"""Who the agents are: cards from core/team/cards, one did:key each, a signed credential from the parent, lineage.

The studio root stands for this installation. It vouches for the orchestrator, the orchestrator for every specialist, and a
child only gets tools its parent holds. `Toolbox` is the one gate: every tool call of a specialist goes through `use`, which
checks the stored credential in code. No model sees a key or decides what it may do.
"""
from __future__ import annotations

import pathlib
import threading
from typing import Any, Dict, List, Optional

import yaml
from agent_card import credentials as cred
from db.agents import TeamAgent

from team import keys, log

CARDS = pathlib.Path(__file__).resolve().parent / "cards"
ROOT_ID = "studio"
TOOLS = {  # every tool there is, in plain words. There is none for publishing.
    "job.run": "start and order the steps of a job",
    "model.chat": "ask the model set for it in models.yaml",
    "web.search": "search OpenAlex, arXiv, Wikipedia and Hacker News",
    "source.read": "read the article or text the job is about",
    "profile.read": "read the writer's profile, only what its job needs",
    "draft.write": "save a draft in the job's folder",
    "qa.check": "run the checks",
    "qa.fix": "repair small faults that rules can repair",
    "queue.add": "put a finished text in the approval queue, when you press the button",
    "clips.read": "read the clip log",
    "library.read": "search the library, without its private, held and refused items",
}
_LOCK = threading.RLock()


class NotAllowed(PermissionError):
    pass


def definitions(folder: pathlib.Path = CARDS) -> Dict[str, Dict[str, Any]]:
    """The cards in Git, parents before children. Raises ValueError for a card that names an unknown tool or parent."""
    raw = {}
    for f in sorted(folder.glob("*.yaml")):
        d = yaml.safe_load(f.read_text(encoding="utf-8"))
        if f.stem != d["agent_id"]:
            raise ValueError(f"{f.name} holds the card of {d['agent_id']}")
        unknown = set(d["tools"]) - set(TOOLS)
        if unknown:
            raise ValueError(f"{f.name} names a tool that does not exist: {', '.join(sorted(unknown))}")
        raw[d["agent_id"]] = d
    out: Dict[str, Dict[str, Any]] = {}
    while len(out) < len(raw):
        ready = [k for k, d in raw.items() if k not in out and (d["parent"] == ROOT_ID or d["parent"] in out)]
        if not ready:
            raise ValueError("cards whose parent does not exist: " + ", ".join(k for k in raw if k not in out))
        out.update({k: raw[k] for k in ready})
    return out


SCHEMA_VERSION = "1.0"


def _card(d: Dict[str, Any], ident, tools: List[str]) -> Dict[str, Any]:
    """The card as stored and signed. What an agent may do is `tools`; models.yaml says which model runs its job."""
    return {"schema_version": SCHEMA_VERSION, "agent_id": d["agent_id"], "role": d["role"], "display_name": d["display_name"],
            "role_description": d["role_description"], "system_prompt_template": d.get("prompt") or "", "tools": tools,
            "model": {"routing": "models.yaml", "job": d.get("model_job")},
            "did": {"method": "did:key", "id": ident.did, "public_key_multibase": ident.public_key_multibase, "deterministic": False},
            "version": str(d["version"]), "input_contract": d.get("input_contract"), "output_contract": d.get("output_contract"),
            "parent": d["parent"]}


def _active(s, agent_id: str) -> Optional[TeamAgent]:
    return s.query(TeamAgent).filter_by(agent_id=agent_id, status="active").first()


def _identity(s, agent_id: str):
    """The stored identity, or a new one when there is none or its key file is missing or wrong."""
    row = _active(s, agent_id)
    if row:
        try:
            return keys.load(row.did), row
        except (FileNotFoundError, ValueError):
            row.status = "replaced"
            s.flush()
            return keys.create(agent_id), row
    return keys.create(agent_id), None


