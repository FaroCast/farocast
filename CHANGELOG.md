# Changelog

All notable changes are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and
the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- **Why each picture is there** (`videokit plan`, off by default: `videokit.check.visual_rules`). Plan inserts may carry
  `why`, `text` and `source`; with the setting on, a definition or quote without its source fails, and inserts without
  `why`, plain text boxes and cards over `text_words` (or `long_words`) words are flagged. The video stage skills now
  choose each visual from the words said at that moment, and docs/video-producer.md explains the order and the research.
- **Use it with a coding agent** (`AGENTS.md`, `CLAUDE.md`, the `farocast` skill in `.claude/skills/` and
  `.agents/skills/`, docs/coding-agents.md). A step-by-step guide for Claude Code, Codex, OpenCode and similar agents:
  check the computer, install, ask which platforms the person uses and help connect each one, run the work from an
  idea to posts, videos and clips, handle errors, and report Farocast's own bugs. The person does every sign-in and
  says yes before anything is published or filed.
- **Machine report** (`farocast doctor --machine`, `--json`, `core/machine.py`). System, CPU, memory, free disk, GPUs and
  their memory, the tools Farocast uses, what is installed, which local model servers answer and their models, the
  names of the keys that are set (never values), and model slots that fit the machine. `--no-probe` makes no network
  call.
- **Issue drafts** (`farocast report`). Writes a bug report with the version, the machine report and recent warning and
  error lines, with keys, tokens, e-mail addresses, private addresses and the home folder removed; `--fix` and `--diff`
  add a fix. It never sends anything.
- Issue and pull request templates ask who found a bug (a person or an agent), for the machine report and a proposed
  fix; CONTRIBUTING.md welcomes agent-made fixes with tests and a person who reviewed them.

- **Sound check and repair** (`python -m videokit sound|repair`). Clipping, dropouts, clicks, hum, the noise floor of raw
  recordings, level jumps and breaths at cuts, loudness and true peak, each fault with its time, a short clip and a fix;
  repair writes a new file (short holes filled, declip, declick, denoise, level ride). Off unless run.
- **Music as a step** (`python -m videokit music pick|check|themes`). Mood from the words, only tracks of your cleared list,
  fixed themes (empty by default), no music under heavy speech.
- **Voice model registry and correction clips** (`core/videokit/voice.py`, `python -m videokit voice|patch`). Versions with
  data manifests by SHA-256, language, scores, promotion only when better; clean speech gathered from new footage; a
  correction clip says only the words that were said, is fitted and checked, logged, and sets the synthetic flag in the
  description inputs. Off until `videokit.voice.registry` is set.
- **Plan checks and one timing authority** (`python -m videokit retime|replace`, `qa --plan`, `qa --host`). Show clips with
  host and logo, trims with a reason, end-screen boxes filled for hosts without end screens, the change log; the film's frame
  count against the plan, motion pieces from their first frame, every cut at a quiet moment and, with faster-whisper, no word
  cut or doubled; replaced pieces kept for shorts.
- **Chief tools and stage skills** (`video.qa`, `video.plan_check`, `audio.check`, `audio.repair`, `music.pick`; skills
  video-planning, screenplay, asset-research, motion-design, video-qa, music-and-voice). Shown only with `videokit.enabled`.

- **Checks on the finished film** (`core/videokit/check.py`, `python -m videokit qa|plan`). Short shots and flashes found
  from every decoded frame, whatever the picture shows, each on a frame strip; subtitles checked for order, overlaps, a cue
  that ends before it starts, length, lines and reading speed, and against the word times of the finished film; on-screen
  text read by tesseract for web addresses outside a per-show allow list, banned and internal words and third-person labels
  about the speaker; a plan check in whole frames for long stretches of the speaker alone, short returns between two pictures
  and film or game excerpts (no original sound unless marked, the line as text, the source on screen). Off unless run.
- **Smart render** (`python -m videokit splice`). Only the groups of pictures that hold a change are encoded again; the
  sound is mixed again only from the first changed second; frame count, decode, play and length checks before the result
  takes its name.
