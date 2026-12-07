from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def canonical_json(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def hmac_hex(secret: bytes, body: bytes) -> str:
    return hmac.new(secret, body, hashlib.sha256).hexdigest()


def commitment_preimage(
    *,
    agent_id: str,
    base_commit: str,
    fix_commit: str,
    diff_sha256: str,
    decl_id: str,
    p: Optional[float],
    nonce: str,
) -> bytes:
    """Bytes that are hashed to form the commit-phase commitment.

    p and nonce stay hidden until reveal. The public declaration fields are
    bound in so a reveal cannot be reused for a different fix.
    """
    return canonical_json({
        "agent_id": agent_id,
        "base_commit": base_commit,
        "fix_commit": fix_commit,
        "diff_sha256": diff_sha256,
        "decl_id": decl_id,
        "p": p,
        "nonce": nonce,
    })


def make_commitment(**kwargs) -> str:
    return hashlib.sha256(commitment_preimage(**kwargs)).hexdigest()


@dataclass
class Declaration:
    """Public commit-phase record. Does not carry p or nonce."""

    agent_id: str
    base_commit: str
    fix_commit: str
    diff_sha256: str
    commitment: str
    timestamp: str = field(default_factory=utcnow)
    decl_id: str = field(default_factory=lambda: uuid.uuid4().hex[:16])
    signature: str = ""

    def public_dict(self) -> dict:
        return {
            "agent_id": self.agent_id,
            "base_commit": self.base_commit,
            "fix_commit": self.fix_commit,
            "diff_sha256": self.diff_sha256,
            "commitment": self.commitment,
            "timestamp": self.timestamp,
            "decl_id": self.decl_id,
            "signature": self.signature,
        }

    def canonical(self) -> bytes:
        d = self.public_dict()
        d.pop("signature", None)
        return canonical_json(d)

    def sign(self, secret: bytes) -> None:
        self.signature = hmac_hex(secret, self.canonical())

    def verify(self, secret: bytes) -> bool:
        if not self.signature:
            return False
        return hmac.compare_digest(self.signature, hmac_hex(secret, self.canonical()))

    @classmethod
    def from_payload(cls, payload: dict) -> "Declaration":
        keys = {
            "agent_id", "base_commit", "fix_commit", "diff_sha256",
            "commitment", "timestamp", "decl_id", "signature",
        }
        return cls(**{k: v for k, v in payload.items() if k in keys})


def validate_p(p: Optional[float]) -> None:
    if p is not None and not (0.0 <= p <= 1.0):
        raise ValueError(f"p must be in [0,1] or None, got {p}")


@dataclass
class Reveal:
    """Reveal-phase record: publishes p and nonce, checked against the commitment."""

    decl_id: str
    p: Optional[float]
    nonce: str
    timestamp: str = field(default_factory=utcnow)
    signature: str = ""

    def canonical(self) -> bytes:
        d = asdict(self)
        d.pop("signature", None)
        return canonical_json(d)

    def sign(self, secret: bytes) -> None:
        self.signature = hmac_hex(secret, self.canonical())

    def verify(self, secret: bytes) -> bool:
        if not self.signature:
            return False
        return hmac.compare_digest(self.signature, hmac_hex(secret, self.canonical()))

    def matches_declaration(self, decl: Declaration) -> bool:
        expected = make_commitment(
            agent_id=decl.agent_id,
            base_commit=decl.base_commit,
            fix_commit=decl.fix_commit,
            diff_sha256=decl.diff_sha256,
            decl_id=decl.decl_id,
            p=self.p,
            nonce=self.nonce,
        )
        return hmac.compare_digest(expected, decl.commitment)

    @classmethod
    def from_payload(cls, payload: dict) -> "Reveal":
        keys = {"decl_id", "p", "nonce", "timestamp", "signature"}
        return cls(**{k: v for k, v in payload.items() if k in keys})


@dataclass
class Seal:
    """Local 0600 envelope of hidden p+nonce. Never written to the ledger."""

    decl_id: str
    p: Optional[float]
    nonce: str
    commitment: str
