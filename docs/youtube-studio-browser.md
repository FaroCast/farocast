# YouTube Studio by browser (experimental, off by default)

Farocast uploads to YouTube through the official API ([platforms.md](platforms.md), "YouTube"). When the post's video
names a thumbnail or a captions file, two more API calls follow the upload, and either can be refused for a channel
even when the upload itself works:

| API call | Refusal | Cause and fix |
|---|---|---|
| `captions.insert` | HTTP 403 "Request had insufficient authentication scopes" | The sign-in was made before Farocast asked for `youtube.force-ssl`. Add that scope to your OAuth consent screen and press Connect YouTube again. |
| `thumbnails.set` | HTTP 403 "The authenticated user doesn't have permissions to upload and set custom video thumbnails" | Custom thumbnails are not enabled for this channel. Verify it in YouTube Studio > Settings > Channel > Feature eligibility (phone verification, done by you **while that channel is selected**; a brand channel is verified on its own). |

Fixing the cause is the better route. Where that is not possible yet, you can let Farocast do the refused step in
YouTube Studio itself, in your own signed-in Chrome, through the browser worker. That is this page.

With `experimental.youtube_studio: true`, a thumbnail or captions step refused with HTTP 403 runs as a browser task
(`youtube_studio.thumbnail` or `youtube_studio.captions`) instead. The run's step "Thumbnail and captions" names the
route of each (`api`, `browser` or `none`). The video is already up at that point, so a step that still fails is
reported with its reason, and a screenshot when the browser took one; the post is not marked failed. Any other error
(a server error, a missing file) is only reported; the browser is used for 403 refusals alone.

Code: `core/agent/youtube_steps.py` (when to use the browser) and `core/worker/tasks/youtube_studio.mjs` (the Studio
steps). Tests: `core/tests/test_youtube_steps.py` and `core/worker/tests/youtube_studio.test.mjs`, both offline.

## What the tasks do

1. **Channel check.** Every task opens studio.youtube.com, which redirects to `/channel/<id>` of the channel Chrome is
   using. If that id is not `platforms.youtube.studio_browser.channel_id`, the task stops before anything is touched
   and names the channel it saw. Switch channel in Studio (avatar > Switch account) and try again.
2. **Thumbnail.** On the video's Details page (`/video/<id>/edit`) it gives the file to the thumbnail control and
   presses Save. When Studio asks for phone verification instead, the task stops and says so.
3. **Captions.** On the Subtitles page (`/video/<id>/translations`) it uploads the file "With timing". When the video
   has no language yet, Studio asks for one first; "Make this the default for my channel" is unticked, because it is a
   channel-wide setting. Uploads that set `platforms.youtube.api.language` (or the post's `language`) avoid that step.
4. **Leaving.** Each task ends by sending its tab to about:blank, so the next task reuses it instead of opening
   another. A live change that failed keeps its page, so you can see what Studio showed.

## Setup

1. **The browser worker**, as for the browser platforms ([platforms.md](platforms.md), "The experimental browser
   mode"): `./install.sh --browser`, the Playwright MCP Bridge extension in Chrome, and its token in Settings > Keys
   (`PLAYWRIGHT_MCP_EXTENSION_TOKEN`). No platform has to use browser mode; start Farocast with
   `farocast start --browser` so the worker runs.
2. **Your own Chrome signed in** to the Google account that owns the channel, with that channel selected in Studio.
   Farocast never signs in and never sees a password.
3. **Settings** in `config/local.yaml` (or Settings > Safety and schedule for the switch):

   ```yaml
   experimental:
     youtube_studio: true
   platforms:
     youtube:
       method: api
       studio_browser: {channel_id: UCxxxxxxxxxxxxxxxxxxxxxx}
   ```

   The channel id is in the address of YouTube Studio once it opens your channel
   (`studio.youtube.com/channel/UC...`), and at youtube.com/account_advanced.
4. **Check, read only.** `farocast youtube-studio check VIDEO_ID` opens Studio, confirms the channel and opens the
   video's Details page. It clicks, types and uploads nothing. Run it once after setup, and again when Studio changes
   its look.

In a post, the video carries the files, for example
`extra.video = {path: talk.mp4, title: "A talk", thumbnail: talk.png, captions: talk.srt, language: en}`.

## When Studio changes

Studio's page changes without notice. The selectors are in `core/worker/tasks/youtube_studio.mjs`, next to the step
that uses them. A failed step names what it waited for, and the worker saves a screenshot of the tab in the run's
folder (`youtube-studio-failed.png`). Fix the selector and run the check again.

## Limits

- **Your own channel, your own session.** It drives your own signed-in session, for your own channel only, the way a
  person would. It is not for other people's channels, bulk changes, scraping, or getting round a limit YouTube sets
  on purpose. YouTube's Terms of Service restrict automated access to the service; keep the volume low and the use
  personal, and turn the switch off if YouTube objects. You use it at your own risk.
- **Only after a refusal, and only after your approval.** It runs inside an approved publish run, for a step the API
  refused with HTTP 403, one video at a time.
- **Nothing becomes public** through the browser: the tasks set a thumbnail and captions, never the visibility.
- **Phone verification, codes, payments and channel-wide settings** are never done by Farocast.
- **The check is the test.** Studio's markup changes; run `farocast youtube-studio check` when a step starts failing.
- **Tabs in the Farocast group.** Each task ends on about:blank. A YouTube extension in Chrome that puts its own
  frames into Studio can make Chrome cut the worker off a Studio tab partway through; the tab then stays open on the
  Studio page and the next task opens a new one. Close such tabs by hand, or set the extension's site access for
  studio.youtube.com to "on click".