- **Whole-frame helpers, description inputs, clearing old runs** (`core/videokit/jobs.py`, `python -m videokit describe|clear`).
  A cut's rows sit on frame boundaries; each cut writes its chapters, credits, AI and voice notes; older runs are removed only
  after the current run's check passed for that very file.

- **Footage: camera lag and natural pauses** (`core/videokit/footage.py`). A paper edit may give `"picture_lag"` as
  [[raw time, seconds]] points; the render then moves only the picture later by the lag at each part, in whole frames, so a
  phone used as a webcam no longer shows the mouth after the sound. With `"pauses": true` (or a dict of `stop`, `comma`,
  `word`) the silence kept after a word follows its punctuation: about 0.85 s after a full stop, 0.55 s after a comma and
  0.45 s inside a phrase, the ranges measured for natural speech, instead of one length everywhere.
- **Cutting a long recording by its words** (`core/videokit/footage.py`, `python -m videokit.footage candidates|read|spans|render`).
  From a word-timed transcript and a paper edit of cuts by word index: lists likely retakes (words said twice, "sorry",
  long pauses), reads each cut back as the sentence that remains, trims every kept stretch to where the voice really is
  (speech recognisers stretch a word over the silence before it), holds chosen pauses for a set length, and renders the
  picture and a sample-exact sound join as H.264 4:2:0. Needs ffmpeg and numpy. The render refuses to hand over a film whose picture and
  sound lengths differ by more than a frame. A paper edit may also `drop` raw-time ranges, for retakes the
  transcript never wrote down.

- **Short names across Studio, Best Performing by period and a floating chief.** Every tab, heading, card title, menu
  item, table header and form label is now a short noun in Title Case ("Identity", "Activities", "Pending Projects",
  "Statistics", "Sources"), and buttons are short verbs; explanations stay as one muted line under a heading
  (`DESIGN.md`, Typography). Home's Best Performing card has a period list (7 days to 12 months), served by the new
  `GET /api/home/best?days=N`. The chief on Home floats at the bottom right, folds to a small button and remembers
  whether it was open; on a phone it takes the screen width. Insights opens the tab named in `?tab=`, the Agents tabs
  scroll sideways on a phone, and choosing a job there scrolls to it.

- **Chief skills for clips and numbers.** `clip-posts` picks the clips that may go out this week (permission yes, one
  per interview, nothing posted twice) and lists what you must check; `numbers-review` reviews each platform on its
  own and says "too early to rank" below ten posts. `insights.read` now gives that verdict per platform itself and
  shows a missing figure as missing, not 0. `clips.list` accepts only real permissions, tool choices are shown from
  their values, and a question you already answered is refused.

- **Comment labels, the typical post by month and a Publishing tab.** Insights > Audience labels each new comment
  (positive, neutral or negative, whether it asks a question, what it is about) with the local model job
  `comment_labels`, and lists the questions nobody has answered yet. Overview shows the median post of each platform
  month by month. The Writer profile has a Publishing tab: where and how often you post, the topics with most posts,
  and the posts readers answered most. Settings `insights.label_batch` and `insights.label_max`.

- **API first, then the browser** (`api.browser_fallback`, on). A text post whose API refuses the sign-in or a
  permission before anything was posted goes through the browser worker, when it has that platform's post task and
  you accepted browser automation for it. Videos and other API errors never switch. See docs/platforms.md.

- **Video producer** (off unless `videokit.enabled`; docs/video-producer.md). Pictures and B-roll with a clear
  licence (the library, your listed photos, Openverse, Wikimedia Commons, Pexels and Pixabay with keys), each saved
  and credited; covers, thumbnails and post images from HTML templates with text fit and contrast checks; motion
  graphics; a B-roll cut with music, subtitles and a closing slide; one job folder per video. The chief gets the
  tools `video.find`, `video.assets`, `video.design`, `video.covers`, `video.motion`, `video.build`, `video.package`,
  and the work queue lists jobs with no cut, designs to look at and problems. Nothing is posted.
