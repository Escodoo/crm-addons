- Leads that came from an ad show the tab **Ad Attribution** with the
  attributed click and the list of touches.
- The filters **From Ads** and **From Google Ads** and the grouping **Ad
  Platform** are in the pipeline search.
- **CRM > Reporting > Ad Touches** lists every touch, by campaign, channel and
  platform.
- An integration records a touch with:

  ```python
  lead._ads_add_touch(
      {"gclid": "...", "utm_campaign": "odoo-erp", "clicked_at": 1764633600},
      channel="whatsapp",
  )
  ```
