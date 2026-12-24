"""Record one plan's scenes inside the studio container, in step with the voice.

    record.py PLAN.yaml BEATS.json OUT_DIR

It opens the terminal, the editor and the browser in a real Chromium on a virtual 1920x1080 screen at 150% zoom, records
the screen at 30 frames per second, and plays each beat: its `do` actions start with its speech, the beat lasts as long as
the speech or the actions, whichever is longer, then its `then` actions run. Commands really run, so what the terminal
shows is real output. It writes OUT_DIR/screen.mkv and OUT_DIR/timeline.json, and exits 3 when something on screen did not
happen as planned (a pattern that never appeared, a button that is not there).
"""
import base64, json, mimetypes, os, random, re, subprocess, sys, time

import yaml
from playwright.sync_api import sync_playwright

W, H, ZOOM = 1920, 1080, 1.5
LEAD = 0.35          # seconds between a beat's start and its speech
HOLD = 3.0           # seconds the screen stays put after a wait_for matches (spec key hold: overrides)
TYPE_MAX = 4.5       # seconds; a command longer than about 80 characters is typed faster, to stay inside its beat
READ = 2.5           # seconds the result of a beat's last command stays up, even when the speech is already over
GAP = 0.45           # silence after a beat's speech before the next beat
URLS = {"terminal": "http://127.0.0.1:7681/"}
HOME, PROJECT, VIDEO = "/home/demo", "/home/demo/project", "/video"


def as_user(cmd):
    """Run a setup command off camera, as the person on screen, in the project folder."""
    subprocess.run(["sudo", "-u", "demo", "-H", "bash", "-lc", f"cd {PROJECT} && {cmd}"], check=True)


def action_of(a):
    """The action's name, whatever order its keys are written in (`timeout: 90` may come before `wait_for:`)."""
    options = ("timeout", "time_lapse", "hold")
    return "terminal" if "terminal" in a else next((k for k in a if k not in options), next(iter(a)))


def wait_http(url, timeout=120):
    """Wait until the URL answers with any HTTP status below 500."""
    import urllib.request, urllib.error
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            urllib.request.urlopen(url, timeout=3)
            return
        except urllib.error.HTTPError as e:
            if e.code < 500:
                return
        except Exception:
            pass
        time.sleep(1)
    raise TimeoutError(f"{url} did not answer in {timeout} s")


