"""S144-R-31 (b1), S144-P-1106 - the dead overlay status-bar reads are gone.

Why they were dead (measured 2026-12-14, every tracked surface, docs/_archive
and the append-only history files excluded and then re-checked):

  - `self._overlay` is only ever `{}`: BaseCoach.__init__ and TftCoach.__init__
    assign the empty dict and NOTHING writes a key into it - no `_overlay[...]`
    store, no `.update`, no `setattr` and no assignment from app/, main.py,
    core/, ops/, dashboard/, modes/ or coach_integration/ (the tkinter overlay
    that once filled it was retired). Only test fakes ever put a key in it.
  - So `coaches/aram_coach.py` read `self._overlay.get("ai_bar")` (twice) and
    `.get("coach_bar")` into locals that were always None, and the guarded
    `set_scanning` / `set_done` / `set_calling` calls never ran. Those methods
    have no implementation anywhere in the repo.
  - `core/hotkeys.py` `_trigger_force_scan` read `getattr(coach, "_overlay")`
    and called `ai_bar.set_force_scan()` - never reached for the same reason.
    Its live half, resetting each coach's `_last_vision` to 0.0, stays.

The precedent is RM-1308 (tests/test_tft_live_analysis_ai_bar_removed_s144p66.py),
which removed the same dead ai_bar chain from tft/tft_live_analysis.py.

Still to go (its own slice): the now write-only `self._overlay = {}` init in
BaseCoach / TftCoach and the test fakes that assign it. This guard pins the
READS only: an `_overlay` attribute in a Store context is allowed here.

If you find yourself adding any of these back, first confirm a real consumer
(a defined status-bar object that something actually stores in `_overlay`).
"""
from __future__ import annotations

import ast
from pathlib import Path

from core import hotkeys

REPO = Path(__file__).resolve().parent.parent

DEAD_KEYS = {"ai_bar", "coach_bar"}
DEAD_CALLS = {"set_scanning", "set_calling", "set_force_scan"}


def _scanned() -> list[Path]:
    files = sorted(p for p in (REPO / "coaches").rglob("*.py")
                   if "__pycache__" not in p.parts)
    files.append(REPO / "core" / "hotkeys.py")
    return files


def _offences(src: str) -> list[str]:
    found = []
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Constant) and node.value in DEAD_KEYS | {"_overlay"}:
            found.append(f"string {node.value!r} line {node.lineno}")
        elif isinstance(node, ast.Attribute):
            if node.attr in DEAD_CALLS:
                found.append(f".{node.attr} line {node.lineno}")
            elif node.attr == "_overlay" and isinstance(node.ctx, ast.Load):
                found.append(f"read of ._overlay line {node.lineno}")
    return found


def test_scan_covers_the_two_former_readers():
    """Anchor: an empty or wrong file set would pass the absence check."""
    rels = {p.relative_to(REPO).as_posix() for p in _scanned()}
    assert "coaches/aram_coach.py" in rels
    assert "core/hotkeys.py" in rels
    assert "coaches/_base_coach.py" in rels
    assert len(rels) > 10


def test_the_scan_still_bites():
    """Positive control: each removed shape is caught by _offences."""
    removed = (
        '_ai = self._overlay.get("ai_bar") if self._overlay else None\n'
        '_cb = self._overlay.get("coach_bar")\n'
        '_cb.set_calling()\n'
        'overlay = getattr(coach, "_overlay", None)\n'
        'ai_bar.set_force_scan()\n'
        '_ai.set_scanning(0)\n'
    )
    hits = _offences(removed)
    for needle in ("'ai_bar'", "'coach_bar'", ".set_calling",
                   "'_overlay'", ".set_force_scan", ".set_scanning",
                   "read of ._overlay"):
        assert any(needle in h for h in hits), (needle, hits)
    # The write-only init is out of this slice and must not be flagged.
    assert _offences("self._overlay: dict = {}\nself._overlay = {}\n") == []


def test_no_overlay_bar_read_is_left():
    bad = {}
    for path in _scanned():
        hits = _offences(path.read_text(encoding="utf-8"))
        if hits:
            bad[path.relative_to(REPO).as_posix()] = hits
    assert bad == {}


class _Coach:
    def __init__(self, overlay):
        self._overlay = overlay
        self._last_vision = 123.0


def test_force_scan_resets_the_timer_and_signals_no_bar(monkeypatch, tmp_path):
    """The live half stays: _last_vision is zeroed. The dead half is gone:
    a bar planted in _overlay is never called."""
    monkeypatch.setattr(hotkeys, "_APP_DIR", tmp_path)
    seen = []

    class _Bar:
        def set_force_scan(self):
            seen.append("bar")

    coach = _Coach({"ai_bar": _Bar()})
    monkeypatch.setattr(hotkeys, "_coaches", [coach])
    hotkeys._trigger_force_scan()
    assert coach._last_vision == 0.0
    assert seen == []
    assert (tmp_path / "data" / "force_scan.json").is_file()
