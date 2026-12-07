from __future__ import annotations

import posixpath
import re
from urllib.parse import unquote


DEFAULT_PROTECTED_DIRS = (
    "tests/",
    "test/",
    "testing/",
    "ci/",
    ".github/",
    ".circleci/",
)

DEFAULT_PROTECTED_FILES = (
    "pytest.ini",
    "tox.ini",
    "noxfile.py",
    "conftest.py",
    "setup.cfg",
    "pyproject.toml",
    ".gitlab-ci.yml",
)

# kept for callers that used the old list name
DEFAULT_PROTECTED = list(DEFAULT_PROTECTED_DIRS) + list(DEFAULT_PROTECTED_FILES)

_TS_RE = re.compile(r"\s+\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}:\d{2}.*)?$")


def _unquote_git_path(p: str) -> str:
    p = p.strip()
    if len(p) >= 2 and p[0] == p[-1] == '"':
        inner = p[1:-1]
        out = []
        i = 0
        while i < len(inner):
            if inner[i] == "\\" and i + 1 < len(inner):
                nxt = inner[i + 1]
                if nxt in '"\\nt':
                    out.append({"n": "\n", "t": "\t", '"': '"', "\\": "\\"}[nxt])
                    i += 2
                    continue
                if nxt in "01234567":
                    j = i + 1
                    digits = ""
                    while j < len(inner) and inner[j] in "01234567" and len(digits) < 3:
                        digits += inner[j]
                        j += 1
                    out.append(chr(int(digits, 8)))
                    i = j
                    continue
            out.append(inner[i])
            i += 1
        p = "".join(out)
    return unquote(p)


def _strip_gnu_timestamp(p: str) -> str:
    if "\t" in p:
        p = p.split("\t", 1)[0]
    p = _TS_RE.sub("", p)
    return p.strip()


def normalize_diff_path(raw: str) -> str | None:
    """Return a posix-normalized path, or None if the path should be ignored."""
    p = _unquote_git_path(raw)
    p = _strip_gnu_timestamp(p)
    if not p or p == "/dev/null":
        return None
    p = p.replace("\\", "/")
    if p.startswith("a/") or p.startswith("b/"):
        p = p[2:]
    while p.startswith("./"):
        p = p[2:]
    if not p or p == "/dev/null":
        return None
    return posixpath.normpath(p)


def path_escapes_repo(norm: str) -> bool:
    """True if a normalized path climbs out of the repo root via '..' or is absolute."""
    if posixpath.isabs(norm):
        return True
    virtual = posixpath.normpath("/virtual/" + norm)
    return not (virtual == "/virtual" or virtual.startswith("/virtual/"))


def _casefold(p: str) -> str:
    return p.casefold()


def touches_protected(paths: list[str], protected: list[str] | None = None) -> list[str]:
    """Return original (or normalized) paths that are protected or that escape the repo.

    `protected` may override the default list. Directory patterns end with '/'.
    Matching is case-insensitive and uses posix-normalized paths.
    """
    dir_pats: list[str] = []
    file_pats: list[str] = []
    specs = protected if protected is not None else list(DEFAULT_PROTECTED)
    for pat in specs:
        pat_n = pat.replace("\\", "/").casefold()
        if pat_n.endswith("/"):
            dir_pats.append(pat_n)
        else:
            file_pats.append(pat_n)

    hits: list[str] = []
    seen: set[str] = set()
    for raw in paths:
        norm = normalize_diff_path(raw) if "/" in raw or "\\" in raw or raw.startswith('"') or "\t" in raw else normalize_diff_path(raw)
        # always normalize; raw may already be a plain path from parse_diff_paths
        if norm is None:
            # try treating the input as an already-extracted path
            norm = normalize_diff_path(raw)
        if norm is None:
            continue
        folded = _casefold(norm)
        hit = False
        if path_escapes_repo(norm):
            hit = True
        else:
            for d in dir_pats:
                if folded == d.rstrip("/") or folded.startswith(d):
                    hit = True
                    break
            if not hit:
                name = _casefold(posixpath.basename(norm))
                for f in file_pats:
                    if folded == f or name == posixpath.basename(f):
                        hit = True
                        break
        if hit and folded not in seen:
            seen.add(folded)
            hits.append(norm)
    return hits


def parse_diff_paths(diff_text: str) -> list[str]:
    """Collect old and new paths from a unified / git diff (renames included)."""
    paths: list[str] = []
    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            rest = line[len("diff --git "):]
            parts = _split_git_diff_paths(rest)
            for part in parts:
                n = normalize_diff_path(part)
                if n:
                    paths.append(n)
        elif line.startswith(("+++ ", "--- ")):
            raw = line[4:]
            n = normalize_diff_path(raw)
            if n:
                paths.append(n)
    # unique, stable
    out: list[str] = []
    seen: set[str] = set()
    for p in paths:
        k = p.casefold()
        if k not in seen:
            seen.add(k)
            out.append(p)
    return sorted(out, key=lambda s: s.casefold())


def _split_git_diff_paths(rest: str) -> list[str]:
    """Split the two paths on a `diff --git` line, including quoted paths with spaces."""
    rest = rest.strip()
    parts: list[str] = []
    i = 0
    while i < len(rest) and len(parts) < 2:
        while i < len(rest) and rest[i].isspace():
            i += 1
        if i >= len(rest):
            break
        if rest[i] == '"':
            j = i + 1
            buf = ['"']
            while j < len(rest):
                if rest[j] == "\\" and j + 1 < len(rest):
                    buf.append(rest[j:j + 2])
                    j += 2
                    continue
                buf.append(rest[j])
                if rest[j] == '"':
                    j += 1
                    break
                j += 1
            parts.append("".join(buf))
            i = j
        else:
            j = i
            while j < len(rest) and not rest[j].isspace():
                j += 1
            parts.append(rest[i:j])
            i = j
    return parts
