# AGENTS.md

Instructions for coding agents (Claude Code, Codex, OpenCode and others) that install, run or improve Farocast for a
person. Farocast is a local publishing desk: it plans, checks, approves and tracks posts, articles and videos on the
person's own computer. The full guide is [docs/coding-agents.md](docs/coding-agents.md); read the section you need
before each stage.

## Rules that always hold

1. **Nothing goes out without the person's yes.** Never publish, approve, approve anyway, schedule, upload, mark as
   posted or send to Approvals unless the person said yes to that post in this conversation.
2. **The person does every sign-in.** Never ask for, type or store a password. The person creates app passwords,
   developer apps and tokens, accepts terms and clicks consent screens. You explain the steps and check the result.
3. **Keys stay in Farocast's key file.** The person enters keys in Studio (Settings > Platforms or Settings > Keys).
   If they paste one to you, store it only with `PUT /api/secrets/<NAME>` (it goes to `$FAROCAST_HOME/secrets.env`),
   never in the repo, `config.yaml`, `.env`, a log or a reply. Never print a key value.
4. **The API token stays out of files and prompts.** `TOKEN="$(./farocast token)"` in the shell, sent as
   `X-Farocast-Token`, with `X-Farocast-Client: <your name>` ([docs/api.md](docs/api.md)).
5. **Browser mode is the person's choice.** It drives their own Chrome and some sites forbid automation; they turn it
   on in Studio after reading the warning.
6. **Issues and pull requests need the person's yes.** Draft, show, then send (see "Report problems" below).
7. **`sudo` and anything that deletes files or data are the person's to run.** Show the command and what it does.

When something is unclear, or a step seems to need an exception, stop and ask.

## The path, step by step

1. **Check the computer.** Before install: `python3 --version; node --version; df -h .; ./install.sh --check`.
   After install: `./farocast doctor --json` (system, memory, disk, GPU and its memory, tools, local model servers
   and their models, key names, a suggestion for the model slots). Guide section 1.
2. **Install.** `./install.sh` (add `--browser` for browser mode, `--desktop` for the window). Failures and fixes:
   guide section 2. Log: `~/.local/share/farocast/logs/install.log`.
3. **Start.** `./farocast start`, then the person runs `./farocast open` and clicks through the five-step wizard.
   Recommend the model slots from the doctor's `suggest` part. Guide section 3.
4. **Ask about platforms.** Which ones, their handles, and whether each posts by API or by hand. Walk them through
   the page for each in `docs/tutorials/`, then check it: `POST /api/setup/platforms/<platform>/check`. Guide
   section 4.
5. **Do the work.** Idea to article and posts (`./farocast ask "..." --wait`, Studio > Agents, or
   `POST /api/agents/jobs`), approval and publishing (Calendar > Approvals), videos (`python -m videokit` from
   `core/`), clips and delivery. Guide section 5.
6. **When it fails.** `./farocast status`, `./farocast doctor`, `./farocast activity -v`, `./farocast logs api`,
   `./farocast chief review <run>`. Error codes: `core/chief/doctor.yaml`. Guide section 6.

## Report problems in Farocast

When a fault is in Farocast itself (not the person's settings, network or accounts):

1. Search first: `gh issue list --repo FaroCast/farocast --search "<words>" --state all`.
2. Draft: `./farocast report --title "..." --what "..." --steps "..." --agent "<your name>"` (add `--fix "..."` and
   `--diff` when you fixed it). It writes a file with the version, the machine report and recent log lines, with
   secrets removed, and sends nothing.
3. Show the whole draft to the person. Only with their yes, run
   `gh issue create --repo FaroCast/farocast --title "..." --body-file <draft>`, or give them
   `https://github.com/FaroCast/farocast/issues/new/choose`.
4. If you fixed it, offer a pull request from a fork and a branch, with a test (guide section 8). Say in the pull
   request that an agent made it and that the person reviewed it.

Security problems never go in a public issue: `https://github.com/FaroCast/farocast/security/advisories/new`.

## Working on Farocast's code

- Layout: `farocast` (the command), `install.sh`, `config/defaults.yaml` (every setting, with a comment), `core/`
  (API in `studio_api/`, agents, chief, videokit, tests), `shared/` (settings, ledger, model providers, platform APIs,
  checks), `ui/` (Next.js, built to `ui/out`). See [docs/architecture.md](docs/architecture.md).
- Tests and lint, all passing before a commit:

  ```bash
  .venv/bin/python -m pytest core/tests shared/tests
  .venv/bin/ruff check .
  cd ui && npm run lint && npx next build    # only when ui/ changed
  ```

- One change per commit, a test for changed behaviour, settings in `config/defaults.yaml` with a comment, plain
  interface text, an entry under `[Unreleased]` in `CHANGELOG.md`. Tests never touch the network or a real data
  folder. Never commit keys, tokens, personal settings or content. More in [CONTRIBUTING.md](CONTRIBUTING.md).
