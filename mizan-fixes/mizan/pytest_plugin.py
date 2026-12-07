"""Tiny pytest plugin: write {nodeid: outcome} JSON for the judge.

Loaded with `pytest -p mizan.pytest_plugin`. The path is taken from
MIZAN_NODEID_REPORT. This module imports nothing from the rest of mizan
so collection stays light.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

_results: dict[str, str] = {}


def pytest_runtest_logreport(report) -> None:
    nodeid = report.nodeid
    if report.when == "setup" and report.failed:
        _results[nodeid] = "failed"
    elif report.when == "setup" and report.skipped:
        _results.setdefault(nodeid, "skipped")
    elif report.when == "call":
        if report.passed:
            _results[nodeid] = "passed"
        elif report.skipped:
            _results[nodeid] = "skipped"
        else:
            _results[nodeid] = "failed"


def pytest_collectreport(report) -> None:
    if report.failed:
        _results[report.nodeid] = "failed"


def pytest_sessionfinish(session, exitstatus) -> None:  # noqa: ARG001
    path = os.environ.get("MIZAN_NODEID_REPORT")
    if path:
        Path(path).write_text(json.dumps(_results, sort_keys=True), encoding="utf-8")
