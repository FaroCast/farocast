# Models

Farocast uses a language model for checks, short drafts, replies, ideas and the weekly analysis. It never needs one
to post: with no model chosen, everything except those helpers still works, and each helper tells you where to choose
a model.

## Two choices cover everything

| Slot | Used for | A good start |
|---|---|---|
| Everyday | Rule checks and rewrites, short posts, replies, ideas, deriving platform versions | A 7B to 8B local model (`qwen3:8b`, `llama3.1:8b`) or a small hosted one |
| Strong | Long drafts, the weekly analysis, building your writer profile | A larger local model, or a hosted one |
| Embeddings | Searching your archive by meaning | `nomic-embed-text` in Ollama; optional |

If you choose only an everyday model, the strong jobs use it too. Each job falls back to the everyday model when the
strong one cannot be reached, and a server that is off is skipped after a two-second check instead of a long wait.

The optional agent team (docs/agents.md) uses the same slots: its writers the strong one, its QA agent the everyday one.

Advanced: `$FAROCAST_HOME/models.yaml` (written by the wizard) maps each job to a slot or to a specific model, with
options such as `reasoning_effort` or `num_ctx`. Settings > Models edits it.

## Presets and the backup model

Settings > Models starts with four presets: **Local small** (one small Ollama model on this computer), **Local
large** (vLLM on a GPU machine you run, with Ollama as the backup), **API budget** (Groq, with Gemini as the backup)
and **API best** (Anthropic, with Gemini as the backup). A preset only fills the form; nothing is saved until you
press Save, which keeps a copy of the previous `models.yaml`. Each preset card lists the providers it uses and where
your text goes with each. The presets live in `config/defaults.yaml` under `model_presets`; add your own in your
settings file with `slots`, optional `jobs` (a model of its own for one job) and an optional `backup` (`null`
removes yours).

The **backup for every job** is tried last, after a job's own model and its fallback, so work goes on when your main
server is off. A job can opt out with "use the backup" unticked (`no_backup: true` in `models.yaml`).

Every model choice shows where text sent to it goes: **stays on this machine**, **stays on your own network** or
**sent to** the provider. It is read from the provider's address only; set `location: this_machine`, `own_network`
or `hosted` on a provider under `llm.providers` when the address says too little (a proxy, for example).

## Local or hosted

| Provider | Kind | Default address | Key |
|---|---|---|---|
| Ollama | local | `http://localhost:11434` | none |
| LM Studio | local | `http://localhost:1234/v1` | none |
| llama.cpp server | local | `http://localhost:8080/v1` | none |
| vLLM | local | `http://localhost:8000/v1` | none |
| OpenAI | hosted | | `OPENAI_API_KEY` |
| Anthropic | hosted | | `ANTHROPIC_API_KEY` |
| Google Gemini | hosted | | `GEMINI_API_KEY` |
| OpenRouter | hosted | | `OPENROUTER_API_KEY` |
| Groq | hosted | | `GROQ_API_KEY` |

A server on your own network (a GPU box at `192.168.1.20`, say) counts as local. Change addresses in Settings > Models.
Every place that sends text to a model shows a badge: **Stays local** or **Sent to provider**.

Keys are kept in `$FAROCAST_HOME/secrets.env` (readable only by you), never in the settings files. A key set as an
environment variable wins over the file.

## A model server on another computer

If your models run on a bigger machine (a desktop with a GPU, a home server, a box on your Tailscale network), press
**My model server runs on another computer** in the wizard's Models step and give its address, for example
`http://gpu-box.lan:11434` for Ollama or `http://gpu-box.lan:8000` for vLLM. It is saved as
`llm.providers.<server>.base_url` in your settings. Farocast counts private addresses, `.local`, `.lan`, `.home.arpa`,
`.ts.net` names and Tailscale's `100.64.0.0/10` range as your own network, so those models carry the "Stays local"
badge. Make sure the server listens on that network only (Ollama: `OLLAMA_HOST=0.0.0.0` behind your firewall, or
the Tailscale address).
