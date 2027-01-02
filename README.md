<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/wordmark-dark.svg">
    <img src="docs/assets/wordmark-light.svg" alt="Farocast" width="360">
  </picture>
</p>

<p align="center">
  A local dashboard for writers who publish in many places. Plan, check, approve and track every post from one desk,<br>
  with a language model that can run on your own computer.
</p>

<p align="center">
  <a href="LICENSE"><img alt="Licence: Apache 2.0" src="https://img.shields.io/badge/licence-Apache%202.0-0E7470"></a>
  <a href="https://github.com/FaroCast/farocast/releases"><img alt="Release" src="https://img.shields.io/github/v/release/FaroCast/farocast?color=0E7470&include_prereleases"></a>
  <a href="https://github.com/FaroCast/farocast/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/FaroCast/farocast/actions/workflows/ci.yml/badge.svg"></a>
  <img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-13243A">
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="docs/getting-started.md">Docs</a> ·
  <a href="docs/platforms.md">Platforms</a> ·
  <a href="docs/models.md">Models</a> ·
  <a href="docs/coding-agents.md">Coding agents</a> ·
  <a href="https://github.com/FaroCast/farocast/discussions">Discussions</a>
</p>

<p align="center">
  <img src="docs/assets/demo-write-approve.gif" alt="Write drafts Bluesky, Mastodon and LinkedIn posts from an article with a local model, then the posts wait in Approvals" width="900">
</p>

<p align="center">
  <a href="docs/assets/farocast-demo.mp4"><b>Watch the 95-second demo</b></a> (setup wizard, writing with a local model, approvals, desktop app)<br>
  <sub>Music: <a href="https://www.youtube.com/watch?v=5Ba440lx4_U">Technology Innovation Motivational</a> by cleanmindsounds, offered by the composer for free use in videos.</sub>
</p>

