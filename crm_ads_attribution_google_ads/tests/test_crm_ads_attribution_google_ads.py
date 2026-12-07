# Copyright 2026 - TODAY, Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from datetime import timedelta
from unittest.mock import MagicMock, patch

import requests

from odoo import fields
from odoo.exceptions import ValidationError
from odoo.tests.common import TransactionCase

REQUESTS = (
    "odoo.addons.crm_ads_attribution_google_ads.models.crm_ads_google_account.requests"
)


def fake_response(status, body):
    response = MagicMock(status_code=status, text=str(body))
    response.json.return_value = body
    return response


class TestGoogleAdsConversions(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.stage_new = cls.env["crm.stage"].create({"name": "Ads New", "sequence": 1})
        cls.stage_qualified = cls.env["crm.stage"].create(
            {"name": "Ads Qualified", "sequence": 2}
        )
        cls.account = cls.env["crm.ads.google.account"].create(
            {
                "name": "Test Ads",
                "customer_id": "123-456-7890",
                "client_id": "client",
                "client_secret": "secret",
                "refresh_token": "refresh",
            }
        )
        cls.action = cls.env["crm.ads.conversion.action"].create(
            {
                "name": "Qualified lead",
                "account_id": cls.account.id,
                "conversion_action_id": "987654321",
                "stage_id": cls.stage_qualified.id,
                "value_source": "expected_revenue",
            }
        )

    def _lead(self, payload=None, stage=None):
        lead = self.env["crm.lead"].create(
            {
                "name": "Ad lead",
                "type": "opportunity",
                "stage_id": (stage or self.stage_new).id,
                "expected_revenue": 1500.0,
            }
        )
        if payload is not None:
            lead._ads_add_touch(payload, channel="website_form")
        return lead

    # Queue

    def test_reaching_the_stage_queues_a_conversion(self):
        lead = self._lead({"gclid": "click-1"})
        self.assertFalse(lead.ads_conversion_ids)
        lead.stage_id = self.stage_qualified
        conversion = lead.ads_conversion_ids
        self.assertEqual(len(conversion), 1)
        self.assertEqual(conversion.state, "pending")
        self.assertEqual(conversion.click_id_type, "gclid")
        self.assertEqual(conversion.click_id, "click-1")
        self.assertEqual(conversion.value, 1500.0)
        self.assertEqual(conversion.currency_id, lead.company_currency)
        self.assertEqual(
            conversion.transaction_id,
            "odoo-lead-%s-action-%s" % (lead.id, self.action.id),
        )

    def test_conversion_is_queued_once(self):
        lead = self._lead({"gclid": "click-2"})
        lead.stage_id = self.stage_qualified
        lead.stage_id = self.stage_new
        lead.stage_id = self.stage_qualified
        self.assertEqual(len(lead.ads_conversion_ids), 1)

    def test_click_matched_after_the_stage_queues_a_conversion(self):
        lead = self._lead(stage=self.stage_qualified)
        self.assertFalse(lead.ads_conversion_ids)
        lead._ads_add_touch({"wbraid": "braid-3"}, channel="whatsapp")
        self.assertEqual(lead.ads_conversion_ids.click_id_type, "wbraid")

    def test_leads_without_google_click_are_ignored(self):
        lead = self._lead({"fbclid": "meta-4", "utm_source": "facebook"})
        lead.stage_id = self.stage_qualified
        plain = self._lead({"utm_source": "newsletter"})
        plain.stage_id = self.stage_qualified
        self.assertFalse(lead.ads_conversion_ids | plain.ads_conversion_ids)

    def test_old_click_is_not_sent(self):
        clicked_at = fields.Datetime.now() - timedelta(days=95)
        lead = self._lead({"gclid": "old-5", "clicked_at": clicked_at.isoformat()})
        lead.stage_id = self.stage_qualified
        self.assertEqual(lead.ads_conversion_ids.state, "skipped")

    def test_customer_id_must_have_ten_digits(self):
        with self.assertRaises(ValidationError):
            self.account.customer_id = "12345"

    # Upload

    def _send(self, *conversions, ingest_response=None):
        with patch(REQUESTS) as mocked:
            mocked.RequestException = requests.RequestException
            mocked.post.return_value = fake_response(200, {"access_token": "token"})
            mocked.request.return_value = ingest_response or fake_response(
                200, {"requestId": "req-1"}
            )
            self.env["crm.ads.conversion"].browse(
                [conversion.id for conversion in conversions]
            )._ads_upload()
        return mocked

    def test_upload_sends_the_events(self):
        lead = self._lead({"gclid": "click-6"})
        lead.stage_id = self.stage_qualified
        conversion = lead.ads_conversion_ids
        mocked = self._send(conversion)

        method, url = mocked.request.call_args.args
        payload = mocked.request.call_args.kwargs["json"]
        self.assertEqual(method, "POST")
        self.assertTrue(url.endswith("/v1/events:ingest"))
        self.assertEqual(
            mocked.request.call_args.kwargs["headers"]["Authorization"], "Bearer token"
        )
        self.assertEqual(
            payload["destinations"],
            [
                {
                    "operatingAccount": {
                        "accountType": "GOOGLE_ADS",
                        "accountId": "1234567890",
                    },
                    "productDestinationId": "987654321",
                }
            ],
        )
        event = payload["events"][0]
        self.assertEqual(event["adIdentifiers"], {"gclid": "click-6"})
        self.assertEqual(event["conversionValue"], 1500.0)
        self.assertEqual(event["currency"], lead.company_currency.name)
        self.assertEqual(event["transactionId"], conversion.transaction_id)
        self.assertRegex(event["eventTimestamp"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertEqual(conversion.state, "sent")
        self.assertEqual(conversion.request_id, "req-1")

    def test_rejected_request_marks_the_conversions(self):
        lead = self._lead({"gclid": "click-7"})
        lead.stage_id = self.stage_qualified
        self._send(
            lead.ads_conversion_ids,
            ingest_response=fake_response(
                403, {"error": {"message": "The caller does not have permission"}}
            ),
        )
        self.assertEqual(lead.ads_conversion_ids.state, "error")
        self.assertIn("permission", lead.ads_conversion_ids.message)

    def test_temporary_failure_keeps_the_conversion_to_send(self):
        lead = self._lead({"gclid": "click-8"})
        lead.stage_id = self.stage_qualified
        self._send(lead.ads_conversion_ids, ingest_response=fake_response(503, {}))
        self.assertEqual(lead.ads_conversion_ids.state, "pending")
        self.assertIn("503", lead.ads_conversion_ids.message)

    # Status

    def test_partial_success_maps_errors_by_index(self):
        first = self._lead({"gclid": "click-9"})
        second = self._lead({"gclid": "click-10"})
        (first | second).write({"stage_id": self.stage_qualified.id})
        conversions = first.ads_conversion_ids | second.ads_conversion_ids
        self._send(*conversions)
        bad = second.ads_conversion_ids
        status = {
            "requestStatusPerDestination": [
                {
                    "requestStatus": "PARTIAL_SUCCESS",
                    "errorInfo": {
                        "errorCounts": [
                            {
                                "recordCount": "1",
                                "reason": "PROCESSING_ERROR_REASON_INVALID_GCLID",
                                "recordIndices": [bad.request_index],
                            }
                        ]
                    },
                }
            ]
        }
        with patch(REQUESTS) as mocked:
            mocked.RequestException = requests.RequestException
            mocked.post.return_value = fake_response(200, {"access_token": "token"})
            mocked.request.return_value = fake_response(200, status)
            conversions._ads_check_status()
        self.assertEqual(
            mocked.request.call_args.kwargs["params"], {"requestId": "req-1"}
        )
        self.assertEqual(first.ads_conversion_ids.state, "done")
        self.assertEqual(bad.state, "error")
        self.assertIn("INVALID_GCLID", bad.message)

    def test_processing_keeps_the_conversion_sent(self):
        lead = self._lead({"gclid": "click-11"})
        lead.stage_id = self.stage_qualified
        self._send(lead.ads_conversion_ids)
        lead.ads_conversion_ids._ads_apply_status(
            {"requestStatusPerDestination": [{"requestStatus": "PROCESSING"}]}
        )
        self.assertEqual(lead.ads_conversion_ids.state, "sent")

    def test_send_again_requeues_a_rejected_conversion(self):
        lead = self._lead({"gclid": "click-12"})
        lead.stage_id = self.stage_qualified
        conversion = lead.ads_conversion_ids
        conversion.write({"state": "error", "message": "rejected"})
        conversion.action_retry()
        self.assertEqual(conversion.state, "pending")
        self.assertFalse(conversion.message)
