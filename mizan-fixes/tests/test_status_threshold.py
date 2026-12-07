import io
import json
from contextlib import redirect_stderr, redirect_stdout

from mizan.cli import main
from mizan.ledger import Ledger
from mizan.secret import write_new_secret


def _run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = main(argv)
    return rc, out.getvalue(), err.getvalue()


def _ledger_with_n_scores(tmp_path, n):
    secret = tmp_path / "secret.key"
    write_new_secret(secret)
    ledger = tmp_path / "ledger.jsonl"
    argv_base = ["--ledger", str(ledger), "--secret", str(secret)]
    rc, _, err = _run(["init", *argv_base])
    assert rc == 0, err
    L = Ledger(ledger)
    s = __import__("mizan.secret", fromlist=["read_secret"]).read_secret(secret)
    for i in range(n):
        L.append("score", {
            "timestamp": f"t{i}",
            "decl_id": f"d{i:03d}",
            "brier": 0.1 + (i % 5) * 0.01,
            "reward": 16.0,
            "decided": True,
        }, s)
    return argv_base


def test_status_hides_aggregates_below_50(tmp_path):
    argv = _ledger_with_n_scores(tmp_path, 49)
    rc, out, err = _run(["status", *argv, "--threshold", "50"])
    assert rc == 0, err
    obj = json.loads(out)
    assert obj["decided"] == 49
    assert obj["evaluation_ready"] is False
    assert obj["mean_brier"] is None
    assert obj["mean_reward"] is None
    assert "withheld" in obj["note"]


def test_status_shows_aggregates_at_50(tmp_path):
    argv = _ledger_with_n_scores(tmp_path, 50)
    rc, out, err = _run(["status", *argv, "--threshold", "50"])
    assert rc == 0, err
    obj = json.loads(out)
    assert obj["decided"] == 50
    assert obj["evaluation_ready"] is True
    assert obj["mean_brier"] is not None
    assert obj["mean_reward"] is not None
    # 0.1, 0.11, 0.12, 0.13, 0.14 repeated 10 times
    assert abs(obj["mean_brier"] - 0.12) < 1e-9
    assert obj["mean_reward"] == 16.0
