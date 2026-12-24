"""Identities of the agents: did:key (did_key.py) and signed statements of one agent about another (credentials.py)."""
from .did_key import AgentIdentity, verify_signature

__all__ = ["AgentIdentity", "verify_signature"]
