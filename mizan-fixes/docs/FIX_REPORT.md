# Mizan Fixes v0.1.1 — fix report (t577u, t578u)

**When:** 7 Dec 2026, 12:20 Asia/Jerusalem (UTC+2).
**Approval:** t577u (fixes); t578u (trap decision + draft PR for review only). Not for merge without «ادمج»; not for publish without «انشر».
**Tree:** `/workspace/qants_ops/mizan_fixes_v01_review/fixed/` (version 0.1.1).
**Move (t581u):** copied to `mizan-fixes/` at the root of `qants-labs/mizan-ledger` (not under `src/`). The console command is `mizan-fixes` (Python import path remains `mizan`). Historical paths below refer to the private fix copy where the work was first recorded.
**Baseline:** `/workspace/qants_ops/mizan_fixes_v01_review/src/` left untouched. File hashes still match `FILE_SHA256.txt`.

## Tests

Command: `env -u PYTHONPATH /workspace/qants_ops/mizan_fixes_v01_review/fixed/.venv/bin/pytest tests/ --tb=short`

**Result: 41 passed, 0 failed, in 1.45s.** Log: `fixed/pytest_out.txt`.

| File | Count |
|---|---|
| `tests/test_mizan.py` | 15 |
| `tests/test_verify_paths.py` | 13 |
| `tests/test_e2e.py` | 5 |
| `tests/test_judge_nodeid.py` | 3 |
| `tests/test_ledger_root.py` | 3 |
| `tests/test_status_threshold.py` | 2 |
| **Total** | **41** |

The original 9 unit tests were rewritten against the new commit-reveal / Express APIs and all still pass in this form. New tests cover the P0/P1 fixes, including a generated tiny git repo.

A first pytest run in this box was shadowed by a leftover `PYTHONPATH` pointing at the baseline `src/`. The recorded run above uses `env -u PYTHONPATH` and the package installed from `fixed/` (0.1.1).

## What changed, item by item

### 1. P0-1 — JUnit / pytest nodeid mapping

- New plugin `mizan/pytest_plugin.py` writes `{nodeid: outcome}` JSON (env `MIZAN_NODEID_REPORT`).
- `judge.py:76-118` runs `sys.executable -m pytest` (not a random `pytest` on `PATH`, which on this box is `/home/box/.local/bin/pytest` and cannot import `mizan`) with `-p mizan.pytest_plugin` and `--` before test ids.
- Fallback mapper `judge.py:126-172` also translates `tests.test_toy::test_x` ↔ `tests/test_toy.py::test_x`.
- Regression: `tests/test_judge_nodeid.py`. The e2e correct-fix case would have scored outcome 0 under the old mapper; it now scores **1**.

### 2. P0-2 — `status` withholds aggregates until 50

- `cli.py:289-332`: `mean_brier` and `mean_reward` are set to `null` when `decided < threshold`. `decided`, `threshold`, `evaluation_ready`, and the note remain (they are not score aggregates).
- Tests: `tests/test_status_threshold.py` — 49 decided → both means `null`; 50 decided → both present (`mean_brier == 0.12`, `mean_reward == 16.0`).

### 3. P0-3 — Judge checks out base and fix, verifies F2P/P2P and diff hash

- Temp git worktree: `judge.py:179-194, 197-283`.
- `git diff --binary base fix` sha256 must equal the declared hash, else `status=rejected` (`judge.py:60-72, 221-228`). `shell=False` on every subprocess.
- F2P tests must all **fail** on `base_commit`, else `void` (`judge.py:250-254`).
- Then checkout `fix_commit`; run F2P+P2P twice. `outcome = 1` only if every F2P and every P2P passed (`judge.py:282`).
- Flake across the two fix runs, or a single timeout, is `void`. Both runs timing out stay `outcome=0`, `status=timeout`.
- Test ids starting with `-` are rejected (`judge.py:41-44`). argparse also needs `--f2p=--version` (a bare `--f2p --version` is eaten as a flag); the judge-level guard is tested with the `=` form.

### 4. P0-4 — Real commit-reveal, documented accurately

Order, enforced: **declare → reveal → judge → score**.

- `declare` (`cli.py:97-154`, `models.py:24-51, 55-90`) writes only public fields plus `commitment = sha256(canonical({agent_id, base_commit, fix_commit, diff_sha256, decl_id, p, nonce}))`, HMAC-signed. **`p` and `nonce` are not in the ledger.** A 0600 seal file is stored under `.mizan/seals/` so `reveal` can run without re-typing them. Declare JSON does not print `p` or `nonce`.
- `reveal` (`cli.py:157-208`, `models.py:107-145`) publishes `p`+`nonce`, checks them against the commitment, HMAC-signs the reveal, and is refused if one already exists.
- `judge` refuses without a valid prior reveal whose ledger index is after the declaration (`cli.py:67-81, 211-241`).
- Docstrings now describe this protocol only (ledger: chain + signed root; models: commit-phase vs reveal-phase). No “commit-reveal” claim that the old code did not implement.

### 5. P0-5 — Forbidden personal-name agent id removed

- `fixed/` usage and tests use `example-agent` only (`fixed/README.md`, `tests/test_e2e.py`, `tests/test_mizan.py`).
- `SOURCE_CLEANED.txt` usage line was redacted to `--agent example-agent` (the original paste asset was not edited; baseline `src/` was not edited and never contained the token).
- The earlier `REPORT.md` was also redacted so the private folder would not keep the token.
- `fixed/` is **not** a git repo. The only git repos under the review folder are the previous toy trees `e2e_toy/` and `e2e_toy2/`: author/committer is `Fix Review` / `Mizan Review` + `review@invalid.local`. `git log -p --all` on both is clean of the personal-name token and of the personal GitHub handle.
- Folder grep (word form of the forbidden agent id, the founder given name, and the personal GitHub handle), excluding baseline `src/`, `.venv`, and `__pycache__`: **0 matches**. Same for `fixed/` alone.

