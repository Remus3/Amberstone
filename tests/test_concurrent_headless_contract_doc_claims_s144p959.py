"""S144-P-959 - the RC-specific claims in ``docs/CONCURRENT_HEADLESS_CONTRACT.md`` are pinned against the tree.

The page is a portable three-project contract (2026-08-01, roster update 2026-09-06) and no test pinned it. Read
against the tree (2026-11-14) five statements about RC itself had drifted: it named a ``MAX_CONCURRENT_SLOTS``
constant that exists nowhere (the governor's N is the config key ``max_concurrent_lanes``), a byte-identity test
``..._to_lw`` that is now ``..._to_the_carrier``, the superseded pin ``1c4f8af4`` as if live, the Desktop as RC's
hand-off location (it is ``RC-NEXT-SESSION.txt`` in the repo root since 2026-09-06), and a .gitignore line-number cite for a
rule that moved. Section 14 also still said the third loop "joins next".

Pinned here, every value read from the files and never from the doc:
  * the doc is 7-bit ASCII, LF only, and the Status section is the first heading after the title block;
  * ``MAX_CONCURRENT_SLOTS`` is defined nowhere outside this doc, and ``max_concurrent_lanes`` is a key the loop
    controller reads and the shipped config sets to the value the doc says (3);
  * every test name the doc backticks as a byte-identity test exists in ``tests/test_loop_concurrency.py`` or is
    marked as the old name; the superseded pin is no longer a key of ``SHARED_SHA256``'s current digests;
  * the hand-off the doc says RC uses is ``ops/loop/intents.py`` ``DEFAULT_NEXT_SESSION_PATH`` and is not a Desktop path;
  * the doc cites no ``.gitignore`` line number and ``.gitignore`` really carries the ``.claude/`` pattern;
  * Section 14 no longer says the third loop "joins next".
"""
from __future__ import annotations

import json
import re
import subprocess

from tests._repo_walk import REPO_ROOT

_DOC = "docs/CONCURRENT_HEADLESS_CONTRACT.md"
_RAW = (REPO_ROOT / _DOC).read_bytes()
_TEXT = _RAW.decode("utf-8")
_FLAT = " ".join(_TEXT.split())


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def test_doc_is_ascii_lf_and_opens_on_its_status():
    assert all(b < 0x80 for b in _RAW)
    assert b"\r" not in _RAW
    heads = [ln for ln in _TEXT.splitlines() if ln.startswith("## ")]
    assert heads[0].startswith("## Status"), heads[0]
    assert "S144-P-959" in heads[0]


def test_max_concurrent_slots_is_not_a_symbol_and_the_real_key_is_read_and_set():
    """The doc names MAX_CONCURRENT_SLOTS only as an absent symbol."""
    out = subprocess.run(
        ["git", "grep", "-l", "MAX_CONCURRENT_SLOTS", "--", "*.py"], cwd=REPO_ROOT, capture_output=True, text=True, check=False,
    ).stdout
    hits = [ln for ln in out.splitlines() if ln]
    assert hits in ([], ["tests/test_concurrent_headless_contract_doc_claims_s144p959.py"]), hits
    assert "No `MAX_CONCURRENT_SLOTS` symbol exists" in _FLAT
    controller = _read("ops/loop/loop_controller.py")
    assert 'CFG.get("max_concurrent_lanes"' in controller
    cfg = json.loads(_read("ops/loop/config.json"))
    assert cfg["max_concurrent_lanes"] == 3
    assert "`max_concurrent_lanes` stays 3" in _FLAT
    assert "(3 in `ops/loop/config.json`" in _FLAT


def test_byte_identity_test_names_resolve_and_the_old_pin_is_marked_superseded():
    conc = _read("tests/test_loop_concurrency.py")
    assert "def test_shared_modules_are_byte_identical_to_the_carrier" in conc
    assert "def test_shared_modules_are_byte_identical_to_lw" not in conc
    for name in re.findall(r"`(test_shared_modules_are_byte_identical_to_[a-z_]+)`", _TEXT):
        assert name == "test_shared_modules_are_byte_identical_to_the_carrier", name
    # The old pin survives only as a comment ("previous ..."), never as a live digest literal.
    block = conc.split("SHARED_SHA256 = {", 1)[1].split("\n}", 1)[0]
    live = "\n".join(ln for ln in block.splitlines() if not ln.strip().startswith("#"))
    assert re.findall(r'"[0-9a-f]{64}"', live), "no live digest literal found"
    assert "1c4f8af43ff349709c11bf3fe622e922b24cb720771c49a522b13a4d5e58c492" not in live
    assert "(since superseded; read the live digests from `SHARED_SHA256`)" in _FLAT


def test_rc_hand_off_is_the_repo_root_file_not_the_desktop():
    intents = _read("ops/loop/intents.py")
    assert 'REPO_PREFIX = "RC"' in intents
    assert 'DEFAULT_NEXT_SESSION_PATH = f"{REPO_PREFIX}-NEXT-SESSION.txt"' in intents
    assert "**RC no longer does this (2026-09-06).**" in _FLAT
    assert "`RC-NEXT-SESSION.txt` in the repo root" in _FLAT


def test_gitignore_is_cited_by_pattern_not_by_line():
    assert not re.search(r"\.gitignore:\d+", _TEXT)
    assert any(ln.strip() == ".claude/" for ln in _read(".gitignore").splitlines())


def test_the_third_loop_is_no_longer_said_to_join_next():
    assert "The third joins next" not in _FLAT
    assert "the third has since joined" in _FLAT
