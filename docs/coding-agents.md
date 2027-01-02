# Use Farocast with a coding agent

Farocast has a full interface (Studio), and it can also be run by a coding agent such as Claude Code, Codex or
OpenCode. The agent installs it, checks your computer, helps you connect your platforms, runs the work from an idea to
posts and videos, and explains errors. You keep every decision that matters: nothing is published, scheduled or
uploaded without your yes, and you do every sign-in yourself.

To start, open a terminal in your Farocast folder, start your agent and say:

> Read AGENTS.md and set up Farocast for me.

The agent reads [AGENTS.md](../AGENTS.md), the short version of this page, and comes back here for the details. Claude
Code also reads [CLAUDE.md](../CLAUDE.md) and can use the `farocast` skill in `.claude/skills/`. Everything below also
works by hand, and Studio stays the easiest way to look at your work.

## Rules for the agent

These hold in every step. When a step below seems to need an exception, the agent stops and asks.

1. **Nothing goes out without the person's yes.** Publishing, approving, approving anyway, scheduling, uploading,
   marking a post as posted and sending a text to Approvals each need the person's explicit yes in this conversation,
   for that post. A yes for one post is not a yes for the next.
2. **The person does every sign-in.** The agent never asks for, types or stores a password. The person creates app
   passwords, developer apps and tokens, accepts terms and clicks every consent screen. The agent explains each step
   and checks the result.
3. **Keys stay in Farocast's key file.** The best place to enter a key is Studio (Settings > Platforms, or Settings >
   Keys). If the person pastes a key to the agent anyway, the agent stores it only with
   `PUT /api/secrets/<NAME>`, which writes `$FAROCAST_HOME/secrets.env` (readable only by the owner). Never in the
   repo, `config.yaml`, a `.env` file, a shell history, a log or a reply. The agent never prints a key value.
   `farocast doctor --json` shows key names only.
4. **The API token stays out of files and prompts.** Read it into a shell variable with `farocast token` when a call
   needs it, and send `X-Farocast-Client: <agent name>` so the audit log shows who acted ([api.md](api.md)).
5. **Experimental browser mode is the person's choice.** It drives their own signed-in Chrome and some sites forbid
   automation. The person reads the warning and turns it on in Studio, platform by platform.
6. **Issues and pull requests need the person's yes too.** The agent drafts them and shows them first (section 8).
7. **Commands that need `sudo`, or that remove files, folders or data, are the person's to run.** Show the command
   and say what it does.

## 1. Check the computer

Before anything is installed, a few plain commands tell what the computer has:

```bash
uname -a; python3 --version; node --version
free -h 2>/dev/null || sysctl hw.memsize     # memory (Linux, macOS)
df -h .                                      # free disk where Farocast lives
nvidia-smi 2>/dev/null | head -15            # an NVIDIA GPU and its memory, if there is one
./install.sh --check                         # what Farocast still needs; changes nothing
```

Once Farocast is installed (section 2), one command gives the full report:

```bash
./farocast doctor             # install, settings, model servers and ports, in words
./farocast doctor --machine   # the machine report in words
./farocast doctor --json      # the same as one JSON object, for agents
```

The machine report lists the operating system, CPU, memory, free disk, GPUs and their memory, the tools Farocast
uses (Python, Node, ffmpeg, ffprobe, tesseract, Docker, git, gh, Playwright and its Chromium), which parts are
installed, which local model servers answer (Ollama, LM Studio, llama.cpp, vLLM, on their usual ports and on any
address in the settings) and the models they serve, the names of the keys that are set, and whether Studio runs. It
ends with a suggestion for the two model slots and a list of things to look at. `--no-probe` skips every network call.

What the tools are for:

| Tool | Needed for |
|---|---|
| Python 3.10+ | Everything |
| Node 18+ | Building the interface once; the browser worker and desktop window |
| ffmpeg, ffprobe | Videos, clips and the sound checks |
| tesseract | Only the on-screen text check of videos (`videokit qa --ocr`) |
| Playwright with Chromium | Only the video producer's renders |
| Docker | Only the narrated screen recordings ([video.md](video.md)) |
| gh | Only for opening issues and pull requests (section 8) |

### Choosing the model slots

Farocast uses an **everyday** model for checks, short posts and replies, and a **strong** one for long drafts
([models.md](models.md)). The report's `suggest` part picks a size class from the memory that models can use: the
GPU's memory, most of the memory on Apple silicon, or part of the system memory on a computer without a GPU.

| Memory for models | Everyday | Strong |
|---|---|---|
| under 5 GB | 3B to 4B | a hosted model, if there is a key |
| 5 to 10 GB | 8B | 8B |
| 10 to 20 GB | 8B | 14B |
| 20 to 40 GB | 8B | about 32B |
| over 40 GB | 8B | about 70B |

