The cookie `odoo_ads_attribution` is an optional cookie. When the website cookie
bar is enabled, it is stored only after the visitor accepts optional cookies.
Until the visitor chooses, the landing waits in the Odoo session: a form sent
in the meantime still gets the touch, and the landing moves to the cookie on
the first page after the visitor accepts. When the visitor accepts essential
cookies only, the landing is dropped.

Turn on auto-tagging in Google Ads so the ad links carry `gclid`. For other
networks, add the `utm_*` parameters to the ad links.

Other scripts on the website can read the cookie: its value is base64url
encoded JSON with the same keys that `crm.lead._ads_add_touch()` accepts.
