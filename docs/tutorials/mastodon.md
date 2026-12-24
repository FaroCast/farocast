# Connect Mastodon

Farocast posts to Mastodon (or any Mastodon-compatible server) through its REST API with an access token, and reads
the numbers and replies of your public posts without the token.

## On your server

1. Sign in on your server and open Preferences > Development > New application.
2. Give it a name (Farocast) and tick the scopes `write:statuses`, `write:media` and `read:accounts`. Untick the rest.
3. Save, open the application and copy **Your access token**.

## In Farocast

4. In the setup wizard (`/studio/welcome`, step Platforms) or Settings > Platforms > Mastodon, turn Mastodon on and
   enter your server's address (`https://mastodon.social`, say).
5. Paste the token as `MASTODON_TOKEN` and save it.
6. Press **Check the connection** in the wizard. It names the account. Nothing is posted.

A retried post uses the same idempotency key, so a timeout never posts twice. Numbers come from
`GET /api/v1/statuses/:id` and replies from `GET /api/v1/statuses/:id/context`.

## Common errors

- **401 "The access token is invalid"**: the token was revoked or copied with a space. Copy it again from the
  application's page.
- **403 "This action is outside the authorized scopes"**: `write:statuses` (or `write:media` for images) was not
  ticked. Tick it, save, and copy the new token.
- **A long post is held**: the default limit is 500 characters. If your server allows more, change
  `platforms.mastodon.char_limit` in Settings.
- **Only 60 replies show**: a server gives a reader without a token at most 60 replies per post.
