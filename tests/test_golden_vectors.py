"""MIZAN-CORE-001 (revised 11 Dec 2026): golden vectors for the official scoring engine.

Checks metrics.brier(), metrics.ece() and metrics.reliability_table() against tests/golden_vectors.json,
whose expected values were derived by hand. Tolerance 1e-4, because reliability_table() rounds to 4 decimals.
Read-only: nothing here changes metrics.py or any existing output.
"""
import json
import pathlib

import pytest

from mizan_ledger import metrics

GOLDEN = json.loads((pathlib.Path(__file__).resolve().parent / "golden_vectors.json").read_text(encoding="utf-8"))
VECTORS = GOLDEN["vectors"]
TOL = 1e-4
IDS = [v["name"] for v in VECTORS]


def _pairs(v):
    return [(r["confidence"], r["outcome"]) for r in v["inputs"]]


def _label(bin_index, bin_count):
    # reliability_table() labels: f"{i/bins:.1f}-{(i+1)/bins:.1f}"
    return f"{bin_index / bin_count:.1f}-{(bin_index + 1) / bin_count:.1f}"


def test_golden_file_header():
    assert len(VECTORS) == 5
    assert GOLDEN["bin_count"] == 10
    assert GOLDEN["edge_rule"] == "[lower, upper); 1.0 -> last bin"
    assert GOLDEN["tolerance"] == pytest.approx(TOL)


@pytest.mark.parametrize("v", VECTORS, ids=IDS)
def test_sample_count(v):
    assert len(v["inputs"]) == v["sample_count"]
    assert metrics.summarize(_pairs(v))["n"] == v["sample_count"]


@pytest.mark.parametrize("v", VECTORS, ids=IDS)
def test_brier(v):
    assert metrics.brier(_pairs(v)) == pytest.approx(v["brier"], abs=TOL)


@pytest.mark.parametrize("v", VECTORS, ids=IDS)
def test_ece(v):
    assert metrics.ece(_pairs(v), bins=GOLDEN["bin_count"]) == pytest.approx(v["ece"], abs=TOL)


@pytest.mark.parametrize("v", VECTORS, ids=IDS)
def test_reliability_table(v):
    table = metrics.reliability_table(_pairs(v), bins=GOLDEN["bin_count"])
    # reliability_table() lists non-empty bins only, in bin order.
    assert [row["bin"] for row in table] == [_label(b["bin"], GOLDEN["bin_count"]) for b in v["bins"]]
    assert sum(row["n"] for row in table) == v["sample_count"]
    for row, want in zip(table, v["bins"]):
        assert row["n"] == want["count"]
        assert row["mean_p"] == pytest.approx(want["mean_confidence"], abs=TOL)
        assert row["freq"] == pytest.approx(want["observed_frequency"], abs=TOL)


def test_edge_rule_one_goes_to_last_bin():
    assert metrics.reliability_table([(1.0, 1)])[0]["bin"] == "0.9-1.0"
    for k in range(1, 10):
        c = k / 10
        assert metrics.reliability_table([(c, 0)])[0]["bin"] == _label(k, 10), c
