"""The library: search that forgives spelling, an import that never deletes, places on a drive that may be away, linked clips, private items, the API.

Run: python -m pytest core/tests/test_materials.py
"""
from __future__ import annotations

import json
import os
import pathlib
import sys
import tempfile

import pytest

if "studio_api.app" not in sys.modules:
    _TMP = pathlib.Path(tempfile.mkdtemp(prefix="cf-library-test-"))
    os.environ["FAROCAST_HOME"] = str(_TMP / "home")
    os.environ["FAROCAST_CONFIG"] = str(_TMP / "local.yaml")
    (_TMP / "local.yaml").write_text(f'workspace:\n  root: "{_TMP / "ws"}"\n')

from fastapi.testclient import TestClient  # noqa: E402

from db.clips import Clip  # noqa: E402
from db.materials import Material, MaterialPlace, MaterialUse  # noqa: E402
from materials import agents as L, importer, scan, search, store  # noqa: E402
from studio_api import app as A  # noqa: E402

ME = {"x-farocast-client": "studio"}
ROWS = [
    {"id": "dotcom", "kind": "film_clip", "title": "Come to our dot-com", "people": ["Ada Example"], "show": "A Comedy (2001)", "credit": "Source: A Comedy (2001)", "permission": "excerpt",
     "said": "Shaadi karwani ho, to website par aaiye, dot-com", "english": "Want to arrange a wedding?", "topics": ["dot-com bubble", "hype"], "places": [{"root": "drive", "path": "films/dotcom-wide.mp4", "role": "wide"}]},
    {"id": "padlock", "kind": "document", "title": "Notes on encryption", "said": "The little padlock in the corner", "topics": ["security"], "checked": True, "url": "https://example.org/p", "permission": "own"},
    {"id": "envision", "kind": "song", "title": "Envision", "people": ["K. Composer"], "credit": '"Envision" K. Composer, CC BY 4.0', "permission": "credit", "topics": ["explain", "curious"]},
    {"id": "ghazal", "kind": "song", "title": "Meri mohabbat ki kahani", "topics": ["love"], "permission": "no"},
    {"id": "letter", "kind": "idea", "title": "A letter I never sent", "private": True},
]


@pytest.fixture
def lib(tmp_path, monkeypatch):
    ws, drive = tmp_path / "ws", tmp_path / "Bank Drive" / "Library"
    (ws / "log").mkdir(parents=True)
    (drive / "films").mkdir(parents=True)
    (drive / "films" / "dotcom-wide.mp4").write_bytes(b"film")
    base = A.cfg()
    conf = {**base, "workspace": {**base["workspace"], "root": str(ws)}, "database": {**base["database"], "url": f"sqlite:///{tmp_path / 'l.db'}"},
            "storage": {**base["storage"], "backups_dir": str(tmp_path / "backups")},
            "library": {**base["library"], "enabled": True, "roots": {"drive": {"path": str(drive)}}, "import_files": ["list.jsonl"], "settle_minutes": 0, "never": ["passport", "bank", "my diary"],
                        "folders": [{"root": "drive", "path": "films", "kind": "film_clip"}, {"root": "drive", "path": "clips"}]}}
    monkeypatch.setattr(A, "cfg", lambda: conf)
    c = TestClient(A.app)
    c.ws, c.drive, c.conf = ws, drive, conf

    def load(rows=ROWS, **kw):
        with A.db() as s:
            r = importer.import_rows(s, conf, list(enumerate(rows, 1)), **kw)
            s.commit()
            return r
    c.load = load

    def keys(q="", **kw):
        with A.db() as s:
            return [v["key"] for v in search.find(s, conf, q, **kw)]
    c.keys = keys
    with A.db() as s:
        s.add_all([Clip(clip_id="show-01", title="Why a map lies", speaker="Ada and Bob", show="The Show", mood="explain", music="Envision", first_words="naqsha jhoot bolta hai", permission="yes", kind="short"),
                   Clip(clip_id="show-02", title="The last bridge", speaker="Bob", permission="held", condition="wait for the speaker's yes", kind="short")])
        s.commit()
    load()
    return c