- **Audio editor and branding assistant** for the chief: `audio.measure`, `audio.clean` (loudness to target, long
  pauses shortened, a video keeps its picture), `brand.kit` and `brand.check`, with short skills for video editing,
  audio editing and branding. A neutral sample brand kit is in examples/brand-kit.

- **Studio: the chief on Home and Home > Queue.** When `chief.enabled`, Home has a Chief box: a request, the plan
  with each step's state, the chief's question with an answer box, what went wrong on the way, Stop, and per text a
  Send to Approvals button (it still waits for your approval there). Each step links its team job (Agents opens
  `?job=<id>`) and its files. When `work_queue.enabled`, Home gets a Queue tab: the work that is left, grouped by kind
  or project, who can do it, and an Open link to where it is done.

- **Chief agent** (off unless `chief.enabled`). One agent you talk to with `farocast chief ask` (short `farocast ask`)
  or the Studio API (`/api/chief/...`). Each decision is one model call (job `chief_plan`) that must answer in JSON:
  ask, plan or done. Steps run Farocast's own tools one at a time, a step may use an earlier step's result, and draft
  and public tools never run: the run stops and says what waits for you. A QA stop ends the run as "fix first", and
  the team's new revise job repairs the text. A doctor turns error codes into plain advice. `farocast chief review`
  and `farocast chief again` let you or a coding agent find what failed, fix it and run the same request again. Short
  skills (core/chief/skills, your own in `chief.skills_dir`) are read when a request uses their words. Tools of an
  optional part that is off are not offered. Docs in docs/chief.md.

- **Work queue** (off unless `work_queue.enabled`). `farocast queue list|summary|show|claim|release|done|skip|snooze|add`
  and `/api/queue/items` list the posting work that is left, found from what Farocast already keeps: outlines and
  articles not written, articles not live, platform versions missing or not sent, posts waiting or late, failed posts,
  comments, stale numbers, team jobs and chief runs that wait on you, sign-ins that end soon (`work_queue.expiries`)
  and open lines of your to-do files (`work_queue.todo_files`). Each item says who can do it. Claims hold for a while,
  so two agents never take the same item, and the chief can read, claim and finish items inside a run.

- **Machine profile light** (`machine_profile: light`, for a computer with 8 GB or less). The values under
  `machine_profiles.light` replace the defaults they name and a value of your own still wins: the browser
  connection stops after 3 idle minutes, model servers on this computer are skipped (`llm.this_machine: false`, the
  job's fallback answers), agent jobs and video renders run one at a time (`jobs.one_at_a_time`), thumbnails are
  smaller.

- **Browser connection rests when idle.** The worker stops its Playwright MCP child after
  `browser.idle_stop_minutes` (default 10) with no task and starts it again on the next one, in the same tab group
  and with the same extension token, so no connect tab appears. Health checks never keep it alive.

- **Form tasks** (off unless `forms.enabled`). Settings > Forms lists form tasks (templates in shared/form-tasks, your
  own in `forms.tasks_dir`) and runs one in the browser worker (`forms.fill`, `forms.open_pages`). Each form opens in
  a tab of its own in the Farocast tab group, is filled field by field and stays open with a screenshot as proof; the
  final button (send, save, publish, pay, accept) is always left to you. Passwords, codes, card and bank numbers and
  keys are never typed, a terms box is never ticked, and a value that looks like a card number, IBAN or key stops the
  task before any page opens. `{{name}}` placeholders come from what you type, then from `forms.values`. A template
  marked `template_only` never runs.

- **YouTube Studio by browser** (experimental, off unless `experimental.youtube_studio`). A thumbnail or captions
  step that the YouTube API refused with HTTP 403 is done in YouTube Studio in your own Chrome instead, through new
  browser-worker tasks (`youtube_studio.thumbnail`, `youtube_studio.captions`, `youtube_studio.check`). Each task
  first confirms that Studio shows the channel in `platforms.youtube.studio_browser.channel_id` and changes nothing
  otherwise, never touches channel-wide settings, visibility or phone verification, and ends by sending its tab to
  about:blank so Studio tabs do not pile up (a live change that failed keeps its page). `farocast youtube-studio check
  [VIDEO_ID]` is a read-only check of the setup. Setup and limits, YouTube's terms included, in
  docs/youtube-studio-browser.md.

- **Thumbnail and captions after a YouTube upload.** A post's video may name `thumbnail` and `captions` (with
  `caption_language` and `caption_name`); once the video is up they go through `thumbnails.set` and `captions.insert`
  in a run step of their own that names the route of each. A step that fails is reported with its reason and does not
  fail the post, and the two refusals seen on real channels (captions without the `youtube.force-ssl` scope, custom
  thumbnails not enabled for the channel) get a plain cause and fix. API errors now carry their HTTP status. See
  docs/platforms.md, "YouTube".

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
- **Model presets** in Settings > Models: Local small, Local large, API budget and API best fill your model slots in
  one click (nothing is saved until Save), with a **backup model for every job** that each job can opt out of. Every
  model shows where your text goes: stays on this machine, stays on your own network, or sent to the provider
  (`model_presets` in `config/defaults.yaml`, `GET /api/models/presets`, test `core/tests/test_model_presets.py`).
