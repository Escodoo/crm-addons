Record the ad click behind each lead, so that the deals it becomes can be sent
back to the ad networks as offline conversions.

When a visitor lands on the website with a click id (`gclid`, `gbraid`,
`wbraid`, `fbclid`) or UTM parameters in the URL, the landing is kept in a
first-party cookie for 90 days. A lead created later by a website form gets an
**ad touch** with the click id, the UTM values, the landing page, the referrer
and the click time.

Integrations add touches through `crm.lead._ads_add_touch()`, for leads that
start outside the website forms, such as a WhatsApp conversation or a chat
widget. A lead keeps every touch and is attributed to the latest one that has a
click id.
