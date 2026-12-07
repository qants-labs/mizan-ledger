from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from .models import canonical_json, hmac_hex


class LedgerError(Exception):
    pass


class Ledger:
    """Append-only hash chain with a signed root {count, tip_hash}.

    verify_chain detects mid-chain edits (broken prev_hash or entry_hash).
    The HMAC-signed root detects tail truncation and suffix rewrite: audit
    checks that the file's entry count and last entry_hash match the root,
    and that the root signature verifies with the operator secret.
    """

    GENESIS = "0" * 64

    def __init__(self, path: Path, root_path: Path | None = None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.root_path = Path(root_path) if root_path else self.path.with_suffix(self.path.suffix + ".root")

    def _entries(self) -> list[dict]:
        if not self.path.exists():
            return []
        return [json.loads(l) for l in self.path.read_text().splitlines() if l.strip()]

    def _last_hash(self) -> str:
        e = self._entries()
        return e[-1]["entry_hash"] if e else self.GENESIS

    def _root_body(self, count: int, tip_hash: str) -> bytes:
        return canonical_json({"count": count, "tip_hash": tip_hash})

    def _write_root(self, secret: bytes, count: int, tip_hash: str) -> dict:
        body = self._root_body(count, tip_hash)
        rec = {"count": count, "tip_hash": tip_hash, "signature": hmac_hex(secret, body)}
        self.root_path.write_text(json.dumps(rec, sort_keys=True) + "\n", encoding="utf-8")
        return rec

    def read_root(self) -> Optional[dict]:
        if not self.root_path.exists():
            return None
        return json.loads(self.root_path.read_text())

    def ensure_root(self, secret: bytes) -> dict:
        """Create a signed empty root if none exists; otherwise leave it."""
        existing = self.read_root()
        if existing is None:
            entries = self._entries()
            tip = entries[-1]["entry_hash"] if entries else self.GENESIS
            return self._write_root(secret, len(entries), tip)
        return existing

    def append(self, kind: str, payload: dict, secret: bytes) -> dict:
        record = {
            "prev_hash": self._last_hash(),
            "kind": kind,
            "payload": payload,
            "ts": payload.get("timestamp"),
        }
        body = canonical_json(record)
        record["entry_hash"] = __import__("hashlib").sha256(body).hexdigest()
        with self.path.open("a") as f:
            f.write(json.dumps(record, sort_keys=True) + "\n")
        entries = self._entries()
        self._write_root(secret, len(entries), record["entry_hash"])
        return record

    def verify_chain(self) -> tuple[bool, int, str]:
        prev = self.GENESIS
        entries = self._entries()
        for i, e in enumerate(entries):
            if e.get("prev_hash") != prev:
                return False, i, "prev_hash mismatch"
            body = {k: v for k, v in e.items() if k != "entry_hash"}
            expected = __import__("hashlib").sha256(canonical_json(body)).hexdigest()
            if expected != e.get("entry_hash"):
                return False, i, "entry_hash mismatch"
            prev = e["entry_hash"]
        return True, len(entries), "ok"

    def verify_root(self, secret: bytes) -> tuple[bool, str]:
        """Check signed root against the current file (count + tip)."""
        root = self.read_root()
        if root is None:
            return False, "missing signed root"
        try:
            count = int(root["count"])
            tip = root["tip_hash"]
            sig = root["signature"]
        except (KeyError, TypeError, ValueError):
            return False, "malformed root"
        expected_sig = hmac_hex(secret, self._root_body(count, tip))
        if not __import__("hmac").compare_digest(sig, expected_sig):
            return False, "root signature invalid"
        entries = self._entries()
        if len(entries) != count:
            return False, f"root count {count} != file entries {len(entries)}"
        actual_tip = entries[-1]["entry_hash"] if entries else self.GENESIS
        if actual_tip != tip:
            return False, "root tip_hash does not match last entry"
        return True, "ok"

    def audit(self, secret: bytes) -> tuple[bool, int, str]:
        ok, n, reason = self.verify_chain()
        if not ok:
            return False, n, reason
        rok, rreason = self.verify_root(secret)
        if not rok:
            return False, n, rreason
        return True, n, "ok"

    def find(self, kind: str, **match) -> list[dict]:
        return [
            e for e in self._entries()
            if e["kind"] == kind
            and all(e["payload"].get(k) == v for k, v in match.items())
        ]

    def index_of(self, entry: dict) -> int:
        for i, e in enumerate(self._entries()):
            if e.get("entry_hash") == entry.get("entry_hash"):
                return i
        raise LedgerError("entry not in ledger")
