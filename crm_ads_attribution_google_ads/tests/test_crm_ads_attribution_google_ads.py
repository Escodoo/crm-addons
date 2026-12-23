# Copyright 2026 - TODAY, Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from datetime import timedelta
from unittest.mock import MagicMock, patch

import requests

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import TransactionCase

REQUESTS = (
    "odoo.addons.crm_ads_attribution_google_ads.models.crm_ads_google_account.requests"
)
CONVERSION_LOGGER = (
    "odoo.addons.crm_ads_attribution_google_ads.models.crm_ads_conversion"
)


def fake_response(status, body):
    response = MagicMock(status_code=status, text=str(body))
    if isinstance(body, Exception):
        response.json.side_effect = body
    else:
        response.json.return_value = body
    return response


def mock_google(token=None, api=None):
    """Patch requests: ``token`` answers the OAuth call, ``api`` Data Manager.

    Each may be a response or an exception to raise.
    """
    patcher = patch(REQUESTS)
    mocked = patcher.start()
    mocked.RequestException = requests.RequestException
    for attr, answer, default in (
        ("post", token, fake_response(200, {"access_token": "token"})),
        ("request", api, fake_response(200, {"requestId": "req-1"})),
    ):
        answer = default if answer is None else answer
        if isinstance(answer, Exception):
            getattr(mocked, attr).side_effect = answer
        else:
            getattr(mocked, attr).return_value = answer
    return patcher, mocked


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
            f"odoo-lead-{lead.id}-action-{self.action.id}",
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
        with self.assertLogs(CONVERSION_LOGGER, level="WARNING") as logs:
            self._send(lead.ads_conversion_ids, ingest_response=fake_response(503, {}))
        self.assertIn("Google Ads upload will be retried", " ".join(logs.output))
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

    # Coverage of the less common paths

    def _queued(self, click="click-x"):
        lead = self._lead({"gclid": click})
        lead.stage_id = self.stage_qualified
        return lead.ads_conversion_ids

    def _run(self, method, records, token=None, api=None):
        patcher, mocked = mock_google(token, api)
        try:
            result = getattr(records, method)()
        finally:
            patcher.stop()
        return result, mocked

    def test_destination_with_manager_account(self):
        self.account.login_customer_id = "111-222-3333"
        destination = self.account._ads_destination("42")
        self.assertEqual(
            destination["loginAccount"],
            {"accountType": "GOOGLE_ADS", "accountId": "1112223333"},
        )

    def test_missing_credentials_reject_the_conversion(self):
        conversion = self._queued("click-13")
        self.account.refresh_token = False
        self._run("_ads_upload", conversion)
        self.assertEqual(conversion.state, "error")
        self.assertIn("no OAuth credentials", conversion.message)

    def test_refused_credentials_reject_the_conversion(self):
        conversion = self._queued("click-14")
        token = fake_response(
            400, {"error": "invalid_grant", "error_description": "Token revoked"}
        )
        self._run("_ads_upload", conversion, token=token)
        self.assertEqual(conversion.state, "error")
        self.assertIn("Token revoked", conversion.message)

    def test_network_errors_keep_the_conversion_to_send(self):
        conversion = self._queued("click-15")
        with self.assertLogs(CONVERSION_LOGGER, level="WARNING") as logs:
            self._run("_ads_upload", conversion, token=requests.ConnectionError("down"))
            self.assertEqual(conversion.state, "pending")
            self._run("_ads_upload", conversion, api=requests.Timeout("slow"))
        self.assertIn("Could not reach Google to sign in: down", " ".join(logs.output))
        self.assertIn("Could not reach Google Ads: slow", " ".join(logs.output))
        self.assertEqual(conversion.state, "pending")
        self.assertIn("slow", conversion.message)

    def test_error_body_that_is_not_json(self):
        conversion = self._queued("click-16")
        response = fake_response(400, ValueError("not json"))
        response.text = "<html>Bad request</html>"
        self._run("_ads_upload", conversion, api=response)
        self.assertIn("Bad request", conversion.message)

    def test_test_connection_validates_only(self):
        result, mocked = self._run("action_test_connection", self.account)
        payload = mocked.request.call_args.kwargs["json"]
        self.assertTrue(payload["validateOnly"])
        self.assertEqual(len(payload["destinations"]), 1)
        self.assertEqual(result["params"]["type"], "success")

    def test_test_connection_needs_an_action(self):
        account = self.account.copy({"name": "Empty"})
        with self.assertRaises(UserError):
            account.action_test_connection()

    def test_value_sources(self):
        self.action.value_source = "none"
        event = self._queued("click-17")._ads_event()
        self.assertNotIn("conversionValue", event)
        self.action.write({"value_source": "fixed", "fixed_value": 80.0})
        lead = self._lead({"gclid": "click-18"})
        value, currency = self.action._ads_value(lead)
        self.assertEqual((value, currency), (80.0, self.action.currency_id))

    def test_status_read_failure_keeps_the_conversion_sent(self):
        conversion = self._queued("click-19")
        self._send(conversion)
        with self.assertLogs(CONVERSION_LOGGER, level="WARNING") as logs:
            self._run("_ads_check_status", conversion, api=fake_response(500, {}))
        self.assertIn(
            "Could not read the Google Ads request req-1", " ".join(logs.output)
        )
        self.assertEqual(conversion.state, "sent")

    def test_failed_request_without_indices(self):
        conversion = self._queued("click-20")
        self._send(conversion)
        conversion._ads_apply_status(
            {
                "requestStatusPerDestination": [
                    {
                        "requestStatus": "FAILED",
                        "errorInfo": {
                            "errorCounts": [
                                {"reason": "PROCESSING_ERROR_REASON_EXPIRED_CLICK"}
                            ]
                        },
                    }
                ]
            }
        )
        self.assertEqual(conversion.state, "error")
        self.assertIn("conversion window", conversion.message)

    def test_cron_sends_and_reads_the_status(self):
        conversion = self._queued("click-21")
        self._run("_cron_send", self.env["crm.ads.conversion"])
        self.assertEqual(conversion.state, "sent")
        success = fake_response(
            200, {"requestStatusPerDestination": [{"requestStatus": "SUCCESS"}]}
        )
        self._run("_cron_send", self.env["crm.ads.conversion"], api=success)
        self.assertEqual(conversion.state, "done")

    def test_manual_buttons(self):
        conversion = self._queued("click-22")
        self._run("action_send", conversion)
        self.assertEqual(conversion.state, "sent")
        with self.assertRaises(UserError):
            conversion.action_send()
        success = fake_response(
            200, {"requestStatusPerDestination": [{"requestStatus": "SUCCESS"}]}
        )
        self._run("action_check_status", conversion, api=success)
        self.assertEqual(conversion.state, "done")

    def test_action_checks_and_counts(self):
        with self.assertRaises(ValidationError):
            self.action.conversion_action_id = "AW-123"
        self._queued("click-23")
        self.assertEqual(self.action.conversion_count, 1)
        window = self.action.action_view_conversions()
        self.assertEqual(window["domain"], [("action_id", "=", self.action.id)])

    def test_queue_matches_stage_and_company(self):
        self.env["crm.lead"]._ads_queue_conversions()
        other_stage = self.action.copy(
            {"name": "New lead", "stage_id": self.stage_new.id}
        )
        waiting = self._lead({"gclid": "click-24"})
        qualified = self._lead({"gclid": "click-25"}, stage=self.stage_qualified)
        (waiting | qualified)._ads_queue_conversions()
        self.assertEqual(waiting.ads_conversion_ids.action_id, other_stage)
        self.assertEqual(qualified.ads_conversion_ids.action_id, self.action)
        company = self.env["res.company"].create({"name": "Other Ads Company"})
        foreign = self._lead({"gclid": "click-26"})
        foreign.write({"company_id": company.id, "team_id": False, "user_id": False})
        foreign.stage_id = self.stage_qualified
        self.assertNotIn(self.action, foreign.ads_conversion_ids.action_id)
