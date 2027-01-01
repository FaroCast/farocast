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


def _qa(cfg, J, args):
    """Every check on the finished file, in one report with the film's SHA-256 (clear reads it before old runs go)."""
    from videokit import check as C
    film, out = pathlib.Path(args.film), pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    designed = [[int(x) for x in r.split("-")] for r in args.designed.split(",") if r]
    rep = {"film": str(film), "sha256": J.sha256(film), "playable": J.playable(film)}
    rep["shots"] = C.shots(film, out / "strips", cfg, designed)
    if args.srt:
        from videokit import footage as F
        words = F.words(pathlib.Path(args.words)) if args.words else ()
        rep["subtitles"] = C.subtitles(pathlib.Path(args.srt).read_text(encoding="utf-8"), words, cfg, fps=rep["shots"]["fps"])
    if args.ocr:
        rep["screen_text"] = C.screen_text(film, out / "frames", cfg, [a for a in args.allow.split(",") if a])
    parts = [rep[k] for k in ("shots", "subtitles", "screen_text") if k in rep]
    rep["problems"] = rep["playable"] + [p for x in parts for p in x["problems"]]
    rep["ok"] = not rep["problems"]
    J.write_json(out / "report.json", rep)
    return {"ok_film": rep["ok"], "report": str(out / "report.json"), "problems": rep["problems"][:40], "problem_count": len(rep["problems"])}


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
    q = sub.add_parser("qa", help="check a finished film: playback, short shots and flashes, subtitles, on-screen text; writes report.json")
    q.add_argument("film")
    q.add_argument("--out", required=True, help="folder for report.json, frame strips and read frames")
    q.add_argument("--srt", default="")
    q.add_argument("--words", default="", help="word times of the finished film (words.json: segments with words w, s, e)")
    q.add_argument("--ocr", action="store_true", help="read the on-screen text too (slow: one frame every few seconds)")
    q.add_argument("--allow", default="", help="web addresses this show may show, comma separated (its own banner)")
    q.add_argument("--designed", default="", help="frame ranges of chosen effects, as 100-130,900-910")
    sp = sub.add_parser("plan", help="check a film plan before the render: face-only stretches, short returns, film excerpts")
    sp.add_argument("plan")
    sl = sub.add_parser("splice", help="the film again with only its changed stretches encoded (smart render)")
    sl.add_argument("film")
    sl.add_argument("--change", action="append", default=[], help="FROM:TO:FILE, whole frames; FILE replaces frames FROM to TO-1")
    sl.add_argument("--sound", default="", help="the new sound from --sound-from seconds on")
    sl.add_argument("--sound-from", type=float, default=None)
    sl.add_argument("--frames", type=int, default=None, help="the frame count of the plan, checked on the result")
    sl.add_argument("--out", default="")
    sl.add_argument("--dry-run", action="store_true", help="only say which stretches would be encoded and from which second the sound")
    cr = sub.add_parser("clear", help="remove older runs once the current run passed its check (a list first; --yes removes)")
    cr.add_argument("folder")
    cr.add_argument("--keep", required=True, help="the current run's film, with its run number in the name")
    cr.add_argument("--report", required=True, help="the current run's report.json from qa")
    cr.add_argument("--inputs", default="", help="names never removed, comma separated")
    cr.add_argument("--yes", action="store_true")
    ds = sub.add_parser("describe", help="write the description inputs of a job: chapters, credits, AI and voice notes")
    ds.add_argument("job")
    ds.add_argument("--chapters", default="", help="a JSON list of {at: seconds, title}")
    ds.add_argument("--voice-note", default="")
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
        elif args.cmd == "qa":
            out = _qa(cfg, J, args)
        elif args.cmd == "plan":
            from videokit import check as C
            out = C.plan(json.loads(pathlib.Path(args.plan).read_text(encoding="utf-8")), cfg)
        elif args.cmd == "splice":
            from videokit import footage as F
            ch = [{"from": int(a), "to": int(b), "file": f} for a, b, f in (c.split(":", 2) for c in args.change)]
            if args.dry_run:
                out = F.splice_plan(pathlib.Path(args.film), ch, J.fps_of(pathlib.Path(args.film)))
            elif not args.out:
                raise J.VideoKitError("give --out for the spliced film")
            else:
                out = F.splice(pathlib.Path(args.film), ch, pathlib.Path(args.out), pathlib.Path(args.sound) if args.sound else None,
                               args.sound_from, args.frames)
        elif args.cmd == "clear":
            out = J.clear_runs(pathlib.Path(args.folder), args.keep, pathlib.Path(args.report), tuple(x for x in args.inputs.split(",") if x), args.yes)
        elif args.cmd == "describe":
            ch = json.loads(pathlib.Path(args.chapters).read_text(encoding="utf-8")) if args.chapters else []
            out = J.description_inputs(J.job(cfg, args.job), ch, args.voice_note or str(J.conf(cfg).get("voice_note") or ""))
        else:
            out = {str(p): J.playable(pathlib.Path(p)) for p in args.files}
    except J.VideoKitError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps({"ok": True, **(out if isinstance(out, dict) else {"result": out})}, indent=1, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
