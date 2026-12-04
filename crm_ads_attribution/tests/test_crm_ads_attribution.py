# Copyright 2026 - TODAY, Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from datetime import datetime, timedelta

from odoo.tests.common import HttpCase, TransactionCase, tagged

from ..const import COOKIE_NAME
from ..models.crm_ads_touch import decode_payload, encode_payload


class TestAdsPayload(TransactionCase):
    def test_encode_decode_round_trip(self):
        payload = {"gclid": "Cj0-abc_123", "utm_campaign": "erp odoo ç"}
        self.assertEqual(decode_payload(encode_payload(payload)), payload)

    def test_decode_rejects_garbage(self):
        for value in (None, "", "not base64 !", encode_payload(["a", "list"])):
            self.assertEqual(decode_payload(value), {})

    def test_values_keep_known_keys_only(self):
        touch_model = self.env["crm.ads.touch"]
        values = touch_model._ads_values_from_payload(
            {
                "wbraid": "w-1",
                "fbclid": "fb-1",
                "utm_source": "google",
                "utm_term": "x" * 2000,
                "evil": "drop me",
                "landing_url": "https://example.com/?wbraid=w-1",
                "clicked_at": 1764633600,
            }
        )
        # gclid, gbraid and wbraid are preferred over fbclid.
        self.assertEqual(values["click_id_type"], "wbraid")
        self.assertEqual(values["click_id"], "w-1")
        self.assertEqual(len(values["utm_term"]), 512)
        self.assertNotIn("evil", values)
        self.assertEqual(values["clicked_at"], datetime(2025, 12, 2, 0, 0))

    def test_values_without_ad_data(self):
        touch_model = self.env["crm.ads.touch"]
        self.assertEqual(
            touch_model._ads_values_from_payload({"landing_url": "https://x"}), {}
        )
        self.assertEqual(touch_model._ads_values_from_payload("gclid"), {})

    def test_timestamp_parsing(self):
        parse = self.env["crm.ads.touch"]._ads_parse_timestamp
        self.assertEqual(
            parse("2025-12-02T03:00:00-03:00"), datetime(2025, 12, 2, 6, 0)
        )
        self.assertEqual(parse("2025-12-02T06:00:00Z"), datetime(2025, 12, 2, 6, 0))
        future = datetime.utcnow() + timedelta(days=2)
        self.assertFalse(parse(future.isoformat()))
        self.assertFalse(parse("yesterday"))
        self.assertFalse(parse(True))


