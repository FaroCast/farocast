# Connect TikTok (official API, opt-in)

Farocast posts the video attached to an approved post to TikTok through the Content Posting API.

## On TikTok's site

1. Register at developers.tiktok.com and create an app. Add the products **Login Kit** and **Content Posting API**,
   with Direct Post on. Note the Client key and the Client secret.
2. Add the scopes `user.info.basic`, `video.upload` and `video.publish`, and a redirect address you control.
3. Turn on the app's **Sandbox** and add your TikTok account as a target user.
4. Sign in once through Login Kit (the authorize page at tiktok.com/v2/auth/authorize with your client key, the
   scopes and the redirect address), then exchange the code you get back at open.tiktokapis.com/v2/oauth/token.

## In Farocast

5. Settings > Platforms > TikTok: save `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET`, `TIKTOK_ACCESS_TOKEN` and
   `TIKTOK_REFRESH_TOKEN`, and enter your handle in the wizard (it builds the post's link).
6. Press **Check the connection** in the wizard. It names the account and lists the privacy choices TikTok allows you.

## Common errors

- **Every post is private**: until TikTok audits the app, posts are visible only to you (`SELF_ONLY`), which is why
  that is the default. After the audit set `platforms.tiktok.api.privacy` to `PUBLIC_TO_EVERYONE`.
- **"access_token_invalid" after a day**: the access token lasts a day. Farocast renews it with the refresh token; if
  the refresh token is gone or a year old, repeat step 4.
- **No link to the post**: enter your handle in the wizard or as `platforms.tiktok.handle`.
