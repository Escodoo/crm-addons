In Google Ads:

1. Create a conversion action of the type **Import > CRMs, files or other data
   sources > Track conversions from clicks**. Its ID is the `ctId` value in the
   URL of the action.
2. Make sure the Google user whose credentials Odoo uses has access to the
   Google Ads account (or to its manager account).

In Google Cloud:

1. Enable the **Data Manager API** in a project.
2. Create an OAuth client of the type **Web application** and add
   `https://developers.google.com/oauthplayground` as a redirect URI.
3. In the [OAuth Playground](https://developers.google.com/oauthplayground),
   open the settings, tick **Use your own OAuth credentials**, enter the client
   ID and secret, authorize the scope
   `https://www.googleapis.com/auth/datamanager` with that Google user, and
   exchange the code for a refresh token.

In Odoo, go to **CRM > Configuration > Google Ads**:

1. Create an account with the Google Ads customer ID (and the manager customer
   ID when access comes through a manager account), the OAuth client ID,
   client secret and refresh token.
2. Add one line per conversion action: its ID, the stage that triggers it and
   the value to send (none, a fixed value or the expected revenue of the lead).
3. Click **Test Connection**. Google Ads validates a sample event for each
   action without recording it.
