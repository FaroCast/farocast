"""python -m videokit <command> ... (run from core). Every command prints one JSON answer, so the chief and scripts
can read it. Heavy commands run at low priority (nice, ionice)."""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "core"), str(ROOT / "shared")]


def _cfg():
    import cf_config
    cf_config.load_dotenv()
    return cf_config.load()


def _look(cfg, J, args):
    d = J.job(cfg, args.job)
    verdict = "bad" if args.bad else "good"
    if args.name == "cut":
        rep = J.read_json(d / "edit" / "edit.json")
        if not rep:
            raise J.VideoKitError("the job has no cut yet")
        rep["look"], rep["look_note"] = verdict, args.note
        J.write_json(d / "edit" / "edit.json", rep)
        J.note_step(d, "edit", looked=True, look=verdict)
        return {"cut": verdict}
    if (d / "designs" / f"{args.name}.json").is_file():
        from videokit import design as D
        return D.look(d, args.name, not args.bad, args.note)
    m = d / "motion" / f"{args.name}.json"
    if m.is_file():
        rep = J.read_json(m)
        rep["look"], rep["look_note"] = verdict, args.note
        J.write_json(m, rep)
        return {args.name: verdict}
    raise J.VideoKitError(f"no design, motion piece or cut named {args.name} in {d.name}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m videokit", description="The video producer's tools. Nothing is posted.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("assets", help="find pictures and B-roll for a job")
    a.add_argument("job")
    a.add_argument("query")
    a.add_argument("--kinds", default="photo,video")
    a.add_argument("-n", type=int, default=4)
    a.add_argument("--sources", default="")
    a.add_argument("--for", dest="used_for", default="")
    d = sub.add_parser("design", help="render a cover, thumbnail or post image from a template")
    d.add_argument("job")
    d.add_argument("template")
    d.add_argument("--title", required=True)
    d.add_argument("--line", default="")
    d.add_argument("--kicker", default="")
    d.add_argument("--image", default="")
    d.add_argument("--urdu", default="")
    d.add_argument("--name", default="")
    m = sub.add_parser("motion", help="make a motion graphic")
    m.add_argument("job")
    m.add_argument("kind")
    m.add_argument("--spec", required=True, help="JSON with the fields of that kind")
    m.add_argument("--name", default="")
    b = sub.add_parser("build", help="cut a video from a screenplay, a lesson or a narration file")
    b.add_argument("job")
    b.add_argument("source", help="screenplay.json in the job, a lesson .yaml or a narration .md")
    b.add_argument("--mood", default="")
    b.add_argument("--title", default="")
    b.add_argument("--voice", default="")
    b.add_argument("--seconds", type=float, default=0)
    c = sub.add_parser("covers", help="the thumbnail, the short cover and the post images in one go")
    c.add_argument("job")
    c.add_argument("--title", required=True)
    c.add_argument("--line", default="")
    c.add_argument("--kicker", default="")
    c.add_argument("--image", default="")
    f = sub.add_parser("find", help="find a lesson or video in the content folder")
    f.add_argument("words")
    lk = sub.add_parser("look", help="record that you looked at a design, a motion piece or the cut (name 'cut')")
    lk.add_argument("job")
    lk.add_argument("name")
    lk.add_argument("--bad", action="store_true", help="it is not good yet")
    lk.add_argument("--note", default="")
    k = sub.add_parser("check", help="can every player show these films?")
    k.add_argument("files", nargs="+")
    args = ap.parse_args(argv)
    cfg = _cfg()
    from videokit import jobs as J
    try:
        if args.cmd == "assets":
            from videokit import assets as A
            out = A.find(cfg, J.job(cfg, args.job), args.query, tuple(args.kinds.split(",")), args.n,
                         [s for s in args.sources.split(",") if s] or None, args.used_for, log=lambda x: print(x, file=sys.stderr))
        elif args.cmd == "design":
            from videokit import design as D
            out = D.render(cfg, J.job(cfg, args.job), args.template, {"title": args.title, "line": args.line, "kicker": args.kicker,
                                                                       "image": args.image, "urdu": args.urdu}, name=args.name)
        elif args.cmd == "covers":
            from videokit import design as D
            out = D.covers(cfg, J.job(cfg, args.job), {"title": args.title, "line": args.line, "kicker": args.kicker, "image": args.image})
        elif args.cmd == "motion":
            from videokit import motion as M
            out = M.make(cfg, J.job(cfg, args.job), args.kind, json.loads(args.spec), name=args.name)
        elif args.cmd == "build":
            from videokit import edit as E
            out = E.build(cfg, J.job(cfg, args.job), args.source, mood=args.mood, title=args.title, voice=args.voice, seconds=args.seconds,
                          log=lambda x: print(x, file=sys.stderr))
        elif args.cmd == "find":
            from videokit import brief as B
            out = B.find(cfg, args.words)
        elif args.cmd == "look":
            out = _look(cfg, J, args)
        else:
            out = {str(p): J.playable(pathlib.Path(p)) for p in args.files}
    except J.VideoKitError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps({"ok": True, **(out if isinstance(out, dict) else {"result": out})}, indent=1, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
