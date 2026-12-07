- When a lead with a Google Ads click reaches the stage of a conversion action,
  the tab **Ad Attribution** of the lead lists the conversion as *To Send*.
  A lead is converted once per action, even if it goes back and reaches the
  stage again.
- The cron **CRM: send Google Ads conversions** runs every hour. A sent
  conversion is *Processing* until Google Ads reports the result: *Accepted*,
  or *Rejected* with the reason (invalid click, click older than the action's
  conversion window, and so on).
- **CRM > Reporting > Google Ads Conversions** lists every conversion. Managers
  can send one at once (**Send Now**), check its status, or send a rejected
  one again (**Send Again**).
- Clicks older than 90 days are not sent and show as *Not Sent*.
- Test click ids, such as the ones typed by hand in a URL, are rejected by
  Google Ads: only real ad clicks are accepted.
