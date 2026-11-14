"""S144-P-921 - the pointers and claims in ``docs/CITE_BY_SYMBOL.md`` are pinned against the tree.

``docs/CITE_BY_SYMBOL.md`` is a public document whose whole subject is that "a citation that RESOLVES is not a
citation that is RIGHT", and its own pointers had rotted in exactly that way. Measured 2026-11-14 over the tracked tree:
  * it sent a reader to ``WAKEUP_NOTES.md`` for the heading sentence "A CITATION THAT RESOLVES IS NOT A CITATION THAT
    IS RIGHT." and the 26 / 97 / 140-line figures; ``WAKEUP_NOTES.md`` keeps the last 2-3 sessions only, so the phrase
    now lives in ``docs/history_notes.md`` alone (zero hits in ``WAKEUP_NOTES.md``);
  * it sent a reader to ``ROADMAP.md`` for the archived "three small lanes" row carrying the CITE THE PIN note and the
    ``:474`` -> ``:480`` drift; the row was relocated to ``docs/ROADMAP_HISTORY.md`` and ``ROADMAP.md`` holds only a
    pointer line, without either the note or the drift;
  * it quoted ``CLAUDE.md``'s boundary paragraph as "BY SYMBOL only, never by line number", which is not the text
    (the rule reads "Name pinned artifacts by SYMBOL only (...), never by line number").

Pinned here, each claim read from the file itself:
  * the document carries no ``file:line`` citation (its "Self-consistency note"), and is 7-bit ASCII;
  * every backticked repo-file token resolves to a tracked file;
  * each "Provenance" pointer holds the phrase the document attributes to it;
  * the two byte pins have exactly one anchored definition site (the section 5 worked example), the
    ``sorted(SHARED_SHA256)`` consumer exists, and ``CHANNEL_VERSION`` is a marker line that ``_VERSION_RE`` matches;
  * the ``docs/CHANNEL.md`` headings ``## 0.`` through ``## 9.`` and the ``docs/PORTABLE_PROJECT_CONVENTIONS.md``
    section-number prose both resolve;
  * the licence block (Apache-2.0, ``Copyright 2026 Moonbeam``, the named repository) agrees with ``LICENSE`` and
    ``README.md``.

Not pinned: the 2026-10-02 hit counts (17 / 9 / 4 / 1 and 9) are dated measurements, labelled as such in the document,
and only the "exactly one anchored definition" half of them is a standing claim.
"""
from __future__ import annotations

import re
import subprocess

from tests._repo_walk import REPO_ROOT

_DOC = "docs/CITE_BY_SYMBOL.md"
_TEXT = (REPO_ROOT / _DOC).read_text(encoding="utf-8")
_FILE_TOKEN = re.compile(r"`((?:[\w.-]+/)*[\w.-]+\.(?:py|md|txt|json|ps1|yml))`")
_LINE_CITE = re.compile(r"\.(?:py|md|txt|json|ps1):[0-9]+")


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _tracked() -> set[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=REPO_ROOT, capture_output=True, check=True,
    ).stdout.decode("utf-8")
    return {p for p in out.split("\0") if p}


def _anchored_definitions(symbol: str) -> list[str]:
    """Tracked .py files with a line starting `SYMBOL =` (the section 5 anchored pattern)."""
    pattern = re.compile(r"^" + re.escape(symbol) + r"\s*=", re.MULTILINE)
    hits = []
    for rel in sorted(p for p in _tracked() if p.endswith(".py")):
        if pattern.search(_read(rel)):
            hits.append(rel)
    return hits


def test_reader_is_live():
    tokens = set(_FILE_TOKEN.findall(_TEXT))
    assert len(tokens) >= 10, tokens
    assert {"CLAUDE.md", "BACKLOG.md", "tests/test_loop_concurrency.py", "docs/CHANNEL.md"} <= tokens


def test_document_has_no_file_line_citation_and_is_ascii():
    assert not _LINE_CITE.findall(_TEXT), _LINE_CITE.findall(_TEXT)
    _TEXT.encode("ascii")
    assert "\r" not in _TEXT


def test_every_backticked_file_token_is_tracked():
    tracked = _tracked()
    missing = sorted(t for t in set(_FILE_TOKEN.findall(_TEXT)) if t not in tracked)
    assert not missing, f"{_DOC} names files that are not tracked: {missing}"


