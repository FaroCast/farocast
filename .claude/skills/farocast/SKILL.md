---
name: farocast
description: Set up, run and troubleshoot Farocast, the local publishing desk in this folder. Use when the person asks to install Farocast, check what their computer can run, choose models, connect a platform (Bluesky, Mastodon, LinkedIn, YouTube and others), write an article or posts, approve and publish, make videos or clips, read an error, or report a Farocast bug.
---

# Farocast

Read `AGENTS.md` at the repo root first. Its rules always hold: nothing goes out without the person's yes for that
post, the person does every sign-in, keys go only into Farocast's key file, and issues or pull requests are sent only
with their yes. The full guide is `docs/coding-agents.md`; read the section for the stage you are in.

1. **Machine.** `./install.sh --check`, then after install `./farocast doctor --json`. Tell the person in plain words
   what the computer can run, and which model slots the `suggest` part recommends (section 1).
2. **Install.** `./install.sh`, with `--browser` or `--desktop` only when wanted. Match any failure against the table
   in section 2 before trying anything else.
3. **Start.** `./farocast start`; the person runs `./farocast open` and does the wizard (section 3).
4. **Platforms.** Ask which platforms they use and their handles, one question at a time. For each, follow its page in
   `docs/tutorials/`: they do the site's part, you check with `POST /api/setup/platforms/<platform>/check` (section 4).
5. **Work.** Articles and posts through `./farocast ask "..." --wait` or `POST /api/agents/jobs`; approval in
   Calendar > Approvals; videos with `python -m videokit` from `core/`; clips and delivery (section 5).
6. **Errors.** `./farocast doctor`, `./farocast activity -v`, `./farocast logs api`, `./farocast chief review <run>`,
   and the codes in `core/chief/doctor.yaml` (section 6).
7. **A fault in Farocast.** Search the issues, write a draft with `./farocast report --agent claude-code ...`, show
   it, and open it only with their yes. Offer a pull request when you fixed it (section 8).
