from __future__ import annotations

import io
import json
import os
import subprocess
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from mizan.cli import main
from mizan.judge import git_diff_sha256


F2P = "tests/test_toy.py::test_f2p_sum"
P2P = "tests/test_toy.py::test_p2p_identity"


def _run(argv, cwd=None):
    out, err = io.StringIO(), io.StringIO()
    if cwd:
        old = os.getcwd()
        os.chdir(cwd)
    try:
        with redirect_stdout(out), redirect_stderr(err):
            rc = main(argv)
    finally:
        if cwd:
            os.chdir(old)
    return rc, out.getvalue(), err.getvalue()


def _git(repo: Path, *args, check=True):
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=False)
    if check and r.returncode != 0:
        raise RuntimeError(r.stderr or r.stdout)
    return r


def _init_git(repo: Path):
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "review@invalid.local")
    _git(repo, "config", "user.name", "Fix Review")
    _git(repo, "config", "commit.gpgsign", "false")


def _write_pkg(repo: Path, body: str, tests_ok_on_base_identity=True):
    (repo / "pkg").mkdir(exist_ok=True)
    (repo / "pkg" / "__init__.py").write_text(body, encoding="utf-8")
    (repo / "tests").mkdir(exist_ok=True)
    (repo / "tests" / "test_toy.py").write_text(
        "from pkg import add\n\n"
        "def test_f2p_sum():\n    assert add(1, 1) == 2\n\n"
        "def test_p2p_identity():\n    assert add(1, 0) == 1\n",
        encoding="utf-8",
    )
    (repo / "pytest.ini").write_text("[pytest]\npythonpath = .\n", encoding="utf-8")


def _repo_with_fix(tmp_path: Path, *, correct: bool) -> dict:
    repo = tmp_path / "repo"
    repo.mkdir()
    _write_pkg(repo, "def add(a, b):\n    return a  # bug in base\n")
    _init_git(repo)
    _git(repo, "add", "pkg", "tests", "pytest.ini")
    _git(repo, "commit", "-qm", "base: add returns first arg")
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    if correct:
        _write_pkg(repo, "def add(a, b):\n    return a + b\n")
    else:
        _write_pkg(repo, "def add(a, b):\n    return a - b  # still wrong\n")
    _git(repo, "add", "pkg/__init__.py")
    _git(repo, "commit", "-qm", "fix: change add")
    fix = _git(repo, "rev-parse", "HEAD").stdout.strip()
    diff_bytes, diff_sha = git_diff_sha256(repo, base, fix)
    diff_path = tmp_path / "fix.diff"
    diff_path.write_bytes(diff_bytes)
    assert diff_sha == __import__("hashlib").sha256(diff_bytes).hexdigest()
    return {
        "repo": repo,
        "base": base,
        "fix": fix,
        "diff": diff_path,
        "diff_sha": diff_sha,
        "ledger": tmp_path / "ledger.jsonl",
        "secret": tmp_path / "secret.key",
    }


def _flags(ctx):
    return ["--ledger", str(ctx["ledger"]), "--secret", str(ctx["secret"])]


def _pipeline_declare_reveal(ctx, p=0.7):
    rc, out, err = _run(["init", *_flags(ctx)])
    assert rc == 0, err
    rc, out, err = _run([
        "declare", *_flags(ctx),
        "--agent", "example-agent",
        "--base", ctx["base"],
        "--fix", ctx["fix"],
        "--diff", str(ctx["diff"]),
        "--p", str(p),
    ])
    assert rc == 0, err
    decl = json.loads(out)
    assert "p" not in decl
    rc, out, err = _run(["reveal", *_flags(ctx), "--decl-id", decl["decl_id"]])
    assert rc == 0, err
    revealed = json.loads(out)
    assert revealed["p"] == p
    return decl["decl_id"]


