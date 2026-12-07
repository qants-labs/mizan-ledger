from __future__ import annotations

import argparse
import hashlib
import json
import sys
import uuid
from dataclasses import asdict
from pathlib import Path

from .judge import JudgeError, judge
from .ledger import Ledger
from .models import Declaration, Reveal, Seal, make_commitment, utcnow, validate_p
from .score import compute
from .secret import read_secret, write_new_secret
from .verify import DEFAULT_PROTECTED, parse_diff_paths, touches_protected


def _secret(path: Path) -> bytes:
    return read_secret(Path(path))


def _ledger(a) -> Ledger:
    return Ledger(Path(a.ledger), Path(a.root) if getattr(a, "root", None) else None)


def _seal_path(ledger: Path, decl_id: str) -> Path:
    return Path(ledger).parent / "seals" / f"{decl_id}.json"


def _write_seal(ledger: Path, seal: Seal) -> Path:
    path = _seal_path(ledger, seal.decl_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    import os
    flags = os.O_CREAT | os.O_TRUNC | os.O_WRONLY
    fd = os.open(str(path), flags, 0o600)
    try:
        os.fchmod(fd, 0o600)
        os.write(fd, json.dumps(asdict(seal), sort_keys=True).encode())
    finally:
        os.close(fd)
    return path


def _read_seal(ledger: Path, decl_id: str) -> Seal | None:
    path = _seal_path(ledger, decl_id)
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    return Seal(**{k: data[k] for k in ("decl_id", "p", "nonce", "commitment")})


def _require_audit(L: Ledger, secret: bytes) -> tuple[bool, int, str]:
    return L.audit(secret)


def _load_decl(L: Ledger, decl_id: str, secret: bytes) -> Declaration:
    decls = L.find("declaration", decl_id=decl_id)
    if not decls:
        raise SystemExit("no such declaration")
    d = Declaration.from_payload(decls[0]["payload"])
    if not d.verify(secret):
        raise SystemExit("declaration signature invalid")
    return d


def _load_reveal(L: Ledger, decl_id: str, secret: bytes, decl: Declaration) -> tuple[Reveal, dict]:
    reveals = L.find("reveal", decl_id=decl_id)
    if not reveals:
        raise SystemExit("no reveal for this declaration (judge requires a prior valid reveal)")
    rec = reveals[0]
    r = Reveal.from_payload(rec["payload"])
    if not r.verify(secret):
        raise SystemExit("reveal signature invalid")
    if not r.matches_declaration(decl):
        raise SystemExit("reveal does not match declaration commitment")
    # ordering: reveal after declaration
    decl_rec = L.find("declaration", decl_id=decl_id)[0]
    if L.index_of(rec) <= L.index_of(decl_rec):
        raise SystemExit("reveal is not after declaration in the ledger")
    return r, rec


def cmd_init(a):
    L = _ledger(a)
    secret_path = Path(a.secret)
    if not secret_path.exists():
        write_new_secret(secret_path)
        print(f"generated secret at {a.secret}", file=sys.stderr)
    secret = _secret(secret_path)
    L.ensure_root(secret)
    ok, n, reason = L.audit(secret)
    print(json.dumps({"ledger": a.ledger, "entries": n, "chain_ok": ok, "reason": reason}))
    return 0 if ok else 1


def cmd_declare(a):
    secret = _secret(Path(a.secret))
    L = _ledger(a)
    ok, n, reason = L.audit(secret)
    if not ok:
        print(f"ledger audit failed: {reason}", file=sys.stderr)
        return 1

    diff_bytes = Path(a.diff).read_bytes()
    try:
        paths = parse_diff_paths(diff_bytes.decode("utf-8", "replace"))
    except Exception as e:
        print(f"could not parse diff: {e}", file=sys.stderr)
        return 2
    hits = touches_protected(paths, a.protected if a.protected else None)
    if hits:
        print(f"REJECTED: diff touches protected paths: {hits}", file=sys.stderr)
        return 2

    p = None if a.dont_know else a.p
    try:
        validate_p(p)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2

    decl_id = uuid.uuid4().hex[:16]
    nonce = uuid.uuid4().hex
    commitment = make_commitment(
        agent_id=a.agent,
        base_commit=a.base,
        fix_commit=a.fix,
        diff_sha256=hashlib.sha256(diff_bytes).hexdigest(),
        decl_id=decl_id,
        p=p,
        nonce=nonce,
    )
    d = Declaration(
        agent_id=a.agent,
        base_commit=a.base,
        fix_commit=a.fix,
        diff_sha256=hashlib.sha256(diff_bytes).hexdigest(),
        commitment=commitment,
        decl_id=decl_id,
    )
    d.sign(secret)
    rec = L.append("declaration", d.public_dict(), secret)
    seal = Seal(decl_id=d.decl_id, p=p, nonce=nonce, commitment=commitment)
    seal_path = _write_seal(Path(a.ledger), seal)
    print(json.dumps({
        "decl_id": d.decl_id,
        "commitment": d.commitment,
        "diff_sha256": d.diff_sha256,
        "signature": d.signature,
        "ledger_hash": rec["entry_hash"],
        "seal": str(seal_path),
    }, indent=2))
    return 0


def cmd_reveal(a):
    secret = _secret(Path(a.secret))
    L = _ledger(a)
    ok, n, reason = L.audit(secret)
    if not ok:
        print(f"ledger audit failed: {reason}", file=sys.stderr)
        return 1
    if L.find("reveal", decl_id=a.decl_id):
        print("reveal already recorded for this declaration", file=sys.stderr)
        return 2
    decls = L.find("declaration", decl_id=a.decl_id)
    if not decls:
        print("no such declaration", file=sys.stderr)
        return 2
    d = Declaration.from_payload(decls[0]["payload"])
    if not d.verify(secret):
        print("declaration signature invalid", file=sys.stderr)
        return 3

    seal = _read_seal(Path(a.ledger), a.decl_id)
    if a.dont_know:
        p = None
    elif a.p is not None:
        p = a.p
    elif seal is not None:
        p = seal.p
    else:
        print("need --p / --dont-know or a local seal file from declare", file=sys.stderr)
        return 2
    nonce = a.nonce or (seal.nonce if seal else None)
    if not nonce:
        print("need --nonce or a local seal file from declare", file=sys.stderr)
        return 2
    try:
        validate_p(p)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2

    r = Reveal(decl_id=a.decl_id, p=p, nonce=nonce)
    if not r.matches_declaration(d):
        print("p/nonce do not match the declaration commitment", file=sys.stderr)
        return 3
    r.sign(secret)
    rec = L.append("reveal", asdict(r), secret)
    print(json.dumps({
        "decl_id": r.decl_id,
        "p": r.p,
        "ledger_hash": rec["entry_hash"],
        "commitment_ok": True,
    }, indent=2))
    return 0


def cmd_judge(a):
    secret = _secret(Path(a.secret))
    L = _ledger(a)
    ok, n, reason = L.audit(secret)
    if not ok:
        print(f"ledger audit failed: {reason}", file=sys.stderr)
        return 1
    if L.find("judgment", decl_id=a.decl_id):
        print("judgment already recorded for this declaration", file=sys.stderr)
        return 2
    try:
        d = _load_decl(L, a.decl_id, secret)
        r, _ = _load_reveal(L, a.decl_id, secret, d)
    except SystemExit as e:
        print(str(e), file=sys.stderr)
        return 2 if "signature" not in str(e) else 3

    f2p = [t.strip() for t in a.f2p.split(",") if t.strip()]
    p2p = [t.strip() for t in a.p2p.split(",") if t.strip()]
    try:
        j = judge(
            a.decl_id, Path(a.repo), f2p, p2p,
            base_commit=d.base_commit, fix_commit=d.fix_commit,
            declared_diff_sha256=d.diff_sha256, timeout=a.timeout,
        )
    except JudgeError as e:
        print(str(e), file=sys.stderr)
        return 2
    L.append("judgment", j.to_dict(), secret)
    print(json.dumps(j.to_dict(), indent=2))
    return 0 if j.status == "ok" else 4


def cmd_score(a):
    secret = _secret(Path(a.secret))
    L = _ledger(a)
    ok, n, reason = L.audit(secret)
    if not ok:
        print(f"ledger audit failed: {reason}", file=sys.stderr)
        return 1
    if L.find("score", decl_id=a.decl_id):
        print("score already recorded for this declaration", file=sys.stderr)
        return 2
    try:
        d = _load_decl(L, a.decl_id, secret)
        r, reveal_rec = _load_reveal(L, a.decl_id, secret, d)
    except SystemExit as e:
        print(str(e), file=sys.stderr)
        return 2 if "signature" not in str(e) else 3
    judg = L.find("judgment", decl_id=a.decl_id)
    if not judg:
        print("missing judgment", file=sys.stderr)
        return 2
    # ordering: judgment after reveal
    if L.index_of(judg[0]) <= L.index_of(reveal_rec):
        print("judgment is not after reveal in the ledger", file=sys.stderr)
        return 2
    j = judg[0]["payload"]
    s = compute(a.decl_id, r.p, j.get("outcome"), j.get("status"))
    rec_payload = {
        "timestamp": utcnow(),
        "decl_id": a.decl_id,
        "brier": s.brier,
        "reward": s.reward,
        "decided": s.decided,
    }
    L.append("score", rec_payload, secret)
    print(json.dumps({
        "p": r.p,
        "outcome": j.get("outcome"),
        "status": j.get("status"),
        "brier": s.brier,
        "reward": s.reward,
        "decided": s.decided,
    }, indent=2))
    return 0


def cmd_status(a):
    secret = _secret(Path(a.secret))
    L = _ledger(a)
    ok, n, reason = L.audit(secret)
    if not ok:
        print(f"ledger audit failed: {reason}", file=sys.stderr)
        return 1
    entries = L._entries()
    # verify HMAC on declaration and reveal payloads
    for e in entries:
        if e["kind"] == "declaration":
            if not Declaration.from_payload(e["payload"]).verify(secret):
                print("declaration signature invalid", file=sys.stderr)
                return 3
        elif e["kind"] == "reveal":
            if not Reveal.from_payload(e["payload"]).verify(secret):
                print("reveal signature invalid", file=sys.stderr)
                return 3
    decided_scores = [
        e["payload"] for e in entries
        if e["kind"] == "score" and e["payload"].get("decided")
    ]
    decided = len(decided_scores)
    ready = decided >= a.threshold
    if ready:
        briers = [s["brier"] for s in decided_scores if s.get("brier") is not None]
        rewards = [s["reward"] for s in decided_scores if s.get("reward") is not None]
        mean_brier = (sum(briers) / len(briers)) if briers else None
        mean_reward = (sum(rewards) / len(rewards)) if rewards else None
        note = "evaluation ready"
    else:
        mean_brier = None
        mean_reward = None
        note = "aggregate withheld until threshold"
    print(json.dumps({
        "decided": decided,
        "threshold": a.threshold,
        "evaluation_ready": ready,
        "mean_brier": mean_brier,
        "mean_reward": mean_reward,
        "note": note,
        "entries": n,
    }, indent=2))
    return 0


def cmd_audit(a):
    secret = _secret(Path(a.secret))
    L = _ledger(a)
    ok, n, reason = L.audit(secret)
    # also verify signed declarations / reveals
    if ok:
        for e in L._entries():
            if e["kind"] == "declaration" and not Declaration.from_payload(e["payload"]).verify(secret):
                ok, reason = False, "declaration signature invalid"
                break
            if e["kind"] == "reveal" and not Reveal.from_payload(e["payload"]).verify(secret):
                ok, reason = False, "reveal signature invalid"
                break
    print(json.dumps({"ok": ok, "entries": n, "reason": reason}))
    return 0 if ok else 1


def _common_ledger(sp):
    sp.add_argument("--ledger", default=".mizan/ledger.jsonl")
    sp.add_argument("--secret", default=".mizan/secret.key")
    sp.add_argument("--root", default=None, help="signed root path (default: <ledger>.root)")


def build_parser():
    p = argparse.ArgumentParser(prog="mizan-fixes", description="Mizan Fixes v0.1.1 (private fix copy)")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("init")
    _common_ledger(sp)
    sp.set_defaults(fn=cmd_init)

    sp = sub.add_parser("declare")
    _common_ledger(sp)
    sp.add_argument("--agent", required=True)
    sp.add_argument("--base", required=True)
    sp.add_argument("--fix", required=True)
    sp.add_argument("--diff", required=True)
    g = sp.add_mutually_exclusive_group(required=True)
    g.add_argument("--p", type=float)
    g.add_argument("--dont-know", action="store_true")
    sp.add_argument("--protected", nargs="*")
    sp.set_defaults(fn=cmd_declare)

    sp = sub.add_parser("reveal")
    _common_ledger(sp)
    sp.add_argument("--decl-id", required=True)
    g = sp.add_mutually_exclusive_group(required=False)
    g.add_argument("--p", type=float)
    g.add_argument("--dont-know", action="store_true")
    sp.add_argument("--nonce")
    sp.set_defaults(fn=cmd_reveal)

    sp = sub.add_parser("judge")
    _common_ledger(sp)
    sp.add_argument("--repo", required=True)
    sp.add_argument("--decl-id", required=True)
    sp.add_argument("--f2p", required=True)
    sp.add_argument("--p2p", required=True)
    sp.add_argument("--timeout", type=float, default=120.0)
    sp.set_defaults(fn=cmd_judge)

    sp = sub.add_parser("score")
    _common_ledger(sp)
    sp.add_argument("--decl-id", required=True)
    sp.set_defaults(fn=cmd_score)

    sp = sub.add_parser("status")
    _common_ledger(sp)
    sp.add_argument("--threshold", type=int, default=50)
    sp.set_defaults(fn=cmd_status)

    sp = sub.add_parser("audit")
    _common_ledger(sp)
    sp.set_defaults(fn=cmd_audit)
    return p


def main(argv=None):
    a = build_parser().parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
