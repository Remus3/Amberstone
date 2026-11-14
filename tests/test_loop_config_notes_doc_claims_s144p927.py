"""S144-P-927 - the factual claims in ``docs/LOOP_CONFIG_NOTES.md`` are pinned against the config files and readers.

``tests/test_loop_config_notes_relocated.py`` pins the notes' headings, the load-bearing sentences and one index line
per variant, but never the statements the doc makes ABOUT the tree. Read against the tree (2026-11-14) one was stale:
the opening paragraph lists every reader of ``ops/loop/config.json`` "by exact name" and omitted
``ops/loop/launch_loop.ps1``, which opens the chosen config and reads ``claude_window_title`` to bind the window.

Pinned here, each value read from the files and never from the doc:
  * the reader list in the opening paragraph names tracked files, and the set of files that open the loop config by
    a code-form path (a ``"loop" / "config.json"`` join, ``_HERE / "config.json"``, ``Join-Path $PSScriptRoot
    "config.json"`` or an ``ops\\loop\\config[.dry].json`` literal) is exactly that list minus ``ops/loop/adjudicator.py``,
    which never opens the file and takes its ``claude_adjudicator`` block from the controller's config;
  * the variant lines say what the variants are: ``config.dry-budget.json`` equals ``config.dry.json`` minus exactly
    its three window / exe keys and carries no ``ceiling_usd``; ``config.dry-hang.json`` differs from it only by
    ``cycle_deadline_sec`` 15 against 120; ``config.live1.json`` has ``max_cycles`` 1 and a no-push suffix;
    ``config.fixed.json`` has ``fixed_directive`` (10 scouts); ``config.gate.json`` and ``config.p5.json`` run the
    ``sdk`` channel; ``config.p5.json``, ``config.overlay.json`` and ``config.rc2.json`` carry ``cycle_command``;
    ``config.mdclean.json`` has 8 cycles and ``launch_mdclean.ps1`` names it;
  * ``launch_loop.ps1`` defaults ``-Mode live`` to ``config.json`` and the other mode to ``config.dry.json``;
  * every test file the doc names exists and is tracked, and the four tests the doc says sweep
    ``ops/loop/config*.json`` by glob really contain that glob.
"""
from __future__ import annotations

import json
import re
import subprocess

from tests._repo_walk import REPO_ROOT

_DOC = "docs/LOOP_CONFIG_NOTES.md"
_TEXT = (REPO_ROOT / _DOC).read_text(encoding="utf-8")
_LOOP = REPO_ROOT / "ops" / "loop"

_CODE_FORMS = (
    re.compile(r"\"loop\"\s*/\s*\"config\.json\""),
    re.compile(r"_HERE\s*/\s*\"config\.json\""),
    re.compile(r"Join-Path\s+\$PSScriptRoot\s+\"config\.json\""),
    re.compile(r"ops\\loop\\config(\.dry)?\.json"),
)
_NEVER_OPENS = {"ops/loop/adjudicator.py"}


def _tracked(*patterns: str) -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z", "--", *patterns], cwd=REPO_ROOT, capture_output=True,
                         check=True, text=True).stdout
    return [p for p in out.split("\0") if p]


def _cfg(name: str) -> dict:
    return json.loads((_LOOP / name).read_text(encoding="utf-8"))


def _doc_readers() -> set[str]:
    head = " ".join(_TEXT.split("Rules:", 1)[0].split())
    listed = head.split("by exact name (", 1)[1].split(")", 1)[0]
    return set(re.findall(r"`([^`]+)`", listed))


def _code_readers() -> set[str]:
    skip = ("tests/", "ops/fleet_kit/", "docs/", "agents/agent3/")
    found = set()
    for rel in _tracked("*.py", "*.ps1"):
        if rel.startswith(skip):
            continue
        text = (REPO_ROOT / rel).read_text(encoding="utf-8", errors="replace")
        if any(rx.search(text) for rx in _CODE_FORMS):
            found.add(rel)
    return found


def test_the_doc_is_ascii_and_lf():
    raw = (REPO_ROOT / _DOC).read_bytes()
    assert raw.isascii() and b"\r\n" not in raw