- **A workspace kept in a bucket or another folder** (off by default). Settings > Folder and storage pulls the text and
  images of an S3-compatible bucket (AWS S3, DigitalOcean Spaces, MinIO) or another folder into a local copy; in Files
  each file of that copy has **Save locally** and **Update live**, which shows the change first and writes only after a
  confirm, refusing when the remote changed in between. Nothing is deleted on the remote, local changes are never
  overwritten by a pull, and a published post's live version on its platform is never touched. A bucket needs boto3.
  Tutorial: `docs/tutorials/s3-and-spaces.md` (`remote_storage` in `config/defaults.yaml`, test
  `core/tests/test_remote_storage.py`).
- **AI-text and plagiarism checks on Approvals** (experimental, off by default; they warn and never block). The local
  part runs on this computer: an AI-text heuristic from your own word lists and sentence rhythm, with its reasons, and
  a comparison with your archive by runs of eight words. An outside detector (GPTZero, Sapling) or a web search for a
  few quoted phrases (Brave Search API, your own SearXNG) sends text away only when you click and confirm, after
  Studio has said what goes where. Tutorial: `docs/tutorials/checks.md` (`checks` in `config/defaults.yaml`, test
  `core/tests/test_checks.py`).
- **Make a GIF** in Images, from a few images or a short clip (ffmpeg with a palette pass), sized for the platform it
  is for (X, LinkedIn, Bluesky, Mastodon, Substack, Medium): a GIF over the limit is made again with fewer colours,
  then a smaller width. Made on this computer and saved with provenance like any image (`images.gif`, test
  `core/tests/test_gifs.py`).
- **Gemini in your Chrome as a second image chat** (experimental, off unless `experimental.gemini_images` is on), with
  the same steps and safety as the ChatGPT task, which now shares them (`core/worker/tasks/gemini_image.mjs`).
- **Patreon** as a platform posted by hand (its API cannot make posts), with a read-only summary of the campaign, its
  member count and latest posts in Settings > Platforms and on Insights when `PATREON_CREATOR_ACCESS_TOKEN` is set
  (`shared/platform_api/patreon.py`, `GET /api/patreon/summary`), a `platform-patreon.md` rule file in the platform
  pack, and **paid pairs**: with `paid_pairs.pairs: {substack: patreon}`, a paid post without its Patreon copy shows an
  issue in Projects. Nothing is paired by default. Tutorial: `docs/tutorials/patreon.md` (test `core/tests/test_patreon.py`).
- **Tutorials for every connection** in `docs/tutorials/`: Bluesky, Mastodon, LinkedIn, YouTube, Vimeo, Facebook
  Page, Instagram, TikTok, Patreon, a bucket for the workspace, and the checks. Each says what to make on the
  provider's site, which scopes to tick, which key to fill in, how to test it and the common errors. Each platform's
  panel in Settings opens its page in place ("How to connect", `GET /api/tutorials/{name}`, test
  `core/tests/test_tutorials.py`).
