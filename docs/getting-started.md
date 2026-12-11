# Getting started

## Install

Farocast runs on Linux and macOS. You need Python 3.10 or newer and Node 18 or newer. Node is only used to build the
interface once; day to day, Farocast is a single Python process.

```bash
git clone https://github.com/FaroCast/farocast.git
cd farocast
./install.sh            # add --browser for the experimental browser mode
./farocast start
```

`./install.sh --check` reports what is missing without changing anything. Running `./install.sh` again is safe, since
finished steps are skipped. Its log is `~/.local/share/farocast/logs/install.log`.

To have `farocast` on your path, link it once: `ln -s "$PWD/farocast" ~/.local/bin/farocast`.

## The setup wizard

The first time you open Studio it shows a short wizard. Every step saves on its own, so you can leave and come back,
and Settings can change all of it later.

1. **Your writing.** Choose your Markdown folder, or copy the sample workspace to try things first.
2. **Models.** Farocast looks for Ollama (port 11434), LM Studio (1234), llama.cpp (8080) and vLLM (8000). Pick an
   everyday model and, if you like, a stronger one for long drafts. Press Test to see a reply and how long it took.
   Keys for hosted providers are optional.
3. **Platforms.** Turn on where you publish and choose manual, official API or browser mode for each.
4. **Safety.** Quiet hours, and whether numbers and comments are checked on their own.
5. **Notifications.** Desktop pop-ups when something runs without you.

## How a content folder is laid out

```
my-writing/
  local-first-writing/                         one folder per piece
    outline-local-first-writing.md             notes and status (optional)
    substack/posts/2026-11-20-local-first.md   the main article
    bluesky/posts/2026-11-21-local-first.md    one file per platform version
    linkedin/posts/2026-11-22-local-first.md
```

A post file may start with YAML front matter. Farocast reads `title`, `status` (draft, published) and the post's own
link (`substack_url`, `bluesky_url`, `linkedin_url` and so on). Folder names that differ from the platform name can be
mapped in Settings > Writing (the `layout` block). See `examples/workspace` for a complete small example.

## A first post

1. Open **Compose**, pick a platform and write, or open a project and send one of its post files to the queue.
2. The post is checked against your writing rules. Fix what it finds or accept it.
3. Open **Calendar > Approvals** and approve it. A platform with an official API posts at the chosen time. For a
   manual platform, press **Copy and open**, paste and post on the site, then paste the link back and press
   **Mark as posted**.
4. The link goes into your ledger and, once numbers are read, into **Insights**.

## Updating

```bash
farocast stop
git pull
./install.sh
farocast start
```

Your settings, keys and history live in `~/.local/share/farocast` and are not touched by an update.