class Studio:
    def __init__(self, spec, page_for):
        self.spec, self.page_for = spec, page_for
        self.current = None
        self.open_file = None       # lines of the file open in the editor
        self.folder = PROJECT
        self.lapses = []
        self.problems = []          # anything that makes the take unusable; main() exits 3 if there is one

    # ---- surfaces ----
    def show(self, name):
        page = self.page_for[name]
        if self.current is not page:
            page.bring_to_front()
            self.current = page
            time.sleep(0.5)
        if name == "terminal":
            page.locator(".xterm-helper-textarea").focus()
        return page

    def term_text(self):
        page = self.page_for["terminal"]
        return page.evaluate("""() => {
            const t = window.term; if (!t) return document.querySelector('.xterm-rows').innerText;
            const b = t.buffer.active, out = [];
            for (let i = 0; i < b.length; i++) out.push(b.getLine(i).translateToString(true));
            return out.join('\\n'); }""")

    def seen(self):
        """What is on screen now, as text, so a take can be checked without looking at pictures."""
        name = next(n for n, pg in self.page_for.items() if pg is self.current)
        page = self.current
        if name == "terminal":
            text = page.evaluate("""() => { const t = window.term, b = t.buffer.active, out = [];
                for (let i = 0; i < t.rows; i++) { const l = b.getLine(b.viewportY + i); out.push(l ? l.translateToString(true) : ''); }
                return out.join('\\n').trimEnd(); }""")
        elif name == "editor":
            text = page.evaluate("""() => [...document.querySelectorAll('.editor-instance .view-line')]
                .sort((a, b) => a.offsetTop - b.offsetTop).map(e => e.innerText.replace(/\\u00a0/g, ' ')).join('\\n')""")
        elif name == "image":
            text = page.title()
        else:
            text = page.url + "\n" + page.evaluate("() => document.body.innerText")[:3000]
        return {"surface": name, "text": text}

    def check_geometry(self):
        """Every tool's page must be exactly as big as the recorded screen. A bigger page is cropped on the right and
        at the bottom, and its long lines run off the picture instead of wrapping."""
        for name in self.page_for:
            page = self.show(name)
            time.sleep(1.0)
            w, h, oh, dpr = page.evaluate("[innerWidth, innerHeight, outerHeight, devicePixelRatio]")
            w, h = w * dpr, (oh if name == "browser" else h) * dpr
            if abs(w - W) > 3 or abs(h - H) > 3:
                raise SystemExit(f"FAIL geometry: {name} is {w:.0f}x{h:.0f} px, the recorded screen is {W}x{H}")
            print(f"geometry ok: {name} {w:.0f}x{h:.0f}")

    # ---- actions ----
    def act(self, a):
        name = action_of(a)
        v = a[name]
        if name == "show":
            self.show(v)
        elif name == "wait":
            time.sleep(float(v))
        elif name == "keys":
            (self.current or self.show("terminal")).keyboard.press(v)
            time.sleep(0.3)
        elif name == "terminal":
            page = self.show("terminal")
            total, t0 = min(0.055 * len(v), TYPE_MAX), time.time()   # human-like typing, a little uneven
            for i, ch in enumerate(v, 1):
                page.keyboard.type(ch)
                left = t0 + total * i / len(v) - time.time()         # keeps to the plan even when the machine is slow
                if left > 0:
                    time.sleep(left * random.uniform(0.4, 1.5))
            time.sleep(0.25)
            page.keyboard.press("Enter")
            if a.get("wait_for"):
                self.wait_for(a["wait_for"], a.get("timeout", 60), a.get("time_lapse"))
                time.sleep(float(a.get("hold", HOLD)))   # output that just appeared stays readable
            else:
                time.sleep(0.4)
        elif name == "wait_for":
            self.wait_for(v, a.get("timeout", 60), a.get("time_lapse"))
            time.sleep(float(a.get("hold", HOLD)))   # output that just appeared stays readable
        elif name == "editor_open":
            page = self.show("editor")
            page.keyboard.press("Escape")
            page.keyboard.press("Control+p")
            time.sleep(0.5)
            page.keyboard.type(v, delay=40)
            time.sleep(0.7)
            page.keyboard.press("Enter")
            time.sleep(0.9)
            self.open_file = open(os.path.join(self.folder, v)).read().splitlines()
        elif name in ("editor_select", "editor_cursor"):
            self.editor_select(v, select=(name == "editor_select"))
        elif name == "browser_open":
            wait_http(v)                             # a service still starting would show an error page on camera
            page = self.show("browser")
            page.goto(v)
            page.wait_for_load_state("networkidle")
        elif name == "image":
            # A full-screen picture from the video's folder, such as a slide or a diagram, for a beat that explains a design and not a tool.
            page = self.show("image")
            data = base64.b64encode(open(os.path.join(VIDEO, v), "rb").read()).decode()
            page.set_content(f'<title>{v}</title><body style="margin:0;background:#fff"><img style="width:100vw;height:100vh;'
                             f'object-fit:contain" src="data:{mimetypes.guess_type(v)[0]};base64,{data}"></body>')
            page.wait_for_function("document.images[0].complete")
            time.sleep(0.3)
        elif name == "click":
            loc = self.current.get_by_text(v, exact=False).first
            try:
                loc.wait_for(state="visible", timeout=8000)
            except Exception:
                self.problems.append(f"click: no visible text '{v}' on the page")
                return
            box = loc.bounding_box()
            self.current.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, steps=18)
            time.sleep(0.25)
            loc.click()
            time.sleep(0.5)
        elif name == "scroll":
            self.current.mouse.wheel(0, int(v))
            time.sleep(0.8)
        else:
            raise ValueError(f"unknown action {name}")

    def wait_for(self, pattern, timeout, lapse):
        t0 = time.time()
        rx = re.compile(pattern)
        while not rx.search(self.term_text()):
            if time.time() - t0 > timeout:
                self.problems.append(f"wait_for timed out after {timeout}s: {pattern}")
                break
            time.sleep(0.25)
        if lapse:
            self.lapses.append([t0, time.time()])

    def editor_select(self, v, select):
        page = self.show("editor")
        lines = self.open_file
        first = next(i for i, l in enumerate(lines) if (v.get("from") or v.get("at")) in l) + 1 - v.get("back", 0)
        last = first
        if v.get("to"):
            last = next(i for i, l in enumerate(lines) if i + 1 >= first and l.rstrip() == v["to"]) + 1
        elif v.get("lines"):
            last = first + int(v["lines"]) - 1
        page.keyboard.press("Escape")
        page.keyboard.press("Control+g")
        time.sleep(0.35)
        page.keyboard.type(str(first), delay=60)
        time.sleep(0.3)
        page.keyboard.press("Enter")
        page.keyboard.press("Home")
        page.keyboard.press("Home")              # twice: the first goes to the indent, the second to column 1
        time.sleep(0.25)
        if select:                               # Control+l takes whole lines of the file, also when a long one wraps
            for _ in range(last - first + 1):
                page.keyboard.press("Control+l")
                time.sleep(0.05)
        time.sleep(0.3)