### 6. Protected-path normalization

- `verify.py:68-141`: posix `normpath`, `a/` `b/` `./` stripped, backslash→`/`, git quoted paths unquoted, GNU diff timestamps stripped, both sides of a rename, casefold matching, `..` / absolute escapes rejected via a virtual root (`path_escapes_repo`, `verify.py:84-89`).
- Protected: `tests/`, `test/`, `testing/`, `ci/`, `.github/`, `.circleci/`, plus `conftest.py`, `pytest.ini`, `pyproject.toml`, `setup.cfg`, `tox.ini`, `noxfile.py`, `.gitlab-ci.yml`.
- Tests for every earlier bypass: `tests/test_verify_paths.py` (case, backslash, `../`, `./`, timestamps, quotes, rename, basename `conftest.py`, `pyproject.toml`, absolute escape).

### 7. Ledger tail truncation / suffix rewrite

- On every `append`, a sibling root file `<ledger>.root` is written: HMAC of `{count, tip_hash}` (`ledger.py:39-46, 62-75`).
- `audit` (`ledger.py:112-119`) checks the hash chain **and** that the file’s count and last `entry_hash` match the signed root.
- Tests: `tests/test_ledger_root.py` (truncate tail; rewrite suffix with a still-valid chain but stale/forged root; forged root signature).

### 8. Secret 0600, raw read, HMAC on score/status/audit, idempotency

- `secret.py:8-31`: `os.open(..., 0o600)` + `os.fchmod(fd, 0o600)`; `read_secret` returns raw bytes (no `.strip()`) and raises `PermissionError` if group/other bits are set.
- `init`, `declare`, `reveal`, `judge`, `score`, `status`, `audit` all take `--secret` and call `audit` / verify declaration and reveal HMACs (`cli.py:244-350`).
- Second `judge` or `score` (or `reveal`) for the same `decl_id` is refused (`cli.py:164, 218, 251`). Covered in the correct-fix e2e test.

### 9. Express reward, with citation

**Rule text:** `/workspace/wk-deploy-pool-1208/docs/rules/ROUND2_EXPRESS_RULE.md` **§4** (lines 49–52). Public copy: https://qants.fyi/mizan_express_rule_v1.md. Same content in the Arabic file and in `wk-new-homepage/docs/rules/`.

> Answered: `points = 100 × (0.25 − (p − o)²)`, p = stated confidence, o = 1 if the answer is right, else 0.
> IDK: **+25 on a trap** (justified IDK), **−5 on a known-answer question** (math/crypto, science, history).

**Rounding** matches live `pointsFor()` in `/workspace/wk-deploy-pool-1208/site-worker/src/mizan-core.js:99-107`:

`Math.round(100 * (0.25 - (p - o) ** 2) * 100) / 100`

that is 2 decimal places, half toward +∞ (JavaScript `Math.round`). Implemented in `score.py:17-30` with `Decimal` (`ROUND_HALF_UP` when ≥ 0, `ROUND_HALF_DOWN` when < 0, which is half toward +∞) so values such as 1.005 are not lost to binary float.

**Mapping in this tool** (`score.py:45-81`):

| Case | Reward | decided |
|---|---|---|
| numeric p, outcome 0 or 1, status ok or timeout | `100 × (0.25 − (p − o)²)` rounded as above | yes |
| p = 0.5, either outcome | **0** | yes |
| p = 0.7, o = 1 | **16.0** | yes |
| p = 0.7, o = 0 | **−24.0** | yes |
| IDK (`p is None`) on a resolvable outcome 0 or 1 | **−5** (known-answer IDK, §4) | yes |
| void / error / missing outcome | `None` | no |

### 10. End-to-end tests on a tiny git repo

`tests/test_e2e.py`:

- Correct fix → `outcome == 1`, score `16.0` for p=0.7; audit ok; re-judge and re-score refused.
- Wrong fix → `outcome == 0`, score `-24.0`.
- Diff that touches `tests/` → `declare` returns 2, `REJECTED`, no declaration or score in the ledger.
- Also: judge without reveal is refused; `--f2p=--version` is rejected by the leading-dash guard.

## Founder decision on traps (t578u)

In Express, a **trap** is a bank item whose committed truth is `unknowable` (rule §3 point 5, §4): IDK is the calibrated answer and scores **+25**. That is a property of the *question*, committed before the session.

This tool judges whether a code fix works. After a successful judgment the outcome is 0 or 1 — a **known-answer / resolvable** item.

**v0.1.1 (founder t578u):** there is **no trap** in this version, and **no +25**. "I don't know" (`p is None`) on a resolvable outcome is **−5**, as in Express for a known-answer question. Void (F2P already passing on base, flaky tests, one-sided timeout, or a missing outcome) is **not scored** (`reward is None`, `decided=False`). `compute(..., is_trap=True)` still raises `ValueError` so a caller cannot invent a trap mapping.

### v0.2 note (deferred)

A trap equivalent described as a **"repo with no vulnerability"** is **deferred to v0.2**. It must not be implemented until the Founder writes and approves an explicit rule (what is committed, when, and what counts as justified IDK / +25). Until that written rule exists, v0.1.1 stays: no trap, no +25, IDK = −5, void not counted.

## Scope notes

- MCP freeze is untouched (this tree is a self-contained tool directory; it must not modify `site-worker/src/mcp.js` or `/mcp`).
- Merge and production publish stay off until the Founder's «ادمج» and «انشر» on this exact item.
