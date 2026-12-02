# Copyright 2026 - TODAY, Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64
import binascii
import json
from datetime import datetime, timezone

from odoo import api, fields, models

from ..const import (
    CHANNELS,
    CLICK_ID_PLATFORM,
    CLICK_ID_TYPES,
    MAX_URL_LENGTH,
    MAX_VALUE_LENGTH,
    PLATFORMS,
    UTM_PARAMS,
)


def encode_payload(payload):
    """Serialize a landing payload into a cookie-safe string."""
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True)
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_payload(value):
    """Read a cookie written by :func:`encode_payload`.

    A missing, truncated or tampered cookie gives an empty dict: attribution
    is best effort and must never block a form submission.
    """
    if not value:
        return {}
    try:
        padded = value + "=" * (-len(value) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode()).decode())
    except (binascii.Error, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


class CrmAdsTouch(models.Model):
    """One ad landing that led to a lead.

    A lead can have several touches: a website form, then a WhatsApp
    conversation started from another ad. The lead keeps all of them and
    picks one as its attribution, see ``crm.lead.ads_touch_id``.
    """

    _name = "crm.ads.touch"
    _description = "CRM Ad Touch"
    _order = "clicked_at desc, id desc"
    _rec_name = "click_id"

    lead_id = fields.Many2one("crm.lead", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="lead_id.company_id", store=True, index=True)
    channel = fields.Selection(CHANNELS, required=True, default="manual")
    click_id_type = fields.Selection(CLICK_ID_TYPES, string="Click ID Type")
    click_id = fields.Char(string="Click ID", index="btree_not_null")
    platform = fields.Selection(
        PLATFORMS,
        compute="_compute_platform",
        store=True,
        help="Ad network that issued the click id.",
    )
    utm_source = fields.Char(string="UTM Source")
    utm_medium = fields.Char(string="UTM Medium")
    utm_campaign = fields.Char(string="UTM Campaign")
    utm_term = fields.Char(string="UTM Term")
    utm_content = fields.Char(string="UTM Content")
    landing_url = fields.Char()
    referrer = fields.Char()
    clicked_at = fields.Datetime(
        required=True,
        default=fields.Datetime.now,
        help="When the visitor landed from the ad. Google Ads needs it to "
        "accept an offline conversion.",
    )
    reference = fields.Char(
        help="Code that tied this touch to the lead outside the website, "
        "such as the reference sent in a WhatsApp message.",
    )

    @api.depends("click_id_type", "click_id")
    def _compute_platform(self):
        for touch in self:
            touch.platform = (
                CLICK_ID_PLATFORM.get(touch.click_id_type) if touch.click_id else False
            )

    @api.model
    def _ads_values_from_payload(self, payload):
        """Turn an untrusted landing payload into ``crm.ads.touch`` values.

        The payload comes from a browser cookie or from an integration, so
        unknown keys are dropped and every value is cut to a safe length.
        Returns an empty dict when the payload carries no ad data at all.
        """
        if not isinstance(payload, dict):
            return {}

        def text(key, limit=MAX_VALUE_LENGTH):
            value = payload.get(key)
            if value is None or isinstance(value, (dict, list)):
                return False
            value = str(value).strip()
            return value[:limit] or False

        values = {}
        for click_type, _label in CLICK_ID_TYPES:
            click_id = text(click_type)
            if click_id:
                values.update(click_id_type=click_type, click_id=click_id)
                break
        for param in UTM_PARAMS:
            value = text(param)
            if value:
                values[param] = value
        if not values:
            return {}
        for key in ("landing_url", "referrer"):
            value = text(key, MAX_URL_LENGTH)
            if value:
                values[key] = value
        reference = text("reference")
        if reference:
            values["reference"] = reference
        clicked_at = self._ads_parse_timestamp(payload.get("clicked_at"))
        if clicked_at:
            values["clicked_at"] = clicked_at
        return values

    @api.model
    def _ads_parse_timestamp(self, value):
        """Accept unix seconds or an ISO 8601 string, return a naive UTC datetime."""
        if value in (None, "", False):
            return False
        try:
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                moment = datetime.fromtimestamp(value, timezone.utc)
            else:
                moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except (OverflowError, OSError, ValueError):
            return False
        if moment.tzinfo:
            moment = moment.astimezone(timezone.utc).replace(tzinfo=None)
        if moment > fields.Datetime.now():
            return False
        return moment
