"""The library from a terminal (farocast library ...). Private items are left out everywhere, as agents use this command too.

  python -m materials search "harbour dawn" --kind film_clip --available
  python -m materials show harbour-at-dawn
  python -m materials add --kind idea --title "..." --topics "a|b" --notes "..."
  python -m materials import FILE [--check]
  python -m materials scan [--root drive --folder "Music" --kind song] [--hash-mb 64] [--check]
  python -m materials look | rebuild | export [FILE]
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "core"), str(ROOT / "shared")]

from agent.runtime import session_factory, settings  # noqa: E402
from db.materials import KINDS, PERMISSIONS, MaterialPlace  # noqa: E402
from materials import importer, scan, search, store  # noqa: E402


def _line(v) -> str:
    who = ", ".join(x for x in (", ".join(v["people"][:3]), v["show"] or "", "" if (v["date"] or "") in (v["show"] or "") else v["date"]) if x)
    files = {"here": "file is here", "away": "drive not plugged in", "gone": "file is missing", "none": "no file"}[v["files"]]
    out = [f"{v['key']}", f"    {v['title']}  [{KINDS[v['kind']]}; {PERMISSIONS[v['permission']]}; {files}]"]
    out += [f"    {who}"] if who else []
    out += [f"    credit: {v['credit']}"] if store.needs_credit(v) else []
    out += [f"    {v['excerpt']}"] if v["excerpt"] else []
    return "\n".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="materials", description="The library: find and add film clips, songs, photos, sources and notes. Private items are left out.")
    sub = ap.add_subparsers(dest="do", required=True)
    p = sub.add_parser("search", help="find items; spelling may vary")
    p.add_argument("words", nargs="*")
    p.add_argument("--kind", choices=KINDS, default="")
    p.add_argument("--person", default="")
    p.add_argument("--topic", default="")
    p.add_argument("--permission", choices=PERMISSIONS, default="")
    p.add_argument("--available", action="store_true", help="only items whose file is there now")
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("show", help="one item with everything known about it")
    p.add_argument("key")
    p = sub.add_parser("add", help="add one item, or add to a known one with --id")
    p.add_argument("--id", default="")
    for k in ("kind", "clip", "starts", "ends", *importer.TEXTS, "permission", *importer.LISTS):
        p.add_argument("--" + k.replace("_", "-"), dest=k, default="", help="several, separated by |" if k in importer.LISTS else None)
    p.add_argument("--private", action="store_true")
    p.add_argument("--by", default="terminal")
    p = sub.add_parser("import", help="read a JSONL or CSV file (docs/library.md)")
    p.add_argument("file", type=pathlib.Path)
    p.add_argument("--check", action="store_true", help="only say what would happen")
    p.add_argument("--by", default="import")
    p = sub.add_parser("scan", help="look through the folders of the settings, or one folder")
    p.add_argument("--root", default="")
    p.add_argument("--folder", default="")
    p.add_argument("--kind", choices=KINDS, default="")
    p.add_argument("--hash-mb", type=float, default=0, help="also make checksums, for files up to this size")
    p.add_argument("--check", action="store_true", help="only say what would happen")
    sub.add_parser("look", help="look whether every known file is there")
    sub.add_parser("rebuild", help="make the search index again")
    p = sub.add_parser("export", help="write every item that is not private")
    p.add_argument("file", nargs="?", type=pathlib.Path)
    a = ap.parse_args(argv)
    cfg = settings()
    with session_factory(cfg)() as s:
        try:
            return _do(a, s, cfg)
        except (ValueError, OSError) as exc:
            print(exc, file=sys.stderr)
            return 1


def _do(a, s, cfg) -> int:
    say = lambda x: print(json.dumps(x, ensure_ascii=False, indent=1, default=str))
    if a.do == "search":
        got = search.find(s, cfg, " ".join(a.words), kind=a.kind, person=a.person, topic=a.topic, permission=a.permission, available=a.available)
        if a.json:
            say(got[:a.limit])
        else:
            how = {"spelling": "Spelt differently:", "part": "Inside a word:", "some": "Only some of the words:"}
            last = None
            for v in got[:a.limit]:
                if v["match"] != last and v["match"] in how:
                    print(how[v["match"]])
                last = v["match"]
                print(_line(v))
            print(f"{len(got)} found" + (f", {a.limit} shown" if len(got) > a.limit else ""))
        return 0 if got else 3
    if a.do == "show":
        got = store.by_key(s, a.key)
        if got is None or got[0].private:
            raise ValueError(f"the library has no item {a.key}")
        say({k: v for k, v in store.view(*got).items() if v not in (None, [], "")} | {"places": [f"{p.root}: {p.path} ({p.role}, {p.state})" for p in s.query(MaterialPlace).filter_by(material_id=got[0].id)]})
    elif a.do == "add":
        row = {k: ([x.strip() for x in v.split("|")] if k in importer.LISTS else v) for k in KNOWN_ARGS if (v := getattr(a, k))}
        row["id"] = a.id or "-".join(search.tokens(a.title)[:8])[:100] or "x"
        if not a.id and store.by_key(s, row["id"]):
            raise ValueError(f"{row['id']} is there already; give --id {row['id']} to add to it, or another --id")
        if a.private:
            row["private"] = True
        r = importer.import_rows(s, cfg, [(1, row)], a.by)
        s.commit()
        print(f"{row['id']}: {'added' if r['new'] else 'changed' if r['changed'] else 'nothing new'}" + "".join(f"\n{x}" for x in r["look_alike"]))
    elif a.do == "import":
        r = importer.import_file(s, cfg, a.file.expanduser(), a.by, a.check)
        s.rollback() if a.check else s.commit()
        say(r)
    elif a.do == "scan":
        r = scan.scan(s, cfg, root=a.root, folder=a.folder, kind=a.kind, hash_mb=a.hash_mb, dry=a.check)
        s.rollback() if a.check else s.commit()
        say(r)
    elif a.do == "look":
        n = store.look(cfg, s.query(MaterialPlace).all())
        s.commit()
        say(n)
    elif a.do == "rebuild":
        search.create(s)
        print(f"{search.rebuild(s)} items in the index")
        s.commit()
    elif a.do == "export":
        from studio_api.materials import export_rows
        text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in export_rows(s, cfg))
        a.file.expanduser().write_text(text, encoding="utf-8") if a.file else sys.stdout.write(text)
    return 0


KNOWN_ARGS = ("kind", "clip", "starts", "ends", *importer.TEXTS, "permission", *importer.LISTS)

if __name__ == "__main__":
    sys.exit(main())
