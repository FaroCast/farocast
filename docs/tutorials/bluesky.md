# Connect Bluesky

Farocast posts to Bluesky through its official AT Protocol API with an app password, and reads the numbers and
replies of your posts from Bluesky's public API.

## On Bluesky's site

1. Sign in at bsky.app and open Settings > Privacy and security > App passwords.
2. Add an app password, name it Farocast, and copy it. Never use your account password.

## In Farocast

3. In the setup wizard (`/studio/welcome`, step Platforms) or Settings > Platforms > Bluesky, turn Bluesky on and enter
   your handle (`you.bsky.social`, or your own domain).
4. Paste the app password as `BLUESKY_APP_PASSWORD` and save it.
5. Press **Check the connection** in the wizard. It signs in and names the account. Nothing is posted.

Numbers (likes, reposts, replies, quotes) and replies are read from `public.api.bsky.app` with no sign-in, and appear
in Insights and Comments. You answer replies on Bluesky.

## Common errors

- **"Invalid identifier or password"**: the handle is missing its domain (`you.bsky.social`), or the account password
  was pasted instead of an app password.
- **A post over 300 characters is held**: Bluesky counts graphemes, so an emoji counts as one. Shorten the post.
- **A link is not clickable**: links become clickable only when the full address is in the text.
