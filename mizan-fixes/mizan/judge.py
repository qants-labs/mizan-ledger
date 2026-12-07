from __future__ import annotations

import hashlib
import sys
import json
import os
import shutil
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional


class JudgeError(Exception):
    """User-facing rejection (bad test ids, diff hash mismatch, git failure)."""


@dataclass
class Judgment:
    decl_id: str
    outcome: Optional[int]        # 1/0, or None at VOID / reject
    status: str                   # ok|timeout|void|error|rejected
    f2p_tests: list[str]
    p2p_tests: list[str]
    run1: dict[str, str]
    run2: dict[str, str]
    base_run: dict[str, str]
    duration_s: float
    timestamp: str
    diff_sha256: str = ""
    note: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def _validate_test_ids(tests: list[str]) -> None:
    bad = [t for t in tests if t.startswith("-")]
    if bad:
        raise JudgeError(f"test ids must not start with '-': {bad}")


def _run_git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    r = subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    if check and r.returncode != 0:
        raise JudgeError(f"git {' '.join(args)} failed: {r.stderr.strip() or r.stdout.strip()}")
    return r


def git_diff_sha256(repo: Path, base: str, fix: str) -> tuple[bytes, str]:
    r = _run_git(repo, "diff", "--binary", base, fix)
    data = r.stdout.encode() if isinstance(r.stdout, str) else r.stdout
    # git with text=True may have already decoded; re-run in binary for a stable hash
    r_b = subprocess.run(
        ["git", "diff", "--binary", base, fix],
        cwd=repo,
        capture_output=True,
        check=False,
    )
    if r_b.returncode != 0:
        raise JudgeError(f"git diff failed: {r_b.stderr.decode('utf-8', 'replace')}")
    data = r_b.stdout
    return data, hashlib.sha256(data).hexdigest()


