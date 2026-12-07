# Copyright 2026 - TODAY, Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import logging
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .crm_ads_google_account import GoogleAdsRequestError

_logger = logging.getLogger(__name__)

# Click ids the Data Manager API accepts as Google Ads ad identifiers.
GOOGLE_CLICK_ID_TYPES = ("gclid", "gbraid", "wbraid")
# Google Ads drops conversions of clicks older than this.
MAX_CLICK_AGE = timedelta(days=90)
# Events per Data Manager ingest request.
BATCH_SIZE = 2000


class CrmAdsConversion(models.Model):
    _name = "crm.ads.conversion"
    _description = "Google Ads Offline Conversion"
    _order = "event_time desc, id desc"
    _rec_name = "action_id"

    lead_id = fields.Many2one(
        "crm.lead", required=True, ondelete="cascade", index=True, readonly=True
    )
    action_id = fields.Many2one(
        "crm.ads.conversion.action",
        string="Conversion Action",
        required=True,
        ondelete="cascade",
        readonly=True,
    )
    company_id = fields.Many2one(related="action_id.company_id", store=True, index=True)
    touch_id = fields.Many2one("crm.ads.touch", ondelete="set null", readonly=True)
    click_id_type = fields.Char(readonly=True)
    click_id = fields.Char(string="Click ID", readonly=True)
    event_time = fields.Datetime(
        required=True,
        readonly=True,
        help="When the lead reached the stage of the conversion action.",
    )
    value = fields.Monetary(currency_field="currency_id", readonly=True)
    currency_id = fields.Many2one("res.currency", readonly=True)
    transaction_id = fields.Char(
        readonly=True,
        help="Google Ads keeps the first conversion it receives with this id.",
    )
    state = fields.Selection(
        [
            ("pending", "To Send"),
            ("sent", "Processing"),
            ("done", "Accepted"),
            ("error", "Rejected"),
            ("skipped", "Not Sent"),
        ],
        required=True,
        default="pending",
        index=True,
        readonly=True,
    )
    request_id = fields.Char(string="Request ID", readonly=True, copy=False)
    request_index = fields.Integer(readonly=True, copy=False)
    sent_at = fields.Datetime(readonly=True, copy=False)
    message = fields.Text(readonly=True, copy=False)

    _sql_constraints = [
        (
            "lead_action_unique",
            "unique(lead_id, action_id)",
            "A lead is converted once per conversion action.",
        )
    ]

    @api.model
    def _ads_prepare(self, lead, action):
        """Values of the conversion of ``lead`` for ``action``, or None.

        None when the lead has no Google Ads click to report.
        """
        touch = lead.ads_touch_id
        if not touch.click_id or touch.click_id_type not in GOOGLE_CLICK_ID_TYPES:
            return None
        now = fields.Datetime.now()
        value, currency = action._ads_value(lead)
        values = {
            "lead_id": lead.id,
            "action_id": action.id,
            "touch_id": touch.id,
            "click_id_type": touch.click_id_type,
            "click_id": touch.click_id,
            "event_time": now,
            "value": value,
            "currency_id": currency.id if currency else False,
            "transaction_id": "odoo-lead-%s-action-%s" % (lead.id, action.id),
        }
        if touch.clicked_at and now - touch.clicked_at > MAX_CLICK_AGE:
            values.update(
                state="skipped",
                message=_("The click is older than 90 days; Google Ads ignores it."),
            )
        return values

    def _ads_event(self):
        self.ensure_one()
        event = {
            "adIdentifiers": {self.click_id_type: self.click_id},
            "eventTimestamp": self.event_time.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "transactionId": self.transaction_id,
            "eventSource": "WEB",
        }
        if self.value and self.currency_id:
            event["conversionValue"] = self.value
            event["currency"] = self.currency_id.name
        return event

    def _ads_upload(self):
        """Send the pending conversions, one request per conversion action."""
        pending = self.filtered(lambda conversion: conversion.state == "pending")
        for action in pending.action_id:
            batch_all = pending.filtered(lambda c, a=action: c.action_id == a)
            for start in range(0, len(batch_all), BATCH_SIZE):
                batch = batch_all[start : start + BATCH_SIZE]
                batch._ads_upload_batch(action)

    def _ads_upload_batch(self, action):
        account = action.account_id
        payload = {
            "destinations": [account._ads_destination(action.conversion_action_id)],
            "events": [conversion._ads_event() for conversion in self],
        }
        try:
            body = account._ads_request("POST", "events:ingest", payload)
        except GoogleAdsRequestError as error:
            message = str(error.args[0] if error.args else error)
            if error.retry:
                _logger.warning("Google Ads upload will be retried: %s", message)
                self.write({"message": message})
            else:
                self.write({"state": "error", "message": message})
            return
        now = fields.Datetime.now()
        for index, conversion in enumerate(self):
            conversion.write(
                {
                    "state": "sent",
                    "request_id": body.get("requestId"),
                    "request_index": index,
                    "sent_at": now,
                    "message": False,
                }
            )

    def _ads_check_status(self):
        """Ask Google Ads how the sent conversions were processed."""
        sent = self.filtered(
            lambda conversion: conversion.state == "sent" and conversion.request_id
        )
        for request_id in set(sent.mapped("request_id")):
            batch = sent.filtered(lambda c, r=request_id: c.request_id == r)
            account = batch.action_id.account_id[:1]
            try:
                body = account._ads_request(
                    "GET", "requestStatus:retrieve", params={"requestId": request_id}
                )
            except GoogleAdsRequestError as error:
                _logger.warning(
                    "Could not read the Google Ads request %s: %s", request_id, error
                )
                continue
            batch._ads_apply_status(body)

    def _ads_apply_status(self, body):
        statuses = body.get("requestStatusPerDestination") or [{}]
        status = statuses[0]
        state = status.get("requestStatus")
        if state not in ("SUCCESS", "FAILED", "PARTIAL_SUCCESS"):
            return
        reasons = {}
        unindexed_reason = False
        for error in (status.get("errorInfo") or {}).get("errorCounts") or []:
            reason = error.get("reason") or "PROCESSING_ERROR_REASON_UNSPECIFIED"
            indices = error.get("recordIndices") or []
            for index in indices:
                reasons[int(index)] = reason
            if not indices:
                unindexed_reason = reason
        for conversion in self:
            reason = reasons.get(conversion.request_index)
            if not reason and state == "FAILED":
                reason = unindexed_reason or "PROCESSING_ERROR_REASON_UNSPECIFIED"
            if reason:
                conversion.write(
                    {"state": "error", "message": self._ads_reason_text(reason)}
                )
            else:
                conversion.write({"state": "done", "message": False})

    @api.model
    def _ads_reason_text(self, reason):
        short = reason.replace("PROCESSING_ERROR_REASON_", "")
        explained = {
            "INVALID_GCLID": _("Google could not read the click id."),
            "INVALID_GBRAID": _("Google could not read the click id."),
            "INVALID_WBRAID": _("Google could not read the click id."),
            "INVALID_CLICK": _("The click did not come from a Google Ads campaign."),
            "CLICK_NOT_FOUND": _("Google Ads does not know this click."),
            "EXPIRED_CLICK": _(
                "The click is older than the conversion window of the action."
            ),
            "TOO_RECENT_CLICK": _(
                "The click is too recent; Google Ads accepts it a few hours later."
            ),
            "CONVERSION_PRECEDES_CLICK": _("The conversion is older than the click."),
            "DUPLICATE_TRANSACTION_ID": _("Google Ads already has this conversion."),
            "DESTINATION_TOO_RECENTLY_CREATED": _(
                "The conversion action is new; try again in a few hours."
            ),
        }.get(short)
        return "%s (%s)" % (explained, short) if explained else short

    @api.model
    def _cron_send(self):
        """Read the status of sent conversions, then send the pending ones."""
        self.search([("state", "=", "sent")])._ads_check_status()
        self.search([("state", "=", "pending")])._ads_upload()

    def action_send(self):
        if not self.filtered(lambda conversion: conversion.state == "pending"):
            raise UserError(_("Only conversions to send can be sent."))
        self._ads_upload()

    def action_check_status(self):
        self._ads_check_status()

    def action_retry(self):
        self.filtered(lambda c: c.state in ("error", "skipped")).write(
            {
                "state": "pending",
                "event_time": fields.Datetime.now(),
                "request_id": False,
                "message": False,
            }
        )