def test_reader_list_is_exactly_the_files_that_open_the_loop_config():
    listed = _doc_readers()
    assert len(listed) >= 7, listed
    tracked = set(_tracked(*sorted(listed)))
    assert listed <= tracked, f"{_DOC} names untracked readers: {sorted(listed - tracked)}"
    actual = _code_readers()
    assert len(actual) >= 6, actual
    assert actual == listed - _NEVER_OPENS, (
        f"readers of ops/loop/config*.json differ from the opening paragraph of {_DOC}: "
        f"open it but not listed: {sorted(actual - listed)}; listed but never open it: {sorted(listed - actual - _NEVER_OPENS)}")


def test_adjudicator_takes_its_block_from_the_controller_not_from_disk():
    text = (REPO_ROOT / "ops/loop/adjudicator.py").read_text(encoding="utf-8")
    assert 'self.cfg.get("claude_adjudicator")' in text
    assert not any(rx.search(text) for rx in _CODE_FORMS)


def test_launch_loop_picks_config_by_mode_and_reads_the_window_title():
    text = (_LOOP / "launch_loop.ps1").read_text(encoding="utf-8")
    assert re.search(r'\$Mode -eq "live"\) \{ "\$root\\ops\\loop\\config\.json" \} '
                     r'else \{ "\$root\\ops\\loop\\config\.dry\.json" \}', text)
    assert "(Get-Content $Cfg -Raw | ConvertFrom-Json).claude_window_title" in text
    assert "`-Mode live` defaults to `config.json` and `-Mode dry` to `config.dry.json`" in " ".join(_TEXT.split())


def test_dry_variants_are_what_the_index_says():
    dry, budget, hang = _cfg("config.dry.json"), _cfg("config.dry-budget.json"), _cfg("config.dry-hang.json")
    assert set(dry) - set(budget) == {"claude_exe", "claude_window_title", "dryrun_window_title"}
    assert set(budget) <= set(dry)
    assert all(budget[k] == dry[k] for k in budget)
    assert "ceiling_usd" not in budget and "ceiling_usd" not in dry
    assert dry["cycle_deadline_sec"] == 120
    assert hang["cycle_deadline_sec"] == 15
    assert {k: v for k, v in hang.items() if k != "cycle_deadline_sec"} == {
        k: v for k, v in budget.items() if k != "cycle_deadline_sec"}


def test_live_and_fixed_variants_are_what_the_index_says():
    live1, fixed = _cfg("config.live1.json"), _cfg("config.fixed.json")
    assert live1["max_cycles"] == 1 and live1["dry_run"] is False
    suffix = live1["directive_suffix"]
    assert "commit locally" in suffix and "DO NOT push" in suffix
    assert isinstance(fixed.get("fixed_directive"), str) and "Fan out 10 parallel sub-agents" in fixed["fixed_directive"]
    assert "config.fixed.json" in (_LOOP / "executor.py").read_text(encoding="utf-8")


def test_sdk_and_cycle_command_variants_are_what_the_index_says():
    for name in ("config.gate.json", "config.p5.json"):
        assert _cfg(name)["channel"] == "sdk", name
    for name in ("config.p5.json", "config.overlay.json", "config.rc2.json"):
        assert isinstance(_cfg(name).get("cycle_command"), str) and _cfg(name)["cycle_command"], name
    assert "/RC2-Continue" in _cfg("config.rc2.json")["cycle_command"]
    assert "/overlay-build-continue" in _cfg("config.overlay.json")["cycle_command"]
    assert "one line" in _cfg("config.p5.json")["cycle_command"].lower() or "ONE line" in _cfg("config.p5.json")["cycle_command"]
    assert _cfg("config.mdclean.json")["max_cycles"] == 8
    assert "config.mdclean.json" in (_LOOP / "launch_mdclean.ps1").read_text(encoding="utf-8")


def test_named_tests_exist_and_the_glob_sweepers_really_glob():
    named = sorted(set(re.findall(r"`(tests/test_[a-z0-9_]+\.py)`", _TEXT)))
    assert len(named) >= 6, named
    assert set(named) <= set(_tracked(*named)), "the doc names a test that is not tracked"
    sweepers = ("tests/test_loop_adjudicator.py", "tests/test_loop_concurrency.py",
                "tests/test_rm511_model_pins_current.py", "tests/test_rm516_coach_vision_model_pins.py")
    flat = " ".join(_TEXT.split())
    for rel in sweepers:
        assert "config*.json" in (REPO_ROOT / rel).read_text(encoding="utf-8"), rel
        assert rel in flat, f"{_DOC} no longer names the glob sweeper {rel}"
