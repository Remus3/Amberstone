"""S144-P-1140 - every GitHub Linguist rule in ``.gitattributes`` matches a tracked file.

Linguist builds the Languages bar from the COMMITTED tree only, so a ``linguist-vendored`` /
``linguist-generated`` rule whose pattern matches no tracked path changes nothing on the repo page, and
the comment above it describes content the repo does not carry. Measured 2026-12-14 over ``git ls-files``:
``python-embed/**`` and the root-anchored ``_archive/**`` matched 0 tracked files (both roots are
gitignored), while the header said Linguist "buries" the Python under them; the tracked archive is
``docs/_archive/`` (439 files), which ``_archive/**`` never matched because a pattern with a slash is
anchored to the ``.gitattributes`` directory.

Pinned here:
  * every rule line carrying a ``linguist-*`` attribute matches at least one tracked file, read through
    git's own pathspec glob (the gitattributes wildmatch), unless it is named in ``_UNTRACKED_ON_PURPOSE``;
  * that set is exact: each entry is still a rule in the file and still matches nothing tracked;
  * for a matching rule, ``git check-attr`` on one matched file reports the attribute the rule sets, so
    the reader and git agree on what the pattern covers;
  * the file names no gitignored root as Linguist content (``python-embed``, a root ``_archive/`` rule).

Blind spot: a rule whose pattern has no slash would match at any depth, which ``:(glob)`` does not model;
``test_every_linguist_rule_is_anchored`` fails on such a rule so the reader is extended, not fooled.
"""
from __future__ import annotations

import subprocess

from tests._repo_walk import REPO_ROOT

_ATTR = REPO_ROOT / ".gitattributes"

# Rules kept although they match no tracked file, each with its reason (read from the comment above it).
_UNTRACKED_ON_PURPOSE = {
    # data/meta_build/ itself is tracked and the extractors can write scraped HTML there; the rule is a
    # guard rail so an accidental commit of that HTML stays out of the Languages bar.
    "data/meta_build/**/*.html",
    "data/meta_build/**/_*_html/**",
}


def _rules() -> list[tuple[str, list[str]]]:
    rules = []
    for raw in _ATTR.read_bytes().decode("utf-8").split("\n"):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        pattern, *attrs = line.split()
        if any(a.startswith("linguist-") for a in attrs):
            rules.append((pattern, attrs))
    assert len(rules) >= 4, f"the reader found only {rules}"
    return rules


def _matches(pattern: str) -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z", "--", f":(glob){pattern}"], cwd=REPO_ROOT, capture_output=True, check=True,
    ).stdout.decode("utf-8")
    return [p for p in out.split("\0") if p]


def _check_attr(path: str, name: str) -> str:
    out = subprocess.run(
        ["git", "check-attr", name, "--", path], cwd=REPO_ROOT, capture_output=True, check=True,
    ).stdout.decode("utf-8").strip()
    return out.rsplit(": ", 1)[-1]


def test_every_linguist_rule_is_anchored():
    loose = [p for p, _ in _rules() if "/" not in p.rstrip("/")]
    assert not loose, f"unanchored linguist rules (match at any depth; extend the reader): {loose}"


def test_every_linguist_rule_matches_a_tracked_file():
    dead = [p for p, _ in _rules() if p not in _UNTRACKED_ON_PURPOSE and not _matches(p)]
    assert not dead, (
        "linguist rules matching no tracked file (Linguist reads only the committed tree): " + ", ".join(dead)
    )


def test_untracked_on_purpose_set_is_exact():
    patterns = {p for p, _ in _rules()}
    missing = sorted(_UNTRACKED_ON_PURPOSE - patterns)
    assert not missing, f"allowlisted rules no longer in .gitattributes, drop them here: {missing}"
    now_tracked = sorted(p for p in _UNTRACKED_ON_PURPOSE if _matches(p))
    assert not now_tracked, f"allowlisted rules now match tracked files, drop them here: {now_tracked}"


def test_git_agrees_on_each_matching_rule():
    checked = 0
    for pattern, attrs in _rules():
        hits = _matches(pattern)
        if not hits:
            continue
        for attr in attrs:
            name, _, value = attr.partition("=")
            if name.startswith("linguist-"):
                assert _check_attr(hits[0], name) == (value or "set"), (pattern, hits[0], attr)
                checked += 1
    assert checked >= 3, f"only {checked} rule/attribute pairs were cross-checked"


def test_no_rule_or_prose_for_gitignored_roots():
    text = _ATTR.read_bytes().decode("utf-8")
    patterns = [p for p, _ in _rules()]
    assert not any(p.startswith(("python-embed", "_archive/")) for p in patterns), patterns
    assert "buries" not in text, "the header still says Linguist content is buried under untracked roots"


def test_reader_is_live():
    patterns = [p for p, _ in _rules()]
    assert "data/icons/**" in patterns
    assert _matches("data/icons/**"), "data/icons/** matches nothing: the pathspec reader is blind"
    assert not _matches("no_such_root_s144p1140/**")