def ensure(session_factory, folder: pathlib.Path = CARDS) -> Dict[str, str]:
    """Make sure every card has an identity and an up-to-date credential. Safe to call again. Returns agent_id -> did."""
    defs = definitions(folder)
    with _LOCK, session_factory() as s:
        notes = []
        root, old = _identity(s, ROOT_ID)
        row = _active(s, ROOT_ID)
        if row is None:
            s.add(TeamAgent(agent_id=ROOT_ID, did=root.did, role="stands for this installation", version="1", replaces_did=old.did if old else None,
                            card={"agent_id": ROOT_ID, "display_name": "This studio", "role": "stands for this installation",
                                  "role_description": "The root of trust. It vouches for the orchestrator and signs the end of the log. It runs no tasks.",
                                  "tools": list(TOOLS), "version": "1", "did": {"id": root.did}}))
            notes.append((root, "identity_created" if old is None else "identity_replaced", root.did, {"replaces": old.did if old else None}))
        idents, tools_of = {ROOT_ID: root}, {ROOT_ID: list(TOOLS)}
        for agent_id, d in defs.items():
            ident, before = _identity(s, agent_id)
            parent = idents[d["parent"]]
            tools = cred.attenuate(d["tools"], tools_of[d["parent"]])
            card = _card(d, ident, tools)
            idents[agent_id], tools_of[agent_id] = ident, tools
            row = _active(s, agent_id)
            same = row is not None and row.card == card and row.parent_did == parent.did and cred.verify(row.credential or {})
            if same:
                continue
            credential = cred.issue(parent, ident.did, {
                "agentId": agent_id, "role": d["role"], "version": str(d["version"]), "tools": tools,
                "toolsRefused": [t for t in d["tools"] if t not in tools], "cardSha256": cred.sha256(card)})
            if row is None:
                row = TeamAgent(agent_id=agent_id, did=ident.did, role=d["role"], version=str(d["version"]), card=card,
                                replaces_did=before.did if before else None)
                s.add(row)
                notes.append((parent, "agent_created" if before is None else "agent_replaced", ident.did,
                              {"agent": agent_id, "replaces": before.did if before else None, "card": cred.sha256(card)}))
            else:
                notes.append((parent, "card_changed", ident.did, {"agent": agent_id, "version": str(d["version"]), "card": cred.sha256(card)}))
            row.role, row.version, row.card, row.credential, row.parent_did = d["role"], str(d["version"]), card, credential, parent.did
        for row in s.query(TeamAgent).filter_by(status="active").all():
            if row.agent_id != ROOT_ID and row.agent_id not in defs:
                row.status = "retired"
                notes.append((root, "agent_retired", row.did, {"agent": row.agent_id}))
        s.commit()
    by_did = {i.did: a for a, i in idents.items()}
    for ident, action, subject, data in notes:
        log.add(session_factory, by_did[ident.did], ident, action, subject, data)
    return {a: i.did for a, i in idents.items()}


def problems(session_factory) -> List[str]:
    """Everything wrong with the identities: signatures, the chain up to the studio, tools a parent does not hold, key files."""
    out = []
    with session_factory() as s:
        rows = {r.did: r for r in s.query(TeamAgent).filter_by(status="active").all()}
        for r in rows.values():
            if not keys.safe(r.did):
                out.append(f"{r.agent_id}: its key file is missing or readable by others")
            if r.agent_id == ROOT_ID:
                continue
            out += [f"{r.agent_id}: {m}" for m in _credential_faults(r, rows)]
    return out


def _credential_faults(r: TeamAgent, rows: Dict[str, TeamAgent]) -> List[str]:
    c = r.credential or {}
    if not cred.verify(c):
        return ["its credential is not signed correctly"]
    sub, bad = c["credentialSubject"], []
    parent = rows.get(c["issuer"])
    if parent is None or c["issuer"] != r.parent_did:
        bad.append("nobody active vouches for it")
    elif set(sub["tools"]) - set(parent.card.get("tools") or []):
        bad.append("it holds a tool its parent does not")
    if sub["id"] != r.did or sub["cardSha256"] != cred.sha256(r.card):
        bad.append("its card was changed without a new credential")
    return bad


class Toolbox:
    """What one agent may use during one job. `use(tool)` raises NotAllowed unless the agent's checked credential lists the tool."""

    def __init__(self, session_factory, agent_id: str):
        self.sf, self.agent_id = session_factory, agent_id
        with session_factory() as s:
            rows = {r.did: r for r in s.query(TeamAgent).filter_by(status="active").all()}
            me = next((r for r in rows.values() if r.agent_id == agent_id), None)
            if me is None:
                raise NotAllowed(f"there is no agent called {agent_id}")
            chain = me  # every link up to the studio is checked, not only the last one
            while chain.agent_id != ROOT_ID:
                faults = _credential_faults(chain, rows)
                if faults:
                    raise NotAllowed(f"{chain.agent_id}: {faults[0]}")
                chain = rows[chain.parent_did]
            self.card, self.did = dict(me.card), me.did
            self.tools = list(me.credential["credentialSubject"]["tools"]) if me.credential else list(me.card["tools"])
        self.identity = keys.load(self.did)

    def use(self, tool: str) -> None:
        if tool not in self.tools:
            self.note("tool_refused", tool, {})
            raise NotAllowed(f"{self.card['display_name']} may not use {tool}")

    def note(self, action: str, subject: Optional[str], data: Dict[str, Any]) -> None:
        log.add(self.sf, self.agent_id, self.identity, action, subject, data)

    @property
    def prompt(self) -> str:
        return self.card["system_prompt_template"]

    @property
    def model_job(self) -> str:
        return self.card["model"]["job"]


def lineage(session_factory) -> List[Dict[str, Any]]:
    with session_factory() as s:
        return [{"agent_id": r.agent_id, "did": r.did, "parent_did": r.parent_did, "replaces": r.replaces_did, "status": r.status,
                 "version": r.version, "since": r.created_at.isoformat() if r.created_at else None}
                for r in s.query(TeamAgent).order_by(TeamAgent.created_at).all()]
