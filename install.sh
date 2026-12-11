#!/usr/bin/env bash
# Farocast installer for Linux and macOS. Safe to run again: finished steps are skipped.
#
#   ./install.sh             Python packages (.venv), the Studio UI build
#   ./install.sh --browser   also the browser worker (Node packages for the experimental browser mode)
#   ./install.sh --check     report what is missing and change nothing
#
# Nothing is installed outside this folder except Farocast's data folder ($FAROCAST_HOME, default
# ~/.local/share/farocast). No keys are asked for here: the setup wizard in Studio does that.
set -euo pipefail
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
venv="$repo/.venv"; browser=0; check=0
for a in "$@"; do
  case "$a" in
    --browser) browser=1 ;; --check) check=1 ;;
    -h|--help) sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown option $a (see ./install.sh --help)" >&2; exit 2 ;;
  esac
done
ok()   { printf '  \033[32mok\033[0m   %s\n' "$*"; }
need() { printf '  \033[33mneed\033[0m %s\n' "$*"; missing=1; }
die()  { printf '\n\033[31mStopped:\033[0m %s\n' "$*" >&2; exit 1; }
missing=0

echo "Farocast $(cat "$repo/VERSION") installer"
command -v python3 >/dev/null || die "Python 3.10 or newer is needed (python3 not found)."
python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' || die "Python 3.10 or newer is needed; found $(python3 -V)."
ok "$(python3 -V)"
if command -v node >/dev/null && node -e 'process.exit(+process.versions.node.split(".")[0] < 18)'; then ok "Node $(node -v)"
else need "Node 18 or newer (to build the UI once; https://nodejs.org)"; fi
[ -f "$venv/.farocast-ready" ] && ok "Python packages in .venv" || need "Python packages in .venv"
[ -f "$repo/ui/out/index.html" ] && ok "Studio UI built" || need "Studio UI build (ui/out)"
if [ "$browser" = 1 ]; then
  [ -d "$repo/core/worker/node_modules" ] && ok "browser worker packages" || need "browser worker packages (core/worker)"
fi
if [ "$check" = 1 ]; then exit "$missing"; fi
[ "$missing" = 0 ] && { echo; echo "Everything is installed. Start with: ./farocast start"; exit 0; }
command -v node >/dev/null || die "install Node 18 or newer, then run ./install.sh again."

log="${FAROCAST_HOME:-$HOME/.local/share/farocast}/logs"; mkdir -p "$log"; log="$log/install.log"
run() { echo "  ... $1"; shift; "$@" >>"$log" 2>&1 || { tail -n 20 "$log"; die "that step failed; the full log is $log"; }; }

if [ ! -f "$venv/.farocast-ready" ]; then
  run "creating .venv" python3 -m venv "$venv"
  run "installing Python packages" "$venv/bin/pip" install -q -r "$repo/core/requirements.txt"
  (cd "$repo/core" && PYTHONPATH="$repo/shared" "$venv/bin/python" -c "import studio_api.app") >>"$log" 2>&1 \
    || { tail -n 20 "$log"; die "the API does not import; see $log"; }
  touch "$venv/.farocast-ready"; ok "Python packages"
fi
if [ ! -f "$repo/ui/out/index.html" ]; then
  run "installing UI packages (npm ci)" bash -c "cd '$repo/ui' && npm ci --no-audit --no-fund"
  run "building the UI (about a minute)" bash -c "cd '$repo/ui' && npx next build"
  ok "Studio UI"
fi
if [ "$browser" = 1 ] && [ ! -d "$repo/core/worker/node_modules" ]; then
  run "installing browser worker packages" bash -c "cd '$repo/core/worker' && npm ci --no-audit --no-fund"
  ok "browser worker"
fi
echo
echo "Done. Start Farocast with:  ./farocast start"