Without a GPU the suggestion stays at 8B, since larger models answer very slowly on a CPU. When a model of the right
size is already installed, the report names it. Otherwise, with Ollama, `ollama pull qwen3:8b` fetches a good
everyday model. Hosted providers need a key the person creates (OpenAI, Anthropic, Gemini, OpenRouter, Groq), and the
text they check then leaves the computer; say so when you suggest one. Posting works without any model.

## 2. Install

```bash
./install.sh              # Python packages in .venv and the interface build
./install.sh --browser    # also the browser worker, for the experimental browser mode
./install.sh --desktop    # also the desktop window
./install.sh --check      # report what is missing, change nothing
```

It is safe to run again. Its log is `~/.local/share/farocast/logs/install.log`. To have `farocast` on the path:
`ln -s "$PWD/farocast" ~/.local/bin/farocast`.

Optional parts, only when the person wants them:

- Video producer: ffmpeg from the system's packages, then `.venv/bin/pip install playwright` and
  `.venv/bin/python -m playwright install chromium`.
- On-screen text check: tesseract from the system's packages.
- Narrated screen recordings: Docker, then `farocast video studio` (downloads about 2 GB).

Common failures and their fixes:

| What you see | Cause | Fix |
|---|---|---|
| `ensurepip is not available` or `No module named venv` | Debian and Ubuntu ship venv separately | The person runs `sudo apt install python3-venv`, then `./install.sh` again |
| `Python 3.10 or newer is needed` | An old system Python | Install a newer Python (package manager, pyenv or python.org) |
| `Node 18 or newer` | Node is missing or old | Install Node from nodejs.org or with nvm; never `sudo npm` |
| `npm ci` fails with a network error or `EACCES` | No network, a proxy, or a folder owned by root | Check the network; `rm -rf ui/node_modules` and run again; fix the owner of the folder |
| The interface build stops or is killed | Not enough memory for `next build` | Close other programs and run `./install.sh` again |
| A Python package fails to build | An unusual platform without a ready wheel | `.venv/bin/pip install -U pip`, then `./install.sh` again; read the end of install.log |
| `the API does not import` | A package is missing | Read the end of install.log; delete `.venv` and run `./install.sh` again |
| `Something already answers on http://127.0.0.1:8765` | Another program uses the port | Stop it, or set `studio.api_port` in `~/.local/share/farocast/config.yaml` |
| `farocast doctor --json` fails before install | The system Python lacks PyYAML | Run `./install.sh` first; the report then uses `.venv` |

## 3. Start, and the setup wizard

```bash
./farocast start      # the API and Studio on http://127.0.0.1:8765/studio/
./farocast open       # opens Studio in the browser and signs it in
./farocast status     # what runs, the address and the data folder
```

The first time, Studio shows a five-step wizard: the writing folder (or the bundled sample), models, platforms,
safety and notifications ([getting-started.md](getting-started.md)). The person clicks through it. The agent can
explain each step and recommend the model slots from the machine report. Settings can change everything later.

Settings live in `~/.local/share/farocast/config.yaml` (`FAROCAST_HOME` moves the data folder); defaults, with a
comment for each, are in `config/defaults.yaml`. Optional parts are off until turned on, for example:

```yaml
agents:   {enabled: true}   # the agent team: research, articles, posts, video scripts
chief:    {enabled: true}   # the chief agent: farocast ask
videokit: {enabled: true}   # the video producer
clips:    {enabled: true}   # the clip log
work_queue: {enabled: true} # the list of posting work that is left
```

After changing the file, run `farocast restart`. Ask the person before turning on a part that sends text to a hosted
model or a platform.

## 4. Connect the platforms

Ask the person, one question at a time:

1. Where do you publish? (Bluesky, Mastodon, LinkedIn, X, Substack, Medium, Instagram, YouTube, Vimeo, a Facebook
   Page, TikTok, Patreon and the video mirrors are supported; [platforms.md](platforms.md).)
2. What is your handle or address on each?
3. For each one: should Farocast post for you through an official API, or do you prefer to press Post yourself
   (manual)? Manual needs no setup at all. Browser mode is experimental (rule 5).

Then help with each connection, one page at a time, from [tutorials/](tutorials/README.md). The person does the
parts on the platform's site. The agent tells them what to click, which permissions to tick and which key name to
fill in, then checks the connection.

