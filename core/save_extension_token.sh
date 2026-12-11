#!/usr/bin/env bash
# Save the Playwright Extension token from the clipboard into Farocast's key file, $FAROCAST_HOME/secrets.env, without
# printing it. FAROCAST_HOME is found as shared/cf_config does: $FAROCAST_HOME, else FAROCAST_HOME in the old repo-root .env, else
# ~/.local/share/farocast. The same file is what Studio > Settings > Keys edits.
# First: Playwright Extension icon > Manage clients > Token > "Copy to clipboard".
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
legacy_env="$here/../.env"
cf_home="${FAROCAST_HOME:-}"
if [ -z "$cf_home" ] && [ -f "$legacy_env" ]; then
  cf_home="$(sed -n 's/^[[:space:]]*FAROCAST_HOME=//p' "$legacy_env" | tail -n 1 | sed 's/[[:space:]]*$//')"
fi
cf_home="${cf_home:-$HOME/.local/share/farocast}"
cf_home="${cf_home/#\~/$HOME}"
env_file="$cf_home/secrets.env"
clip="$( (xclip -o -selection clipboard 2>/dev/null || wl-paste 2>/dev/null) | tr -d '\r' )"
tok="$(printf '%s' "$clip" | sed -E 's/^.*PLAYWRIGHT_MCP_EXTENSION_TOKEN=//; s/[[:space:]"'"'"']//g')"
if ! [[ "$tok" =~ ^[A-Za-z0-9_-]{16,}$ ]]; then echo "Clipboard does not hold the token; copy it again." >&2; exit 1; fi
mkdir -p "$cf_home"
umask 077
if [ ! -s "$env_file" ]; then
  printf '%s\n' "# Farocast keys and tokens for this machine. Never commit or share this file." \
    "# One NAME=value line each. Studio > Settings > Keys edits this file for you." > "$env_file"
fi
chmod 600 "$env_file"
tmp="$(mktemp "$cf_home/.secrets.env.XXXXXX")"
trap 'rm -f "$tmp"' EXIT
grep -v '^PLAYWRIGHT_MCP_EXTENSION_TOKEN=' "$env_file" > "$tmp" || true
printf 'PLAYWRIGHT_MCP_EXTENSION_TOKEN=%s\n' "$tok" >> "$tmp"
chmod 600 "$tmp"; mv "$tmp" "$env_file"; trap - EXIT
echo "Saved token (${#tok} characters) to $env_file"
if [ -f "$legacy_env" ] && grep -q '^PLAYWRIGHT_MCP_EXTENSION_TOKEN=..*' "$legacy_env"; then
  echo "Note: the old .env next to the repo also holds a token; Studio moves it out at its next start." >&2
fi