- **Numbers and comments by official API first** for YouTube, Vimeo, Facebook Pages, Instagram and TikTok (numbers
  only; its API lists no comments), with `metrics.read_method` (`api`, `browser` or `manual`) per platform, the
  browser as the fallback where the worker has a reader, a platform without keys skipped quietly, and the path kept on
  every snapshot and shown on Insights. Plays and views get their own `views` column; `shared/db/migrate.py` adds a
  missing column that may be empty to an older database file, after a checked copy of the file
  (`metrics()` and `comments()` in `shared/platform_api/`, test `core/tests/test_video_reads.py`).
- **Statistics in Insights**: a Statistics tab, a tested-findings card on Overview and on Home, all from plain code
  with no model and no extra library: the typical post and its spread per platform, trends (Mann-Kendall with Sen's
  slope), comparisons between platforms and kinds of post with effect sizes (Kruskal-Wallis, Mann-Whitney U), a range
  for what a new post will likely get, and the weekday, hour and length that do best. Each sentence says how many posts
  it rests on and says so when they are too few; nothing is called a finding unless its test clears `alpha`. Bluesky
  and Mastodon, which report no reach number, are measured by what people did, and video hosts by views. Settings in
  `insights.stats`; Comments shows the count and read path per platform (`GET /api/insights/stats`,
  `core/studio_api/stats.py`, `ui/src/studio/statcharts.tsx`, test `core/tests/test_insights_stats.py`).
- **Guests and shared graphs** (Studio > Guests): profiles of the people in your shows, read with plain code from
  transcripts, posts and the clip log where there is one, each fact with its source and your decision, which a new
  read never undoes; links only from a source or from you; shared with nobody until you add readers. A JSON-LD export
  that follows the sharing lists, an import kept apart under its own name and never merged, and a search across both
  that tags each answer with its graph (`core/studio_api/guests.py`, `core/studio_api/graphs.py`, `shared/db/guests.py`,
  `docs/guests.md`, test `core/tests/test_guests_graphs.py`).

- **Export records as CSV, from Settings.** Every ledger table (topics, posts, schedule, publications, metrics,
  comments, audit log) is written as CSV files into the Farocast home folder, under `exports/ledger-<time>/`
  (`POST /api/ledger/export`, test `core/tests/test_ledger_export.py`).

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

- **A cut resumes after a stop** (`core/videokit/edit.py`). Its parts keep a key and stay until the cut passes its check,
  so a run stopped halfway renders only what is missing; films and parts are written under a `.part` name first. Subtitle
  cues now keep two frames apart.

- Settings files are parsed once (with libyaml when installed) and again only when they change, and the model
  vendor SDKs are imported when a provider is first built, so the Studio API starts faster and most requests answer
  in tens of milliseconds.
- The live-activity pill, the Logs page and the notification bell stop polling while the Studio tab is hidden.
- Every Studio colour is a named token (DESIGN.md, "Colors"); the Home button reads "New idea".

- **The Studio menu follows the order of the work.** Groups are now Create (Ideas, Write, Video, Images), Publish
  (Calendar), Audience (Comments, Insights, Guests) and Workspace (Projects, Library, Profile), with Home and Agents on
  top and Logs and Settings pinned at the bottom. Pages that belong together are tabs of one entry, shown as a strip
  under the top bar: Video holds Videos and Clips, Calendar holds Calendar and Approvals, Projects holds Projects and
  Files (the former Project explorer). Brainstorm is now Ideas and Writer profile is Profile. Optional parts stay
  hidden until they are on, tab by tab. The new DESIGN.md records the tokens, the menu and the rules for adding a page.

- **YouTube uploads can set the video's language** (`platforms.youtube.api.language`, or `language` on the post's
  video), sent as `snippet.defaultLanguage` and `defaultAudioLanguage`, so Studio does not ask for it before captions.
  Empty by default: nothing is sent.

