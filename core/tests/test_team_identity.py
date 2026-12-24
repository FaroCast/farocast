"""Agent identities, credentials, tools and the signed log.

Run: python -m pytest core/tests/test_team_identity.py
"""
from __future__ import annotations

import json
import os
import pathlib
import stat

import pytest
import yaml
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from agent_card import credentials as cred
from agent_card.did_key import AgentIdentity, public_from_did_key, verify_signature
from db.agents import AGENT_TABLES, TeamAgent
from db.base import Base
from team import keys, log, registry


@pytest.fixture
def sf(tmp_path, monkeypatch):
    monkeypatch.setenv("FAROCAST_HOME", str(tmp_path / "home"))
    e = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    Base.metadata.create_all(e, tables=[t.__table__ for t in AGENT_TABLES])
    return sessionmaker(e, expire_on_commit=False)


def _cards(folder: pathlib.Path, **more):
    folder.mkdir()
    base = dict(display_name="A", version="1", role="r", role_description="d", prompt="p", model_job="agent_post")
    (folder / "boss.yaml").write_text(yaml.safe_dump(dict(base, agent_id="boss", parent="studio", tools=["model.chat", "draft.write"])))
    (folder / "kid.yaml").write_text(yaml.safe_dump(dict(base, agent_id="kid", parent="boss", tools=["model.chat", "queue.add"], **more)))
    return folder


def test_did_key_round_trip_and_bad_input():
    a = AgentIdentity.generate_random("a")
    assert public_from_did_key(a.did).public_bytes_raw() == a._private_key.public_key().public_bytes_raw()
    assert verify_signature(a.did, b"x", a.sign(b"x")) and not verify_signature(a.did, b"y", a.sign(b"x"))
    assert not verify_signature("did:web:example.com", b"x", a.sign(b"x"))
    assert AgentIdentity.from_private_bytes(a.private_bytes()).did == a.did
    assert "private" not in repr(a).lower()


def test_a_changed_credential_does_not_verify():
    a, b = AgentIdentity.generate_random("a"), AgentIdentity.generate_random("b")
    c = cred.issue(a, b.did, {"tools": ["model.chat"]})
    assert cred.verify(c)
    c2 = json.loads(json.dumps(c))
    c2["credentialSubject"]["tools"].append("queue.add")
    assert not cred.verify(c2) and not cred.verify({}) and not cred.verify(dict(c, issuer=b.did))


def test_keys_are_private_files_and_stay_the_same(sf):
    first = registry.ensure(sf)
    assert registry.ensure(sf) == first
    for did in first.values():
        f = keys.keys_dir() / f"{did.rsplit(':', 1)[-1]}.key"
        assert stat.S_IMODE(f.stat().st_mode) == 0o600
    assert stat.S_IMODE(keys.keys_dir().stat().st_mode) == 0o700
    assert registry.problems(sf) == []


def test_no_private_key_reaches_the_database(sf, tmp_path):
    dids = registry.ensure(sf)
    blob = (tmp_path / "t.db").read_bytes()
    for did in dids.values():
        raw = keys.load(did).private_bytes()
        assert raw not in blob and raw.hex().encode() not in blob


def test_no_agent_can_publish():
    assert not [t for t in registry.TOOLS if "publish" in t or "post" in t]
    holders = [a for a, d in registry.definitions().items() if "queue.add" in d["tools"]]
    assert holders == ["orchestrator"]


def test_a_child_gets_only_what_its_parent_holds(sf, tmp_path):
    registry.ensure(sf, _cards(tmp_path / "c"))
    box = registry.Toolbox(sf, "kid")
    box.use("model.chat")
    with pytest.raises(registry.NotAllowed):
        box.use("queue.add")
    assert log.verify(sf)["ok"]


def test_a_tool_added_in_the_database_is_refused(sf, tmp_path):
    registry.ensure(sf, _cards(tmp_path / "c"))
    with sf() as s:
        r = s.query(TeamAgent).filter_by(agent_id="kid").one()
        r.card = dict(r.card, tools=["model.chat", "queue.add"])
        s.commit()
    assert any("changed without a new credential" in p for p in registry.problems(sf))
    with pytest.raises(registry.NotAllowed):
        registry.Toolbox(sf, "kid")


def test_a_lost_key_gives_a_new_identity_and_keeps_the_old_one(sf, tmp_path):
    folder = _cards(tmp_path / "c")
    a = registry.ensure(sf, folder)
    (keys.keys_dir() / f"{a['kid'].rsplit(':', 1)[-1]}.key").unlink()
    b = registry.ensure(sf, folder)
    assert b["kid"] != a["kid"] and b["boss"] == a["boss"]
    rows = {x["did"]: x for x in registry.lineage(sf)}
    assert rows[a["kid"]]["status"] == "replaced" and rows[b["kid"]]["replaces"] == a["kid"]
    assert log.verify(sf)["ok"] and registry.problems(sf) == []


def test_a_changed_card_gets_a_new_credential_and_a_removed_one_retires(sf, tmp_path):
    folder = _cards(tmp_path / "c")
    a = registry.ensure(sf, folder)
    d = yaml.safe_load((folder / "kid.yaml").read_text())
    (folder / "kid.yaml").write_text(yaml.safe_dump(dict(d, version="2")))
    assert registry.ensure(sf, folder) == a and registry.problems(sf) == []
    (folder / "kid.yaml").unlink()
    registry.ensure(sf, folder)
    with pytest.raises(registry.NotAllowed):
        registry.Toolbox(sf, "kid")


def test_unknown_tools_and_parents_are_refused(tmp_path):
    folder = _cards(tmp_path / "c")
    d = yaml.safe_load((folder / "kid.yaml").read_text())
    (folder / "kid.yaml").write_text(yaml.safe_dump(dict(d, tools=["post.publish"])))
    with pytest.raises(ValueError, match="does not exist"):
        registry.definitions(folder)
    (folder / "kid.yaml").write_text(yaml.safe_dump(dict(d, parent="nobody")))
    with pytest.raises(ValueError, match="parent"):
        registry.definitions(folder)


@pytest.mark.parametrize("sql, says", [
    ("UPDATE team_log SET action='nothing' WHERE seq=3", "entry 3 was changed"),
    ("DELETE FROM team_log WHERE seq=3", "entry 4 does not follow"),
    ("DELETE FROM team_log WHERE seq=(SELECT max(seq) FROM team_log)", "shorter than it was"),
    ("UPDATE team_log SET signature=(SELECT signature FROM team_log WHERE seq=1) WHERE seq=3", "entry 3 is not signed"),
    ("DELETE FROM team_log", "shorter than it was"),
])
def test_the_log_notices_tampering(sf, sql, says):
    registry.ensure(sf)
    assert log.verify(sf) == {"ok": True, "entries": len(registry.definitions()) + 1, "problems": []}
    with sf() as s:
        s.execute(text(sql))
        s.commit()
    r = log.verify(sf)
    assert not r["ok"] and says in r["problems"][0]


def test_log_entries_from_several_threads_stay_in_one_chain(sf):
    import threading
    registry.ensure(sf)
    boxes = [registry.Toolbox(sf, a) for a in ("qa", "linkedin", "xthread")]
    ts = [threading.Thread(target=lambda b=b: [b.note("test", str(i), {"n": i}) for i in range(8)]) for b in boxes]
    [t.start() for t in ts]
    [t.join() for t in ts]
    r = log.verify(sf)
    assert r["ok"] and r["entries"] == len(registry.definitions()) + 1 + 24
    assert os.path.exists(keys.keys_dir().parent / "log-head.json")