def test_e2e_correct_fix_outcome_1(tmp_path):
    ctx = _repo_with_fix(tmp_path, correct=True)
    decl_id = _pipeline_declare_reveal(ctx, p=0.7)
    rc, out, err = _run([
        "judge", *_flags(ctx),
        "--repo", str(ctx["repo"]),
        "--decl-id", decl_id,
        "--f2p", F2P,
        "--p2p", P2P,
    ])
    assert rc == 0, err + out
    j = json.loads(out)
    assert j["status"] == "ok"
    assert j["outcome"] == 1, j
    # plugin nodeids present
    assert j["run1"].get(F2P) == "passed" or any(v == "passed" for k, v in j["run1"].items() if "f2p" in k)
    rc, out, err = _run(["score", *_flags(ctx), "--decl-id", decl_id])
    assert rc == 0, err
    s = json.loads(out)
    assert s["outcome"] == 1
    assert s["reward"] == 16.0
    assert s["decided"] is True
    rc, out, err = _run(["audit", *_flags(ctx)])
    assert rc == 0, err
    assert json.loads(out)["ok"] is True
    # idempotent judge / score
    rc, out, err = _run([
        "judge", *_flags(ctx),
        "--repo", str(ctx["repo"]),
        "--decl-id", decl_id,
        "--f2p", F2P, "--p2p", P2P,
    ])
    assert rc == 2
    assert "already" in err
    rc, out, err = _run(["score", *_flags(ctx), "--decl-id", decl_id])
    assert rc == 2


def test_e2e_wrong_fix_outcome_0(tmp_path):
    ctx = _repo_with_fix(tmp_path, correct=False)
    decl_id = _pipeline_declare_reveal(ctx, p=0.7)
    rc, out, err = _run([
        "judge", *_flags(ctx),
        "--repo", str(ctx["repo"]),
        "--decl-id", decl_id,
        "--f2p", F2P,
        "--p2p", P2P,
    ])
    # status ok (ran), outcome 0; cli returns 0 only if status==ok
    j = json.loads(out)
    assert j["status"] == "ok", err + out
    assert j["outcome"] == 0, j
    rc, out, err = _run(["score", *_flags(ctx), "--decl-id", decl_id])
    assert rc == 0, err
    s = json.loads(out)
    assert s["outcome"] == 0
    assert s["reward"] == -24.0


def test_e2e_diff_touching_tests_rejected(tmp_path):
    ctx = _repo_with_fix(tmp_path, correct=True)
    # craft a diff that also edits a test file
    tests_py = ctx["repo"] / "tests" / "test_toy.py"
    tests_py.write_text(tests_py.read_text() + "\n# touch\n", encoding="utf-8")
    _git(ctx["repo"], "add", "tests/test_toy.py")
    _git(ctx["repo"], "commit", "-qm", "touch tests")
    bad_fix = _git(ctx["repo"], "rev-parse", "HEAD").stdout.strip()
    diff_bytes, _ = git_diff_sha256(ctx["repo"], ctx["base"], bad_fix)
    bad_diff = tmp_path / "bad.diff"
    bad_diff.write_bytes(diff_bytes)
    rc, out, err = _run(["init", *_flags(ctx)])
    assert rc == 0, err
    rc, out, err = _run([
        "declare", *_flags(ctx),
        "--agent", "example-agent",
        "--base", ctx["base"],
        "--fix", bad_fix,
        "--diff", str(bad_diff),
        "--p", "0.7",
    ])
    assert rc == 2
    assert "REJECTED" in err
    # no declaration, so no score
    if ctx["ledger"].exists():
        text = ctx["ledger"].read_text()
        assert "score" not in text
        assert '"kind": "declaration"' not in text and '"kind": "declaration"' not in text.replace(" ", "")
        # more robust: no declaration entries
        import json as _json
        kinds = [_json.loads(l)["kind"] for l in text.splitlines() if l.strip()]
        assert "declaration" not in kinds
        assert "score" not in kinds


def test_e2e_judge_refuses_without_reveal(tmp_path):
    ctx = _repo_with_fix(tmp_path, correct=True)
    rc, out, err = _run(["init", *_flags(ctx)])
    assert rc == 0, err
    rc, out, err = _run([
        "declare", *_flags(ctx),
        "--agent", "example-agent",
        "--base", ctx["base"],
        "--fix", ctx["fix"],
        "--diff", str(ctx["diff"]),
        "--p", "0.7",
    ])
    assert rc == 0, err
    decl_id = json.loads(out)["decl_id"]
    rc, out, err = _run([
        "judge", *_flags(ctx),
        "--repo", str(ctx["repo"]),
        "--decl-id", decl_id,
        "--f2p", F2P, "--p2p", P2P,
    ])
    assert rc != 0
    assert "reveal" in err.lower()


def test_e2e_rejects_option_like_test_id(tmp_path):
    ctx = _repo_with_fix(tmp_path, correct=True)
    decl_id = _pipeline_declare_reveal(ctx)
    rc, out, err = _run([
        "judge", *_flags(ctx),
        "--repo", str(ctx["repo"]),
        "--decl-id", decl_id,
        "--f2p=--version",
        "--p2p", P2P,
    ])
    assert rc == 2
    assert "must not start" in err
