"""Start Farocast's desktop window, or add it to the applications menu.

    farocast desktop              open the desktop window (starts Farocast first if it is not running)
    farocast desktop --install    add Farocast to the applications menu (Linux) or ~/Applications (macOS)
    farocast desktop --uninstall  remove it again

The window is Electron (install it with ./install.sh --desktop) and shows the same Studio as the web version, from
the same local server, so both can be open at once. A server the window started is stopped when the window closes,
unless desktop.keep_server_running is true; then closing the window leaves Farocast in the tray (scheduled posts
only go out while Farocast runs). Without Electron, the window opens in Chrome, Chromium, Edge or Brave in app mode,
and failing that in your usual browser.
"""
from __future__ import annotations

import argparse
import os
import pathlib
import shutil
import stat
import subprocess
import sys
import time
import urllib.request
import webbrowser

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent
CLI = str(REPO / "farocast")
sys.path[:0] = [str(REPO / "shared"), str(REPO / "core")]
import cf_config  # noqa: E402
from studio_api.security import ensure_token  # noqa: E402  (the API token; the window signs in with it)

APP_ID = "farocast"
BROWSERS = ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge", "brave-browser",
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"]


def settings():
    s = cf_config.load()
    st = s.get("studio") or {}
    url = f"http://{st.get('api_host') or '127.0.0.1'}:{int(st.get('api_port') or 8765)}"
    return url, bool((s.get("desktop") or {}).get("keep_server_running")), pathlib.Path(cf_config.cf_home())


