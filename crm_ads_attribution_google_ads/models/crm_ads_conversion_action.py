# Copyright 2026 - TODAY, Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import re

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class CrmAdsConversionAction(models.Model):
    _name = "crm.ads.conversion.action"
    _description = "Google Ads Conversion Action"
    _order = "sequence, id"

    name = fields.Char(required=True)
    active = fields.Boolean(default=True)
    sequence = fields.Integer(default=10)
    account_id = fields.Many2one(
        "crm.ads.google.account",
        string="Google Ads Account",
        required=True,
        ondelete="cascade",
    )
    company_id = fields.Many2one(
        related="account_id.company_id", store=True, index=True
    )
    conversion_action_id = fields.Char(
        string="Conversion Action ID",
        required=True,
        help="ID of a Google Ads conversion action of the type 'Import from "
        "clicks'. Google Ads shows it in the action's URL as ctId.",
    )
    stage_id = fields.Many2one(
        "crm.stage",
        required=True,
        ondelete="restrict",
        help="The conversion is sent when a lead with a Google Ads click "
        "reaches this stage.",
    )
    value_source = fields.Selection(
        [
            ("none", "No value"),
            ("fixed", "Fixed value"),
            ("expected_revenue", "Expected revenue of the lead"),
        ],
        string="Value",
        required=True,
        default="none",
    )
    fixed_value = fields.Monetary(currency_field="currency_id")
    currency_id = fields.Many2one(
        "res.currency",
        required=True,
        default=lambda self: self.env.company.currency_id,
    )
    conversion_count = fields.Integer(compute="_compute_conversion_count")

    @api.constrains("conversion_action_id")
    def _check_conversion_action_id(self):
        for action in self:
            if not re.fullmatch(r"\d+", action.conversion_action_id or ""):
                raise ValidationError(_("The conversion action ID has digits only."))

    def _compute_conversion_count(self):
        groups = self.env["crm.ads.conversion"].read_group(
            [("action_id", "in", self.ids)], ["action_id"], ["action_id"]
        )
        counts = {group["action_id"][0]: group["action_id_count"] for group in groups}
        for action in self:
            action.conversion_count = counts.get(action.id, 0)

    def _ads_value(self, lead):
        """Value and currency of the conversion of ``lead``, or (0, False)."""
        self.ensure_one()
        if self.value_source == "fixed":
            return self.fixed_value, self.currency_id
        if self.value_source == "expected_revenue":
            return lead.expected_revenue, lead.company_currency or self.currency_id
        return 0.0, False

    def action_view_conversions(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id(
            "crm_ads_attribution_google_ads.crm_ads_conversion_action_window"
        )
        action["domain"] = [("action_id", "=", self.id)]
        return action
