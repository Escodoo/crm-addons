# Copyright 2026 - TODAY, Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import api, fields, models


class CrmLead(models.Model):
    _inherit = "crm.lead"

    ads_conversion_ids = fields.One2many(
        "crm.ads.conversion", "lead_id", string="Google Ads Conversions"
    )

    @api.model_create_multi
    def create(self, vals_list):
        leads = super().create(vals_list)
        leads._ads_queue_conversions()
        return leads

    def write(self, vals):
        res = super().write(vals)
        if "stage_id" in vals:
            self._ads_queue_conversions()
        return res

    def _ads_add_touch(self, payload, channel="api"):
        res = super()._ads_add_touch(payload, channel=channel)
        # The click may arrive after the lead reached the stage, such as a
        # WhatsApp reference matched later.
        self._ads_queue_conversions()
        return res

    def _ads_queue_conversions(self):
        """Queue the conversions of the actions tied to the current stage."""
        leads = self.filtered("stage_id")
        if not leads:
            return
        actions = (
            self.env["crm.ads.conversion.action"]
            .sudo()
            .search(
                [
                    ("stage_id", "in", leads.stage_id.ids),
                    ("account_id.active", "=", True),
                ]
            )
        )
        if not actions:
            return
        conversions = self.env["crm.ads.conversion"].sudo()
        existing = {
            (conversion.lead_id.id, conversion.action_id.id)
            for conversion in conversions.search(
                [("lead_id", "in", leads.ids), ("action_id", "in", actions.ids)]
            )
        }
        vals_list = []
        for lead in leads:
            for action in actions:
                if action.stage_id != lead.stage_id:
                    continue
                if lead.company_id and action.company_id != lead.company_id:
                    continue
                if (lead.id, action.id) in existing:
                    continue
                values = conversions._ads_prepare(lead, action)
                if values:
                    vals_list.append(values)
        if vals_list:
            conversions.create(vals_list)
