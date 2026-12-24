"""The clip log: import, permission, postings with their real time, readings at the same ages, numbers from files.

Run: python -m pytest core/tests/test_clips.py
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import os
import pathlib
import sys
import tempfile

import pytest

if "studio_api.app" not in sys.modules:
    _TMP = pathlib.Path(tempfile.mkdtemp(prefix="cf-clips-test-"))
    os.environ["FAROCAST_HOME"] = str(_TMP / "home")
    os.environ["FAROCAST_CONFIG"] = str(_TMP / "local.yaml")
    (_TMP / "local.yaml").write_text(f'workspace:\n  root: "{_TMP / "ws"}"\n')

from fastapi.testclient import TestClient  # noqa: E402

from db.clips import Clip, ClipPosting, ClipReading, ClipVersion  # noqa: E402
from studio_api import app as A, clips as C  # noqa: E402

HEAD = ["clip_id", "kind", "seconds", "title", "speaker", "mood", "version", "film", "sha256", "cover", "post_text", "permission", "to_check", "held_because", "english_subtitles"]
ROWS = [("show-01", "short", "20.0", "How a map is made", "A", "explain", "yes"), ("show-02", "short", "31.5", "The last bridge", "B", "hope", ""),
        ("show-03", "long", "300.0", "Two crews", "A", "drive", "yes, with a link to the full episode"), ("show-04", "short", "12.0", "A boat", "B", "fun", "B: wait for the word")]


@pytest.fixture
def api(tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    (ws / "log" / "films" / "show-01").mkdir(parents=True)
    (ws / "log" / "films" / "show-01" / "clip.mp4").write_bytes(b"film")
    base = A.cfg()
    conf = {**base, "workspace": {**base["workspace"], "root": str(ws)}, "database": {**base["database"], "url": f"sqlite:///{tmp_path / 'f.db'}"},
            "storage": {**base["storage"], "backups_dir": str(tmp_path / "backups")}, "studio": {**base["studio"], "timezone": "America/New_York"},
            "clips": {**base["clips"], "enabled": True, "import_csv": "log/clips.csv", "films_json": "log/films.json", "export_dir": "log/out"}}
    monkeypatch.setattr(A, "cfg", lambda: conf)
    c = TestClient(A.app)
    c.ws, c.conf = ws, conf

    def write(rows=ROWS, version=1, sha="a", **film):
        with (ws / "log" / "clips.csv").open("w", newline="") as f:
            w = csv.DictWriter(f, HEAD)
            w.writeheader()
            for cid, kind, sec, title, who, mood, perm in rows:
                w.writerow({"clip_id": cid, "kind": kind, "seconds": sec, "title": title, "speaker": who, "mood": mood, "version": version, "film": f"log/films/{cid}",
                            "sha256": sha * 64, "permission": perm, "english_subtitles": "yes"})
        (ws / "log" / "films.json").write_text(json.dumps({r[0]: {"seconds": film.get("seconds", float(r[2])), "mb": 1.5, "sha256": sha * 64, "version": version} for r in rows}))
    c.write = write
    write()
    assert c.post("/api/clips/import").json()["new_clips"] == 4
    return c


def _post(api, cid="show-01", link="https://youtu.be/abcdefghijk", days=10.0, **more):
    when = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)).isoformat()
    return api.post(f"/api/clips/detail/{cid}/postings", json={"platform": "youtube", "account": "channel", "link": link, "posted_at": when, **more})


def test_a_second_import_adds_nothing_and_a_new_film_is_a_new_version(api):
    r = api.post("/api/clips/import").json()
    assert (r["new_clips"], r["new_versions"], r["changed"]) == (0, 0, 0)
    api.write(version=2, sha="b")
    r = api.post("/api/clips/import").json()
    assert (r["new_clips"], r["new_versions"], r["changed"]) == (0, 4, 4)
    with A.db() as s:
        assert s.query(Clip).count() == 4 and s.query(ClipVersion).count() == 8


def test_files_that_do_not_fit_each_other_import_nothing(api):
    api.write(rows=[*ROWS, ("show-05", "short", "9", "x", "A", "fun", "yes")], seconds=99.0)
    r = api.post("/api/clips/import")
    assert r.status_code == 400 and "nothing was imported" in r.json()["detail"]
    assert api.get("/api/clips").json()["all"] == 4


@pytest.mark.parametrize("words, held, want", [("", "", ("open", None)), ("yes", "", ("yes", None)), ("Yes, with credit", "", ("yes", "with credit")), ("no", "", ("no", None)),
                                               ("B: wait", "", ("held", "B: wait")), ("yes", "music claim", ("held", "music claim")), ("yesterday", "", ("held", "yesterday"))])
def test_only_a_clear_yes_is_a_yes(words, held, want):
    assert C.permission_of(words, held) == want


def test_filters_count_what_is_in_the_log(api):
    _post(api)
    get = lambda **p: [x["id"] for x in api.get("/api/clips", params=p).json()["clips"]]
    assert get(not_on="youtube") == ["show-02", "show-03", "show-04"] and get(on="youtube") == ["show-01"]
    assert get(permission="open") == ["show-02"] and get(speaker="A", kind="short") == ["show-01"] and get(q="bridge") == ["show-02"] and get(q="%") == []
    r = api.get("/api/clips").json()
    assert r["counts"] == {"open": 1, "yes": 2, "no": 0, "held": 1} and r["facets"]["speaker"] == ["A", "B"]


def test_a_clip_without_permission_cannot_be_posted(api):
    for cid, why in (("show-02", "nobody has decided"), ("show-04", "wait for the word"), ("show-03", "Tick that it is done")):
        r = _post(api, cid)
        assert r.status_code == 409 and why in r.json()["detail"]
    assert _post(api, "show-03", condition_met=True).status_code == 200
    with A.db() as s:
        assert s.query(ClipPosting).count() == 1


def test_your_decision_outlives_the_next_import(api):
    assert api.post("/api/clips/permission", json={"clip_ids": ["show-02", "show-04"], "permission": "yes"}).json() == {"changed": 2}
    assert api.post("/api/clips/import").json()["kept_decisions"] == 2
    assert _post(api, "show-02").status_code == 200
    assert api.post("/api/clips/permission", json={"clip_ids": ["show-02"], "permission": "held"}).status_code == 400
    with A.db() as s:
        assert s.query(A.ledger.AuditEvent).filter_by(action="clip_permission").count() == 2


def test_the_real_time_is_kept(api):
    r = api.post("/api/clips/detail/show-01/postings", json={"platform": "rumble", "account": "a", "link": "https://rumble.com/v1-x.html", "posted_at": "2026-07-01T18:30"}).json()
    assert r["posted_at"] == "2026-07-01T22:30:00+00:00"  # New York in summer
    assert _post(api, days=-2).status_code == 400
    assert _post(api).status_code == 200 and _post(api, link="https://www.youtube.com/watch?v=abcdefghijk&t=4").status_code == 409


def test_a_taken_down_clip_is_free_again(api):
    pid = _post(api).json()["id"]
    assert api.patch(f"/api/clips/postings/{pid}", json={"status": "taken_down", "claim": "claimed", "claim_by": "a label"}).json()["claim"] == "claimed"
    assert len(api.get("/api/clips", params={"not_on": "youtube"}).json()["clips"]) == 4
    assert api.patch(f"/api/clips/postings/{pid}", json={"claim": "perhaps"}).status_code == 400


def test_each_due_reading_is_made_once_and_a_week_off_is_caught_up(api):
    _post(api, days=0.5)
    with A.db() as s:
        p = s.query(ClipPosting).one()
        t0 = C._utc(p.posted_at)
        made = []
        for day in (0.5, 1.1, 1.5, 2.9, 12, 13, 29, 95, 96):  # the laptop was off between day 3 and day 12
            at = t0 + dt.timedelta(days=day)
            for d in C.due(s, at):
                assert C.add_reading(s, p, {"views": int(100 * day)}, "test", at)
                made.append((day, d["slot"], d["missed"]))
        assert made == [(1.1, 1, []), (12, 7, [3]), (29, 28, [3]), (95, 90, [3])]
        assert C.due(s, t0 + dt.timedelta(days=200)) == []


def test_numbers_by_hand(api):
    pid = _post(api).json()["id"]
    put = lambda **v: api.post(f"/api/clips/postings/{pid}/readings", json={"values": v})
    for bad in ({"views": -1}, {"views": 1.5}, {"skipped_3s": 130}, {}, {"fame": 3}):
        assert put(**bad).status_code == 400
    r = put(views=1200, skipped_3s=41.5).json()["readings"]
    assert r[0]["views"] == 1200 and r[0]["slot"] == 7 and "likes" not in r[0]
    assert put(views=1300).status_code == 409


FILE = """Exported for a test

