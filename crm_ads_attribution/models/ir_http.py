# Copyright 2026 - TODAY, Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import logging
import time

from odoo import models
from odoo.http import Response, request

from ..const import (
    CLICK_ID_TYPES,
    COOKIE_MAX_AGE,
    COOKIE_NAME,
    MAX_URL_LENGTH,
    MAX_VALUE_LENGTH,
    UTM_PARAMS,
)
from .crm_ads_touch import encode_payload

_logger = logging.getLogger(__name__)


class IrHttp(models.AbstractModel):
    _inherit = "ir.http"

    @classmethod
    def _ads_landing_payload(cls):
        """The ad data of the current request, or an empty dict.

        A landing counts when the URL has a click id or any UTM parameter.
        """
        params = request.params
        payload = {}
        for key in [click_type for click_type, _label in CLICK_ID_TYPES] + UTM_PARAMS:
            value = params.get(key)
            if isinstance(value, str) and value.strip():
                payload[key] = value.strip()[:MAX_VALUE_LENGTH]
        if not payload:
            return {}
        httprequest = request.httprequest
        payload["landing_url"] = httprequest.url[:MAX_URL_LENGTH]
        if httprequest.referrer:
            payload["referrer"] = httprequest.referrer[:MAX_URL_LENGTH]
        payload["clicked_at"] = int(time.time())
        return payload

    @classmethod
    def _ads_store_landing(cls, response):
        """Keep the latest ad landing in a cookie for the forms that follow.

        A new landing replaces the previous one, so the attribution follows
        the last ad the visitor clicked.
        """
        payload = cls._ads_landing_payload()
        if not payload:
            return
        response = Response.load(response)
        response.set_cookie(
            COOKIE_NAME,
            encode_payload(payload),
            max_age=COOKIE_MAX_AGE,
            domain=cls.get_utm_domain_cookies(),
            samesite="Lax",
            cookie_type="optional",
        )

    @classmethod
    def _post_dispatch(cls, response):
        try:
            cls._ads_store_landing(response)
        except Exception:
            # Tracking must never break the page the visitor asked for.
            _logger.debug("Could not store the ad landing cookie", exc_info=True)
        return super()._post_dispatch(response)
