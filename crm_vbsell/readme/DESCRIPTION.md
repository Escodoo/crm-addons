Synchronize Odoo CRM opportunities with VBSell.

Inbound stage changes arrive on a signed webhook. Outbound stage, won and lost changes
are sent back to the VBSell API by a retried job. Writes that came from VBSell are not
pushed again.

When the module `crm_ads_attribution` is installed, the ad click that VBSell tied
to the opportunity (WhatsApp reference or web chat landing) is recorded as an ad
touch on the lead, so the lead can be sent back to the ad network as an offline
conversion. A lead created earlier gets the touch on its next stage change.
