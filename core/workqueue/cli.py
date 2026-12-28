"""`farocast queue`: the work queue from a terminal (and from a coding agent).

  farocast queue list [--owner agent,agent_then_you] [--kind clip.] [--project SLUG] [--all] [--limit N] [--json]
  farocast queue summary
  farocast queue show <id>
  farocast queue claim <id> [--as NAME] [--minutes 30]
  farocast queue release <id> [--as NAME]
  farocast queue done <id> ["note"] [--as NAME]
  farocast queue skip <id> "reason" [--as NAME]
  farocast queue snooze <id> <YYYY-MM-DD> ["reason"] [--as NAME]
  farocast queue add "title" [--next "..."] [--owner you] [--project SLUG] [--priority 1] [--as NAME]

<id> may be the first characters of an item id when only one open item starts with them. --as names the agent (default
"cli"); "you" acts for you, the writer.
"""
from __future__ import annotations

import json
import urllib.parse
from typing import Any, Dict

WHO = {"agent": "agent", "agent_then_you": "agent>you", "you": "you"}


def add_parser(sub) -> None:
    q = sub.add_parser("queue", help="the work queue: what is left, claim it, finish it")
    qs = q.add_subparsers(dest="qcmd", required=True)
    ls = qs.add_parser("list", help="open items, best first")
    ls.add_argument("--owner", default="", help="agent, agent_then_you, you (comma list)")
    ls.add_argument("--kind", default="", help="kind prefixes, e.g. clip. or post.failed")
    ls.add_argument("--project", default="")
    ls.add_argument("--all", action="store_true", help="also claimed, snoozed, skipped and done items")
    ls.add_argument("--limit", type=int, default=40)
    ls.add_argument("--json", action="store_true")
    qs.add_parser("summary", help="counts by kind and owner")
    for name in ("show", "claim", "release", "done", "skip", "snooze"):
        p = qs.add_parser(name)
        p.add_argument("id")
        if name == "snooze":
            p.add_argument("until")
        if name in ("done", "skip", "snooze"):
            p.add_argument("text", nargs="?", default="")
        if name != "show":
            p.add_argument("--as", dest="who", default="cli")
        if name == "claim":
            p.add_argument("--minutes", type=float)
    a = qs.add_parser("add", help="an item no detector finds")
    a.add_argument("title")
    a.add_argument("--next", default="")
    a.add_argument("--why", default="")
    a.add_argument("--owner", default="agent", choices=list(WHO))
    a.add_argument("--project")
    a.add_argument("--priority", type=int, default=2, choices=[1, 2, 3])
    a.add_argument("--as", dest="who", default="cli")


def _path(item_id: str) -> str:
    return "/api/queue/items/" + urllib.parse.quote(item_id, safe="")


def _resolve(api, given: str) -> str:
    items = api.call("GET", "/api/queue/items?status=all&limit=2000")["items"]
    if any(d["id"] == given for d in items):
        return given
    hits = [d["id"] for d in items if d["id"].startswith(given)]
    if len(hits) != 1:
        raise SystemExit(f"{len(hits)} items start with {given!r}; give more of the id." if hits else f"no item {given!r}")
    return hits[0]


def _line(d: Dict[str, Any]) -> str:
    age = f"{d['age_days']:.0f}d" if d.get("age_days") is not None else "-"
    held = f"  [{d['claimed_by']}]" if d.get("claimed_by") else f"  [{d['status']}]" if d["status"] != "open" else ""
    return f"P{d['priority']} {WHO.get(d['owner'], d['owner']):<9} {age:>4}  {d['title'][:90]}{held}\n     {d['id']}"


def run(o, api) -> int:
    c = o.qcmd
    if c == "list":
        qs = {"limit": o.limit, "status": "all" if o.all else "open,claimed"}
        qs.update({k: v for k, v in (("owner", o.owner), ("kind", o.kind), ("project", o.project)) if v})
        items = api.call("GET", "/api/queue/items?" + urllib.parse.urlencode(qs))["items"]
        if o.json:
            print(json.dumps(items, indent=1, ensure_ascii=False))
        else:
            print("\n".join(_line(d) for d in items) or "nothing is left")
        return 0
    if c == "summary":
        s = api.call("GET", "/api/queue/summary")
        print(f"{s['open']} open ({', '.join(f'{k} {v}' for k, v in s['by_owner'].items())}), looked at {s['at'][:16]} in {s['seconds']} s")
        for k, v in s["by_kind"].items():
            if v["open"] or v["claimed"]:
                print(f"  {k:<30} {v['open'] + v['claimed']:>4}" + (f"  ({v['things']} things)" if v["things"] > v["open"] + v["claimed"] else ""))
        for e in s["errors"]:
            print(f"  could not run {e['detector']}: {e['error']}")
        return 0
    if c == "add":
        d = api.call("POST", "/api/queue/items", {"title": o.title, "next": o.next, "why": o.why, "owner": o.owner,
                                                  "project": o.project, "priority": o.priority, "by": o.who})
        print(f"added {d['id']}")
        return 0
    item = _resolve(api, o.id)
    if c == "show":
        print(json.dumps(api.call("GET", _path(item)), indent=1, ensure_ascii=False))
        return 0
    body: Dict[str, Any] = {"agent": o.who, "by": o.who}
    if c == "claim" and o.minutes:
        body["minutes"] = o.minutes
    if c in ("done", "skip", "snooze"):
        body["note"] = body["reason"] = o.text
    if c == "snooze":
        body["until"] = o.until
    got = api.call("POST", f"{_path(item)}/{c}", body)
    print(f"{item}: {got.get('status') or got.get('state') or ('released' if got.get('released') else 'ok')}"
          + (f" by {got['claimed_by']} until {got['lease_until'][:16]}" if c == "claim" else ""))
    return 0
