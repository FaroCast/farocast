# Changelog

All notable changes are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and
the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- **Narrated demo videos** (Studio > Videos and `farocast video`, off unless `video.enabled`). A Markdown script (spoken
  lines, what to show, finished clips) becomes a screen recording of a real terminal, editor and browser in a Docker
  container with its own screen, explained by a voice. The model (job `video_plan`) suggests the actions, code checks
  the plan, and you approve it before anything is recorded; after recording, the result is checked for awaited text,
  errors on screen, length and loudness. The voice is Piper, your own command or your own recording; no voice is
  shipped. A shipped pronunciation list of computing terms (`core/video/pronounce.yaml`: spelled, mixed, words and how
  a speech checker hears them), your own `video.voice.say_as` on top, warnings for undecided terms and "a" before
  spelled letters, and `voice.letter_error` to compare what was said with what a speech checker heard. See
  docs/video.md.

- **Agent team** (Studio > Agents, off unless `agents.enabled`). An orchestrator runs fixed recipes (article from an
  idea, article and posts, posts from an article, research and outline, video scripts, check a text) with one
  specialist per kind of work, each with its own short prompt and only the context it needs, and a separate QA agent
  that checks in code first (rules, links, numbers, citations, private words), makes only repairs that cannot change
  the meaning, and then has a model read the text against its source. Research asks the material library before the
  web. Every agent has its own did:key identity and a credential signed by the agent above it that lists the tools it
  may use; one gate in code checks it on every call, and there is no tool for publishing. What the agents do goes into
  a signed, hash-chained log. Texts end as drafts in the job; sending one to Approvals is your click. The writers use
  the strong model slot and QA the everyday one (new jobs `agent_*` in models.yaml). A writer graph with sourced,
  confirmed facts about you is read by the agents (`/api/writer`). The video producer writes long and short scripts
  with checked titles, moods, sources and English lines, and hands nothing over without a recorded consent for any
  cloned voice or face. See docs/agents.md.

- **Material library** (Studio > Library, off unless `library.enabled`). Keep what was once found (film clips, songs,
  photos, recordings, web sources, quotes, documents, ideas) with the place of each file, its credit line and the terms
  on which it may be used. Search runs in SQLite's own full-text index and forgives spelling, also of words written in
  Latin letters without a fixed spelling. Items come from the page, from JSONL or CSV files (checked first, never
  deleting anything) or from a scan of the folders you name; a drive that is not plugged in marks its files "not
  reachable", never gone. Private items reach no agent and no export. Clips of the clip log are linked, not copied.
  `farocast library` does the same from a terminal. See docs/library.md.

- **Clip log** (Studio > Clips, off unless `clips.enabled`). Read a CSV list of clips (and optionally a JSON file of
  their films' lengths and checksums), decide which clips may be posted (only a clear yes allows it, and a decision
  made in Studio survives the next import), record where and when each went up, and keep its numbers at the same ages
  (1, 3, 7, 28 and 90 days by default), by hand or from a CSV file. Postings and readings can be written as CSV for
  Git. Nothing is uploaded from this page. YouTube links are now compared by video id. See docs/clips.md.

- **Export records as CSV, from Settings.** Every ledger table (topics, posts, schedule, publications, metrics,
  comments, audit log) is written as CSV files into the Farocast home folder, under `exports/ledger-<time>/`
  (`POST /api/ledger/export`, test `core/tests/test_ledger_export.py`).

### Changed

- **A job added in a newer release runs on its slot** even when your own `models.yaml` (written by the wizard) does
  not list it yet, instead of saying no model is set up.

- **A Facebook Page token that does not expire, from Settings.** In the Facebook panel, paste a user token from
  Meta's Graph API Explorer: Studio swaps it with your app's id and secret (new keys META_APP_ID and META_APP_SECRET)
  and saves the Page's lasting token. The Instagram account linked to the Page is taken only when its username matches
  the new `platforms.instagram.username`, so a token never points at another account by accident.