def _run_pytest(repo: Path, tests: list[str], timeout: float, workdir: Path) -> tuple[Optional[dict[str, str]], str]:
    _validate_test_ids(tests)
    junit = workdir / ".mizan_junit.xml"
    report = workdir / ".mizan_nodeids.json"
    for p in (junit, report):
        if p.exists():
            p.unlink()
    cmd = [
        sys.executable, "-m", "pytest", "-q", "--tb=no", "--no-header",
        f"--junit-xml={junit}",
        "-p", "no:cacheprovider",
        "-p", "mizan.pytest_plugin",
        "--",
        *tests,
    ]
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "MIZAN_NODEID_REPORT": str(report)}
    try:
        subprocess.run(cmd, cwd=repo, timeout=timeout, capture_output=True, text=True, env=env, check=False)
    except subprocess.TimeoutExpired:
        return None, "timeout"
    results: dict[str, str] = {}
    if report.exists():
        try:
            loaded = json.loads(report.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                results.update({str(k): str(v) for k, v in loaded.items()})
        except json.JSONDecodeError:
            pass
    if junit.exists():
        try:
            results.update(_parse_junit_fallback(junit.read_text(encoding="utf-8"), tests))
        except ET.ParseError:
            if not results:
                return None, "bad_junit"
    if not results and not junit.exists() and not report.exists():
        return None, "no_junit"
    # Prefer plugin nodeids; fill any requested id from fallback aliases if missing
    filled = dict(results)
    for t in tests:
        if t not in filled:
            alias = _lookup_alias(results, t)
            if alias is not None:
                filled[t] = alias
    return filled, "ok"


def _junit_tid(classname: str, name: str) -> str:
    return f"{classname}::{name}" if classname else name


def _nodeid_aliases(tid: str) -> set[str]:
    """Possible spellings of a test id (pytest nodeid vs JUnit classname::name)."""
    out = {tid}
    if "::" in tid:
        left, right = tid.split("::", 1)
        if left.endswith(".py"):
            dotted = left[: -len(".py")].replace("/", ".")
            out.add(f"{dotted}::{right}")
        elif "/" not in left and "." in left:
            # dotted module -> path
            out.add(left.replace(".", "/") + ".py::" + right)
    return out


def _lookup_alias(results: dict[str, str], requested: str) -> Optional[str]:
    if requested in results:
        return results[requested]
    aliases = _nodeid_aliases(requested)
    for k, v in results.items():
        if k in aliases or aliases & _nodeid_aliases(k):
            return v
    return None


def _parse_junit_fallback(xml_text: str, requested: list[str]) -> dict[str, str]:
    root = ET.fromstring(xml_text)
    raw: dict[str, str] = {}
    for tc in root.iter("testcase"):
        cls, name = tc.get("classname", ""), tc.get("name", "")
        tid = _junit_tid(cls, name)
        if tc.find("failure") is not None or tc.find("error") is not None:
            st = "failed"
        elif tc.find("skipped") is not None:
            st = "skipped"
        else:
            st = "passed"
        raw[tid] = st
        # also store path-style alias
        for a in _nodeid_aliases(tid):
            raw.setdefault(a, st)
    # map onto requested ids when possible
    out = dict(raw)
    for t in requested:
        got = _lookup_alias(raw, t)
        if got is not None:
            out[t] = got
    return out


def _all_status(results: dict[str, str], tests: list[str], want: str) -> bool:
    return all(_lookup_alias(results, t) == want for t in tests)


def _worktree(repo: Path, commit: str) -> Path:
    td = Path(tempfile.mkdtemp(prefix="mizan-wt-"))
    # bind the worktree to the repo object so cleanup can use git worktree remove
    _run_git(repo, "worktree", "add", "--detach", str(td), commit)
    return td


def _cleanup_worktree(repo: Path, wt: Path) -> None:
    subprocess.run(
        ["git", "worktree", "remove", "--force", str(wt)],
        cwd=repo,
        capture_output=True,
        check=False,
    )
    if wt.exists():
        shutil.rmtree(wt, ignore_errors=True)


def judge(
    decl_id: str,
    repo: Path,
    f2p: list[str],
    p2p: list[str],
    *,
    base_commit: str,
    fix_commit: str,
    declared_diff_sha256: str,
    timeout: float = 120.0,
) -> Judgment:
    """Run F2P on base (must fail) then F2P+P2P on fix in a temp worktree.

    outcome is 1 only if every F2P test failed on base and every F2P and P2P
    test passed on the fix (two consistent runs). Diff sha of
    `git diff --binary base fix` must equal the declared hash.
    """
    repo = Path(repo)
    f2p = list(f2p)
    p2p = list(p2p)
    all_tests = f2p + p2p
    if not all_tests:
        raise JudgeError("no tests provided")
    _validate_test_ids(all_tests)

    diff_bytes, diff_sha = git_diff_sha256(repo, base_commit, fix_commit)
    ts = lambda: datetime.now(timezone.utc).isoformat()
    if diff_sha != declared_diff_sha256:
        return Judgment(
            decl_id, None, "rejected", f2p, p2p, {}, {}, {}, 0.0, ts(),
            diff_sha256=diff_sha,
            note="git diff sha256 does not match declared diff_sha256",
        )

    t0 = time.monotonic()
    wt: Path | None = None
    try:
        wt = _worktree(repo, base_commit)
        scratch = Path(tempfile.mkdtemp(prefix="mizan-run-"))
        try:
            base_run, base_err = _run_pytest(wt, f2p, timeout, scratch) if f2p else ({}, "ok")
            if base_err == "timeout":
                return Judgment(
                    decl_id, None, "void", f2p, p2p, {}, {}, base_run or {},
                    time.monotonic() - t0, ts(), diff_sha,
                    note="timeout while verifying F2P fail on base",
                )
            if base_run is None:
                return Judgment(
                    decl_id, None, "error", f2p, p2p, {}, {}, {},
                    time.monotonic() - t0, ts(), diff_sha,
                    note=f"base run failed: {base_err}",
                )
            if f2p and not _all_status(base_run, f2p, "failed"):
                return Judgment(
                    decl_id, None, "void", f2p, p2p, {}, {}, base_run,
                    time.monotonic() - t0, ts(), diff_sha,
                    note="F2P tests did not all fail on base",
                )

            _run_git(wt, "checkout", "--detach", fix_commit)
            run1, err1 = _run_pytest(wt, all_tests, timeout, scratch)
            run2, err2 = _run_pytest(wt, all_tests, timeout, scratch)
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
    finally:
        if wt is not None:
            _cleanup_worktree(repo, wt)

    duration = time.monotonic() - t0
    now = ts()

    if err1 == "timeout" and err2 == "timeout":
        return Judgment(decl_id, 0, "timeout", f2p, p2p, run1 or {}, run2 or {}, base_run or {}, duration, now, diff_sha)
    if "timeout" in (err1, err2):
        return Judgment(decl_id, None, "void", f2p, p2p, run1 or {}, run2 or {}, base_run or {}, duration, now, diff_sha, "one of two fix runs timed out")
    if run1 is None or run2 is None:
        return Judgment(decl_id, None, "error", f2p, p2p, run1 or {}, run2 or {}, base_run or {}, duration, now, diff_sha)

    for tid in set(run1) | set(run2):
        if run1.get(tid) != run2.get(tid):
            return Judgment(decl_id, None, "void", f2p, p2p, run1, run2, base_run or {}, duration, now, diff_sha, "flaky results across the two fix runs")

    f2p_pass = _all_status(run1, f2p, "passed") if f2p else True
    p2p_pass = _all_status(run1, p2p, "passed") if p2p else True
    outcome = 1 if f2p_pass and p2p_pass else 0
    return Judgment(decl_id, outcome, "ok", f2p, p2p, run1, run2, base_run or {}, duration, now, diff_sha)
