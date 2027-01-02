# Getting started

## Install

Farocast runs on Linux and macOS. You need Python 3.10 or newer and Node 18 or newer. Node is only used to build the
interface once; day to day, Farocast is a single Python process.

```bash
git clone https://github.com/FaroCast/farocast.git
cd farocast
./install.sh            # add --browser for the experimental browser mode
./farocast start
./farocast open         # opens Studio and signs this browser in (docs/api.md)
```

`./install.sh --check` reports what is missing without changing anything. Running `./install.sh` again is safe, since
finished steps are skipped. Its log is `~/.local/share/farocast/logs/install.log`.

To have `farocast` on your path, link it once: `ln -s "$PWD/farocast" ~/.local/bin/farocast`.

A coding agent (Claude Code, Codex, OpenCode) can do all of this for you: see [coding-agents.md](coding-agents.md).

## The setup wizard

The first time you open Studio it shows a short wizard. Every step saves on its own, so you can leave and come back,
and Settings can change all of it later.

1. **Your writing.** Choose your Markdown folder, or copy the sample workspace to try things first.
2. **Models.** Farocast looks for Ollama (port 11434), LM Studio (1234), llama.cpp (8080) and vLLM (8000). Pick an
   everyday model and, if you like, a stronger one for long drafts. Press Test to see a reply and how long it took.
   Keys for hosted providers are optional.
3. **Platforms.** Turn on where you publish and choose manual, official API or browser mode for each.
4. **Safety.** Quiet hours, and whether numbers and comments are checked on their own.
5. **Notifications.** Desktop pop-ups, off by default. When on, only warnings, errors and posts going out.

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
2. The post is checked for mechanical problems and against any rules you added ([writing rules](writing-rules.md)).
   Fix what it finds.
3. Open **Calendar > Approvals** and approve it. A platform with an official API posts at the chosen time. For a
   manual platform, press **Copy and open**, paste and post on the site, then paste the link back and press
   **Mark as posted**.
4. The link goes into your ledger and, once numbers are read, into **Insights**.

Scheduled posts only go out while Farocast is running. If it is closed at a post's time, the post goes out as soon
as Farocast starts again (after your quiet hours, if it is inside them). The desktop window keeps Farocast running in
the tray after you close it, so scheduled posts still go out.

## Updating

```bash
farocast stop
git pull
./install.sh
farocast start
```

Your settings, keys and history live in `~/.local/share/farocast` and are not touched by an update.

## The desktop window

`./install.sh --desktop` adds Electron (about 100 MB, inside the `desktop` folder) and puts Farocast in your
applications menu (Linux) or `~/Applications` (macOS). `./farocast desktop` opens the window; it starts Farocast if
it is not running yet and shows the same Studio as the browser, so you can use both.

- Closing the window leaves Farocast in the tray (top right on most Linux desktops, the menu bar on macOS), so
  scheduled checks and posts keep running. Quit from the tray menu. To have closing the window stop Farocast, set
  `desktop.keep_server_running: false` (Settings, Safety and schedule). On GNOME the tray icon needs the AppIndicator
  extension, which Ubuntu ships turned on.
- The window only shows Farocast's own local address. Links to anything else open in your usual browser.
- On Ubuntu 24.04 and later, Electron's sandbox needs its helper owned by root. The installer prints the one
  `sudo` command for that; until then the window runs without Chromium's sandbox.
- `./farocast desktop --uninstall` removes the menu entry and icons. Your settings and posts stay.