> [!WARNING]
> Farocast 0.1 is an early release for one person on one computer. Bluesky and Mastodon post through their official
> APIs. For LinkedIn, X, Substack and Medium, Farocast prepares the post and you press Post yourself, unless you turn
> on the **experimental browser mode**, which drives your own signed-in Chrome. Those sites' terms may not allow
> automated use, and accounts that use automation can be restricted. Browser mode is off until you accept that risk,
> platform by platform. Read the [disclaimer](#disclaimer) first.

## Why Farocast

Most writers keep their work in one place and publish it in five. The posts end up scattered across platforms that
change their rules, their exports and their reach every year. Farocast starts from the other end: your writing lives
in a folder of Markdown files that you own, one folder per piece, and the platforms are where people read it.

On top of that folder Farocast gives you a calendar, an approval queue, a check of every post against your own writing
rules, the numbers and comments brought back to the same place, and a full log of everything it did. Nothing goes
live without your approval, and nothing leaves your computer unless you choose a hosted model or a platform.

It is not a hosted social-media scheduler and it does not try to replace one for teams. If you want a multi-user tool
with official integrations for many networks, [Postiz](https://github.com/gitroomhq/postiz-app) and
[Mixpost](https://github.com/inovector/mixpost) are good choices. Farocast is for one writer who wants their archive,
their models and their publishing on their own machine.

## Quick start

You need Linux or macOS, Python 3.10 or newer and Node 18 or newer (Node is used once, to build the interface).

```bash
git clone https://github.com/FaroCast/farocast.git
cd farocast
./install.sh
./farocast start
```

Then run `./farocast open`, which opens `http://127.0.0.1:8765/studio/` and signs your browser in with this install's
API token. The setup wizard walks you through five steps:

1. **Your writing.** Point Farocast at your Markdown folder, or start with the bundled sample workspace.
2. **Models.** Farocast looks for Ollama, LM Studio, llama.cpp and vLLM on their usual ports, lets you test one with
   a short prompt, and takes optional keys for OpenAI, Anthropic, Gemini, OpenRouter or Groq.
3. **Platforms.** Turn on the places you publish and choose how each one posts.
4. **Safety.** Quiet hours, daily caps and whether checks run on their own (they are off by default).
5. **Notifications.** Desktop pop-ups, off by default; when on, only warnings, errors and posts going out.

### Use it with your coding agent

Farocast has many screens, and you do not have to learn them first. Open a terminal in the Farocast folder, start
Claude Code, Codex, OpenCode or a similar coding agent, and say:

> Read AGENTS.md and set up Farocast for me.

The agent checks what your computer can run (`farocast doctor --json`), installs Farocast, asks which platforms you
use and walks you through connecting each one, then helps from an idea to published posts, videos and clips. You do
every sign-in yourself, and nothing is published without your yes. When the agent meets a bug in Farocast, it drafts
an issue for you to read (`farocast report`) and files it only if you agree. The full guide is
[docs/coding-agents.md](docs/coding-agents.md). Studio works just the same alongside it.

### Web or desktop, your choice

Farocast is one local app with two front doors, and both can be open at once.

| | Web | Desktop |
|---|---|---|
| Open with | `./farocast start`, then your browser | `./farocast desktop`, or Farocast in your applications menu |
| Install | `./install.sh` | `./install.sh --desktop` (adds Electron and the menu launcher) |
| Window | a browser tab | its own window and a tray icon |
| When you close it | Farocast keeps running until `./farocast stop` | stays in the tray; quit from the tray menu (or set `desktop.keep_server_running: false`) |

Without Electron, `./farocast desktop` opens Studio in Chrome, Chromium, Edge or Brave in app mode instead.

Your settings, keys, ledger and logs live in `~/.local/share/farocast` (set `FAROCAST_HOME` to move it). The code
folder holds no personal data, so `git pull` and `./install.sh` update it safely.

## What it does

| | |
|---|---|
| **Projects** | Every piece of writing with its platform versions, live links, stage and what is still missing. |
| **Write and compose** | An editor on your own files, with platform previews and character counts. |
| **Writing rules** | Each post is checked before it can be approved: mechanical checks out of the box (empty post, placeholders, broken links, length), plus any style rules you add yourself ([docs/writing-rules.md](docs/writing-rules.md)). An optional starter pack of platform rules, and an image check that warns when a post's images do not fit the platform. |
| **Approvals and calendar** | Drafts wait in a queue; an approved post goes out at its time, outside your quiet hours and under your daily cap. |
| **Insights** | Reach and engagement per post and per platform, compared with the period before, read by official API where there is one; a Statistics tab with tested trends, comparisons, ranges for a new post and the best weekday, hour and length, each saying how many posts it rests on. |
| **Guests** | The people in your shows: topics, quotes with the place they said them, appearances and links, each from a source and confirmed by you; JSON-LD export by sharing list, import of another desk's graph kept apart, search across both. |
| **Comments** | Comments from your posts in one list, with replies drafted by your model for you to edit. |
| **Brainstorm and writer profile** | Ideas from your own archive, and a profile of your style built from what you published. |
| **Images** | Openly licensed image search (Openverse), uploads, and a carousel maker. |
| **Narrated videos** (optional) | A script becomes a screen recording of a real terminal, editor and browser, with a voice of your choice ([docs/video.md](docs/video.md)). |
| **Agent team** (optional) | Research, outlines, articles, posts and video scripts by a team of agents with signed identities, each result checked by a separate QA agent and left as a draft for you ([docs/agents.md](docs/agents.md)). |
| **Chief agent** (optional) | One agent you talk to on Studio Home or with `farocast ask`. It plans, runs Farocast's own tools step by step, asks when unsure and never publishes; a work queue lists the posting work that is left ([docs/chief.md](docs/chief.md)). |
| **Video producer** (optional) | Pictures and B-roll with a clear licence, covers, motion graphics, a B-roll cut, sound cleaning and brand checks, made on your computer into one job folder; the chief can run it ([docs/video-producer.md](docs/video-producer.md)). |
| **Material library** (optional) | Clips, songs, photos, sources and notes you found once, with their files, credit lines and terms of use, and a search that forgives spelling ([docs/library.md](docs/library.md)). |
| **Clip log** (optional) | Which clips may be posted, where each went up, and its numbers at the same ages ([docs/clips.md](docs/clips.md)). |
| **Logs** | Every run, step by step, with screenshots for browser runs. `farocast activity -f` follows it in a terminal. |

<p align="center">
  <img src="docs/assets/screenshot-approvals.png" alt="Approvals: a Mastodon post that goes out through the API, and a LinkedIn post with Copy and open and Mark as posted" width="49%">
  <img src="docs/assets/screenshot-welcome.png" alt="The setup wizard, step one: choose your Markdown folder or start with the sample" width="49%">
</p>
<p align="center">
  <img src="docs/assets/screenshot-settings.png" alt="Settings, Models: everyday and strong model with a Stays local badge, and the job each one does" width="49%">
  <img src="docs/assets/screenshot-projects.png" alt="Projects: every piece of writing with its stage and which platforms it is live on" width="49%">
</p>

### The setup wizard

<p align="center">
  <img src="docs/assets/demo-setup.gif" alt="The five-step setup wizard: sample folder, a model on the network tested with one click, platforms, quiet hours, notifications" width="860">
</p>

<p align="center">
  <img src="docs/assets/screenshot-home.png" alt="Farocast Studio home: projects still to finish, posts waiting for approval and the last 30 days of reach" width="860">
</p>

## Platforms

| Platform | How it posts | Post | Comments | Metrics |
|---|---|:---:|:---:|:---:|
| Bluesky | Official API (app password) | ✓ | API | API |
| Mastodon | Official API (access token) | ✓ | API | API |
| LinkedIn | Manual, official API (your own developer app, opt-in), or experimental browser mode | ✓ | browser | browser |
| LinkedIn page | Manual (a company or showcase page you admin; shown once you give its links) | manual | | |
| X | Manual, or experimental browser mode | ✓ | browser | browser |
| Substack | Manual, or experimental browser mode | manual | browser | browser |
| Medium | Manual, or experimental browser mode | manual | | browser |
| Instagram | Manual, or official API for Reels (your own Meta app, opt-in) | ✓ | | |
| YouTube | Manual, or official API upload (your own Google Cloud OAuth client, opt-in) with thumbnail and captions; experimental browser fallback in YouTube Studio for a refused step | ✓ | | |
| Vimeo | Manual, or official API upload (personal access token, opt-in) | ✓ | | |
| Facebook Page | Manual, or official API (Page token, opt-in): text posts and videos | ✓ | | |
| TikTok | Manual, or official API (your own TikTok app, opt-in; private until TikTok audits it) | ✓ | | |
| Rumble, PeerTube, Internet Archive, Dailymotion, Odysee | Manual (Rumble's terms forbid automation) | manual | | |
| Patreon | Manual (its API cannot post); read-only summary of members and posts with the Creator's Access Token | manual | | API (read only) |

**Manual** means Farocast formats the post, copies it and opens the site; you press Post and paste the link back, so
the ledger stays complete. Details, limits and how to get each token are in [docs/platforms.md](docs/platforms.md).

## Models

Farocast works with a model on your own computer or a hosted one, and shows which is which.

| Where it runs | Providers |
|---|---|
| On your computer or your network | Ollama, LM Studio, llama.cpp server, vLLM |
| Hosted | OpenAI, Anthropic, Google Gemini, OpenRouter, Groq |

Jobs use two choices you make once in the wizard: an **everyday** model for checks, short posts and replies, and a
**strong** model for long drafts and the weekly analysis. A 7B to 8B local model handles the everyday jobs well.
Every place that sends text to a model shows a badge saying whether the text stays local or goes to a provider. See
[docs/models.md](docs/models.md).

## How it works

```
 your browser or the desktop window ──► Farocast API + UI (FastAPI, one port, 127.0.0.1)
                    │        │             │
                    │        │             └─► model servers (local) or providers (hosted)
                    │        └─► your Markdown folder, ledger (SQLite), activity log
                    └─► Bluesky / Mastodon APIs
                    └─► browser worker (Node, optional) ──► your own Chrome, via the Playwright MCP extension
```

The interface is a static Next.js build served by the API, so nothing but Python runs day to day. The browser
worker only starts when a platform uses browser mode. More in [docs/architecture.md](docs/architecture.md).

## Commands

```
farocast start | stop | restart | status | open
farocast desktop [--install | --uninstall]
farocast logs [api|browser-worker]
farocast activity [-f] [--now]
farocast doctor [--machine | --json]
farocast report [--title ... --what ... --steps ... --fix ... --diff --agent NAME]
farocast build-ui
farocast library search | show | add | import | scan | look | rebuild | export
farocast video new | plan | check | approve | build | studio FOLDER
```

## Privacy

Farocast listens on `127.0.0.1` only, refuses requests from other web sites, and needs a per-install token for every
change ([docs/api.md](docs/api.md)). It has no account, telemetry or update check. It talks to the outside world
only where you ask it to: the model providers you add keys for, the platforms you turn on, and Openverse when you
search for images. The full list is in [docs/privacy.md](docs/privacy.md).

## Roadmap

Planned for the next releases: packaged desktop builds (AppImage, dmg), a Docker image, a `pipx` install, official APIs where platforms offer them to
individuals, a dark theme, and Windows support. Ideas and votes are welcome in
[Discussions](https://github.com/FaroCast/farocast/discussions).

## Contributing

Bug reports, platform adapters and documentation fixes are welcome. Start with [CONTRIBUTING.md](CONTRIBUTING.md).
Please report security problems privately, as [SECURITY.md](SECURITY.md) describes.

## Disclaimer

Farocast is an independent open-source project and is not affiliated with LinkedIn, Microsoft, X, Substack, Medium,
Meta, Bluesky or Mastodon. The experimental browser mode controls your own signed-in browser session. It does not use
undocumented APIs, bypass sign-in, store your passwords or collect other people's data. Even so, some platforms' terms
prohibit automated access, and accounts that use automation tools can be restricted or suspended. You are responsible
for how you use it and how much it posts. Farocast is provided "as is", without warranty of any kind, as the
[licence](LICENSE) states.

## Licence

[Apache 2.0](LICENSE). Copyright 2026 The Farocast Authors.