# ---------- search ----------

@pytest.mark.parametrize("a, b", [("shaadi", "shadi"), ("shadee", "shaadi"), ("mohabbat", "muhabbat"), ("zaban", "zubaan"), ("nahi", "nahin"), ("nhi", "nahi"), ("kya", "kia"), ("yaadein", "yadain"),
                                  ("phir", "fir"), ("waqt", "vaqt"), ("qaum", "kaum"), ("khwab", "khuab"), ("zindagi", "zindagee"), ("hamare", "humare")])
def test_spellings_of_one_urdu_word_count_as_one(a, b):
    assert search.alike(search.sound(a), search.sound(b))


@pytest.mark.parametrize("a, b", [("ka", "ki"), ("farm", "firm"), ("bridge", "bread"), ("map", "maps"), ("dil", "dal")])
def test_other_words_stay_other_words(a, b):
    assert not search.alike(search.sound(a), search.sound(b))


@pytest.mark.parametrize("q, first", [("padlock", "padlock"), ("padl", "padlock"), ("adloc", "padlock"), ("shadi", "dotcom"), ("shadee karwany", "dotcom"), ("muhabat", "ghazal"), ("naksha", "show-01"),
                                      ("dot com wedding", "dotcom"), ("enviison", "envision"), ("the film where people arrange a wedding on a website", "dotcom"), ("hype", "dotcom"), ("dotcom", "dotcom"), ("bubble dotcom", "dotcom"), ("ADA example", "dotcom")])
def test_things_are_found(lib, q, first):
    assert lib.keys(q)[0] == first


def test_exact_words_come_before_similar_ones(lib):
    lib.load([{"id": "x1", "kind": "idea", "title": "shadi ka din", "notes": "x"}, {"id": "x2", "kind": "idea", "title": "shaadi ka din"}])
    assert lib.keys("shaadi ka din")[:2] == ["x2", "x1"]


def test_nothing_fits_and_odd_input(lib):
    assert lib.keys("zeppelin hangar") == [] and lib.keys('"; DROP TABLE materials; --') == [] and lib.keys("???") == [] and lib.keys('NEAR( AND "') == []
    assert lib.keys("شادی") == []


def test_filters(lib):
    assert lib.keys(kind="song", topic="curious") == ["envision"] and lib.keys(permission="no") == ["ghazal"] and set(lib.keys(person="bob")) == {"show-01", "show-02"}
    assert lib.keys(available=True) == ["dotcom"] and lib.keys("envision", kind="film_clip") == []


def test_the_index_is_built_again_when_it_is_lost(lib):
    with A.db() as s:
        s.execute(search.text(f"DELETE FROM {search.WORDS} WHERE rowid IN (SELECT rowid FROM {search.WORDS} LIMIT 2)"))
        s.commit()
    assert lib.keys("padlock") == ["padlock"]


# ---------- clips ----------

def test_clips_are_linked_and_the_log_decides(lib):
    with A.db() as s:
        m = s.query(Material).filter_by(key="show-01").one()
        assert m.title is None and m.clip_id and s.query(Material).filter(Material.clip_id.isnot(None)).count() == 2
        assert store.view(m, s.get(Clip, m.clip_id))["permission"] == "granted" and store.link_clips(s) == 0
        s.query(Clip).filter_by(clip_id="show-01").one().permission = "no"
        s.commit()
    assert lib.keys(permission="granted") == [] and "show-01" in lib.keys(permission="no")