- **Connect YouTube also asks for `youtube.force-ssl`,** which captions and playlists need (captions.insert refuses a
  sign-in that has only `youtube.upload`). Add the scope to your OAuth consent screen and press Connect YouTube once
  more; an older sign-in keeps uploading as before.

- **YouTube uploads say whether a video holds altered or synthetic content** when you tell them to: `synthetic` on
  the post's video (`extra.video.synthetic`) or `platforms.youtube.api.synthetic` for every upload goes to the API as
  `status.containsSyntheticMedia`. Left unset, nothing is sent. Uploads stay private unless the post or
  `api.privacy` asks otherwise.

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

- **Desktop notifications are one switch, off by default.** When on, pop-ups come only for warnings, errors and a
  post or reply going out; the starts and ends of scheduled checks no longer pop up. The level and "clicks" settings
  are gone. The bell in Studio and the activity log still have everything.
- **Closing the desktop window keeps Farocast in the tray** by default, so scheduled checks and posts keep running;
  quit from the tray menu. `desktop.keep_server_running: false` brings back the old behaviour.

### Fixed

- **numpy is listed** in `core/requirements.txt`; the footage cutter already needed it.


- **Footage: no more clipped word ends** (`core/videokit/footage.py`). Parts were cut at the transcript's word times, which
  end early and stretch the next word back over a pause, so the last sound of a word was lost at many joins. A new last
  step, `reach`, lets each part end where the voice really falls quiet (plus a short fade) and begin where it really starts,
  never into a cut word or the next part, and cuts in the quietest moment between two words when they run together;
  `close_gaps` joins parts less than 0.1 s apart, whose cut only made the voice dip and the picture jump. On a 100-minute
  recording the joins that cut sound fell from 249 of 833 to 57 of 693.

- **Smaller faults from the Studio audit.** `farocast start` keeps a browser worker that was started by hand instead of launching a second one that dies on its port. The project scan behind Home is about twice as fast. QA counts a rule as broken only by what the rule's own words forbid. A placeholder such as "[SUBSTACK LINK]" in an unpublished article is no link, and QA catches it in a draft. Job titles come from the file's front-matter title, and a draft of another job is titled after that job. The browser tests skip when the Playwright package is missing, and `core/requirements.txt` and the video guide now say to install it. The unused `WatchBoard` component is gone.
- **Posts tell the article instead of listing it.** The LinkedIn, newsletter, X and caption agents are told to write the way the writer tells a colleague (why it mattered, what happened, what they found), to carry one or two points, and to leave out features, settings, version numbers, code and file names. A job started from a file is now titled by the file's first heading rather than its path or slug.
- **The chief finds a file by its path.** A path that starts with the workspace folder's own name is found, and a query
  that names a file rather than a topic gives that topic as the project, with its main article.
- **No link yet is a look, not a stop.** The writer is told to write no link while the article is unpublished, so QA no
  longer stops the post for it and the chief no longer repairs the same text in a loop.
- **Plainer run reports.** A reference error lists only the results that hold something, and files the model's report
  names that do not exist are listed under it.

- **Comment labels on a real model.** One subject keeps one theme across batches (the themes already in use go to the
  model), sentiment is towards the post rather than its subject, and the job has 4000 answer tokens, since a thinking
  model used up 2000 on 17 comments and answered nothing. An empty model answer now says so instead of "no JSON: ''".
- **Writer profile.** How often you publish counts publishing days, so one article on five platforms in a day is not
  four zero gaps; posts per month show months without posts as 0.
- **Studio on a phone.** Page tab strips scroll sideways instead of widening the page, the chief's header wraps, and
  the last label of a line chart is no longer cut off.

- **Agent team: research keeps to the topic, and outline jobs leave files.** A search result in which too few of the
  idea's words stand (`agents.research_min_share`) is left out before a model reads it, and an outline job now writes
  `research.md` and `outline.md` in its folder. A repair job (`revise`, used by the chief agent) has QA check a text
  and lets the agent who writes that kind of text repair what QA found. QA reads a non-breaking hyphen or a narrow
  space as the plain one, and a claim in the very words of the source is a look, not a stop.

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
