# Copyright 2026 - TODAY, Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

{
    "name": "CRM Ads Attribution Google Ads",
    "summary": "Send offline conversions of ad leads to Google Ads",
    "version": "16.0.1.0.0",
    "license": "AGPL-3",
    "author": "Escodoo",
    "website": "https://github.com/Escodoo/crm-addons",
    "maintainers": ["marcelsavegnago"],
    "development_status": "Beta",
    "category": "Sales/CRM",
    "depends": ["crm_ads_attribution"],
    "data": [
        "security/ir.model.access.csv",
        "security/crm_ads_google_ads_security.xml",
        "data/ir_cron.xml",
        "views/crm_ads_google_account_views.xml",
        "views/crm_ads_conversion_action_views.xml",
        "views/crm_ads_conversion_views.xml",
        "views/crm_lead_views.xml",
    ],
    "installable": True,
}
