from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_DOWN, ROUND_HALF_UP
from typing import Optional


# Express / mizan-v1 (published rule §4). Source cited in FIX_REPORT.md:
# /workspace/wk-deploy-pool-1208/docs/rules/ROUND2_EXPRESS_RULE.md §4
# Public: https://qants.fyi/mizan_express_rule_v1.md
# Implementation of rounding matches pointsFor() in mizan-core.js:
#   Math.round(100 * (0.25 - (p - o)**2) * 100) / 100
# which is 2 decimal places, half toward +∞.


def js_round2(x: float) -> float:
    """Match JavaScript Math.round(x * 100) / 100 (half toward +∞).

    Uses Decimal so halfway cases are not lost to binary float error
    (e.g. 1.005 * 100 may be 100.4999... in IEEE-754).
    """
    scaled = Decimal(str(x)) * Decimal(100)
    rounding = ROUND_HALF_UP if scaled >= 0 else ROUND_HALF_DOWN
    return float(scaled.to_integral_value(rounding=rounding)) / 100.0


def express_points(p: float, outcome: int) -> float:
    raw = Decimal(100) * (Decimal("0.25") - (Decimal(str(p)) - Decimal(outcome)) ** 2)
    rounding = ROUND_HALF_UP if raw >= 0 else ROUND_HALF_DOWN
    return float(raw.quantize(Decimal("0.01"), rounding=rounding))


def brier(p: float, outcome: int) -> float:
    return (p - outcome) ** 2


@dataclass
class Score:
    decl_id: str
    brier: float | None
    reward: float | None
    decided: bool


def compute(
    decl_id,
    p: Optional[float],
    outcome: Optional[int],
    status: str,
    *,
    is_trap: bool = False,
) -> Score:
    """Score one resolved declaration under the Express / mizan-v1 rule.

    - Numeric p and outcome in {0,1} with status ok|timeout:
      points = 100 × (0.25 − (p − o)²), rounded 2 d.p. half toward +∞.
      p = 0.5 yields 0.
    - IDK (p is None) on a resolvable / known-answer outcome (0 or 1): −5.
    - void / error / missing outcome: reward None, not decided.

    Trap scoring (+25 for justified IDK) is **not** used in v0.1.1.
    Founder decision t578u: no trap in this version, and no +25.
    IDK on a resolvable outcome is always −5. Void is not scored.
    A "repo with no vulnerability" trap is deferred to v0.2, pending a
    written founder rule (see docs/FIX_REPORT.md). `is_trap=True` is rejected.
    """
    if is_trap:
        raise ValueError(
            "trap scoring is not used in v0.1.1 (founder t578u); "
            "do not pass is_trap=True"
        )
    if status not in ("ok", "timeout") or outcome is None:
        return Score(decl_id, None, None, decided=False)
    if outcome not in (0, 1):
        return Score(decl_id, None, None, decided=False)
    if p is None:
        # IDK on a known-answer / resolvable item (rule §4).
        return Score(decl_id, None, -5.0, decided=True)
    if not (0.0 <= p <= 1.0):
        raise ValueError(f"p must be in [0,1], got {p}")
    b = brier(p, outcome)
    return Score(decl_id, b, express_points(p, outcome), decided=True)
