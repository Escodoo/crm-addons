# Copyright 2026 - TODAY, Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import api, fields, models
from odoo.osv import expression

from ..const import VBSELL_MEETING_LOOKBACK_DAYS


class CalendarEvent(models.Model):
    _inherit = "calendar.event"

    @api.model_create_multi
    def create(self, vals_list):
        events = super().create(vals_list)
        events._vbsell_link_opportunities()
        return events

    def write(self, vals):
        result = super().write(vals)
        if not self.env.context.get("vbsell_skip_meeting_link"):
            self._vbsell_link_opportunities()
        return result

    def _vbsell_link_opportunities(self):
        """Link each Google meeting to the one open VBSell opportunity.

        The same routine runs when the event arrives and when the lead is
        created afterwards. An opportunity that is already set is kept.
        """
        if self.env.context.get("vbsell_skip_meeting_link"):
            return
        for event in self:
            event._vbsell_link_opportunity()

    def _vbsell_link_opportunity(self):
        self.ensure_one()
        if self.opportunity_id or not self._vbsell_is_linkable_event():
            return
        lead = self._vbsell_matching_lead()
        if not lead:
            return
        self.sudo().with_context(vbsell_skip_meeting_link=True).write(
            {"opportunity_id": lead.id}
        )
        # Calendar logs the meeting only when the opportunity is already
        # set during create. A Google sync does not know the lead yet.
        lead.log_meeting(self.name, self.start, self.duration)

    def _vbsell_is_linkable_event(self):
        self.ensure_one()
        return self._vbsell_is_google_event() and self._vbsell_within_window()

    def _vbsell_is_google_event(self):
        """True when this event was synced from Google Calendar.

        Without the Google module the field does not exist and nothing is
        linked. A manual Odoo meeting stays untouched.
        """
        self.ensure_one()
        if "google_id" not in self._fields:
            return False
        return bool(self.google_id)

    def _vbsell_within_window(self):
        self.ensure_one()
        return bool(self.start) and self.start >= self._vbsell_meeting_threshold()

    @api.model
    def _vbsell_meeting_threshold(self):
        return fields.Datetime.subtract(
            fields.Datetime.now(), days=VBSELL_MEETING_LOOKBACK_DAYS
        )

    def _vbsell_matching_lead(self):
        self.ensure_one()
        domain = self._vbsell_lead_domain()
        if not domain:
            return self.env["crm.lead"]
        leads = self.env["crm.lead"].sudo().search(domain)
        if len(leads) != 1:
            return self.env["crm.lead"]
        return leads

    def _vbsell_lead_domain(self):
        """Match the customer on the event, limited to one company."""
        self.ensure_one()
        clauses = []
        if self.partner_ids:
            clauses.append([("partner_id", "in", self.partner_ids.ids)])
        for email in self._vbsell_attendee_emails():
            clauses.append([("email_from", "=ilike", email)])
        if not clauses:
            return []
        domain = self.env["crm.lead"]._vbsell_open_opportunity_domain()
        company_ids = self._vbsell_company_ids()
        if company_ids:
            domain = expression.AND([domain, [("company_id", "in", company_ids)]])
        return expression.AND([domain, expression.OR(clauses)])

    def _vbsell_attendee_emails(self):
        self.ensure_one()
        raw = list(self.partner_ids.mapped("email"))
        raw.extend(self.attendee_ids.mapped("email"))
        return {email.strip() for email in raw if email and email.strip()}

    def _vbsell_company_ids(self):
        self.ensure_one()
        companies = self.user_id.company_id | self.partner_ids.mapped("company_id")
        return companies.ids

    @api.model
    def _vbsell_events_for_leads(self, leads):
        """Google meetings that can still be attached to these leads."""
        leads = leads.filtered(
            lambda lead: lead.vbsell_opportunity_id
            and lead.type == "opportunity"
            and lead.active
            and lead.probability != 0
        )
        if not leads:
            return self.browse()
        clauses = []
        partners = leads.partner_id
        if partners:
            clauses.append([("partner_ids", "in", partners.ids)])
        emails = {
            email.strip()
            for email in leads.mapped("email_from")
            if email and email.strip()
        }
        for email in emails:
            clauses.append([("partner_ids.email", "=ilike", email)])
            clauses.append([("attendee_ids.email", "=ilike", email)])
        if not clauses:
            return self.browse()
        domain = [
            ("opportunity_id", "=", False),
            ("start", ">=", self._vbsell_meeting_threshold()),
        ]
        if "google_id" in self._fields:
            domain.append(("google_id", "!=", False))
        found = self.search(expression.AND([domain, expression.OR(clauses)]))
        return found.filtered(
            lambda event: event._vbsell_is_google_event()
            and event._vbsell_within_window()
        )
