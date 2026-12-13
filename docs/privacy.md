# Privacy and outbound connections

Farocast listens on `127.0.0.1` only, refuses requests from other web sites and needs a per-install token for every
change ([the local API](api.md)). It has no account, no telemetry, no analytics and no update check. Your
writing, settings, keys, ledger and logs stay in your content folder and in `$FAROCAST_HOME`
(default `~/.local/share/farocast`).

It connects to other computers only in these cases, each of which you turn on yourself:

| When | Where | What is sent |
|---|---|---|
| A model job runs with a hosted provider | That provider (OpenAI, Anthropic, Google, OpenRouter, Groq) | The text the job needs, such as the post being checked |
| A model job runs with a local server | Your own server | The same, staying on your machine or network |
| A Bluesky or Mastodon post goes out, or you check the connection | bsky.social or your Mastodon server | The post, your handle and token |
| Browser mode is on for a platform | That platform, through your own Chrome | What you would send by hand |
| You search for images | api.openverse.org | Your search words |
| Experimental image features are on | chatgpt.com or google.com, through your Chrome | Your prompt or search words |

Building the interface (`./install.sh`) downloads packages from npm and the interface fonts from Google Fonts once.
Nothing is fetched from those at run time.
