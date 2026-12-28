"""`farocast chief`: talk to the chief agent from a terminal, or from a coding agent. Docs: docs/chief.md.

  farocast chief ask "<request>" [--wait] [--new | --follow RUN]
                                        start a run; with --wait, follow it to its end or its question. A request that
                                        refers to the last run follows on from it (one conversation) unless --new
  farocast chief answer <run> "<text>" [--wait]
  farocast chief runs [--failed] [--limit N]  the newest runs
  farocast chief run <run> [--json]     a run: its plan, every step, files, errors and the report
  farocast chief review <run> [--json]  what to look at in a run: failed steps and where the code that failed lives,
                                        refused plans, unknown error codes, QA stops, model fallbacks
  farocast chief again <run> [--wait]   the same request as a new run, after a fix
  farocast chief stop <run>
  farocast chief tools                  what the chief can run, and what waits for you
  farocast queue list|summary|show|claim|release|done|skip|snooze|add
                                        the work queue: what posting work is left (core/workqueue/cli.py)

`farocast ask` is short for `farocast chief ask`. <run> may be the first characters of a run id. The API address comes
from the settings (studio.api_host and studio.api_port) or FAROCAST_API; the token is read from <data folder>/api-token
and never printed. Exit codes: 0 done, 1 failed or stopped, 2 a question, an approval or a QA fix waits for you, 124
still running at --timeout; review: 0 nothing to fix (looks only), 3 something to fix in Farocast (code, prompt, doctor,
skill), 2 your part is left.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Optional

REPO = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO / "core"), str(REPO / "shared")]

from workqueue import cli as queue_cli  # noqa: E402  (farocast queue ...)
ENDED = ("done", "failed", "stopped", "needs_you", "fix_first")


def _settings() -> Dict[str, Any]:
    import cf_config
    try:
        return {"home": cf_config.cf_home(), "studio": cf_config.load().get("studio") or {}}
    except Exception:  # noqa: BLE001  (settings unreadable: the usual address)
        return {"home": cf_config.cf_home(), "studio": {}}


class Api:
    def __init__(self):
        s = _settings()
        st = s["studio"]
        self.base = os.environ.get("FAROCAST_API") or f"http://{st.get('api_host') or '127.0.0.1'}:{st.get('api_port') or 8765}"
        self.token_file = pathlib.Path(s["home"]) / "api-token"

    def _token(self) -> Optional[str]:
        try:
            return self.token_file.read_text(encoding="utf-8").strip() or None
        except OSError:
            return None

    def call(self, method: str, path: str, body: Optional[Dict[str, Any]] = None, raw: bool = False):
        headers = {"accept": "application/json", "x-farocast-client": "cli"}
        if method != "GET":
            t = self._token()
            if not t:
                sys.exit(f"No API token at {self.token_file}. Start Farocast once with: farocast start")
            headers["x-farocast-token"] = t
        data = None
        if body is not None:
            data, headers["content-type"] = json.dumps(body).encode(), "application/json"
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                got = r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            text = exc.read().decode("utf-8", "replace")
            try:
                text = json.loads(text).get("detail") or text
            except ValueError:
                pass
            sys.exit(f"Farocast answered {exc.code}: {text}")
        except urllib.error.URLError as exc:
            sys.exit(f"The Studio API is not answering at {self.base} ({exc.reason}). Start it with: farocast start")
        return got if raw else json.loads(got)


def _resolve(api: Api, rid: str) -> str:
    if len(rid) == 36:
        return rid
    hits = [r["id"] for r in api.call("GET", "/api/chief/runs?limit=200") if r["id"].startswith(rid)]
    if len(hits) != 1:
        sys.exit(f"{'No run' if not hits else 'More than one run'} starts with {rid}.")
    return hits[0]


def _step_lines(s: Dict[str, Any]) -> list:
    args = json.dumps(s["args"], ensure_ascii=False)
    out = [f"  {s['n']:02d} [{s['status']}] {s['tool']} {args[:300]}" + (f"  ({s['seconds']} s)" if s.get("seconds") is not None else "")]
    if s.get("why"):
        out.append(f"     why: {s['why']}")
    if s.get("summary"):
        out.append(f"     {s['summary'][:1200]}")
    if s.get("error_code"):
        out.append(f"     error {s['error_code']}: {(s.get('detail') or '')[:800]}")
    out += [f"     file: {f}" for f in (s.get("files") or [])[:30]]
    return out


def show(r: Dict[str, Any]) -> None:
    print(f"run {r['id']}  {r['status']}  ({r['rounds']} decisions, model {r.get('model') or '-'})")
    print(f"request: {r['request']}")
    print(f"started {r['created']}" + (f", ended {r['ended']}" if r.get("ended") else ""))
    for e in r.get("earlier") or []:
        print(f"follows on from {e['id'][:8]} ({e['status']}): {e['request'][:100]}")
    for m in r.get("messages") or []:
        if m["kind"] in ("question", "answer"):
            print(f"{'chief asked' if m['kind'] == 'question' else 'you answered'}: {m['text']}")
    if r.get("steps"):
        print("steps:")
        for s in r["steps"]:
            print("\n".join(_step_lines(s)))
    if r.get("error"):
        print(f"error: {r['error']}")
    for d in r.get("doctor") or []:
        print(f"doctor{' (step ' + str(d['step']) + ')' if d.get('step') else ''}: {d['code']}: {d['say']} Next: {d['next']}.")
    if r.get("question") and r["status"] == "asking":
        print(f"\nThe chief asks: {r['question']}\nAnswer with: farocast chief answer {r['id'][:8]} \"<your answer>\"")
    if r.get("report"):
        print(f"\nreport:\n{r['report']}")
    if r.get("folder"):
        print(f"\nrun folder: {r['folder']}")


# Where the code of a tool lives, by its name's start, so a review points at the file to fix.
CODE = {"team.": "core/team/ (orchestrator.py, qa.py, specialists.py) and its card in team/cards/",
        "queue.": "core/workqueue/", "web.": "core/chief/tools.py (web_search)",
        "library.": "core/chief/tools.py and core/materials/", "workspace.": "core/chief/tools.py (workspace_find)",
        "video.": "core/videokit/chief_tools.py and the videokit module it calls", "audio.": "core/videokit/finish.py",
        "brand.": "core/videokit/finish.py"}


def _code_of(tool: str) -> str:
    return next((v for k, v in CODE.items() if tool.startswith(k)), "core/chief/tools.py")


def review(r: Dict[str, Any], decisions: Optional[list] = None, known: Optional[set] = None) -> list:
    """The review of one run, made by code: [{kind, fix (Farocast) or you (the writer), what, where}]. `decisions` is the
    run folder's plan.json; `known` the doctor's codes."""
    out = []
    for s in r.get("steps") or []:
        code = s.get("error_code")
        if s["status"] == "failed" and code == "tool_error":
            out.append({"kind": "fault", "what": f"step {s['n']} {s['tool']} broke: {(s.get('detail') or '')[:300]}", "where": _code_of(s["tool"])})
        elif s["status"] == "failed" and code in ("bad_input", "bad_reference"):
            out.append({"kind": "fault", "what": f"step {s['n']} {s['tool']} was planned with arguments it does not take: {(s.get('detail') or '')[:300]}",
                        "where": "core/chief/planner.py (prompt and checks) or the tool's argument model"})
        elif s["status"] == "failed":
            out.append({"kind": "look", "what": f"step {s['n']} {s['tool']} failed ({code}): {(s.get('detail') or '')[:300]}", "where": _code_of(s["tool"])})
        if code and known is not None and code not in known:
            out.append({"kind": "fault", "what": f"error code {code} has no doctor entry, so the chief had no next route", "where": "core/chief/doctor.yaml"})
    first_ok: Dict[tuple, int] = {}
    for s in r.get("steps") or []:
        k = (s["tool"], json.dumps(s.get("args"), sort_keys=True))
        if k in first_ok and s["status"] == "ok":
            out.append({"kind": "fault", "what": f"step {s['n']} repeats step {first_ok[k]}, which had already succeeded with the same arguments", "where": "core/chief/planner.py"})
        elif s["status"] == "ok":
            first_ok[k] = s["n"]
    for d in decisions or []:
        if d.get("kind") == "refused":
            out.append({"kind": "fault", "what": f"a decision was refused: {str(d.get('error'))[:300]}", "where": "core/chief/planner.py (prompt, wanted(), check())"})
        for hop in d.get("route") or []:
            out.append({"kind": "look", "what": f"model route: {str(hop)[:200]}", "where": "Settings > Models (a model server did not answer or answered in plain text)"})
    for d in r.get("doctor") or []:
        if d.get("code") == "qa_stop" or (d.get("code") or "").startswith("team_paused"):
            out.append({"kind": "you", "what": f"QA stopped a text: {d.get('say')}", "where": "the text in Studio > Agents; a false alarm is a fault in core/team/qa.py"})
    if r.get("status") in ("needs_you", "asking"):
        out.append({"kind": "you", "what": "the run waits for the writer: " + ((r.get("question") or "") if r["status"] == "asking" else "an approval in Studio"), "where": "Studio > Home"})
    if r.get("status") == "fix_first" and not any(x["kind"] == "you" and x["what"].startswith("QA") for x in out):
        out.append({"kind": "you", "what": "the run ended with fix first (QA's findings are in the report)", "where": "Studio > Agents"})
    return list({(x["kind"], x["what"]): x for x in out}.values())   # the same model hop in every decision is said once


def _decisions(r: Dict[str, Any]) -> list:
    try:
        return json.loads((pathlib.Path(r.get("folder") or "") / "plan.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _known_codes() -> Optional[set]:
    try:
        import yaml
        return set((yaml.safe_load((REPO / "core" / "chief" / "doctor.yaml").read_text(encoding="utf-8")) or {}).get("codes") or {})
    except Exception:  # noqa: BLE001
        return None


def _code(status: str) -> int:
    return {"done": 0, "asking": 2, "needs_you": 2, "fix_first": 2}.get(status, 1)


def follow(api: Api, rid: str, timeout: float) -> int:
    seen: Dict[int, str] = {}
    end = time.time() + timeout
    last = None
    while time.time() < end:
        r = api.call("GET", f"/api/chief/runs/{rid}")
        if r["status"] != last:
            print(f"[{r['status']}]", flush=True)
            last = r["status"]
        for s in r["steps"]:
            if seen.get(s["n"]) != s["status"]:
                seen[s["n"]] = s["status"]
                print(f"  {s['n']:02d} {s['tool']}: {s['status']}", flush=True)
        if r["status"] in ENDED or r["status"] == "asking":
            print()
            show(r)
            return _code(r["status"])
        time.sleep(2)
    print(f"still {last} after {int(timeout)} s; follow it with: farocast chief run {rid[:8]}")
    return 124


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="farocast chief", description="Talk to Farocast's chief agent.")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("ask", help="send a request to the chief")
    a.add_argument("text")
    a.add_argument("--wait", action="store_true", help="follow the run to its end or its question")
    a.add_argument("--timeout", type=float, default=3600)
    a.add_argument("--new", action="store_true", help="start a new conversation, even when the text refers to the last run")
    a.add_argument("--follow", metavar="RUN", help="follow on from this run")
    b = sub.add_parser("answer", help="answer the chief's question")
    b.add_argument("run")
    b.add_argument("text")
    b.add_argument("--wait", action="store_true")
    b.add_argument("--timeout", type=float, default=3600)
    c = sub.add_parser("runs", help="the newest runs")
    c.add_argument("--failed", action="store_true", help="only failed and stopped runs")
    c.add_argument("--limit", type=int, default=20)
    d = sub.add_parser("run", help="one run in full")
    d.add_argument("run")
    d.add_argument("--json", action="store_true")
    rv = sub.add_parser("review", help="what to fix in a run, found by code")
    rv.add_argument("run")
    rv.add_argument("--json", action="store_true")
    ag = sub.add_parser("again", help="the same request as a new run, after a fix")
    ag.add_argument("run")
    ag.add_argument("--wait", action="store_true")
    ag.add_argument("--timeout", type=float, default=3600)
    e = sub.add_parser("stop", help="stop a run")
    e.add_argument("run")
    sub.add_parser("tools", help="what the chief can run")
    queue_cli.add_parser(sub)
    o = p.parse_args(argv)
    api = Api()
    if o.cmd == "queue":
        return queue_cli.run(o, api)
    if o.cmd == "ask":
        body: Dict[str, Any] = {"text": o.text, "new": o.new}
        if o.follow:
            body["follows"] = _resolve(api, o.follow)
        got = api.call("POST", "/api/chief/messages", body)
        rid = got["run_id"]
        print(f"run {rid}" + (f" (follows on from {got['follows'][:8]})" if got.get("follows") else ""))
        return follow(api, rid, o.timeout) if o.wait else 0
    if o.cmd == "answer":
        rid = _resolve(api, o.run)
        api.call("POST", f"/api/chief/runs/{rid}/answer", {"text": o.text})
        print(f"run {rid}: answered")
        return follow(api, rid, o.timeout) if o.wait else 0
    if o.cmd == "runs":
        rows = api.call("GET", f"/api/chief/runs?limit={o.limit}" + ("&failed=true" if o.failed else ""))
        for r in rows:
            fails = f", {r['failed_steps']} failed" if r.get("failed_steps") else ""
            print(f"{r['id'][:8]}  {r['created'][:16].replace('T', ' ')}  {r['status']:<9}  {r['steps']} steps{fails}  {r['request'][:70]}")
            if r.get("error"):
                print(f"          error: {r['error'][:160]}")
        if not rows:
            print("no runs")
        return 0
    if o.cmd == "run":
        r = api.call("GET", f"/api/chief/runs/{_resolve(api, o.run)}")
        print(json.dumps(r, indent=1, ensure_ascii=False)) if o.json else show(r)
        return 0
    if o.cmd == "review":
        r = api.call("GET", f"/api/chief/runs/{_resolve(api, o.run)}")
        found = review(r, _decisions(r), _known_codes())
        if o.json:
            print(json.dumps({"run": r["id"], "status": r["status"], "findings": found}, indent=1, ensure_ascii=False))
        else:
            print(f"review of run {r['id'][:8]} ({r['status']}): {r['request'][:100]}")
            for x in found:
                print(f"- [{x['kind']}] {x['what']}\n    where: {x['where']}")
            if not found:
                print("nothing to fix")
            print(f"run folder: {r.get('folder')}\nafter a fix: farocast chief again {r['id'][:8]} --wait")
        return 3 if any(x["kind"] == "fault" for x in found) else 2 if any(x["kind"] == "you" for x in found) else 0
    if o.cmd == "again":
        old_run = api.call("GET", f"/api/chief/runs/{_resolve(api, o.run)}")
        got = api.call("POST", "/api/chief/messages", {"text": old_run["request"], "new": True})
        print(f"run {got['run_id']} (again: {old_run['id'][:8]})")
        return follow(api, got["run_id"], o.timeout) if o.wait else 0
    if o.cmd == "stop":
        rid = _resolve(api, o.run)
        print(f"run {rid}: {api.call('POST', f'/api/chief/runs/{rid}/stop')['status']}")
        return 0
    for t in api.call("GET", "/api/chief/tools")["tools"]:
        print(f"{t['name']:<24} {t['risk']:<6} {'runs' if t['runs_without_you'] else 'waits for you':<13} {t['args']}\n{'':<24} {t['purpose']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
