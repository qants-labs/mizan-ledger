import json

from mizan.ledger import Ledger
from mizan.secret import read_secret, write_new_secret


def _L(tmp_path):
    sp = tmp_path / "s.key"
    write_new_secret(sp)
    s = read_secret(sp)
    L = Ledger(tmp_path / "l.jsonl")
    L.ensure_root(s)
    return L, s


def test_tail_truncation_detected(tmp_path):
    L, s = _L(tmp_path)
    L.append("declaration", {"timestamp": "t1", "decl_id": "x"}, s)
    L.append("judgment", {"timestamp": "t2", "decl_id": "x"}, s)
    L.append("score", {"timestamp": "t3", "decl_id": "x", "brier": 0.1, "decided": True}, s)
    assert L.audit(s)[0] is True
    lines = L.path.read_text().splitlines()
    L.path.write_text("\n".join(lines[:1]) + "\n")
    ok, n, reason = L.audit(s)
    assert ok is False
    assert "count" in reason or "tip" in reason


def test_suffix_rewrite_detected(tmp_path):
    L, s = _L(tmp_path)
    L.append("declaration", {"timestamp": "t1", "decl_id": "x"}, s)
    L.append("judgment", {"timestamp": "t2", "decl_id": "x"}, s)
    # keep the signed root from the 2-entry state, then truncate the file
    # and append a new tail without updating the stored root first: we simulate
    # an attacker who rewrites the file and tries to append using a *copy*
    # of the ledger object but then we restore the old root.
    root_before = L.root_path.read_text()
    lines = L.path.read_text().splitlines()
    L.path.write_text(lines[0] + "\n")
    # attacker rebuilds a valid chain suffix; if they also have no secret they
    # cannot refresh the root. overwrite root with the pre-attack snapshot
    # *after* a naive append that would otherwise refresh it? We write a new
    # valid second entry with a recomputed hash, then restore the old root.
    from mizan.models import canonical_json
    import hashlib
    rec = {
        "prev_hash": json.loads(lines[0])["entry_hash"],
        "kind": "judgment",
        "payload": {"timestamp": "evil", "decl_id": "x"},
        "ts": "evil",
    }
    rec["entry_hash"] = hashlib.sha256(canonical_json(rec)).hexdigest()
    L.path.write_text(lines[0] + "\n" + json.dumps(rec, sort_keys=True) + "\n")
    L.root_path.write_text(root_before)
    # chain itself still verifies; root tip/count or tip hash will not match
    assert L.verify_chain()[0] is True
    ok, n, reason = L.audit(s)
    assert ok is False
    assert "tip" in reason or "count" in reason or "signature" in reason


def test_forged_root_without_secret(tmp_path):
    L, s = _L(tmp_path)
    L.append("declaration", {"timestamp": "t1", "decl_id": "x"}, s)
    L.append("judgment", {"timestamp": "t2", "decl_id": "x"}, s)
    # truncate and write a root that claims the shorter tip, but with a bad sig
    lines = L.path.read_text().splitlines()
    first = json.loads(lines[0])
    L.path.write_text(lines[0] + "\n")
    L.root_path.write_text(json.dumps({
        "count": 1,
        "tip_hash": first["entry_hash"],
        "signature": "00" * 32,
    }) + "\n")
    ok, n, reason = L.audit(s)
    assert ok is False
    assert "signature" in reason