class TestLeadTouches(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.lead = cls.env["crm.lead"].create({"name": "Ad lead"})

    def test_add_touch_sets_attribution(self):
        touch = self.lead._ads_add_touch(
            {"gclid": "g-1", "utm_campaign": "ERP Search", "clicked_at": 1764633600},
            channel="whatsapp",
        )
        self.assertEqual(touch.channel, "whatsapp")
        self.assertEqual(touch.platform, "google")
        self.assertEqual(self.lead.ads_touch_id, touch)
        self.assertEqual(self.lead.ads_click_id, "g-1")
        self.assertEqual(self.lead.ads_platform, "google")
        self.assertEqual(self.lead.ads_touch_count, 1)

    def test_latest_touch_with_click_id_wins(self):
        older = self.lead._ads_add_touch({"gclid": "g-old", "clicked_at": 1764000000})
        newer = self.lead._ads_add_touch({"fbclid": "f-new", "clicked_at": 1764600000})
        self.lead._ads_add_touch({"utm_source": "newsletter", "clicked_at": 1764633600})
        self.assertTrue(older)
        self.assertEqual(self.lead.ads_touch_id, newer)
        self.assertEqual(self.lead.ads_platform, "meta")
        self.assertEqual(self.lead.ads_touch_count, 3)

    def test_touch_without_click_id_is_used_when_alone(self):
        touch = self.lead._ads_add_touch({"utm_source": "linkedin"})
        self.assertEqual(self.lead.ads_touch_id, touch)
        self.assertFalse(self.lead.ads_platform)

    def test_same_click_is_not_recorded_twice(self):
        self.lead._ads_add_touch({"gclid": "g-dup"})
        self.assertFalse(self.lead._ads_add_touch({"gclid": "g-dup"}))
        self.assertEqual(self.lead.ads_touch_count, 1)

    def test_payload_without_ad_data_adds_nothing(self):
        self.assertFalse(self.lead._ads_add_touch({"referrer": "https://x"}))
        self.assertFalse(self.lead.ads_touch_ids)

    def test_fills_empty_utm_fields_only(self):
        medium = self.env["utm.medium"].create({"name": "Kept Medium"})
        self.lead.medium_id = medium
        self.lead._ads_add_touch(
            {"gclid": "g-2", "utm_campaign": "Odoo ERP Brasil", "utm_medium": "cpc"}
        )
        self.assertEqual(self.lead.campaign_id.name, "Odoo ERP Brasil")
        self.assertEqual(self.lead.medium_id, medium)

    def test_deleting_lead_removes_touches(self):
        touch = self.lead._ads_add_touch({"gclid": "g-3"})
        self.lead.unlink()
        self.assertFalse(touch.exists())


@tagged("post_install", "-at_install")
class TestAdsWebsite(HttpCase):
    def test_landing_sets_cookie(self):
        response = self.url_open("/?gclid=TeSt-1&utm_campaign=erp")
        payload = decode_payload(response.cookies.get(COOKIE_NAME))
        self.assertEqual(payload["gclid"], "TeSt-1")
        self.assertEqual(payload["utm_campaign"], "erp")
        self.assertIn("gclid=TeSt-1", payload["landing_url"])
        self.assertTrue(payload["clicked_at"])

    def test_page_without_ad_data_sets_no_cookie(self):
        response = self.url_open("/")
        self.assertNotIn(COOKIE_NAME, response.cookies)

    def test_website_form_creates_touch(self):
        self.opener.cookies.set(
            COOKIE_NAME, encode_payload({"gclid": "form-1", "utm_source": "google"})
        )
        response = self.url_open(
            "/website/form/crm.lead",
            data={
                "contact_name": "Ad Visitor",
                "email_from": "ad.visitor@example.com",
                "name": "Odoo implementation",
                "description": "We need an ERP",
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        lead = self.env["crm.lead"].search(
            [("email_from", "=", "ad.visitor@example.com")], limit=1
        )
        self.assertTrue(lead)
        self.assertEqual(lead.ads_click_id, "form-1")
        self.assertEqual(lead.ads_touch_id.channel, "website_form")

    def test_website_form_with_bad_cookie_still_creates_lead(self):
        self.opener.cookies.set(COOKIE_NAME, "%%%broken")
        response = self.url_open(
            "/website/form/crm.lead",
            data={
                "contact_name": "Plain Visitor",
                "email_from": "plain.visitor@example.com",
                "name": "Question",
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        lead = self.env["crm.lead"].search(
            [("email_from", "=", "plain.visitor@example.com")], limit=1
        )
        self.assertTrue(lead)
        self.assertFalse(lead.ads_touch_ids)


@tagged("post_install", "-at_install")
class TestAdsWebsiteConsent(HttpCase):
    """The website shows the cookie bar, so the ad cookie needs consent."""

    def setUp(self):
        super().setUp()
        for website in self.env["website"].search([]):
            website.cookies_bar = True

    def _choose_cookies(self, optional):
        # Odoo's cookie bar writes this JSON as is, without encoding.
        self.opener.cookies.set(
            "website_cookies_bar",
            '{"required": true, "optional": %s}' % ("true" if optional else "false"),
        )

    def _submit_form(self, email):
        response = self.url_open(
            "/website/form/crm.lead",
            data={"contact_name": "Ad Visitor", "email_from": email, "name": "ERP"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        lead = self.env["crm.lead"].search([("email_from", "=", email)], limit=1)
        self.assertTrue(lead)
        return lead

    def test_form_before_choice_uses_session_landing(self):
        self.url_open("/?gclid=pending-1")
        self.assertFalse(self.opener.cookies.get(COOKIE_NAME))
        lead = self._submit_form("pending.visitor@example.com")
        self.assertEqual(lead.ads_click_id, "pending-1")
        self.assertEqual(lead.ads_touch_id.channel, "website_form")

    def test_accepting_moves_landing_to_cookie(self):
        self.url_open("/?gclid=pending-2&utm_campaign=erp")
        self._choose_cookies(optional=True)
        self.url_open("/")
        payload = decode_payload(self.opener.cookies.get(COOKIE_NAME))
        self.assertEqual(payload["gclid"], "pending-2")
        self.assertEqual(payload["utm_campaign"], "erp")
        lead = self._submit_form("accepted.visitor@example.com")
        self.assertEqual(lead.ads_click_id, "pending-2")

    def test_landing_after_accepting_sets_cookie(self):
        self._choose_cookies(optional=True)
        self.url_open("/?gclid=accepted-3")
        payload = decode_payload(self.opener.cookies.get(COOKIE_NAME))
        self.assertEqual(payload["gclid"], "accepted-3")

    def test_refusing_drops_landing(self):
        self.url_open("/?gclid=pending-4")
        self._choose_cookies(optional=False)
        self.url_open("/?gclid=refused-4")
        self.assertFalse(self.opener.cookies.get(COOKIE_NAME))
        lead = self._submit_form("refused.visitor@example.com")
        self.assertFalse(lead.ads_touch_ids)