def test_provenance_pointers_hold_the_phrase_attributed_to_them():
    # The heading sentence and the 26 / 97 / 140 figures: docs/history_notes.md, not the rolling WAKEUP_NOTES.md.
    sentence = "A CITATION THAT RESOLVES IS NOT A CITATION THAT IS RIGHT."
    history = _read("docs/history_notes.md")
    assert sentence in history
    assert "by 26, 97 and about 140 lines" in history.replace("\n", " ")
    assert "WAKEUP_NOTES.md" not in _TEXT, "WAKEUP_NOTES.md keeps 2-3 sessions; cite docs/history_notes.md"
    assert "docs/history_notes.md" in _TEXT
    # The archived "three small lanes" row: CITE THE PIN note and the :474 -> :480 drift live in ROADMAP_HISTORY.md.
    roadmap_history = _read("docs/ROADMAP_HISTORY.md")
    assert "three small lanes" in roadmap_history
    assert "CITE THE PIN" in roadmap_history and "`:474` had drifted to `:480`" in roadmap_history
    assert "CITE THE PIN" not in _read("ROADMAP.md")
    assert "docs/ROADMAP_HISTORY.md" in _TEXT
    # RM-499 is the request this document answers.
    assert "RM-499" in _TEXT and "RM-499" in _read("BACKLOG.md")
    # CLAUDE.md: the boundary rule and the pinned-by-symbol example form the document quotes.
    claude = _read("CLAUDE.md")
    assert "by SYMBOL only" in claude and "never by line number" in claude
    assert "pinned by `SHARED_SHA256` in `tests/test_loop_concurrency.py`" in claude
    assert '"BY SYMBOL only, never by line number"' not in _TEXT


def test_the_two_byte_pins_have_exactly_one_anchored_definition():
    assert _anchored_definitions("SHARED_SHA256") == ["tests/test_loop_concurrency.py"]
    assert _anchored_definitions("CHANNEL_PIN") == ["tests/test_channel_doc_pin.py"]
    assert 'sorted(SHARED_SHA256)' in _read("tests/test_loop_concurrency.py")


def test_channel_doc_marker_and_headings_resolve():
    pin_test = _read("tests/test_channel_doc_pin.py")
    match = re.search(r"^_VERSION_RE = re\.compile\((.+)\)$", pin_test, re.MULTILINE)
    assert match, "_VERSION_RE is the symbol the document names"
    channel = _read("docs/CHANNEL.md")
    assert re.search(r"^CHANNEL_VERSION: (\d+)$", channel, re.MULTILINE)
    headings = re.findall(r"^## (\d+)\. (.+)$", channel, re.MULTILINE)
    numbers = [int(n) for n, _ in headings]
    assert numbers[:10] == list(range(10)), numbers
    assert dict((int(n), t) for n, t in headings)[0] == "Roster"
    assert dict((int(n), t) for n, t in headings)[9] == "The joint re-pin round"
    assert "## 0. Roster" in _TEXT and "## 9. The joint re-pin round" in _TEXT


def test_portable_conventions_section_prose_resolves():
    conv = _read("docs/PORTABLE_PROJECT_CONVENTIONS.md")
    assert "Refresh protocol in section 18" in conv
    assert "Section 4 and section 11 exist for this" in conv
    assert re.search(r"^## 18\. Refresh protocol", conv, re.MULTILINE)
    assert re.search(r"^## 4\. ", conv, re.MULTILINE) and re.search(r"^## 11\. ", conv, re.MULTILINE)


def test_needle_arm_docstring_quote_resolves():
    assert "Never matches a code on its own" in _read("tools/sibling_name_sweep.py")
    assert "Never matches a code on its own" in _TEXT


def test_licence_block_agrees_with_licence_and_readme():
    licence = _read("LICENSE")
    assert "Apache License" in licence and "Version 2.0" in licence
    assert "Apache-2.0" in _TEXT
    assert "Copyright 2026 Moonbeam" in licence and "`Copyright 2026 Moonbeam`" in _TEXT
    repo = re.search(r"\*\*Repository:\*\* `([\w.-]+/[\w.-]+)`", _TEXT)
    assert repo, "the licence block names the repository"
    assert f"github.com/{repo.group(1)}" in _read("README.md")


def test_probe_line_cite_pattern_sees_a_citation_and_ignores_a_symbol():
    assert _LINE_CITE.findall("see tests/x.py:480 for it")
    assert _LINE_CITE.findall("see docs/x.md:12")
    assert not _LINE_CITE.findall("`SHARED_SHA256` in `tests/x.py` and the `:480` drift")
