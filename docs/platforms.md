# Platforms

Every platform is off until you turn it on in the wizard or in Settings > Platforms. Each one posts in one of three ways.

| Method | What happens | Risk |
|---|---|---|
| Manual | Farocast formats and checks the post, copies it and opens the site. You press Post and paste the link back. | None |
| Official API | Farocast posts with your own token through the platform's public API. | Normal API use |
| Browser (experimental) | Farocast drives your own signed-in Chrome through the Playwright MCP extension. | Can break the platform's terms; see below |

## Bluesky

Official AT Protocol API. In the wizard, enter your handle (`you.bsky.social`) and an **app password** created at
bsky.app > Settings > Privacy and security > App passwords. Never use your account password. Links in a post become
clickable. Limit: 300 characters. "Check the connection" signs in and posts nothing.

Numbers (likes, reposts, replies, quotes) and replies are read from Bluesky's public API
(`app.bsky.feed.getPosts` and `app.bsky.feed.getPostThread` on `public.api.bsky.app`), with no sign-in. They appear
in Insights and in Comments like any other platform. Replies of replies are included up to `reply_depth` (6) levels;
you answer them on Bluesky.

## Mastodon

Official REST API, on any Mastodon-compatible server. Enter your server's address (`https://mastodon.social`) and an
access token from Preferences > Development > New application, with the scopes `write:statuses` and
`read:accounts`. Limit: 500 characters (some servers allow more; change `char_limit` in Settings). A retried post
uses the same idempotency key, so a timeout never makes it post twice.

Numbers (favourites, boosts, replies) come from `GET /api/v1/statuses/:id` and replies from
`GET /api/v1/statuses/:id/context`, for public posts and without your token (the token only needs to post). A server
returns at most 60 replies to a reader without a token. You answer replies on your server.

## LinkedIn, X, Substack, Medium and Instagram

None of these offers individuals a simple way to post through an API, so they are manual by default. Manual still
gets you the checks, the calendar, the approval and the record; you press Post yourself.

### The experimental browser mode

For LinkedIn, X, Substack and Medium you can let Farocast act in your own Chrome: post, rehearse a post without
publishing it, read numbers and read comments. It works one step at a time with fixed scripts (no model clicks around),
takes a screenshot at each step and reads the text back before it presses Post. On LinkedIn and X it also looks at
your recent posts first, so a run that is repeated does not post the same text twice.

Before you turn it on, know this:

- Some platforms' terms prohibit automated access, and accounts that use automation tools can be restricted or
  suspended. Read the terms of each platform you enable.
- Farocast drives your real, signed-in session. It never stores your password and never reads other people's data,
  but it acts as you.
- You are responsible for how much it posts. Daily caps (Settings > Safety and schedule) and quiet hours help.

To use it, run `./install.sh --browser`, install the Playwright MCP Bridge extension in Chrome, save its token in
Settings > Keys (`PLAYWRIGHT_MCP_EXTENSION_TOKEN`), choose Browser for the platform and accept the warning. Then
`farocast restart` starts the browser worker. Page selectors live in `config/defaults.yaml` under each platform, so a
site redesign can usually be fixed in settings, without a code change.
