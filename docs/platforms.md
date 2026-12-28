# Platforms

Every platform is off until you turn it on in the wizard or in Settings > Platforms. Each one posts in one of three ways.
Step-by-step pages for each connection, opened from each platform's panel in Settings ("How to connect"), are in
[tutorials/](tutorials/README.md).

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

## LinkedIn through its official API (opt-in)

LinkedIn is manual by default. If you want Farocast to post for you without the browser mode, you can use LinkedIn's
official **Share on LinkedIn** product with a developer app of your own. It is free, but it takes a few minutes:

1. Sign in at [developer.linkedin.com](https://developer.linkedin.com/) and create an app. LinkedIn asks for a company
   page to associate the app with; any page you admin works, and the app only posts to your own feed.
2. On the app's **Products** tab, add **Share on LinkedIn** (gives the `w_member_social` scope) and **Sign In with
   LinkedIn using OpenID Connect** (gives `openid` and `profile`, used once to learn your member id).
3. On the **Auth** tab, add this Authorized redirect URL exactly: `http://127.0.0.1:8765/api/connect/linkedin/callback`
   (use your own port if you changed `studio.api_port`; the wizard shows the address to copy).
4. In the setup wizard (`/studio/welcome`, step Platforms), turn LinkedIn on, choose **Official API**, paste the app's
   client id and client secret, press **Connect LinkedIn** and approve on LinkedIn's page. Then press **Check the
   connection**. Nothing is posted by either step.

Posts go through LinkedIn's Posts API (`POST /rest/posts` with a `Linkedin-Version` header; `api.endpoint: ugc`
switches to `POST /v2/ugcPosts`). Text posts and link posts work: the first link becomes an article card titled with
the post's opening line. Images are not sent yet. The access token is kept in `$FAROCAST_HOME/secrets.env` and lasts
about 60 days; after that the post stops with a clear message and you press Connect LinkedIn again. LinkedIn keeps
the scope for reading numbers and comments (`r_member_social`) for approved partners, so those still come through
the browser mode or not at all. Settings live under `platforms.linkedin.api` in `config/defaults.yaml`.

## API first, then the browser

A text post set to the official API goes through the browser worker instead when the API refuses it before anything
is posted: keys not set, a sign-in that expired, a permission (scope) missing. This needs the worker to have a post
task for that platform and your browser consent for it (Settings > Platforms); the run shows the refused API step as
skipped and the browser post after it. Videos never switch, and nor do other API errors, since those could come after
the post was made. `api.browser_fallback: false` keeps the API's stop.

## LinkedIn page

A LinkedIn company or showcase page that you admin is a platform of its own, `linkedin_page`, apart from your feed
(`linkedin`) and your newsletter (`linkedin_newsletter`). Turn it on in the wizard or in Settings > Platforms like any
other. It appears in Compose, Write and Approvals only once you also give the page's links in Settings > Workspace
(the folder's `.farocast/workspace.yaml`):

```yaml
accounts:
  linkedin_page:
    name: "Example"                                              # shown as "Example LinkedIn page"
    page_url: "https://www.linkedin.com/company/example-page/"   # the public page
    admin_url: "https://www.linkedin.com/company/123456/admin/"  # the admin view, where "Start a post" is
```

Either link is enough to turn the page on; with both, Approvals links to the page and opens the admin view. Posting as
a page through LinkedIn's API needs its Community Management API, which LinkedIn opens only to approved partners, so a
page post is always manual. Approve it, press **Copy and open LinkedIn page**, check that the page's name shows as the
author, press Post, then paste the link back with **Mark as posted**. Page posts follow the feed's limits (3,000
characters, the same image rules) and live in `<topic>/linkedin/page/posts/` (or `linkedin-page/`), with the live link
in `linkedin_page_url`.

To plan a page post on the day an article or video goes live, list it in the workspace's `publishing` block, next to
the X post you may already have:

```yaml
publishing:
  day0_extra_posts:
    - {platform: x, links_to: substack}
    - {platform: linkedin_page, links_to: substack}    # or medium, or youtube for a video
```

`links_to` names the platform whose live link the post carries. An entry for a page that is not set up yet is skipped.

## X, Substack, Medium and Instagram (and LinkedIn without a developer app)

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

## Patreon