def test_a_row_can_add_to_a_clip_and_not_change_it(lib):
    r = lib.load([{"kind": "finished_clip", "clip": "show-01", "title": "Another title", "topics": ["cartography"], "uses": ["dotcom"]}])
    assert r["changed"] == 1 and lib.keys("cartography") == ["show-01"] and lib.keys("another title") == []
    with A.db() as s:
        assert [u.used_in for u in s.query(MaterialUse)] == ["item:show-01"]
    d = lib.get("/api/materials/item/dotcom").json()
    assert d["used_in"][0]["where"] == "Why a map lies" and lib.get("/api/materials/item/show-01").json()["contains"] == ["dotcom"]
    assert lib.get("/api/materials/item/envision").json()["in_clips"] == ["show-01"]


# ---------- import ----------

def test_importing_twice_changes_nothing_and_never_erases(lib):
    r = lib.load()
    assert (r["new"], r["changed"], r["same"]) == (0, 0, 5)
    r = lib.load([{"id": "dotcom", "title": "Our dot-com", "said": "", "topics": [], "places": ["log/copy.mp4"]}])
    with A.db() as s:
        m = s.query(Material).filter_by(key="dotcom").one()
        assert r["changed"] == 1 and m.title == "Our dot-com" and m.said and m.topics and s.query(MaterialPlace).filter_by(material_id=m.id).count() == 2


def test_a_faulty_file_stores_nothing_and_names_every_line(lib):
    with pytest.raises(ValueError) as e:
        lib.load([{"id": "new1", "kind": "idea", "title": "fine"}, {"id": "new2", "kind": "movie", "title": "x"}, {"id": "a b", "kind": "idea", "title": "x"}, {"id": "new1", "kind": "idea", "title": "x"},
                  {"id": "new3", "kind": "idea"}, {"id": "new4", "kind": "idea", "title": "x", "date": "last May", "starts": "1:xx", "uses": ["nobody"], "places": [{"root": "moon", "path": "a"}]}])
    t = str(e.value)
    assert all(x in t for x in ("line 2 (new2): kind is 'movie'", "line 3", "line 4 (new1): new1 stands twice", "line 5 (new3): title is missing", "date is 'last May'", "starts", "nobody", "no root called moon"))
    assert "new1" not in lib.keys()


def test_fields_changed_in_studio_survive_the_next_import(lib):
    assert lib.patch("/api/materials/item/dotcom", json={"values": {"title": "The wedding website", "credit": ""}}, headers=ME).status_code == 200
    r = lib.load()
    v = lib.get("/api/materials/item/dotcom").json()
    assert r["kept_yours"] == 2 and v["title"] == "The wedding website" and v["credit"] is None and v["cannot_show"].startswith("it is borrowed")


def test_csv_times_and_unknown_fields(lib, tmp_path):
    f = tmp_path / "x.csv"
    f.write_text('id,kind,title,topics,starts,ends,colour,private\np1,recording,"A talk, long",sea|ship,1:02:03.5,3800,blue,no\n')
    with A.db() as s:
        r = importer.import_file(s, lib.conf, f)
        m = s.query(Material).filter_by(key="p1").one()
        assert (m.starts, m.ends, m.topics, m.private, m.extra, r["unknown_fields"]) == (3723.5, 3800.0, ["sea", "ship"], False, {"colour": "blue"}, ["colour"])


def test_names_on_the_never_list_are_refused(lib):
    for path in ("My Bank/a.pdf", "x/Passport scan.jpg", "My_DIARY/a.mp4"):
        with pytest.raises(ValueError, match="library.never"):
            lib.load([{"id": "n", "kind": "document", "title": "x", "places": [{"root": "drive", "path": path}]}])
    assert store.locate(lib.conf, str(lib.drive / "films" / "a.mp4"))[:2] == ("drive", "films/a.mp4")  # the drive itself has a word of the list in its name
    for bad in ("/etc/passwd", "../x", {"root": "drive", "path": "a/../../b"}):
        with pytest.raises(ValueError):
            store.locate(lib.conf, bad)


# ---------- places ----------