| Platform | Page | What the person creates | Key names |
|---|---|---|---|
| Bluesky | [bluesky.md](tutorials/bluesky.md) | An app password | `BLUESKY_APP_PASSWORD` |
| Mastodon | [mastodon.md](tutorials/mastodon.md) | An application with an access token | `MASTODON_TOKEN` |
| LinkedIn | [linkedin.md](tutorials/linkedin.md) | A developer app; signs in through it | `LINKEDIN_CLIENT_ID`, `LINKEDIN_CLIENT_SECRET` |
| YouTube | [youtube.md](tutorials/youtube.md) | A Google Cloud project with an OAuth client; signs in | `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET` |
| Vimeo | [vimeo.md](tutorials/vimeo.md) | A personal access token with upload | `VIMEO_ACCESS_TOKEN` |
| Facebook Page | [facebook-page.md](tutorials/facebook-page.md) | A Meta app and a Page token | `META_APP_ID`, `META_APP_SECRET`, `FACEBOOK_PAGE_ACCESS_TOKEN` |
| Instagram | [instagram.md](tutorials/instagram.md) | A professional account linked to the Page | `INSTAGRAM_ACCESS_TOKEN` |
| TikTok | [tiktok.md](tutorials/tiktok.md) | A TikTok app; signs in | `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET` |
| Patreon | [patreon.md](tutorials/patreon.md) | The Creator's Access Token (read only) | `PATREON_CREATOR_ACCESS_TOKEN` |
| X, Substack, Medium | [platforms.md](platforms.md) | Nothing for manual; browser mode needs the Playwright MCP Bridge extension | `PLAYWRIGHT_MCP_EXTENSION_TOKEN` (browser mode only) |

The key goes into the platform's panel in Settings > Platforms, or Settings > Keys. To check a connection, press
**Check the connection** in Studio, or call `POST /api/setup/platforms/<platform>/check`, which signs in and names the
account. Nothing is posted. `farocast doctor --json` then lists the key's name under `keys_set`.

## 5. From an idea to posts, videos and clips

Each stage works in Studio, from the terminal and through the local API. Pick what suits the person; Studio is the
easiest place for them to read and approve.

Through the API, reading needs no token and every change does:

```bash
TOKEN="$(./farocast token)"; API=http://127.0.0.1:8765
H=(-H "X-Farocast-Token: $TOKEN" -H "X-Farocast-Client: my-agent" -H "Content-Type: application/json")
```

### An article and its posts

- **Studio:** Agents > new job > "Article and posts from an idea" (or "Posts from an article" for a piece the person
  already wrote). Needs `agents.enabled`.
- **Terminal:** `./farocast ask "write an article on <topic>, then the LinkedIn post and the X thread" --wait`.
  The chief plans the steps and runs them; it asks when it is unsure and never publishes. Needs `chief.enabled` and
  `agents.enabled` ([chief.md](chief.md)).
- **API:** `curl -s -X POST "$API/api/agents/jobs" "${H[@]}" -d '{"recipe": "article_and_posts", "topic": "<topic>",
  "options": {"platforms": ["linkedin", "xthread"]}}'`, then `GET /api/agents/jobs/<id>` until it ends. Recipes:
  `article`, `article_and_posts`, `posts`, `outline`, `video`, `check`.

Every text is checked by a separate QA agent ([agents.md](agents.md)). The verdict is clean, look or stop. The person
reads the drafts and edits them in Studio > Agents.

### Approval and publishing

When the person says a text may go to Approvals, send it (Studio button, or `POST /api/agents/jobs/<id>/queue` with
the task name). Then:

- `GET /api/schedule?status=planned` lists what waits.
- The person approves in Calendar > Approvals. An agent approves only on an explicit yes for that post:
  `POST /api/schedule/<id>/approve` with `{"by": "<person's name>"}`. The checks and the model review still run.
- An API platform then posts at the chosen time, while Farocast runs. For a manual platform, Studio's **Copy and
  open** copies the text and opens the site. The person posts and pastes the live link back, or the agent records it
  with `POST /api/schedule/<id>/mark_posted` and `{"url": "...", "by": "..."}`.
- A quick message without an article goes through `POST /api/queue` ([api.md](api.md)).

### Videos

- **Scripts:** the `video` recipe turns a text into a long script with chapters and several shorts, with the
  narration file and a hand-off for the renderer. Nothing is rendered there.
- **The parts of a video:** with `videokit.enabled`, ask the chief ("make the cover and B-roll for lesson 2") or run
  `cd core && ../.venv/bin/python -m videokit --help`. Covers, motion graphics, a B-roll cut with music and subtitles,
  and the sound check. Every command prints one JSON answer ([video-producer.md](video-producer.md)).
- **Checks on the finished film:** `python -m videokit qa film.mp4 --out qa/` (add `--srt`, `--ocr`, `--plan`).
  `python -m videokit check film.mp4` says whether common players can show it.
- **Narrated screen recordings:** `farocast video new | plan | approve | build <folder>` ([video.md](video.md)).

### Clips

