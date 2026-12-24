# Connect a Facebook Page (official API, opt-in)

Farocast posts text and videos to a Facebook Page you admin, through a Meta app that only you use.

## On Meta's site

1. Register at developers.facebook.com with the account that admins the Page, and create an app of type **Business**.
   Note the App ID and the App secret (App settings > Basic).
2. Open the Graph API Explorer (developers.facebook.com/tools/explorer), pick your app, choose User token and add
   `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `publish_video` and `business_management`. Add
   `instagram_basic` and `instagram_content_publish` too if you will connect Instagram. Generate the token and approve.

## In Farocast

3. Settings > Platforms > Facebook: save `META_APP_ID` and `META_APP_SECRET`, and fill the Page id (the number in the
   Page's About section) in the wizard or as `platforms.facebook.page_id`.
4. In the same panel, under **Lasting Page token**, paste the user token from step 2 and press **Get the Page token**.
   Studio swaps it for a Page token that does not expire and saves it as `FACEBOOK_PAGE_ACCESS_TOKEN`. You may also make that token yourself and paste
   it as the key.
5. Press **Check the connection** in the wizard. It names the Page. Nothing is posted.

## Common errors

- **"(#200) requires pages_manage_posts"**: a permission was left out in step 2. Generate the token again with it.
- **The token stopped working after an hour**: that was the short user token. Do step 4 so a lasting Page token is
  saved.
- **"app not in live mode"**: in development mode the app can post only for people with a role on it. That is you, so
  your own Page works without app review.
