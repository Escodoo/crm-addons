# Copyright 2026 - TODAY, Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

# Click ids in the order they are preferred when a URL carries more than one.
CLICK_ID_TYPES = [
    ("gclid", "Google Click ID (gclid)"),
    ("gbraid", "Google iOS App Click ID (gbraid)"),
    ("wbraid", "Google iOS Web Click ID (wbraid)"),
    ("fbclid", "Meta Click ID (fbclid)"),
]
CLICK_ID_PLATFORM = {
    "gclid": "google",
    "gbraid": "google",
    "wbraid": "google",
    "fbclid": "meta",
}
PLATFORMS = [("google", "Google Ads"), ("meta", "Meta Ads")]
UTM_PARAMS = ["utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content"]
CHANNELS = [
    ("website_form", "Website Form"),
    ("whatsapp", "WhatsApp"),
    ("webchat", "Web Chat"),
    ("api", "API"),
    ("manual", "Manual"),
]

# One cookie holds the last ad landing, base64url encoded JSON. Other scripts on
# the website, such as a chat widget, can read it to forward the same click.
COOKIE_NAME = "odoo_ads_attribution"
# Google Ads accepts offline conversions up to 90 days after the click.
COOKIE_MAX_AGE = 90 * 24 * 3600
# Until the visitor accepts optional cookies, Odoo deletes the cookie above, so
# the landing waits in the server session under this key and moves to the
# cookie once they accept.
SESSION_KEY = "ads_attribution_landing"
MAX_VALUE_LENGTH = 512
MAX_URL_LENGTH = 1024