Post title,Post link,Impressions,Video Views,Likes,Click through rate (CTR),Mystery
A,https://www.youtube.com/watch?v=abcdefghijk,"1,234",1.2K,12,3.5%,x
B,https://youtu.be/unknown0000,5,5,0,0,x
C,https://rumble.com/v1-x.html,many,n/a,,,x
"""


def test_numbers_from_a_file_once(api):
    _post(api)
    _post(api, link="https://rumble.com/v1-x.html", platform="rumble")
    send = lambda body=FILE, **d: api.post("/api/clips/readings/import", files={"file": ("a.csv", body)}, data=d)
    assert send().status_code == 400  # when were they read?
    r = send(read_on=dt.date.today().isoformat()).json()
    assert r["added"] == 1 and r["no_such_link"] == ["https://youtu.be/unknown0000"] and len(r["refused"]) == 1 and "Mystery" in r["left_out"]
    assert send(read_on=dt.date.today().isoformat()).json()["known"] == 1
    with A.db() as s:
        x = s.query(ClipReading).one()
        assert (x.reach, x.views, x.likes, x.cover_click_rate) == (1234, 1200, 12, 3.5)
    assert send(body=b"\xd0\xcf\x11\xe0old excel").status_code == 400 and send(body="a,b\n1,2\n").status_code == 400


def test_films_are_served_from_the_content_folder_only(api):
    assert api.get("/api/clips/file/show-01/film").content == b"film"
    assert api.get("/api/clips/file/show-02/film").status_code == 404
    with A.db() as s:
        s.query(Clip).filter_by(clip_id="show-02").one().cover = "../../../../etc/hostname"
        s.commit()
    assert api.get("/api/clips/file/show-02/cover").status_code == 404


def test_csv_for_git(api):
    pid = _post(api, note="=1+1").json()["id"]
    api.post(f"/api/clips/postings/{pid}/readings", json={"values": {"views": 7}})
    r = api.post("/api/clips/export").json()
    assert (r["postings"], r["readings"]) == (1, 1)
    p = list(csv.DictReader((api.ws / "log" / "out" / "postings.csv").open()))
    v = list(csv.DictReader((api.ws / "log" / "out" / "readings.csv").open()))
    assert p[0]["clip_id"] == "show-01" and p[0]["note"] == "'=1+1" and v[0]["views"] == "7" and v[0]["source"] == "by hand"


def test_youtube_links_are_told_apart():
    from studio_api.sync import _canon
    same = {_canon(u) for u in ("https://www.youtube.com/watch?v=aBcdefghijk&t=3", "https://youtu.be/aBcdefghijk?si=x", "https://youtube.com/shorts/aBcdefghijk", "https://m.youtube.com/watch?app=m&v=aBcdefghijk")}
    assert same == {"yt:aBcdefghijk"} and _canon("https://youtu.be/ABcdefghijk") not in same
    assert _canon("https://www.youtube.com/@name") == "youtube.com/@name"


def test_the_header_of_a_post_text_is_not_part_of_the_post(api):
    (api.ws / "log" / "t.md").write_text("---\nstatus: draft, somebody approves first\n---\n\nA map is made by walking.\n")
    with A.db() as s:
        s.query(Clip).filter_by(clip_id="show-01").one().post_text = "log/t.md"
        s.commit()
    assert api.get("/api/clips/detail/show-01").json()["text"] == "A map is made by walking."


def test_the_clip_log_is_off_until_turned_on():
    assert A.cfg()["clips"]["enabled"] is False
    r = TestClient(A.app).get("/api/clips")
    assert r.status_code == 409 and "clips.enabled" in r.json()["detail"]
    assert C.remind() == 0