def test_a_drive_that_is_away_is_not_a_deleted_file(lib):
    state = lambda: lib.get("/api/materials/item/dotcom").json()["places"][0]["state"]
    look = lambda: lib.post("/api/materials/look").json()
    assert state() == "seen"
    lib.drive.rename(lib.drive.parent / "unplugged")
    lib.drive.mkdir()  # an empty mount point
    assert look()["not_reachable"] == 1 and state() == "not_reachable" and lib.keys("dotcom wedding", available=True) == []
    lib.drive.rmdir()
    (lib.drive.parent / "unplugged").rename(lib.drive)
    assert look()["seen"] == 1 and state() == "seen"
    (lib.drive / "films" / "dotcom-wide.mp4").rename(lib.drive / "films" / "other.txt")
    assert look()["missing"] == 1 and state() == "missing" and "dotcom" in lib.keys()


def test_a_scan_links_clips_finds_moved_files_and_repeats_without_doubles(lib):
    d = lib.drive
    for p in ("clips/show-01/clip.mp4", "clips/show-01/cover.jpg", "clips/show-01/frame-3.png", "clips/show-01/clip.en.srt", "films/storm-wide.mp4", "films/storm-upright.mp4", "films/dotcom-upright.mp4",
              "films/my bank/a.mp4", "films/.hidden.mp4", "films/list.txt"):
        (d / p).parent.mkdir(parents=True, exist_ok=True)
        (d / p).write_bytes(p.encode())

    def go(**k):
        with A.db() as s:
            r = scan.scan(s, lib.conf, **k)
            s.commit()
            return r
    r = go(hash_mb=1)
    assert (r["new"], r["places"], r["by_name"]) == (1, 6, 1), r
    c = lib.get("/api/materials/item/show-01").json()
    assert sorted(p["role"] for p in c["places"]) == ["cover", "main", "text"] and lib.keys(available=True, kind="finished_clip") == ["show-01"]
    assert sorted(p["role"] for p in lib.get("/api/materials/item/dotcom").json()["places"]) == ["upright", "wide"]
    assert len(lib.get(f"/api/materials/item/{lib.keys('storm')[0]}").json()["places"]) == 2 and go()["places"] == 0
    (d / "films" / "new").mkdir()
    (d / "films" / "storm-wide.mp4").rename(d / "films" / "new" / "storm-wide.mp4")
    r = go()
    assert (r["new"], r["moved"]) == (0, 1) and len(lib.get(f"/api/materials/item/{lib.keys('storm')[0]}").json()["places"]) == 3
    assert not any("bank" in p for (p,) in _paths())


def test_a_folder_can_be_read_for_known_files_only_and_photos_stay_photos(lib):
    for p in ("show-01/clip.mp4", "raw/take 1.mp4", "raw/skip me/b.mp4", "raw/still.jpg"):
        (lib.drive / "in" / p).parent.mkdir(parents=True, exist_ok=True)
        (lib.drive / "in" / p).write_bytes(p.encode())

    def go(**folder):
        lib.conf["library"]["folders"] = [{"root": "drive", "path": "in", **folder}]
        with A.db() as s:
            r = scan.scan(s, lib.conf)
            s.commit()
            return r
    r = go(known_only=True)
    assert (r["new"], r["places"], r["not_known"]) == (0, 1, 3)
    assert go(kind="film_clip", skip=["skip me"])["new"] == 2
    assert len(lib.keys(kind="film_clip")) == 2 and len(lib.keys(kind="photo")) == 1


def _paths():
    with A.db() as s:
        return s.query(MaterialPlace.path).all()


# ---------- private items and the API ----------

def test_private_items_only_on_your_own_page(lib):
    assert "letter" not in lib.keys() and lib.get("/api/materials?q=letter").json()["total"] == 0 and lib.get("/api/materials/item/letter").status_code == 404
    assert lib.get("/api/materials?q=letter", headers=ME).json()["items"][0]["key"] == "letter" and lib.get("/api/materials/item/letter", headers=ME).status_code == 200
    assert "letter" not in json.dumps(lib.get("/api/materials/export").json())
    with A.db() as s:
        assert L.offer(s, lib.conf, "letter never sent") == []


