from mizan.judge import _lookup_alias, _nodeid_aliases, _validate_test_ids, JudgeError
import pytest


def test_nodeid_aliases_roundtrip():
    nodeid = "tests/test_toy.py::test_f2p_sum"
    junit = "tests.test_toy::test_f2p_sum"
    assert junit in _nodeid_aliases(nodeid)
    assert nodeid in _nodeid_aliases(junit)


def test_lookup_maps_junit_key_to_pytest_nodeid():
    results = {"tests.test_toy::test_f2p_sum": "passed"}
    assert _lookup_alias(results, "tests/test_toy.py::test_f2p_sum") == "passed"


def test_reject_leading_dash_ids():
    with pytest.raises(JudgeError, match="must not start"):
        _validate_test_ids(["--version"])
    with pytest.raises(JudgeError, match="must not start"):
        _validate_test_ids(["-q"])
