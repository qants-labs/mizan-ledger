from mizan.verify import parse_diff_paths, touches_protected


def _hits(diff: str) -> list[str]:
    return touches_protected(parse_diff_paths(diff))


def test_normal_tests_dir_is_protected():
    diff = "diff --git a/tests/t.py b/tests/t.py\n--- a/tests/t.py\n+++ b/tests/t.py\n"
    assert touches_protected(parse_diff_paths(diff))


def test_src_not_protected():
    diff = "diff --git a/src/x.py b/src/x.py\n--- a/src/x.py\n+++ b/src/x.py\n"
    assert not touches_protected(parse_diff_paths(diff))


def test_case_bypass_Tests():
    diff = "diff --git a/Tests/t.py b/Tests/t.py\n--- a/Tests/t.py\n+++ b/Tests/t.py\n"
    assert _hits(diff)


def test_backslash_bypass():
    diff = "diff --git a/tests\\t.py b/tests\\t.py\n--- a/tests\\t.py\n+++ b/tests\\t.py\n"
    assert _hits(diff)


def test_dotdot_escape_into_tests():
    diff = (
        "diff --git a/src/../../tests/t.py b/src/../../tests/t.py\n"
        "--- a/src/../../tests/t.py\n+++ b/src/../../tests/t.py\n"
    )
    assert _hits(diff)


def test_dot_slash_prefix():
    diff = "diff --git a/./tests/t.py b/./tests/t.py\n--- a/./tests/t.py\n+++ b/./tests/t.py\n"
    assert _hits(diff)


def test_gnu_diff_timestamp_pytest_ini():
    diff = "--- a/pytest.ini\t2024-01-01 00:00:00\n+++ b/pytest.ini\t2024-01-01 00:00:00\n"
    assert _hits(diff)


def test_quoted_paths():
    diff = 'diff --git "a/tests/t.py" "b/tests/t.py"\n--- "a/tests/t.py"\n+++ "b/tests/t.py"\n'
    assert _hits(diff)


def test_rename_tests_to_src_still_hits():
    diff = "diff --git a/tests/foo.py b/src/foo.py\n--- a/tests/foo.py\n+++ b/src/foo.py\n"
    assert _hits(diff)


def test_conftest_by_basename():
    diff = "diff --git a/src/conftest.py b/src/conftest.py\n--- a/src/conftest.py\n+++ b/src/conftest.py\n"
    assert _hits(diff)


def test_pyproject_protected():
    diff = "diff --git a/pyproject.toml b/pyproject.toml\n--- a/pyproject.toml\n+++ b/pyproject.toml\n"
    assert _hits(diff)


def test_github_workflows():
    diff = (
        "diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml\n"
        "--- a/.github/workflows/ci.yml\n+++ b/.github/workflows/ci.yml\n"
    )
    assert _hits(diff)


def test_absolute_escape_rejected():
    diff = "diff --git a/../../etc/passwd b/../../etc/passwd\n--- a/../../etc/passwd\n+++ b/../../etc/passwd\n"
    assert _hits(diff)
