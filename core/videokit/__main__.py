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
    plan = json.loads(pathlib.Path(args.plan).read_text(encoding="utf-8")) if args.plan else {}
    designed += plan.get("designed") or []   # effects chosen on purpose stand in the plan, so every run passes them alike
    rep = {"film": str(film), "sha256": J.sha256(film), "playable": J.playable(film)}
    rep["shots"] = C.shots(film, out / "strips", cfg, designed)
    fps = rep["shots"]["fps"]
    if plan:
        got = J.frame_count(film)
        found = C.plan(plan, cfg)["problems"]
        if plan.get("frames") and got != int(plan["frames"]):
            found.append(f"the film has {got} frames and the plan {plan['frames']}: a step changed a time without writing it to the plan")
        found += C.first_frames(film, plan, pathlib.Path(args.plan).parent, fps)
        if args.host and args.host.lower() in (J.conf(cfg).get("check") or {}).get("no_end_screens", ["rumble", "vimeo", "substack"]):
            found += C.end_boxes(film, plan, fps)
        rep["plan"] = {"ok": not found, "problems": found}
        if plan.get("cuts"):
            rep["cuts"] = C.cuts_heard(film, plan["cuts"], fps, cfg)
    if args.srt:
        from videokit import footage as F
        words = F.words(pathlib.Path(args.words)) if args.words else ()
        rep["subtitles"] = C.subtitles(pathlib.Path(args.srt).read_text(encoding="utf-8"), words, cfg, fps=fps)
    if args.ocr:
        rep["screen_text"] = C.screen_text(film, out / "frames", cfg, [a for a in args.allow.split(",") if a])
    parts = [rep[k] for k in ("shots", "plan", "cuts", "subtitles", "screen_text") if k in rep]
    rep["problems"] = rep["playable"] + [p for x in parts for p in x["problems"]]
    rep["ok"] = not rep["problems"]
    J.write_json(out / "report.json", rep)
    return {"ok_film": rep["ok"], "report": str(out / "report.json"), "problems": rep["problems"][:40], "problem_count": len(rep["problems"])}


def _sound(cfg, J, args):
    from videokit import finish as S
    if args.cmd == "repair":
        return S.repair(pathlib.Path(args.file), pathlib.Path(args.out), tuple(x for x in args.fix.split(",") if x))
    if args.cmd == "music":
        from videokit import edit as E
        themes = (J.conf(cfg).get("music") or {}).get("themes") or {}
        if args.action == "themes":
            return {"themes": themes}
        if args.action == "check":
            rep = S.music_plan(json.loads(pathlib.Path(args.plan).read_text(encoding="utf-8")), cfg) if args.plan else {"problems": []}
            if args.voice and args.music:
                rep["problems"] = rep["problems"] + S.music_under_speech(pathlib.Path(args.voice), pathlib.Path(args.music))["problems"]
            return {**rep, "ok": not rep["problems"]}
        if args.theme:
            if args.theme not in themes:
                raise J.VideoKitError(f"no fixed theme {args.theme!r}; the themes are {sorted(themes) or 'not set'}")
            return {"theme": args.theme, "track": themes[args.theme]}
        text = pathlib.Path(args.text).read_text(encoding="utf-8") if args.text else ""
        mood = args.mood or S.mood_of(text, cfg)
        got = E.pick_music(cfg, mood, args.seconds)
        if not got:
            raise J.VideoKitError(f"no cleared track for the mood {mood!r}; add one to the library with its licence, never an uncleared one")
        return {"mood": mood, **got}
    cuts = []
    if args.cuts.endswith(".json"):
        plan = json.loads(pathlib.Path(args.cuts).read_text(encoding="utf-8"))
        cuts = [int(f) / float(plan.get("fps") or 30) for f in plan.get("cuts") or []]
    elif args.cuts:
        cuts = [float(x) for x in args.cuts.split(",") if x]
    out = pathlib.Path(args.out) if args.out else None
    rep = S.sound_check(pathlib.Path(args.file), out, cuts, target=args.target, raw=args.raw)
    if args.voice and args.music:
        m = S.music_under_speech(pathlib.Path(args.voice), pathlib.Path(args.music))
        rep["problems"] += m["problems"]
        rep["ok"] = not rep["problems"]
    if out:
        J.write_json(out / "sound-report.json", rep)
    return rep


