"""S144-P-912 - the claims in ``.github/CODE_OF_CONDUCT.md`` are pinned against the tree and ``SECURITY.md``.

The code of conduct is the third community-health file GitHub surfaces (beside CONTRIBUTING and SECURITY). Before
this test nothing read it: ``tests/test_github_community_templates_s144p901.py`` and ``tests/test_dot_prefix_strip_rm763.py``
name its path only. Its prose makes claims that are checkable and that can drift from a sibling file that repeats
them.

What this pins:

- the two files that point at it (``.github/CONTRIBUTING.md`` and ``README.md``) link to a tracked file that is this one;
- the reporting channel is the same sentence-level promise as ``SECURITY.md``: both name the private form as
  ``Security -> Report a vulnerability``, both call it the only confidential channel, and both say no email address
  is published - so the two policies cannot start disagreeing about where a concern goes;
- the file itself publishes no email address and no URL (the claim "no email address is published here on purpose"
  is about this file; a URL would also be a second channel the file says does not exist);
- the "only maintainer" claim is not contradicted by the tree: no CODEOWNERS file in any of the three places GitHub
  reads one, and ``.github/dependabot.yml`` names no ``reviewers`` or ``assignees``;
- the four sections the rest of the repo relies on exist, in order (``The standard``, ``Scope``, ``Reporting``,
  ``Enforcement``), under one top-level title;
- the file is 7-bit ASCII with LF endings and carries no tab or trailing space.

Not pinned (named so an empty claim is not read as a covered one): that the private reporting form is switched on
(a hosted setting, not readable from a checkout; ``SECURITY.md`` makes the same claim), and that the owner handles
reports personally.
``test_scanners_are_live`` proves each scanner reports a bad probe.
"""
from __future__ import annotations

import re
import subprocess

from tests._repo_walk import REPO_ROOT

COC = ".github/CODE_OF_CONDUCT.md"
SECURITY = ".github/SECURITY.md"
POINTERS = (".github/CONTRIBUTING.md", "README.md")
_LINK = re.compile(r"\]\(([^)\s]+)\)")
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+\.[A-Za-z]{2,}")
_URL = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*$", re.MULTILINE)
_CODEOWNERS_PLACES = ("CODEOWNERS", ".github/CODEOWNERS", "docs/CODEOWNERS")
_FORM = "Security -> Report a vulnerability"


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _flat(text: str) -> str:
    """Whitespace collapsed to single spaces, so a hard-wrapped sentence reads as one line."""
    return " ".join(text.split())


def _tracked() -> set[str]:
    out = subprocess.run(
        ["git", "ls-files"], cwd=REPO_ROOT, capture_output=True, text=True, check=True
    ).stdout
    return {line for line in out.splitlines() if line}


def _resolve(base_file: str, raw: str) -> str:
    """The repo-root path a relative link target in ``base_file`` points at ('' for anchors and URLs)."""
    if raw.startswith(("http://", "https://", "#", "mailto:")):
        return ""
    parts = base_file.split("/")[:-1]
    for seg in raw.split("#", 1)[0].split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            parts.pop()
        else:
            parts.append(seg)
    return "/".join(parts)


def _links_to(base_file: str, text: str, target: str) -> list[str]:
    return [r for r in _LINK.findall(text) if _resolve(base_file, r) == target]


def _headings(text: str) -> list[tuple[int, str]]:
    return [(len(h), t) for h, t in _HEADING.findall(text)]


def test_the_pointers_link_to_this_file():
    tracked = _tracked()
    assert COC in tracked
    for pointer in POINTERS:
        hits = _links_to(pointer, _read(pointer), COC)
        assert hits, f"{pointer} no longer links to {COC}"


def test_reporting_channel_agrees_with_the_security_policy():
    coc, sec = _flat(_read(COC)), _flat(_read(SECURITY))
    for name, text in ((COC, coc), (SECURITY, sec)):
        assert _FORM in text, f"{name} does not name the private form as {_FORM!r}"
        assert "only confidential channel" in text, f"{name} dropped 'only confidential channel'"
        assert "No email address is published here on purpose" in text, f"{name} dropped the no-email sentence"
        assert "reaches the repository owner directly" in text, f"{name} dropped 'reaches the repository owner directly'"


def test_the_file_publishes_no_email_and_no_url():
    text = _read(COC)
    assert not _EMAIL.findall(text), f"{COC} publishes an email address: {_EMAIL.findall(text)}"
    assert not _URL.findall(text), f"{COC} publishes a URL: {_URL.findall(text)}"


def test_only_maintainer_claim_is_not_contradicted_by_the_tree():
    assert "only maintainer" in _flat(_read(COC))
    tracked = _tracked()
    owners = sorted(p for p in _CODEOWNERS_PLACES if p in tracked)
    assert not owners, f"a CODEOWNERS file exists ({owners}) while {COC} says there is one maintainer"
    dependabot = _read(".github/dependabot.yml")
    named = re.findall(r"^\s*(reviewers|assignees)\s*:", dependabot, re.MULTILINE)
    assert not named, f".github/dependabot.yml names {named} while {COC} says there is one maintainer"


def test_sections_exist_in_order_under_one_title():
    heads = _headings(_read(COC))
    assert heads[0] == (1, "Code of Conduct"), heads
    assert sum(1 for level, _ in heads if level == 1) == 1, f"more than one top-level title: {heads}"
    assert [t for level, t in heads if level == 2] == ["The standard", "Scope", "Reporting", "Enforcement"], heads


def test_file_is_ascii_lf_without_tabs_or_trailing_space():
    raw = (REPO_ROOT / COC).read_bytes()
    assert raw.isascii(), "non-ASCII byte in the code of conduct"
    assert b"\r" not in raw, "CR in the code of conduct"
    assert b"\t" not in raw, "tab in the code of conduct"
    assert raw.endswith(b"\n") and not raw.endswith(b"\n\n"), "file must end in exactly one newline"
    bad = [i + 1 for i, line in enumerate(raw.decode().split("\n")) if line != line.rstrip()]
    assert not bad, f"trailing space on lines {bad}"


def test_scanners_are_live():
    assert _resolve(".github/CONTRIBUTING.md", "./CODE_OF_CONDUCT.md") == ".github/CODE_OF_CONDUCT.md"
    assert _resolve("README.md", "./.github/CODE_OF_CONDUCT.md#x") == ".github/CODE_OF_CONDUCT.md"
    assert _resolve("README.md", "https://x.y/z") == "" and _resolve("README.md", "#top") == ""
    assert _resolve(".github/A.md", "../LICENSE") == "LICENSE"
    assert _links_to(".github/A.md", "see [c](./CODE_OF_CONDUCT.md)", COC) == ["./CODE_OF_CONDUCT.md"]
    assert _links_to(".github/A.md", "see [c](./OTHER.md)", COC) == []
    assert _EMAIL.findall("write a.b@example.org now") == ["a.b@example.org"]
    assert not _EMAIL.findall("no address @ here")
    assert _URL.findall("see https://example.org/x and www.example.org") == [
        "https://example.org/x",
        "www.example.org",
    ]
    assert not _URL.findall("plain prose")
    assert _headings("# A\n\ntext\n## B\n### C\n") == [(1, "A"), (2, "B"), (3, "C")]
    assert _flat("a\n  b   c") == "a b c"