- **Settings > Platforms is one panel per platform.** Platforms are grouped by how they post (the API, your Chrome,
  by hand); each panel opens to its method, its addresses, the API keys it needs (save or clear each, secrets masked,
  stored in Farocast's key file) and its connection state where Studio can read it, with limits, formats and page
  parts folded under "More". Search a setting and its platform opens on it. The key list per platform lives in one
  place, `ui/src/studio/platformKeys.ts`.

### Added

- **Video uploads through official APIs** (opt-in). YouTube (with Connect YouTube, Google's sign-in on a local
  callback with PKCE), Vimeo (tus), a Facebook Page (text posts and videos in parts), Instagram Reels (resumable
  upload, no public URL) and TikTok (Content Posting API) can now upload the video attached to an approved post, after
  a read-only check of whose account the keys reach. Defaults follow the platforms' own limits: YouTube private (an
  unverified API project uploads private only), TikTok `SELF_ONLY` until your app is audited. Rumble stays manual.
  Facebook and TikTok are new platforms; Instagram gains the Official API method for Reels. Keys go in Settings >
  Keys; setup per platform in docs/platforms.md, "Video uploads through official APIs".

- **Platform starter pack** (`examples/rules/platforms/`): rule files for Substack, Medium, LinkedIn posts and
  articles, X, Bluesky, Mastodon, Instagram and Facebook, plus image guidance and an `images.yaml` reference, with the
  official source for every number. Copy it in from Settings > Rules or with `farocast rules install-pack platforms`;
  your own files are never replaced.
- **Image check.** Before approval, a post's images are checked against its platform (count, format, file size,
  dimensions, ratio, alt text), as warnings by default. Specs live in `config/defaults.yaml` under
  `platforms.<name>.images`.
- **Write says what image each post needs**, with a suggested image and a draft alt text.
- **Video hosts and mirrors.** YouTube, Rumble, Vimeo, PeerTube, the Internet Archive, Dailymotion and Odysee are
  platforms posted by hand: the stop message gives the upload page and a note (Rumble's licence options, Vimeo's free
  plan). `video_mirrors.required` lists the hosts every YouTube video should also be on; a video without a recorded
  copy on each then shows an issue. Nothing is required by default. See docs/platforms.md, "Video hosts and mirrors".
- **LinkedIn page** (`linkedin_page`), a company or showcase page you admin, apart from your feed and your newsletter.
  It is offered only once Settings > Workspace has the page's links (`accounts.linkedin_page`: `name`, `page_url`,
  `admin_url`). Page posts are manual, since posting as a page through LinkedIn's API needs partner approval. Approvals
  copies the text and opens the page's admin view, and the stop message names it too. `publishing.day0_extra_posts`
  accepts `{platform: linkedin_page, links_to: substack}` (or `medium`, `youtube`). The stop message of every
  manual platform now carries its `manual_note`. See docs/platforms.md, "LinkedIn page".

### Changed

- **Desktop notifications are one switch, off by default.** When on, pop-ups come only for warnings, errors and a
  post or reply going out; the starts and ends of scheduled checks no longer pop up. The level and "clicks" settings
  are gone. The bell in Studio and the activity log still have everything.
- **Closing the desktop window keeps Farocast in the tray** by default, so scheduled checks and posts keep running;
  quit from the tray menu. `desktop.keep_server_running: false` brings back the old behaviour.

### Fixed

- **Posts in a nested platform folder** (`linkedin/newsletter/posts/`) now get that folder's platform when Write
  lists them or you send them for approval, instead of the inner folder's name.

## [0.1.1] - 2026-12-12

Generic defaults, safer approvals and API, and more done through official APIs.

### Added

- **Approve anyway.** When the model review holds a post, Approvals offers Approve anyway, with a confirmation step
  and a required reason. Who, when, why and what the review found go into the audit and activity logs, and the run
  shows the skipped review. Errors from your own automatic checks still block unless you also tick "Also override my
  automatic checks". Editing the text ends the override. API: `override_review`, `override_lint` and `reason` on
  `POST /api/schedule/{id}/approve`.

- **Scheduled posts need Farocast running.** Approvals now says so, and each scheduled post shows "Farocast must be
  running at <time> for this to go out". The getting-started guide explains what happens to a post whose time passed
  while Farocast was closed.

- **Bluesky and Mastodon numbers and replies.** The metrics pass reads likes, reposts, replies and quotes
  (Bluesky `getPosts`) and favourites, boosts and replies (Mastodon `statuses/:id`) through the official APIs, with no
  browser and no token. The comments pass reads replies (Bluesky `getPostThread`, Mastodon `statuses/:id/context`)
  into the Comments page. Both platforms are in `metrics.platforms` and `comments.platforms` by default.

- **LinkedIn through its official API, opt-in.** A Share on LinkedIn adapter with 3-legged OAuth on a localhost
  callback (scopes `openid profile w_member_social`), the token kept in `$FAROCAST_HOME/secrets.env`, and posting
  through the Posts API (`/rest/posts`; `ugcPosts` as an option). Text posts and link posts. You bring your own
  LinkedIn developer app; `docs/platforms.md` explains the setup. LinkedIn stays manual until you choose it.

