# Connect YouTube (official API, opt-in)

Farocast uploads the video attached to an approved post to your channel through the YouTube Data API, with a small
Google Cloud project that only you use.

## On Google's site

1. Open console.cloud.google.com, create a project, and under APIs and Services > Library turn on **YouTube Data API
   v3**.
2. Under the OAuth consent screen (Google Auth Platform) choose user type External, give the app a name and your
   email. Under Audience add the Google account that owns the channel as a test user. Under Data access add the scopes
   `youtube.upload`, `youtube.readonly` and `youtube.force-ssl` (captions and playlists).
3. Under Clients choose Create client > **Desktop app**. Copy its client id and secret.

## In Farocast

4. Settings > Platforms > YouTube: save the two values as `YOUTUBE_CLIENT_ID` and `YOUTUBE_CLIENT_SECRET`.
5. In the setup wizard (`/studio/welcome`, step Platforms), press **Connect YouTube** and approve on Google's page.
   Google sends you back to `http://127.0.0.1:8765/api/connect/youtube/callback` on your own computer, and the
   refresh token is saved as `YOUTUBE_REFRESH_TOKEN`.
6. Press **Check the connection**. It names your channel. Nothing is uploaded.
7. To upload through the API, set the platform's method to **Official API**. Videos go up private by default
   (`platforms.youtube.api.privacy`).

## Common errors

- **"YouTube sign-in expired"**: while the consent screen is in Testing, Google ends the sign-in after 7 days. Press
  Connect YouTube again, or publish the app (unverified is fine for your own account).
- **Every upload is private**: a project that has not passed YouTube's API audit can only upload private videos.
  Switch them to public in YouTube Studio, or apply for the audit.
- **quotaExceeded**: each upload costs 1,600 of the 10,000 daily units, so about six uploads a day.
- **redirect_uri_mismatch**: the client was made as Web, not Desktop app. Make a Desktop client.
- **HTTP 403 on captions or thumbnails**: "insufficient authentication scopes" means the sign-in was made before the
  captions scope; add `youtube.force-ssl` (step 2) and press Connect YouTube again. "permissions to upload and set custom
  video thumbnails" means custom thumbnails are not enabled for the channel: YouTube Studio > Settings > Channel >
  Feature eligibility. An experimental, off-by-default switch can do such a step in YouTube Studio in your own Chrome
  instead: docs/youtube-studio-browser.md.