def _voice(cfg, J, args):
    from videokit import voice as V
    if args.cmd == "patch":
        return V.patch(pathlib.Path(args.film), args.at, args.to, args.words, pathlib.Path(args.out), cfg, args.why,
                       pathlib.Path(args.said) if args.said else None, args.speaker, args.language,
                       pathlib.Path(args.log) if args.log else None, pathlib.Path(args.room) if args.room else None)
    a = args.action
    mans = [m for m in args.manifests.split(",") if m]
    if a == "list":
        return V.registry(cfg)
    if a == "manifest":
        return V.manifest(pathlib.Path(args.folder), pathlib.Path(args.out), args.language, args.source)
    if a == "add":
        return V.add(cfg, json.loads(pathlib.Path(args.entry).read_text(encoding="utf-8")))
    if a == "score":
        return V.score(cfg, args.id, args.similarity, args.wer, args.note, args.script)
    if a == "promote":
        return V.promote(cfg, args.id, args.why)
    if a == "due":
        return V.retrain_due(cfg, args.speaker or str((J.conf(cfg).get("voice") or {}).get("speaker") or ""), args.language,
                             [pathlib.Path(m) for m in mans])
    if a == "train":
        return {"command": V.train_command(cfg, args.id, args.language, mans), "run": "not run: start it when the GPU is free"}
    bad = [[float(x) for x in r.split("-")] for r in args.bad.split(",") if r]
    return V.gather(pathlib.Path(args.recording), pathlib.Path(args.words), pathlib.Path(args.out), args.language, args.speaker, bad)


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
    q.add_argument("--designed", default="", help="frame ranges of chosen effects, as 100-130,900-910 (or \"designed\" in the plan)")
    q.add_argument("--plan", default="", help="the film plan: its checks, frame count, first frames of pieces, Whisper at its cuts")
    q.add_argument("--host", default="", help="the host this version is for; one without end screens gets the end-box check")
    rt = sub.add_parser("retime", help="change an insert's time in the plan, with the step and the reason (one timing authority)")
    rt.add_argument("plan")
    rt.add_argument("--id", required=True)
    rt.add_argument("--from", dest="start", type=int, required=True)
    rt.add_argument("--to", dest="end", type=int, required=True)
    rt.add_argument("--why", required=True)
    rt.add_argument("--step", required=True)
    rp = sub.add_parser("replace", help="swap an insert's piece; the old one is kept for shorts with an index")
    rp.add_argument("plan")
    rp.add_argument("--id", required=True)
    rp.add_argument("--file", required=True)
    rp.add_argument("--why", required=True)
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
    so = sub.add_parser("sound", help="the sound check: clipping, dropouts, clicks, hum, noise, level jumps and breaths at cuts, loudness")
    so.add_argument("file")
    so.add_argument("--out", default="", help="folder for the report and a short clip of each fault")
    so.add_argument("--cuts", "--plan", dest="cuts", default="", help="cut times in seconds, comma separated, or a plan JSON with \"cuts\" in frames")
    so.add_argument("--voice", default="", help="the voice alone, with --music: checks the music under the speech")
    so.add_argument("--music", default="")
    so.add_argument("--target", type=float, default=-14.0)
    so.add_argument("--raw", action="store_true", help="a raw recording: the noise floor is checked too")
    rr = sub.add_parser("repair", help="a repaired copy of the sound; the original is kept")
    rr.add_argument("file")
    rr.add_argument("--out", required=True)
    rr.add_argument("--fix", default="dropouts,declip,declick,denoise,ride")
    mu = sub.add_parser("music", help="choose the music from what is said, from the cleared list only")
    mu.add_argument("action", choices=["pick", "check", "themes"])
    mu.add_argument("--plan", default="", help="check: the film plan with its \"music\" list")
    mu.add_argument("--voice", default="", help="check: the voice alone, against --music")
    mu.add_argument("--music", default="", help="check: the music bed alone, same start as --voice")
    mu.add_argument("--mood", default="")
    mu.add_argument("--text", default="", help="the script or transcript; the mood comes from its words")
    mu.add_argument("--theme", default="", help="a fixed theme by kind of episode (videokit.music.themes)")
    mu.add_argument("--seconds", type=float, default=60.0)
    vo = sub.add_parser("voice", help="the voice model registry: list, manifest, add, score, promote, due, train, gather")
    vo.add_argument("action", choices=["list", "manifest", "add", "score", "promote", "due", "train", "gather"])
    vo.add_argument("--id", default="")
    vo.add_argument("--entry", default="", help="add: a JSON file of the version (speaker, language, base, where, data, ...)")
    vo.add_argument("--folder", default="")
    vo.add_argument("--out", default="")
    vo.add_argument("--language", default="en", help="a language code, or mixed")
    vo.add_argument("--speaker", default="")
    vo.add_argument("--source", default="")
    vo.add_argument("--similarity", type=float)
    vo.add_argument("--wer", type=float)
    vo.add_argument("--note", default="")
    vo.add_argument("--script", default="", help="the fixed test script the scores come from")
    vo.add_argument("--why", default="", help="promote: the reason when the scores do not decide it")
    vo.add_argument("--manifests", default="", help="comma separated")
    vo.add_argument("--recording", default="")
    vo.add_argument("--words", default="")
    vo.add_argument("--bad", default="", help="gather: spans to leave out, as 10.5-14,80-95")
    pa = sub.add_parser("patch", help="a correction clip of the same words in the current voice model, fitted to its slot and logged")
    pa.add_argument("film")
    pa.add_argument("--at", type=float, required=True)
    pa.add_argument("--to", type=float, required=True)
    pa.add_argument("--words", required=True, help="the words said there")
    pa.add_argument("--said", default="", help="the recording's word times (Whisper JSON): the words must match them")
    pa.add_argument("--why", required=True)
    pa.add_argument("--out", required=True)
    pa.add_argument("--language", default="en", help="a language code, or mixed")
    pa.add_argument("--speaker", default="")
    pa.add_argument("--room", default="", help="room sound of the recording, laid under the clip")
    pa.add_argument("--log", default="", help="the patch log; a job's edit/patches.json feeds its description")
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
        elif args.cmd == "retime":
            out = J.retime(pathlib.Path(args.plan), args.id, args.start, args.end, args.why, args.step)
        elif args.cmd == "replace":
            out = J.replace(pathlib.Path(args.plan), args.id, args.file, args.why)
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
        elif args.cmd in ("sound", "repair", "music"):
            out = _sound(cfg, J, args)
        elif args.cmd in ("voice", "patch"):
            out = _voice(cfg, J, args)
        else:
            out = {str(p): J.playable(pathlib.Path(p)) for p in args.files}
    except J.VideoKitError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps({"ok": True, **(out if isinstance(out, dict) else {"result": out})}, indent=1, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
