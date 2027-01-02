# Contributing to Farocast

Thank you for helping. Bug reports, platform adapters, translations of the docs and small fixes are all welcome.

## Before you start

- For anything larger than a small fix, open an issue or a discussion first, so we can agree on the approach.
- Farocast is for one writer on one computer. Features for teams or hosted use are out of scope for now.
- New platforms should use an official API where one exists for individuals. Browser automation is accepted only
  behind the existing experimental switch and consent step.

## Set up

```bash
./install.sh
.venv/bin/python -m pip install pytest ruff
.venv/bin/python -m pytest core/tests shared/tests
.venv/bin/ruff check .
cd ui && npm run lint && npm run build
```

For UI work with live reload, run `./farocast start`, then in `ui/` run
`NEXT_PUBLIC_STUDIO_API=http://127.0.0.1:8765 npm run dev -- -p 3100`.

## Pull requests

- One change per pull request, with a short description of what changed and why.
- Add or update a test for behaviour you change. Tests must not touch the network or your real data folder.
- Keep settings in `config/defaults.yaml`, with a comment, rather than constants in code.
- Never commit keys, tokens, personal settings or content. CI runs a secret scan.
- Write interface text in plain words: say what happens and what to do next.

## Reports and fixes made with a coding agent

Many people run Farocast through a coding agent such as Claude Code, Codex or OpenCode, and the agent is often the
first to meet a bug. Its reports and fixes are welcome, on the same terms as anyone else's:

- The agent follows [AGENTS.md](AGENTS.md). It drafts an issue with `farocast report`, which adds the machine report
  and recent log lines with secrets removed, and shows the draft to its person. Nothing is filed without that
  person's yes.
- A fix comes as a pull request from a fork and a branch, with a test, and with the checks above passing.
- A person reviews every agent-made change before it is sent, and the pull request says which agent made it.
- Search the open and closed issues first, so the same report does not arrive twice.

By contributing you agree that your work is licensed under the Apache License 2.0, like the rest of the project.