def test_the_export_can_be_read_again(lib, tmp_path):
    rows = lib.get("/api/materials/export").json()
    f = tmp_path / "out.jsonl"
    f.write_text("".join(json.dumps(r) + "\n" for r in rows))
    with A.db() as s:
        r = importer.import_file(s, lib.conf, f)
        assert r["same"] == len(rows) == 6 and not r["unknown_fields"]


def test_page_add_change_and_import(lib):
    r = lib.get("/api/materials?kind=song").json()
    assert r["total"] == 2 and r["all"] == 6 and r["counts"]["finished_clip"] == 2 and "explain" in r["facets"]["topic"]
    k = lib.post("/api/materials", json={"values": {"kind": "quote", "title": "The map is not the land", "people": ["A. K."]}}, headers=ME).json()["key"]
    assert lib.get(f"/api/materials/item/{k}").json()["added_by"] == "you"
    bad = lib.post("/api/materials", json={"values": {"kind": "poem", "title": "x"}})
    assert bad.status_code == 400 and bad.json()["detail"].startswith("Not added")
    assert lib.patch("/api/materials/item/show-01", json={"values": {"title": "x"}}).status_code == 400
    assert lib.post("/api/materials/import").status_code == 400  # the file is not there yet
    (lib.ws / "list.jsonl").write_text('# mine\n{"id": "a1", "kind": "idea", "title": "A boat"}\n')
    assert lib.post("/api/materials/import?check=true").json()["new"] == 1 and "a1" not in lib.keys()
    assert lib.post("/api/materials/import").json()["new"] == 1 and "a1" in lib.keys()


def test_only_written_down_media_files_are_served(lib):
    p = lib.get("/api/materials/item/dotcom").json()["places"][0]
    assert lib.get(f"/api/materials/file/{p['id']}").content == b"film" and lib.get("/api/materials/file/nothing").status_code == 404
    (lib.ws / "keys.txt").write_text("secret")
    lib.load([{"id": "dotcom", "places": ["keys.txt"]}])
    p = next(x for x in lib.get("/api/materials/item/dotcom").json()["places"] if x["path"] == "keys.txt")
    assert lib.get(f"/api/materials/file/{p['id']}").status_code == 404


# ---------- what agents get ----------

def test_agents_never_get_held_or_refused_items_and_credit_is_checked(lib):
    with A.db() as s:
        assert [x["key"] for x in L.offer(s, lib.conf, "mohabbat")] == [] and [x["key"] for x in L.offer(s, lib.conf, "bridge")] == []
        x = L.offer(s, lib.conf, "wedding", L.PICTURES)[0]
        assert x["credit"] == "Source: A Comedy (2001)" and x["cannot_show"] is None
        v = L.picture(s, lib.conf, "dotcom")
        assert v["kind"] == "clip" and v["file"].endswith("films/dotcom-wide.mp4") and L.credit_faults(s, [v]) == []
        assert "credit line is not on the screen" in L.credit_faults(s, [v | {"on_screen": "Source: somewhere"}])[0]
        assert L.by_file(s, lib.conf, v["file"]) == "dotcom"
        with pytest.raises(ValueError, match="may not be used"):
            L.picture(s, lib.conf, "ghazal")
        assert L.songs(s, lib.conf, {"explain", "love"}) == {"explain": [{"material": "envision", "title": "Envision", "credit": '"Envision" K. Composer, CC BY 4.0'}]}


def test_the_library_is_off_until_turned_on():
    assert A.cfg()["library"]["enabled"] is False
    r = TestClient(A.app).get("/api/materials")
    assert r.status_code == 409 and "library.enabled" in r.json()["detail"]
