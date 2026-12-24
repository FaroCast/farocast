"""Private keys of the agents: one file each in the data folder, folder 700, file 600, never in Git and never logged."""
from __future__ import annotations

import os
import pathlib
import stat

from agent_card import AgentIdentity


def keys_dir() -> pathlib.Path:
    import cf_config
    d = pathlib.Path(cf_config.cf_home()) / "agents" / "keys"
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d.parent, 0o700)
    os.chmod(d, 0o700)
    return d


def _file(did: str) -> pathlib.Path:
    return keys_dir() / f"{did.rsplit(':', 1)[-1]}.key"


def create(agent_id: str) -> AgentIdentity:
    ident = AgentIdentity.generate_random(agent_id)
    fd = os.open(_file(ident.did), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(ident.private_bytes())
        f.flush()
        os.fsync(f.fileno())
    return ident


def load(did: str) -> AgentIdentity:
    """Raises FileNotFoundError when the key is gone and ValueError when the file is not the key of this DID."""
    f = _file(did)
    ident = AgentIdentity.from_private_bytes(f.read_bytes())
    if ident.did != did:
        raise ValueError(f"the key file for {did[:24]} holds another key")
    if stat.S_IMODE(f.stat().st_mode) != 0o600:
        os.chmod(f, 0o600)
    return ident


def safe(did: str) -> bool:
    f = _file(did)
    return f.exists() and stat.S_IMODE(f.stat().st_mode) == 0o600
