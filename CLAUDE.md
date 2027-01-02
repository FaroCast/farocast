@AGENTS.md

## Claude Code

- The rules and the path are in AGENTS.md above; the full guide is docs/coding-agents.md.
- The `farocast` skill (`.claude/skills/farocast/`) holds the same steps; `/farocast` starts it.
- To hand work to Farocast's own chief agent, run `./farocast ask "<request>" --wait`, then
  `./farocast chief review <run>`; fix what it points to and `./farocast chief again <run> --wait` (docs/chief.md).
- Keep your permission prompts on for commands that change what goes out: approving, publishing, uploading,
  `gh issue create` and `gh pr create`. Do not allow-list them, and do not run with permission checks turned off.
- Farocast's browser mode uses its own worker and the person's Chrome. Do not drive the person's browser with other
  tools for Farocast's work.
