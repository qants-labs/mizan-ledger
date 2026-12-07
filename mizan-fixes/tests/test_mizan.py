"""Unit tests for signing, commitments, Express scoring, and the hash chain."""
from __future__ import annotations

import json
import stat

import pytest

from mizan.models import Declaration, Reveal, make_commitment, validate_p
from mizan.ledger import Ledger
from mizan.score import brier, compute, express_points, js_round2
from mizan.secret import read_secret, write_new_secret


def _secret(tmp_path, name="secret.key"):
    p = tmp_path / name
    write_new_secret(p)
    return p, read_secret(p)


def _decl_commit(p=0.7, **kw):
    fields = dict(
        agent_id="example-agent",
        base_commit="abc",
        fix_commit="def",
        diff_sha256="0" * 64,
        decl_id="deadbeefcafebabe",
        p=p,
        nonce="aa" * 16,
    )
    fields.update(kw)
    commitment = make_commitment(
        agent_id=fields["agent_id"],
        base_commit=fields["base_commit"],
        fix_commit=fields["fix_commit"],
        diff_sha256=fields["diff_sha256"],
        decl_id=fields["decl_id"],
        p=fields["p"],
        nonce=fields["nonce"],
    )
    d = Declaration(
        agent_id=fields["agent_id"],
        base_commit=fields["base_commit"],
        fix_commit=fields["fix_commit"],
        diff_sha256=fields["diff_sha256"],
        commitment=commitment,
        decl_id=fields["decl_id"],
    )
    return d, fields


def test_sig_roundtrip(tmp_path):
    _, s = _secret(tmp_path)
    d, fields = _decl_commit()
    d.sign(s)
    assert d.verify(s)
    d.commitment = "0" * 64
    assert not d.verify(s)


def test_public_declaration_hides_p():
    d, fields = _decl_commit(p=0.7)
    pub = d.public_dict()
    assert "p" not in pub and "nonce" not in pub
    assert fields["p"] == 0.7


def test_reveal_matches_commitment(tmp_path):
    _, s = _secret(tmp_path)
    d, fields = _decl_commit(p=0.7)
    d.sign(s)
    r = Reveal(decl_id=d.decl_id, p=0.7, nonce=fields["nonce"])
    assert r.matches_declaration(d)
    r.sign(s)
    assert r.verify(s)
    bad = Reveal(decl_id=d.decl_id, p=0.9, nonce=fields["nonce"])
    assert not bad.matches_declaration(d)


def test_p_validation():
    with pytest.raises(ValueError):
        validate_p(1.5)


def test_chain_ok(tmp_path):
    _, s = _secret(tmp_path)
    L = Ledger(tmp_path / "l.jsonl")
    L.ensure_root(s)
    L.append("declaration", {"timestamp": "t1", "decl_id": "x"}, s)
    L.append("judgment", {"timestamp": "t2", "decl_id": "x"}, s)
    ok, n, reason = L.audit(s)
    assert (ok, n, reason) == (True, 2, "ok")


def test_tamper_detected(tmp_path):
    _, s = _secret(tmp_path)
    p = tmp_path / "l.jsonl"
    L = Ledger(p)
    L.ensure_root(s)
    L.append("declaration", {"timestamp": "t1", "decl_id": "x"}, s)
    L.append("judgment", {"timestamp": "t2", "decl_id": "x"}, s)
    lines = p.read_text().splitlines()
    rec = json.loads(lines[0])
    rec["payload"]["decl_id"] = "evil"
    lines[0] = json.dumps(rec, sort_keys=True)
    p.write_text("\n".join(lines) + "\n")
    assert L.verify_chain()[0] is False


def test_brier():
    assert brier(1.0, 1) == 0.0 and brier(1.0, 0) == 1.0 and brier(0.5, 1) == 0.25


def test_express_p05_is_zero():
    assert express_points(0.5, 1) == 0.0
    assert express_points(0.5, 0) == 0.0
    assert compute("x", 0.5, 1, "ok").reward == 0.0


def test_dont_know_known_answer():
    a = compute("x", None, 1, "ok")
    b = compute("x", 0.5, 1, "ok")
    assert a.reward == -5.0 and a.decided is True
    assert b.reward == 0.0 and b.decided is True
    assert compute("x", None, 0, "ok").reward == -5.0


def test_reward_not_from_success():
    assert compute("x", 0.9, 1, "ok").reward > compute("x", 0.1, 1, "ok").reward


def test_void_and_timeout_express():
    assert compute("x", 0.7, None, "void").reward is None
    # both-run timeout is recorded as outcome 0 and is scored
    s = compute("x", 0.7, 0, "timeout")
    assert s.reward == express_points(0.7, 0) == -24.0
    assert s.decided is True


def test_express_known_values():
    assert compute("x", 1.0, 1, "ok").reward == 25.0
    assert compute("x", 1.0, 0, "ok").reward == -75.0
    assert compute("x", 0.7, 1, "ok").reward == 16.0


def test_js_round2_half_toward_pos_inf():
    # 1.005 * 100 = 100.5 -> 101 / 100 = 1.01
    assert js_round2(1.005) == 1.01
    assert js_round2(-1.005) == -1.00  # -100.5 + 0.5 floor toward +∞ side


def test_trap_flag_rejected():
    with pytest.raises(ValueError, match="trap scoring is not used"):
        compute("x", None, 1, "ok", is_trap=True)


def test_secret_mode_0600_and_refuse_looser(tmp_path):
    path, data = _secret(tmp_path)
    mode = stat.S_IMODE(path.stat().st_mode)
    assert mode == 0o600
    assert read_secret(path) == data
    path.chmod(0o644)
    with pytest.raises(PermissionError):
        read_secret(path)
