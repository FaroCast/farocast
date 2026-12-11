# Changelog

All notable changes are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and
the project uses [Semantic Versioning](https://semver.org/).

## [0.1.0] - 2026-12-11

The first public release.

### Added

- **Setup wizard** in five steps: content folder or sample workspace, models, platforms, safety, notifications.
- **Desktop window** (`farocast desktop`, Electron) beside the web version, with a tray icon and an
  applications-menu launcher for Linux and macOS.
- **Studio**, a local web app for projects, writing, compose, approvals, calendar, insights, comments, brainstorm,
  writer profile, images and logs.
- **Model slots** (everyday, strong, vision, embeddings) with local servers found on their usual ports (Ollama,
  LM Studio, llama.cpp, vLLM), hosted providers (OpenAI, Anthropic, Gemini, OpenRouter, Groq), a test prompt, and a
  badge showing whether text stays local.
- **Official API publishing** for Bluesky and Mastodon.
- **Manual publishing** for LinkedIn, X, Substack, Medium and Instagram, with Copy and open, and Mark as posted.
- **Experimental browser mode** for LinkedIn, X, Substack and Medium, off by default and gated per platform by a
  risk warning.
- **Safety defaults**: approval required for every post, daily caps per platform, quiet hours, automatic checks off
  until turned on.
- **Activity log** with desktop notifications and the `farocast activity` command.
- **`farocast` command** for start, stop, status, logs, activity and doctor; the UI is served by the API on one port.
- Sample workspace, documentation, CI, secret scanning.
