# Architecture

```
farocast                  the command: start, stop, status, logs, activity, doctor, report
AGENTS.md, CLAUDE.md      instructions for coding agents (docs/coding-agents.md); .claude/skills/farocast is the skill
install.sh                Python packages (.venv), the UI build, optionally the browser worker
config/defaults.yaml      every setting with its default and a comment; your changes go to $FAROCAST_HOME/config.yaml
core/
  studio_api/             FastAPI app: the API and the built UI on one port (127.0.0.1:8765)
    setup.py              the first-run wizard and the model privacy view
  agent/                  the publish runner, the model router (runtime.py) and the activity log
  worker/                 Node browser worker for the experimental browser mode (Playwright MCP, your own Chrome)
  machine.py              the machine report (farocast doctor --json) and issue drafts (farocast report)
  models.yaml             default job-to-slot routing; the wizard writes your copy to $FAROCAST_HOME/models.yaml
  carousel/               image carousel maker
shared/
  cf_config/              settings layering and the key file
  db/                     the ledger (SQLAlchemy; SQLite by default)
  llm_providers/          one interface over Ollama, OpenAI-compatible servers, Anthropic and Gemini
  platform_api/           official-API publishers (Bluesky, Mastodon, LinkedIn; video: YouTube, Vimeo,
                          Facebook Page, Instagram Reels, TikTok)
  content_lint/           checks a post against your writing rules
ui/                       Next.js 14, exported as static files to ui/out
examples/workspace/       the sample content folder
```

## Settings, in layers

1. `config/defaults.yaml` ships with the code and is never edited by Farocast.
2. `$FAROCAST_HOME/config.yaml` holds what you change in the wizard or Settings (a timestamped backup is kept on each
   save). `FAROCAST_CONFIG` points somewhere else.
3. `<content folder>/.farocast/workspace.yaml` holds settings that belong to one content folder, such as the folder
   layout and the platforms a finished piece should have.

Keys live apart from all three, in `$FAROCAST_HOME/secrets.env`.

## A post's path

Compose or a project file creates a schedule entry. Approval queues it. The scheduler (every 30 seconds) picks up
approved entries whose time has come, outside quiet hours, and starts the publish runner. The runner checks the daily
cap, then posts by the platform's method: the official API, a browser task, or nothing (manual). Every step is
recorded in the ledger and the activity log, and the link of the live post is saved.

## Activity log

Everything Farocast does is a line in `$FAROCAST_HOME/logs/activity.jsonl` with a level (debug, info, warn, error).
Studio's Logs page and `farocast activity` read it. Desktop pop-ups (notify-send on Linux, osascript on macOS) follow
the level set in Settings > Safety and schedule; a live post is always at least a warning.

## Developing

```bash
.venv/bin/python -m pytest core/tests shared/tests
.venv/bin/ruff check .
cd ui && NEXT_PUBLIC_STUDIO_API=http://127.0.0.1:8765 npm run dev -- -p 3100   # live reload; the API allows this port
```
