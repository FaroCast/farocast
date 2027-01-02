# The local API, and calling it from scripts and agents

Studio is a web page on top of a small HTTP API that Farocast runs on your computer, by default at
`http://127.0.0.1:8765`. Everything the page does goes through it, so a script or a coding agent (Claude Code, for
example) can do the same: list what waits for approval, queue a post, approve it, read the activity log.

## What protects it

The API listens on 127.0.0.1 only and checks every request before it reaches a route
(`core/studio_api/security.py`):

| Check | What it stops |
|---|---|
| The `Host` header must be `127.0.0.1`, `localhost` or `[::1]` with Studio's own port | A web page that points its own domain name at 127.0.0.1 (DNS rebinding) |
| A browser request from another site is refused: an `Origin` that is not Studio's own address, or `Sec-Fetch-Site: cross-site` without an allowed `Origin` or `Referer` | Another tab in your browser calling Farocast behind your back |
| Every change (POST, PUT, PATCH, DELETE) and every read of a stored key (`GET /api/secrets/<name>`) needs the API token | Any program on the computer, or any page, approving or publishing a post without you |

The token is made once per install and kept in your data folder as `api-token` (`~/.local/share/farocast/api-token`,
mode 600). The API never hands it out. `farocast open` and the desktop window open Studio at an address ending in
`#farocast-token=...`; the page keeps the token in that browser and removes it from the address bar. A browser that
was never signed in asks for the token once. To start afresh, stop Farocast, delete `api-token` and start it again;
every browser then needs `farocast open` once more.

Reading (other GET requests) needs no token, but it still has to come from this computer and not from another site.
There is no setting that turns the checks off. If you serve Studio under another local name, list it in
`studio.security.allowed_hosts` and `studio.security.allowed_origins` (for example `farocast.localhost:8765` and
`http://farocast.localhost:8765`).

## Calling it

Get the token with `farocast token` and send it in the `X-Farocast-Token` header (or as
`Authorization: Bearer <token>`). Also send `X-Farocast-Client` with a short name for your script or agent: approvals
record it in the audit log next to the name in `by`, so you can always see whether a post was approved in Studio or
by a client holding the token.

```bash
TOKEN="$(farocast token)"
API=http://127.0.0.1:8765

# what waits for approval (reading needs no token)
curl -s "$API/api/schedule?status=planned"

# queue a post for Mastodon, to go out at a set time once approved
curl -s -X POST "$API/api/queue" \
  -H "X-Farocast-Token: $TOKEN" -H "X-Farocast-Client: my-script" -H "Content-Type: application/json" \
  -d '{"posts": [{"platform": "mastodon", "text": "Hello from a script"}], "general": true,
       "scheduled_for": "2026-12-20T09:00:00Z"}'

# approve it (the checks and the model review still run when it is published)
curl -s -X POST "$API/api/schedule/<id>/approve" \
  -H "X-Farocast-Token: $TOKEN" -H "X-Farocast-Client: my-script" -H "Content-Type: application/json" \
  -d '{"by": "Your name"}'
```

### For a coding agent such as Claude Code

Give the agent the address and tell it to read the token itself, so the token never sits in a prompt or a file in
your project:

> Farocast's API runs at http://127.0.0.1:8765. Read the token with `farocast token` and send it as the
> `X-Farocast-Token` header on every POST, PUT, PATCH and DELETE, with `X-Farocast-Client: claude-code`. Do not
> approve, publish or approve anyway unless I ask you to in this conversation.

The full guide for agents, from the machine check to publishing and reporting bugs, is
[coding-agents.md](coding-agents.md). The agent then works through the same checks as Studio: your automatic checks
and the model review run on every post, an approval is recorded with the agent's client name, and "approve anyway" still needs a reason. Treat the
token like a password: anyone who has it can publish as you.

## Approve anyway through the API

`POST /api/schedule/{id}/approve` takes `override_review`, `override_lint` and `reason` besides `by`. See
[writing rules](writing-rules.md#approving-anyway).
