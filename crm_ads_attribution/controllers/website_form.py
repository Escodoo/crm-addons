# Copyright 2026 - TODAY, Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import logging

from odoo.addons.website_crm.controllers.website_form import WebsiteForm

from ..const import COOKIE_NAME
from ..models.crm_ads_touch import decode_payload

_logger = logging.getLogger(__name__)


class WebsiteFormAdsAttribution(WebsiteForm):
    def insert_record(self, request, model, values, custom, meta=None):
        record_id = super().insert_record(request, model, values, custom, meta=meta)
        if record_id and model.sudo().model == "crm.lead":
            self._ads_attach_landing(request, record_id)
        return record_id

    def _ads_attach_landing(self, request, lead_id):
        payload = decode_payload(request.httprequest.cookies.get(COOKIE_NAME))
        if not payload:
            # Sent before the visitor chose on the cookie bar: the landing is
            # still in the session.
            ir_http = request.env["ir.http"]
            if ir_http._ads_cookie_consent() is None:
                payload = ir_http._ads_pending_landing()
        if not payload:
            return
        lead = request.env["crm.lead"].sudo().browse(lead_id).exists()
        if not lead:
            return
        try:
            with request.env.cr.savepoint():
                lead._ads_add_touch(payload, channel="website_form")
        except Exception:
            # The lead is already saved; a bad cookie must not lose it.
            _logger.exception("Could not record the ad touch of lead %s", lead_id)
