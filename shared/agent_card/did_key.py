"""Ed25519 did:key identities for the agents of the team (core/team).

cryptography's Ed25519 primitives and a small base58 encoder, so no multiformats package is needed. Free of FastAPI and
SQLAlchemy, so anything can import it.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

_B58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_MULTICODEC_ED25519_PUB = bytes([0xED, 0x01])


def _b58encode(data: bytes) -> str:
    n = int.from_bytes(data, "big")
    out = ""
    while n > 0:
        n, rem = divmod(n, 58)
        out = _B58_ALPHABET[rem] + out
    pad = len(data) - len(data.lstrip(b"\x00"))
    return ("1" * pad) + out


def _b58decode(s: str) -> bytes:
    n = 0
    for ch in s:
        n = n * 58 + _B58_ALPHABET.index(ch)
    body = n.to_bytes((n.bit_length() + 7) // 8, "big") if n > 0 else b""
    pad = len(s) - len(s.lstrip("1"))
    return (b"\x00" * pad) + body


def did_key_from_public(public_key: Ed25519PublicKey) -> tuple[str, str]:
    """Return (did, public_key_multibase) for a public key."""
    raw = public_key.public_bytes_raw()
    multicodec = _MULTICODEC_ED25519_PUB + raw
    multibase = "z" + _b58encode(multicodec)
    return f"did:key:{multibase}", multibase


def public_from_did_key(did: str) -> Ed25519PublicKey:
    """The public key inside a did:key. Raises ValueError for anything that is not an Ed25519 did:key."""
    if not did.startswith("did:key:z"):
        raise ValueError(f"not a did:key: {did[:40]}")
    raw = _b58decode(did[len("did:key:z"):])
    if len(raw) != 34 or raw[:2] != _MULTICODEC_ED25519_PUB:
        raise ValueError(f"not an Ed25519 did:key: {did[:40]}")
    return Ed25519PublicKey.from_public_bytes(raw[2:])


def verify_signature(did: str, message: bytes, signature: bytes) -> bool:
    """True when `signature` over `message` was made with the key of `did`."""
    try:
        public_from_did_key(did).verify(signature, message)
        return True
    except (InvalidSignature, ValueError):
        return False


@dataclass
class AgentIdentity:
    did: str
    public_key_multibase: str
    deterministic: bool
    _private_key: Ed25519PrivateKey = field(repr=False)

    def sign(self, message: bytes) -> bytes:
        return self._private_key.sign(message)

    @classmethod
    def generate_deterministic(cls, agent_id: str, seed: str) -> "AgentIdentity":
        """Deterministic derivation is a reproducibility property, not a
        security property: anyone who knows the seed can rebuild this key.
        Use generate_random() when impersonation-resistance actually
        matters (e.g. a production agent identity, not a dev fixture)."""
        seed32 = hashlib.sha256(f"{seed}:{agent_id}".encode("utf-8")).digest()
        private_key = Ed25519PrivateKey.from_private_bytes(seed32)
        did, multibase = did_key_from_public(private_key.public_key())
        return cls(did=did, public_key_multibase=multibase, deterministic=True, _private_key=private_key)

    @classmethod
    def generate_random(cls, agent_id: str) -> "AgentIdentity":
        private_key = Ed25519PrivateKey.generate()
        did, multibase = did_key_from_public(private_key.public_key())
        return cls(did=did, public_key_multibase=multibase, deterministic=False, _private_key=private_key)

    @classmethod
    def from_private_bytes(cls, raw: bytes) -> "AgentIdentity":
        """A stored random identity, read back from its key file."""
        private_key = Ed25519PrivateKey.from_private_bytes(raw)
        did, multibase = did_key_from_public(private_key.public_key())
        return cls(did=did, public_key_multibase=multibase, deterministic=False, _private_key=private_key)

    def private_bytes(self) -> bytes:
        """The 32 secret bytes, for the key file only (folder 700, file 600). Never log or return them."""
        return self._private_key.private_bytes_raw()