The clip log ([clips.md](clips.md), `clips.enabled`) keeps which clips may be posted. Only a clip with permission
`yes` can have a posting recorded; the person decides that. Each posting keeps its link, and numbers are read at the
same ages so clips can be compared.

### Delivery

A video post uploads through an official API (YouTube, Vimeo, a Facebook Page, Instagram Reels, TikTok) once it is
approved, with the file in `extra.video.path`, or waits for the person to upload it by hand ([platforms.md](platforms.md)).
Uploads start private where the platform allows. Rumble and the other mirrors are always by hand.

### After publishing

Insights shows the numbers, Comments the replies with drafted answers for the person to edit, and
`./farocast queue list` the work that is left (with `work_queue.enabled`).

## 6. When something fails

Look in this order:

1. `./farocast status` and `./farocast doctor`: is it running, installed and set up?
2. `./farocast activity -v` (or `-f` to follow): every step Farocast took, with warnings and errors.
3. `./farocast logs api` (or `logs browser-worker`): the process logs, in `~/.local/share/farocast/logs/`.
4. For a chief run: `./farocast chief review <run>` lists the failed steps and the code behind each one. Exit 3 means
   a fault in Farocast itself; 2 means only the person's part is left.

Error codes and what to do (the full table is `core/chief/doctor.yaml`):

| Code | Meaning | What to do |
|---|---|---|
| `token_expired` | A platform's sign-in ended | The person signs in again in Settings > Platforms |
| `scope_missing` | The sign-in lacks a permission | The person signs in again and ticks that permission |
| `not_connected` | No key for that platform | Section 4 |
| `quota_hit` | A quota or rate limit | Wait and try later; nothing was lost |
| `model_server_down` | A model server did not answer | Start it, or rely on the fallback model |
| `no_model` | No model answered at all | Check Settings > Models; start a server |
| `browser_not_connected` | The browser worker does not answer | `farocast start --browser`; the extension connects when needed |
| `no_workspace` | No writing folder chosen | Settings > Workspace |
| `qa_stop`, `team_paused` | QA found serious faults | Repair the text (the revise job) or let the person fix it |
| `needs_approval` | The step waits for the person | Tell them; never approve on their behalf |
| `tool_error` | A fault in Farocast itself | Section 8 |

Workarounds that are safe to try on your own: `farocast restart`, `farocast build-ui` when the page is missing, a
second try after a timeout, and starting a model server that is off. Stop and ask the person when a fix needs a
sign-in, a key, `sudo`, removing files, a setting that widens what goes out (browser mode, automatic checks, daily
caps), or when the same fault comes back after one fix.

## 7. Working on Farocast's code

If the fault is in Farocast and you can fix it, follow [CONTRIBUTING.md](../CONTRIBUTING.md): one change, a test for
the behaviour, settings in `config/defaults.yaml` with a comment, and these passing:

```bash
.venv/bin/python -m pytest core/tests shared/tests
.venv/bin/ruff check .
cd ui && npm run lint && npx next build    # only when ui/ changed
```

Tests never touch the network or the person's data folder.

## 8. Report problems upstream

When you meet a bug or a rough edge in Farocast itself (not in the person's settings, network or accounts), help the
project by reporting it. The person decides whether it is sent.

1. Make sure it is Farocast's fault, and try it once more.
2. Look for an existing issue: `gh issue list --repo FaroCast/farocast --search "<words>" --state all`.
3. Write a draft:

   ```bash
   ./farocast report --title "<what fails, in a few words>" --what "<what happened, what was expected>" \
     --steps "<the steps>" --agent "<your name, e.g. claude-code>"
   ```

   It writes `~/.local/share/farocast/reports/issue-<time>.md` with the version, the shortened machine report and
   the last log lines. Keys, tokens, e-mail addresses, private network addresses and the home folder are removed.
   It never sends anything.
4. Show the whole draft to the person, and ask them to remove anything private that is still in it (titles of their
   posts, names, links).
5. Only with their yes: `gh issue create --repo FaroCast/farocast --title "<title>" --body-file <draft>`, or give them
   the link `https://github.com/FaroCast/farocast/issues/new/choose` to open it themselves.

If you fixed it, add the fix: `--fix "<what you changed and why>"` and `--diff` for the change itself. Then offer a
pull request, and open it only with the person's yes:

```bash
gh repo fork FaroCast/farocast --remote    # once
git switch -c fix/<short-name>
# the change and its test; the checks of section 7 pass
git commit -m "fix: <what>"                # the person's name as author, no agent signature lines
git push -u origin fix/<short-name>
gh pr create --repo FaroCast/farocast --fill
```

Fill in the pull request template, say that an agent made the change and that the person reviewed it. A feature
idea goes the same way, as a feature request. A security problem never goes into a public issue: use
`https://github.com/FaroCast/farocast/security/advisories/new`.