- **A guarded local API.** The API on 127.0.0.1 now answers only requests addressed to 127.0.0.1, localhost or
  [::1] on its port (no DNS rebinding), refuses browser requests from other sites, and needs a per-install token
  (`$FAROCAST_HOME/api-token`) for every change and every read of a stored key. `farocast open` and the desktop
  window sign the browser in; `farocast token` prints the token for scripts and agents. Approvals record which
  client sent them (`X-Farocast-Client`). `docs/api.md` shows how to call the API, including from a coding agent.

### Changed

- **New mark.** The lighthouse now broadcasts from its lantern, with sound waves going out on both sides, in the app
  icon, favicon, desktop icons, README wordmarks and social preview. Versions for white backgrounds are in
  `docs/assets/brand/`.

- **Model review reads your rules, not ours.** The review before publishing now asks only for typos, broken or
  cut-off text and contradictions with a source text, plus breaks of your own rules: rule files whose header lists
  `review`, and the style switches in your `.farocast/lint.yaml`. It no longer has built-in opinions about ellipses,
  emoji or em dashes. Compose and publish runs share one prompt builder (`core/agent/review.py`).

- **Neutral default checks.** The automatic checks that ship with Farocast now catch only mechanical problems: an
  empty post, leftover placeholders (`[insert link]`, `{{name}}`, `TODO`), broken links and platform length limits
  (Bluesky, Mastodon and Threads added). Banned phrases, em dashes, emoji, "Label:" frames, colon counts and repeated
  openers are off until you turn them on. `examples/rules/plain-style.yaml` and `plain-style.md` are an optional
  style pack to copy in; `docs/writing-rules.md` explains both.

- **No built-in house style in the model prompts.** Drafts, replies, ideas, brainstorm outlines and the writer profile
  no longer tell the model to avoid emoji, em dashes or hashtags, or assume a Substack-then-Medium routine; they
  follow your own rule files instead. Signature phrases were taken out of the connector list the writer profile
  counts.

### Removed

- **The vision slot and the browser-recovery and browser-vision jobs.** They were routed but nothing used them. The
  setup wizard, Settings > Models and `docs/models.md` no longer offer them. An old `models.yaml` that still names them
  keeps working; the extra entries are ignored.

### Fixed

- The comments in `config/defaults.yaml`, the setup wizard and the settings loader now say where your settings and
  keys really live (`$FAROCAST_HOME/config.yaml` and `$FAROCAST_HOME/secrets.env`), instead of `config/local.yaml`
  and a `.env` file in the code folder.

## [0.1.0] - 2026-12-12

The first public release.

### Added

- **Setup wizard** in five steps: content folder or sample workspace, models, platforms, safety, notifications.
- **Desktop window** (`farocast desktop`, Electron) beside the web version, with a tray icon and an
  applications-menu launcher for Linux and macOS.
- **Studio**, a local web app for projects, writing, compose, approvals, calendar, insights, comments, brainstorm,
  writer profile, images and logs.
- **Model slots** (everyday, strong, vision, embeddings) with local servers found on their usual ports (Ollama,
  LM Studio, llama.cpp, vLLM), hosted providers (OpenAI, Anthropic, Gemini, OpenRouter, Groq), a test prompt, and a
  badge showing whether text stays local.
- **Official API publishing** for Bluesky and Mastodon.
- **Manual publishing** for LinkedIn, X, Substack, Medium and Instagram, with Copy and open, and Mark as posted.
- **Experimental browser mode** for LinkedIn, X, Substack and Medium, off by default and gated per platform by a
  risk warning.
- **Safety defaults**: approval required for every post, daily caps per platform, quiet hours, automatic checks off
  until turned on.
- **Activity log** with desktop notifications and the `farocast activity` command.
- **`farocast` command** for start, stop, status, logs, activity and doctor; the UI is served by the API on one port.
- **Write from an article**: drafts one post per platform you turned on, from a finished article, with the link kept.
- **Model server on another computer**: the wizard takes its address; addresses on your network, `.local` names and
  Tailscale addresses count as local.
- Sample workspace, documentation, a demo video, CI, secret scanning.

[0.1.1]: https://github.com/FaroCast/farocast/releases/tag/v0.1.1
[0.1.0]: https://github.com/FaroCast/farocast/releases/tag/v0.1.0
