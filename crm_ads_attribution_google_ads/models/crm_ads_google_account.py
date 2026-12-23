# Copyright 2026 - TODAY, Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import logging
import re

import requests

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)

TOKEN_URL = "https://oauth2.googleapis.com/token"
DATA_MANAGER_URL = "https://datamanager.googleapis.com/v1"
TIMEOUT = 30


class GoogleAdsRequestError(UserError):
    """A Data Manager request that failed.

    ``retry`` is True when the failure is temporary (network, rate limit,
    server error) and the same request may succeed later.
    """

    def __init__(self, message, retry=False):
        super().__init__(message)
        self.retry = retry


def normalize_customer_id(value):
    """Google Ads shows customer ids as 123-456-7890; the API wants digits."""
    return re.sub(r"[\s-]", "", value or "") or False


class CrmAdsGoogleAccount(models.Model):
    _name = "crm.ads.google.account"
    _description = "Google Ads Account"
    _order = "name"

    name = fields.Char(required=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company
    )
    customer_id = fields.Char(
        string="Customer ID",
        required=True,
        help="Google Ads account that owns the conversion actions, such as "
        "123-456-7890.",
    )
    login_customer_id = fields.Char(
        string="Manager Customer ID",
        help="Manager account the credentials sign in with, when access to the "
        "account comes through a manager account.",
    )
    client_id = fields.Char(string="OAuth Client ID", groups="base.group_system")
    client_secret = fields.Char(
        string="OAuth Client Secret", groups="base.group_system"
    )
    refresh_token = fields.Char(
        string="OAuth Refresh Token",
        groups="base.group_system",
        help="Refresh token of a Google user with access to the Google Ads "
        "account, granted the scope https://www.googleapis.com/auth/datamanager.",
    )
    conversion_action_ids = fields.One2many(
        "crm.ads.conversion.action", "account_id", string="Conversion Actions"
    )

    @api.constrains("customer_id", "login_customer_id")
    def _check_customer_ids(self):
        for account in self:
            for value in (account.customer_id, account.login_customer_id):
                digits = normalize_customer_id(value)
                if digits and not re.fullmatch(r"\d{10}", digits):
                    raise ValidationError(
                        _(
                            "A Google Ads customer ID has 10 digits, "
                            "such as 123-456-7890."
                        )
                    )

    def _ads_destination(self, conversion_action_id):
        """The Data Manager destination of a conversion action of this account."""
        self.ensure_one()
        destination = {
            "operatingAccount": {
                "accountType": "GOOGLE_ADS",
                "accountId": normalize_customer_id(self.customer_id),
            },
            "productDestinationId": str(conversion_action_id),
        }
        if self.login_customer_id:
            destination["loginAccount"] = {
                "accountType": "GOOGLE_ADS",
                "accountId": normalize_customer_id(self.login_customer_id),
            }
        return destination

    def _ads_access_token(self):
        self.ensure_one()
        account = self.sudo()
        if not (account.client_id and account.client_secret and account.refresh_token):
            raise GoogleAdsRequestError(
                _("Google Ads account %s has no OAuth credentials.", self.name)
            )
        try:
            response = requests.post(
                TOKEN_URL,
                data={
                    "client_id": account.client_id,
                    "client_secret": account.client_secret,
                    "refresh_token": account.refresh_token,
                    "grant_type": "refresh_token",
                },
                timeout=TIMEOUT,
            )
        except requests.RequestException as error:
            raise GoogleAdsRequestError(
                _("Could not reach Google to sign in: %s", error), retry=True
            ) from error
        if response.status_code != 200:
            raise GoogleAdsRequestError(
                _(
                    "Google refused the OAuth credentials of %(account)s: %(error)s",
                    account=self.name,
                    error=self._ads_error_text(response),
                ),
                retry=response.status_code >= 500,
            )
        return response.json()["access_token"]

    @api.model
    def _ads_error_text(self, response):
        try:
            body = response.json()
        except ValueError:
            return response.text[:500]
        error = body.get("error")
        if isinstance(error, dict):
            return error.get("message") or str(error)[:500]
        return body.get("error_description") or str(error or body)[:500]

    def _ads_request(self, method, path, payload=None, params=None):
        """Call the Data Manager API and return the decoded JSON body."""
        self.ensure_one()
        headers = {"Authorization": f"Bearer {self._ads_access_token()}"}
        try:
            response = requests.request(
                method,
                f"{DATA_MANAGER_URL}/{path}",
                json=payload,
                params=params,
                headers=headers,
                timeout=TIMEOUT,
            )
        except requests.RequestException as error:
            raise GoogleAdsRequestError(
                _("Could not reach Google Ads: %s", error), retry=True
            ) from error
        if response.status_code != 200:
            raise GoogleAdsRequestError(
                _(
                    "Google Ads answered %(status)s: %(error)s",
                    status=response.status_code,
                    error=self._ads_error_text(response),
                ),
                retry=response.status_code == 429 or response.status_code >= 500,
            )
        return response.json()

    def action_test_connection(self):
        """Validate a sample event with each conversion action, sending nothing."""
        self.ensure_one()
        actions = self.conversion_action_ids
        if not actions:
            raise UserError(_("Add a conversion action to test the connection."))
        event = {
            "adIdentifiers": {"gclid": "odoo-connection-test"},
            "eventTimestamp": fields.Datetime.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
            "transactionId": "odoo-connection-test",
            "eventSource": "WEB",
        }
        self._ads_request(
            "POST",
            "events:ingest",
            {
                "destinations": [
                    self._ads_destination(action.conversion_action_id)
                    for action in actions
                ],
                "events": [event],
                "validateOnly": True,
            },
        )
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "type": "success",
                "message": _("Google Ads accepted the credentials and the actions."),
            },
        }