def main():
    spec_path, beats_path, out = sys.argv[1], sys.argv[2], sys.argv[3]
    spec = yaml.safe_load(open(spec_path))
    beats = json.load(open(beats_path))
    for cmd in spec.get("setup") or []:
        as_user(cmd)

    os.environ["DISPLAY"] = ":99"
    xvfb = subprocess.Popen(["Xvfb", ":99", "-screen", "0", f"{W}x{H}x24", "-nolisten", "tcp"])
    time.sleep(1.5)
    acts = [a for sc in spec["scenes"] for b in sc["beats"] for a in (b.get("do") or []) + (b.get("then") or [])]
    used = {"terminal", spec.get("start", "terminal")} | {action_of(a).split("_")[0] for a in acts} | {a["show"] for a in acts if "show" in a}
    used = [s for s in ("terminal", "editor", "image", "browser") if s in used]   # terminal first
    ffmpeg = None
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False, args=[
            f"--window-size={int(W / ZOOM)},{int(H / ZOOM)}", "--window-position=0,0", f"--force-device-scale-factor={ZOOM}",
            "--no-sandbox", "--disable-infobars", "--noerrdialogs", "--no-first-run", "--no-default-browser-check",
            "--disable-features=Translate,PasswordManager", "--hide-crash-restore-bubble", "--password-store=basic"])
        ctx = browser.new_context(no_viewport=True)
        page_for = {}
        for s in used:
            if s == "browser":
                # A browser scene shows a real browser: its own window, with tab strip and address bar, filling the screen.
                first = next(iter(page_for.values()), None) or ctx.new_page()
                info = ctx.new_cdp_session(first).send("Target.getTargetInfo")["targetInfo"]
                with ctx.expect_page() as new:
                    browser.new_browser_cdp_session().send("Target.createTarget", {
                        "url": "about:blank", "newWindow": True, "browserContextId": info["browserContextId"]})
                page = new.value
                win = ctx.new_cdp_session(page)
                wid = win.send("Browser.getWindowForTarget")["windowId"]
                win.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {
                    "left": 0, "top": 0, "width": int(W / ZOOM), "height": int(H / ZOOM), "windowState": "normal"}})
                page_for[s] = page
                continue
            page = ctx.new_page()
            url = URLS.get(s) or ("http://127.0.0.1:8080/?folder=" + PROJECT if s == "editor" else "about:blank")
            page.goto(url)
            if s == "editor":
                page.wait_for_selector(".monaco-workbench", timeout=60000)
                time.sleep(4)
                page.keyboard.press("Escape")
            if s == "terminal":
                page.wait_for_selector(".xterm", timeout=30000)
                time.sleep(1)
                page.add_style_tag(content=".xterm-viewport{scrollbar-width:none!important}"
                                           ".xterm-viewport::-webkit-scrollbar{display:none!important}")
                page.locator(".xterm-helper-textarea").focus()
                page.keyboard.type("cd ~/project && clear\n")
            page_for[s] = page
        # Terminal and editor fill the screen like full-screen apps: no tab strip, no address bar.
        main_win = ctx.new_cdp_session(next(pg for s, pg in page_for.items() if s != "browser"))
        wid = main_win.send("Browser.getWindowForTarget")["windowId"]
        main_win.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {"windowState": "fullscreen"}})
        time.sleep(1.0)
        st = Studio(spec, page_for)
        st.check_geometry()
        st.show(spec.get("start", "terminal"))
        time.sleep(1.5)

        log = open(os.path.join(out, "ffmpeg.log"), "w")
        ffmpeg = subprocess.Popen(["ffmpeg", "-y", "-f", "x11grab", "-draw_mouse", "0", "-framerate", "30",
                                   "-video_size", f"{W}x{H}", "-i", ":99.0", "-c:v", "libx264", "-preset", "ultrafast",
                                   "-crf", "12", "-pix_fmt", "yuv420p", os.path.join(out, "screen.mkv")],
                                  stdin=subprocess.PIPE, stderr=log)
        time.sleep(1.2)
        timeline = {"parts": spec["parts"], "beats": [], "scenes": []}
        k = 0
        try:
            for i, sc in enumerate(spec["scenes"], 1):
                timeline["scenes"].append({"scene": i, "at": time.time(), "title": sc["scene"], "part": sc.get("part", 1)})
                print(f"scene {i}: {sc['scene']}")
                for j, b in enumerate(sc["beats"], 1):
                    vb = beats[k]; k += 1
                    assert (vb["scene"], vb["beat"]) == (i, j), "beats.json does not match the spec"
                    start = time.time()
                    speech_at = start + LEAD
                    for a in b.get("do") or []:
                        st.act(a)
                    if b.get("speak") == "after":          # the words are about the result, so they wait for it
                        speech_at = time.time() + LEAD
                    seen = st.seen()
                    speech_end = speech_at + vb["dur"]
                    if b.get("do") and "terminal" in b["do"][-1]:
                        speech_end = max(speech_end, time.time() + READ)
                    while time.time() < speech_end:
                        time.sleep(0.02)
                    shown = time.time()                        # the last moment the beat's result is on screen
                    for a in b.get("then") or []:
                        st.act(a)
                    time.sleep(GAP)
                    timeline["beats"].append({"k": vb["k"], "speech_at": speech_at, "dur": vb["dur"], "shown": shown,
                                              "wav": os.path.basename(vb["wav"]), "say": b["say"], "seen": seen})
            time.sleep(1.2)
        finally:
            timeline["end"] = time.time()
            ffmpeg.communicate(b"q", timeout=30)
            browser.close()
            xvfb.terminate()
    start = float(re.search(r"start: (\d+\.\d+)", open(os.path.join(out, "ffmpeg.log")).read()).group(1))
    timeline["screen_start"] = start
    timeline["problems"] = st.problems
    timeline["lapses"] = st.lapses      # build.py speeds up only their silent part
    json.dump(timeline, open(os.path.join(out, "timeline.json"), "w"), indent=1)
    print(f"recorded {timeline['end'] - start:.1f} s, {len(timeline['beats'])} beats, {len(timeline['lapses'])} lapses")
    for x in st.problems:
        print("FAIL", x)
    if st.problems:
        sys.exit(3)


if __name__ == "__main__":
    main()
