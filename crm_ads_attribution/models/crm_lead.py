# Copyright 2026 - TODAY, Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import api, fields, models

# Native UTM fields of the lead filled from a touch when they are still empty.
UTM_FIELDS = [
    ("utm_campaign", "campaign_id", "utm.campaign"),
    ("utm_source", "source_id", "utm.source"),
    ("utm_medium", "medium_id", "utm.medium"),
]


class CrmLead(models.Model):
    _inherit = "crm.lead"

    ads_touch_ids = fields.One2many(
        "crm.ads.touch", "lead_id", string="Ad Touches", copy=False
    )
    ads_touch_count = fields.Integer(compute="_compute_ads_touch_id", store=True)
    ads_touch_id = fields.Many2one(
        "crm.ads.touch",
        string="Attributed Touch",
        compute="_compute_ads_touch_id",
        store=True,
        help="The most recent touch with a click id, or the most recent touch "
        "when none has one. Offline conversions are sent for this click.",
    )
    ads_click_id = fields.Char(
        related="ads_touch_id.click_id", string="Ad Click ID", store=True
    )
    ads_click_id_type = fields.Selection(
        related="ads_touch_id.click_id_type", string="Ad Click ID Type"
    )
    ads_platform = fields.Selection(
        related="ads_touch_id.platform", string="Ad Platform", store=True
    )
    ads_clicked_at = fields.Datetime(
        related="ads_touch_id.clicked_at", string="Ad Clicked At"
    )

    @api.depends(
        "ads_touch_ids.click_id", "ads_touch_ids.clicked_at", "ads_touch_ids.lead_id"
    )
    def _compute_ads_touch_id(self):
        for lead in self:
            touches = lead.ads_touch_ids.sorted(
                lambda touch: (touch.clicked_at, touch.id), reverse=True
            )
            with_click = touches.filtered("click_id")
            lead.ads_touch_id = (with_click or touches)[:1]
            lead.ads_touch_count = len(touches)

    def _ads_add_touch(self, payload, channel="api"):
        """Record an ad landing on the lead.

        ``payload`` is a dict with any of ``gclid``, ``gbraid``, ``wbraid``,
        ``fbclid``, the ``utm_*`` parameters, ``landing_url``, ``referrer``,
        ``clicked_at`` (unix seconds or ISO 8601) and ``reference``. It is the
        format of the website cookie and of integrations such as VBSell.

        Returns the new touch, or an empty recordset when the payload has no
        ad data or the same click is already on the lead.
        """
        self.ensure_one()
        touch_model = self.env["crm.ads.touch"].sudo()
        values = touch_model._ads_values_from_payload(payload)
        if not values:
            return touch_model.browse()
        known_clicks = self.sudo().ads_touch_ids.mapped("click_id")
        if values.get("click_id") and values["click_id"] in known_clicks:
            return touch_model.browse()
        touch = touch_model.create(dict(values, lead_id=self.id, channel=channel))
        self._ads_fill_utm(values)
        return touch

    def _ads_fill_utm(self, values):
        """Fill the lead's own campaign, source and medium when they are empty.

        Odoo already sets them from its UTM cookies on website forms, so this
        mostly serves touches that arrive through integrations.
        """
        self.ensure_one()
        lead = self.sudo()
        updates = {}
        for param, field_name, model_name in UTM_FIELDS:
            name = values.get(param)
            if name and not lead[field_name]:
                updates[field_name] = lead._find_or_create_record(model_name, name).id
        if updates:
            lead.write(updates)