def healthy(url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{url}/api/health", timeout=1.5) as r:
            return r.status == 200
    except OSError:
        return False


def ensure_server(url: str) -> bool:
    """Start Farocast when nothing answers yet; True when this call started it."""
    if healthy(url):
        return False
    if subprocess.call([CLI, "start"]) != 0:
        sys.exit("Farocast did not start. See: farocast logs api")
    for _ in range(40):
        if healthy(url):
            return True
        time.sleep(0.5)
    sys.exit("Farocast started but does not answer. See: farocast logs api")


def electron() -> str | None:
    exe = HERE / "node_modules" / ".bin" / ("electron.cmd" if os.name == "nt" else "electron")
    return str(exe) if exe.exists() else None


def sandbox_ready() -> bool:
    """Linux needs Electron's sandbox helper owned by root with the setuid bit, or user namespaces allowed."""
    if not sys.platform.startswith("linux"):
        return True
    helper = HERE / "node_modules" / "electron" / "dist" / "chrome-sandbox"
    try:
        st = helper.stat()
        if st.st_uid == 0 and st.st_mode & stat.S_ISUID:
            return True
    except OSError:
        pass
    try:  # Ubuntu 24.04 and later block unprivileged user namespaces through AppArmor
        return pathlib.Path("/proc/sys/kernel/apparmor_restrict_unprivileged_userns").read_text().strip() == "0"
    except OSError:
        return True


def electron_window(url: str, keep: bool) -> None:
    args = [electron(), str(HERE)]
    if not sandbox_ready():
        # The window loads only Farocast's own local address (main.js refuses anything else), so it runs without
        # Chromium's process sandbox rather than not at all. ./install.sh --desktop prints how to enable it.
        args.append("--no-sandbox")
    env = dict(os.environ, FAROCAST_URL=url, FAROCAST_CLI=CLI, FAROCAST_KEEP_RUNNING="1" if keep else "0",
               FAROCAST_API_TOKEN=ensure_token())
    subprocess.call(args, env=env)


def app_mode_window(url: str, home: pathlib.Path) -> bool:
    """A Chromium-family browser in app mode (no tabs or address bar). False when there is none."""
    for b in BROWSERS:
        exe = b if os.path.isabs(b) and os.path.exists(b) else shutil.which(b)
        if exe:
            profile = home / "desktop" / "browser-profile"
            profile.mkdir(parents=True, exist_ok=True)
            subprocess.call([exe, f"--app={url}/studio/#farocast-token={ensure_token()}", f"--user-data-dir={profile}", "--window-size=1360,880",
                             f"--class={APP_ID}", "--no-first-run", "--no-default-browser-check"])
            return True
    return False


def install() -> None:
    cmd = f'"{CLI}" desktop'
    if sys.platform == "darwin":
        app = pathlib.Path.home() / "Applications" / "Farocast.app" / "Contents"
        (app / "MacOS").mkdir(parents=True, exist_ok=True)
        (app / "Resources").mkdir(parents=True, exist_ok=True)
        launcher = app / "MacOS" / "Farocast"
        launcher.write_text(f"#!/bin/bash\nexec {cmd}\n")
        launcher.chmod(0o755)
        icon_line = ""
        if shutil.which("iconutil") and shutil.which("sips"):
            iconset = app / "Resources" / "Farocast.iconset"
            iconset.mkdir(exist_ok=True)
            for size in (16, 32, 128, 256, 512):
                for scale, suffix in ((1, ""), (2, "@2x")):
                    subprocess.run(["sips", "-z", str(size * scale), str(size * scale), str(HERE / "icon-512.png"),
                                    "--out", str(iconset / f"icon_{size}x{size}{suffix}.png")], capture_output=True)
            subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(app / "Resources" / "Farocast.icns")])
            shutil.rmtree(iconset, ignore_errors=True)
            icon_line = "<key>CFBundleIconFile</key><string>Farocast</string>"
        (app / "Info.plist").write_text(f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>Farocast</string><key>CFBundleIdentifier</key><string>org.farocast.desktop</string>
<key>CFBundleExecutable</key><string>Farocast</string><key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>{(REPO / "VERSION").read_text().strip()}</string>{icon_line}
</dict></plist>
""")
        print(f"Added {app.parent}. Open it from Launchpad or ~/Applications.")
        return
    data = pathlib.Path(os.environ.get("XDG_DATA_HOME") or pathlib.Path.home() / ".local" / "share")
    for size in (32, 64, 128, 256, 512):
        d = data / "icons" / "hicolor" / f"{size}x{size}" / "apps"
        d.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(HERE / f"icon-{size}.png", d / f"{APP_ID}.png")
    entry = data / "applications" / f"{APP_ID}.desktop"
    entry.parent.mkdir(parents=True, exist_ok=True)
    entry.write_text(f"""[Desktop Entry]
Type=Application
Name=Farocast
GenericName=Publishing studio
Comment=Plan, check, approve and track your writing on every platform
Exec={cmd}
Icon={APP_ID}
Terminal=false
Categories=Office;
StartupWMClass=farocast
""")
    if shutil.which("update-desktop-database"):
        subprocess.run(["update-desktop-database", str(entry.parent)], capture_output=True)
    print(f"Added Farocast to your applications menu ({entry}).")


def uninstall() -> None:
    if sys.platform == "darwin":
        shutil.rmtree(pathlib.Path.home() / "Applications" / "Farocast.app", ignore_errors=True)
    else:
        data = pathlib.Path(os.environ.get("XDG_DATA_HOME") or pathlib.Path.home() / ".local" / "share")
        (data / "applications" / f"{APP_ID}.desktop").unlink(missing_ok=True)
        for p in (data / "icons" / "hicolor").glob(f"*/apps/{APP_ID}.png"):
            p.unlink()
    print("Removed the Farocast launcher. Your settings and posts are untouched.")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="farocast desktop", description="Farocast in its own window.")
    ap.add_argument("--install", action="store_true", help="add Farocast to the applications menu")
    ap.add_argument("--uninstall", action="store_true", help="remove the launcher")
    ap.add_argument("--browser-window", action="store_true", help="use a browser in app mode instead of Electron")
    a = ap.parse_args(argv)
    if a.install:
        return install()
    if a.uninstall:
        return uninstall()
    url, keep, home = settings()
    started = ensure_server(url)
    if electron() and not a.browser_window:
        electron_window(url, keep)
    elif not app_mode_window(url, home):
        webbrowser.open(f"{url}/studio/#farocast-token={ensure_token()}")
        print(f"Farocast is open in your web browser: {url}/studio/  (stop it with: farocast stop)")
        return
    if started and not keep:
        subprocess.call([CLI, "stop"])


if __name__ == "__main__":
    main()