Patreon is posted by hand: its API reads a campaign, its members and its posts but cannot make a post. Approvals copies
the text and opens Patreon; post it in Patreon's editor and paste the link back as `patreon_url`. With the Creator's
Access Token (`PATREON_CREATOR_ACCESS_TOKEN`), Settings > Platforms > Patreon and Insights show the member count and the
latest posts, read only. `paid_pairs` can pair a paid post on one platform with its Patreon copy, so a paid Substack
post without one shows an issue; nothing is paired by default. Steps: [tutorials/patreon.md](tutorials/patreon.md).

## Video hosts and mirrors

YouTube, Rumble, Vimeo, PeerTube, the Internet Archive, Dailymotion and Odysee are platforms, and so are a Facebook
Page and TikTok. By default each is posted by hand: an approved video post stops with "post it yourself", shows the
host's upload page and any note, and you mark it posted with the live link. YouTube, Vimeo, a Facebook Page, Instagram
(Reels) and TikTok can instead upload through their official APIs with your own keys (next section). Rumble stays
manual: it has no public upload API and its terms forbid automated software. Record each copy's link in the video file's front matter
(`youtube_url`, `rumble_url`, `vimeo_url`, `peertube_url`, `archive_org_url`, `dailymotion_url`, `odysee_url`).

A host can remove a video or a whole channel, or go down, so it is worth keeping each video on more than one. Set your
mirrors in `video_mirrors.required` (for example `[rumble, vimeo]`), and every video live on YouTube without a link
for each of them shows an issue in Projects. Nothing is required by default.

What the hosts' own pages said when this was written (December 2026):

