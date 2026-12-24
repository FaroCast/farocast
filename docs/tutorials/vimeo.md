# Connect Vimeo (official API, opt-in)

Farocast uploads the video attached to an approved post to your Vimeo account with a personal access token.

## On Vimeo's site

1. Sign in at developer.vimeo.com/apps and create an app. A name and a short description are enough; it stays private.
2. On the app's page, under Generate an access token, choose **Authenticated (you)** and tick `public`, `private`,
   `upload`, `edit` and `video_files`. Generate the token and copy it at once, since Vimeo shows it only once.

## In Farocast

3. Settings > Platforms > Vimeo: save it as `VIMEO_ACCESS_TOKEN`.
4. Press **Check the connection** in the wizard. It names your account and warns if the token lacks `upload`.
5. Set the platform's method to **Official API** to upload through it. The default privacy is `anybody`
   (`platforms.vimeo.api.privacy`).

## Common errors

- **401 or "unauthorized"**: the token was copied with a space, or revoked. Generate a new one.
- **The check warns about upload**: the `upload` scope was not ticked. Make a new token with it.
- **"over quota"**: your plan's weekly or total upload limit is reached. On the free plan public videos do not count
  against the storage limit; private and embeddable ones do.
