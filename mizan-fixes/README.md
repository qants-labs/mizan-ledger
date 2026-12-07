# Mizan Fixes v0.1.1

Prototype CLI: commit-reveal declarations, a hash-chained ledger with a signed root, and an F2P/P2P judge. **Draft / review only. Not for merge without the Founder's «ادمج». Not for publish or deploy without «انشر».**

This tree lives at the root of `qants-labs/mizan-ledger` as a sibling of `src/mizan_ledger` (the calibration gate). It is a separate installable project. The console command is `mizan-fixes`. The Python import path remains `mizan`.

```bash
# from this directory, or `pip install -e ./mizan-fixes` from the repo root
pip install -e .
mizan-fixes init
mizan-fixes declare --agent example-agent --base <c0> --fix <c1> --diff fix.diff --p 0.7
mizan-fixes reveal --decl-id <id>
mizan-fixes judge --repo . --decl-id <id> --f2p "tests/test_a.py::test_x" --p2p "tests/test_b.py::test_y"
mizan-fixes score --decl-id <id>
mizan-fixes status          # mean_brier / mean_reward are null until 50 decided scores
mizan-fixes audit           # chain + signed root (count, tip)
```

`declare` writes only a commitment (hash of p and nonce bound to the declaration). `reveal` must happen before `judge`.

Scoring follows the published Express / mizan-v1 rule (§4): `points = 100 × (0.25 − (p − o)²)`, rounded to 2 decimal places, half toward +∞. Public text: https://qants.fyi/mizan_express_rule_v1.md

**v0.1.1 trap decision (founder t578u):** there is no trap in this version, and no +25. "I don't know" on a resolvable outcome is **−5**. Void is not scored. A "repo with no vulnerability" trap is deferred to **v0.2**, pending a written founder rule. Details: `docs/FIX_REPORT.md`.