- **Rumble.** The upload form asks for one of four licence options, and the choice cannot be changed later without
  Rumble's written permission. Options A and B make Rumble the exclusive, worldwide agent for the video for 50 years,
  renewing automatically, and the video cannot be removed; you may no longer distribute it elsewhere (B excludes only
  YouTube). Option C ("Rumble Only") and D ("Personal Use") keep your other copies yours and let you remove the video
  at any time. The terms also forbid automated software without Rumble's prior written permission, which is why
  Farocast never drives Rumble. Source: [Rumble Terms and Conditions](https://rumble.com/s/terms).
- **Vimeo.** The free plan holds an unlimited number of public, non-embeddable videos; embeddable and private videos
  share 3 GB. Source: [About the Vimeo Free plan](https://help.vimeo.com/hc/en-us/articles/12425432518801).
- **PeerTube.** Federated and open source; limits are set by each instance. Thumbnails are PNG, JPG or WEBP, up to
  8 MB, 1280 x 720 recommended. Source: [Create and upload a video](https://docs.joinpeertube.org/use/create-upload-video).
- **Internet Archive.** A single file should stay under about 500 GB; items are public and meant to stay. Source:
  [Uploading: troubleshooting](https://help.archive.org/help/uploading-troubleshooting/).
- **Dailymotion.** Upload limits depend on the account type. Source:
  [Upload videos](https://developers.dailymotion.com/guides/upload/).
- **Odysee.** Besides manual upload, its YouTube Sync copies a channel from 50,000 monthly YouTube views. Source:
  [Requirements & Limits](https://help.odysee.tv/category-syncprogram/limits).

## Video uploads through official APIs (opt-in)

Choose **Official API** for YouTube, Vimeo, Facebook, Instagram or TikTok in the wizard (`/studio/welcome`, step
Platforms) or in Settings > Platforms. A queued post then uploads the video file attached to it (`extra.video.path`,
inside your workspace or a folder listed in `api.video_roots`), with its title, description and privacy. Every gate of
a text post still applies: your writing rules, the model review and your approval. Before a long upload starts,
Farocast makes a read-only call that shows whose account the keys reach, and a rehearsal stops there. Nothing is
uploaded without an approval, and no key is ever shown back to the browser. Default privacy is in
`platforms.<name>.api` in `config/defaults.yaml`.

### YouTube

1. In the [Google Cloud console](https://console.cloud.google.com/), create a project and turn on **YouTube Data API
   v3** (APIs and Services > Library).
2. Set up the OAuth consent screen (Google Auth Platform): External, your app name and email. Add the Google account
   that owns your channel as a test user, and the scopes `youtube.upload`, `youtube.readonly` and
   `youtube.force-ssl` (captions and playlists).
3. Clients > Create client > **Desktop app**. Put its client id and secret in Settings > Keys (`YOUTUBE_CLIENT_ID`,
   `YOUTUBE_CLIENT_SECRET`).
4. Press **Connect YouTube** in the wizard and approve on Google's page. Google sends you back to
   `http://127.0.0.1:8765/api/connect/youtube/callback` on your own computer (PKCE, one-time state), and the refresh
   token goes into `$FAROCAST_HOME/secrets.env`. Then press **Check the connection**: it names your channel.

Two limits come from Google. While the consent screen is in **Testing**, the sign-in lasts 7 days; after that Farocast
says "YouTube sign-in expired" and you press Connect YouTube again, or you publish the app (unverified is fine for your
own account). And every video uploaded through an **unverified** API project stays **private** until the project
passes YouTube's API compliance audit, which is why `privacy: private` is the default; switch the video to public in
YouTube Studio. An upload costs 1,600 of the 10,000 daily quota units.

**Thumbnail, captions, language and the synthetic-content answer.** The post's video may also name `thumbnail` (JPG
or PNG), `captions` (SRT, VTT or SBV) with `caption_language` and `caption_name`, `language` and `synthetic`, for
example `extra.video = {path: talk.mp4, title: "A talk", thumbnail: talk.png, captions: talk.srt, language: en,
synthetic: false}`. The files follow the video's rule (inside the workspace or `api.video_roots`). `language` and
`synthetic` go with the upload (`platforms.youtube.api.language` and `api.synthetic` set them for every video); the
thumbnail (`thumbnails.set`, 50 quota units) and the captions (`captions.insert`, 400 units, needs the
`youtube.force-ssl` scope) follow once the video is up, in the run's step "Thumbnail and captions". The video is
already up then, so a step that fails is reported with its reason and the post is not marked failed. Two refusals have
a known cause: HTTP 403 "insufficient authentication scopes" on captions means the sign-in predates the captions
scope (press Connect YouTube again), and HTTP 403 on thumbnails means custom thumbnails are not enabled for the channel
(YouTube Studio > Settings > Channel > Feature eligibility; the phone verification is yours to do). Until the cause
is fixed, an experimental switch can do a step refused with HTTP 403 in YouTube Studio in your own Chrome instead:
[youtube-studio-browser.md](youtube-studio-browser.md) (off by default; read its limits first).

### Vimeo

Create an app at [developer.vimeo.com/apps](https://developer.vimeo.com/apps). Under Generate an access token choose
**Authenticated (you)** with the scopes `public`, `private`, `upload`, `edit` and `video_files`, and put the token in
Settings > Keys (`VIMEO_ACCESS_TOKEN`). The check warns when the token lacks `upload`. Uploads use the tus protocol in
parts and are confirmed by size; your plan's upload limits still apply.

### Facebook Page and Instagram Reels

1. Register at [developers.facebook.com](https://developers.facebook.com/) with an account that admins your Page and
   create an app of type **Business**.
2. Instagram only: the account must be a professional (Business or Creator) account linked to the Page.
3. In the [Graph API Explorer](https://developers.facebook.com/tools/explorer/) choose your app and a User token with
   `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `publish_video`, `instagram_basic`,
   `instagram_content_publish` and `business_management`, and approve.
4. Exchange it for a long-lived user token (`GET /oauth/access_token?grant_type=fb_exchange_token&client_id=...&client_secret=...&fb_exchange_token=...`);
   `GET /me/accounts` with that token then gives each Page's id and a Page token that does not expire.
5. Put the Page id in the wizard (Facebook, Page ID) and the Page token in Settings > Keys
   (`FACEBOOK_PAGE_ACCESS_TOKEN`). For Instagram, `GET /{page-id}?fields=instagram_business_account` gives the user id
   for the wizard, and the same Page token goes in `INSTAGRAM_ACCESS_TOKEN`.

An app in development mode posts for people with a role on it, so your own Page needs no app review. Facebook takes
text posts (the Page feed) and videos uploaded in parts. Instagram takes Reels through the resumable upload on
`rupload.facebook.com`, so no public video URL is needed; carousels are not sent by API, since it takes images only
by public URL.

### TikTok

1. Register at [developers.tiktok.com](https://developers.tiktok.com/), create an app, and add **Login Kit** and the
   **Content Posting API** with Direct Post on; ask for `user.info.basic`, `video.upload` and `video.publish`.
2. In the app's Sandbox add your account as a target user, authorize it once through Login Kit, and exchange the code
   at `https://open.tiktokapis.com/v2/oauth/token/`.
3. Put `TIKTOK_ACCESS_TOKEN`, `TIKTOK_REFRESH_TOKEN`, `TIKTOK_CLIENT_KEY` and `TIKTOK_CLIENT_SECRET` in Settings > Keys,
   and your handle in the wizard. The access token lasts a day; Farocast renews it with the refresh token.

Until TikTok audits your app, every post is visible only to you (`SELF_ONLY`), so that is the default; after the audit
set `platforms.tiktok.api.privacy: PUBLIC_TO_EVERYONE`.

## Reading numbers and comments back

Each platform's numbers are read by its official API where Farocast has a reader, and otherwise from the pages you see
in your own Chrome. `metrics.read_method` sets `api`, `browser` or `manual` per platform; unset, the API is used where
there is a reader. When an API is not connected or refuses as a whole, the browser reads instead where the worker has
a reader for that platform (X, LinkedIn, Substack, Medium, the LinkedIn newsletter); a platform whose keys are not set
and that has no browser reader is skipped quietly. Every snapshot keeps the path that read it, and Insights shows it
per platform ("Read by API"). Comments follow the same setting. Nothing here posts, replies or changes anything.

| Platform | Read by API | Not read |
|---|---|---|
| YouTube | views, likes, comment count (`videos.list`), comments and replies (`commentThreads`) | impressions (they need the YouTube Analytics API) |
| Vimeo | plays, likes, comment count, comments and replies | |
| Facebook Page | reactions, comments, shares, the insight metrics in `platforms.facebook.api`, comments and replies | |
| Instagram | likes, comment count, the insight metrics in `platforms.instagram.api` (views, reach, saves, shares), comments and replies | |
| TikTok | views, likes, comments, shares (`video/query`, scope `video.list`) | the comment list: TikTok's API gives creators none |
| Bluesky, Mastodon | see their sections above | |
| LinkedIn, X | | by API: LinkedIn keeps post statistics for approved partners and X's API is paid, so both are read in the browser |

Meta renames insight metrics now and then (it has announced views in place of impressions). The names asked are
settings, as `{our field: Meta's metric}`; a refused name never stops the counts, and Meta's answer is kept with the
numbers so you can change the name to what your `graph_version` accepts. Plays and views go in their own `views`
column, which an older database file gets on the next start (after a copy of the file is made in `storage.backups_dir`).

## Images per platform

Each platform's image needs are in `config/defaults.yaml` under `platforms.<name>.images` (and `image_specs` for a
LinkedIn newsletter edition, and for Facebook, whose platform entry has no image block). The check before approval and Write
both read them. The numbers come from the platforms' own help and developer pages; the platform rule files in
`examples/rules/platforms/` list the source for each and say where a platform is silent.

| Platform | Image | Per post | Size to make | Ratio kept | Largest file | Alt text |
|---|---|---|---|---|---|---|
| Substack | recommended (the first image is the preview) | | preview 1200 x 630 | up to 1:1 inline | not stated | yes |
| Medium | recommended | | at least 1192 px wide | any | 25 MB | yes |
| LinkedIn post | optional | up to 20 | 1080 x 1350, at least 552 x 276 | 3:1 to 4:5 | 5 MB | yes |
| LinkedIn article (`linkedin_newsletter`) | recommended cover | | 1920 x 1080 | cropped to 16:9 | not stated | yes |
| X | optional | up to 4 | not stated | not stated | 5 MB (GIF 15 MB) | up to 1,000 characters |
| Bluesky | optional | up to 4 | not stated | any | 2 MB | yes |
| Mastodon | optional | up to 4 (server default) | up to 3840 x 2160 kept | any | 16 MB (server default) | up to 1,500 (server default) |
| Instagram | required | up to 10 in the app | 1080 x 1350 | 1.91:1 to 4:5 | 8 MB | up to 1,000 characters |
| Facebook | optional | | not stated (link card 1200 x 630) | not stated | under 15 MB | yes |

The check reads images embedded in a post (`![alt text](file.png)` or `<img>`) and any sent with it, measures local
files with Pillow (size, format, file size) and reads their alt text. Images on a web address are counted and their
alt text checked, but not measured, since the check never goes online. Its findings are warnings; set
`images.check: error` for a platform to make them block approval, or `off` to skip it. A link card's image comes from
the linked page's `og:image`, so one share image at 1200 x 630 under 1 MB suits LinkedIn, Facebook, X, Bluesky and
Mastodon.
