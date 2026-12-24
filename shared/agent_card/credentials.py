"""Signed statements of one agent about another, in the shape of a W3C verifiable credential.

The proof covers the canonical JSON of the credential without its proof (sorted keys, no spaces). That is simpler than the
W3C proof suites, so the proof type is our own name and no outside verifier is claimed to accept it.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from typing import Any, Dict, Iterable, List

from .did_key import AgentIdentity, _b58decode, _b58encode, verify_signature

PROOF_TYPE = "FarocastEd25519JcsLike2026"


def canonical(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sha256(obj: Any) -> str:
    return hashlib.sha256(obj if isinstance(obj, bytes) else canonical(obj)).hexdigest()


def attenuate(requested: Iterable[str], held: Iterable[str]) -> List[str]:
    """What a child may have: only tools it asks for and its parent holds, in the order asked."""
    have = set(held)
    return [t for t in dict.fromkeys(requested) if t in have]


def issue(issuer: AgentIdentity, subject_did: str, claims: Dict[str, Any], kind: str = "AgentCredential") -> Dict[str, Any]:
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    body = {"@context": ["https://www.w3.org/ns/credentials/v2"], "type": ["VerifiableCredential", kind],
            "issuer": issuer.did, "validFrom": now, "credentialSubject": {"id": subject_did, **claims}}
    proof = {"type": PROOF_TYPE, "created": now, "verificationMethod": f"{issuer.did}#{issuer.public_key_multibase}",
             "proofPurpose": "assertionMethod", "proofValue": "z" + _b58encode(issuer.sign(canonical(body)))}
    return {**body, "proof": proof}


def verify(credential: Dict[str, Any]) -> bool:
    """The signature fits the text and the issuer named in it."""
    try:
        body = {k: v for k, v in credential.items() if k != "proof"}
        value = credential["proof"]["proofValue"]
        return value.startswith("z") and verify_signature(body["issuer"], canonical(body), _b58decode(value[1:]))
    except (KeyError, TypeError, ValueError, AttributeError):
        return False
