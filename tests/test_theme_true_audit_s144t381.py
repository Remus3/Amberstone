"""s144 true-audit (lane 8, cycle 381): core/theme.py.

core/theme.py has exactly one live reader: the FROZEN game-end handler
app/_game_lifecycle.py, which runs ``gm not in EXCLUDED_MODES`` on the raw
Live Client ``gameMode`` OUTSIDE any try (game_reader/snapshot_normalizer.py
stores ``game_info.get("gameMode", ...)`` unconverted). Findings pinned here:

  S144-T-1262  a container gameMode (list / dict / set) made that membership
               test raise TypeError (unhashable), aborting on_game_end before
               the coaching fields were blanked, the coach reset and the client
               envelope published. Membership now never raises; a non-text
               mode is "not excluded", so save_rating (inside its own try)
               decides, exactly as for None before.
  S144-T-1263  the pre-filter used a different rule from the authoritative gate
               performance_tracker.is_valid_match (case-folded, plus the
               TUTORIAL / PRACTICE prefixes). It now applies the same rule; a
               differential test holds the two together.
  S144-T-1264  the module claimed to be the "single source of truth" for
               colors, fonts, zone geometry and grade colors. It defined no
               fonts, and its GRADE_COLORS disagreed with the one the rating
               pipeline renders (performance_tracker.GRADE_COLORS); 17 of its
               19 other names had no reader anywhere (tkinter-era panels, ui/
               is gone). The dead names are removed; the surface is pinned.
  S144-T-1265  TAB_COLORS (pinned by the RM-141 jade test) was a shared mutable
               dict any importer could rewrite process-wide; it is read-only.
"""
from __future__ import annotations

import queue
import sys
import types

import pytest

import performance_tracker as pt
from core import theme

_CONTAINERS = ([], ["PRACTICETOOL"], {}, {"PRACTICETOOL": 1}, set(), {"TUTORIAL"})
_NON_TEXT_HASHABLE = (None, 0, 5, 1.5, True, b"PRACTICETOOL", ("PRACTICETOOL",))
_MODE_CORPUS = (
    "PRACTICETOOL", "TUTORIAL", "TUTORIAL_MODULE_1", "TUTORIAL_MODULE_2",
    "TUTORIAL_MODULE_3", "TUTORIAL_MODULE_4", "practicetool", "PracticeTool",
    "tutorial_module_1", "PRACTICE", "PRACTICETOOL2", " PRACTICETOOL",
    "PRACTICETOOL ", "CLASSIC", "ARAM", "KIWI", "CHERRY", "URF", "TFT", "",
    " ", "classic", "NOTPRACTICE", "XTUTORIAL",
)


# ---------------------------------------------------------- S144-T-1262

@pytest.mark.parametrize("mode", _CONTAINERS, ids=repr)
def test_container_mode_membership_never_raises(mode):
    assert (mode in theme.EXCLUDED_MODES) is False
    assert (mode not in theme.EXCLUDED_MODES) is True


@pytest.mark.parametrize("mode", _NON_TEXT_HASHABLE, ids=repr)
def test_non_text_mode_is_not_excluded(mode):
    # Unchanged for every hashable non-text value (None was already "not
    # excluded"); save_rating stays the gate for those.
    assert (mode in theme.EXCLUDED_MODES) is False


class _App:
    def __init__(self, state):
        self._game_state = state
        self._tft_mode = False
        self._arena_mode = False
        self._brawl_mode = False
        self._aram_mode = False
        self._tft_coach = None
        self._tft_worker = None
        self._sr_aram_worker = None
        self._coach = None
        self.data = {}
        self._tft_q = queue.Queue()
        self.written = []
        self.envelopes = []

    def _write_data(self, fields=None):
        self.written.append(fields)

    def _update_envelope(self, *a, **k):
        self.envelopes.append(a)


@pytest.mark.parametrize("mode", _CONTAINERS, ids=repr)
def test_game_end_with_container_mode_still_clears_coaching(monkeypatch, mode):
    from app import _game_lifecycle as gl

    monkeypatch.setattr(gl, "HAS_POSTGAME", False)
    fake_rlw = types.ModuleType("lib.rewind_live_writer")
    fake_rlw.schedule_live_insert = lambda app: None
    monkeypatch.setitem(sys.modules, "lib.rewind_live_writer", fake_rlw)
    saved = []

    def _fake_save(*a, report=None, **k):
        saved.append(a)
        return ("", [])

    monkeypatch.setattr(gl, "save_rating", _fake_save, raising=False)
    monkeypatch.setattr(gl, "HAS_TRACKER", True)
    app = _App({"game_mode": mode, "champion": "Ahri"})
    gl.GameLifecycleManager(app).on_game_end()
    assert app.written, "coaching fields were never blanked"
    assert app.envelopes, "client envelope was never published"
    assert len(saved) == 1  # not excluded: save_rating (in its try) decides


def test_game_end_with_practice_tool_skips_rating(monkeypatch):
    from app import _game_lifecycle as gl

    monkeypatch.setattr(gl, "HAS_POSTGAME", False)
    fake_rlw = types.ModuleType("lib.rewind_live_writer")
    fake_rlw.schedule_live_insert = lambda app: None
    monkeypatch.setitem(sys.modules, "lib.rewind_live_writer", fake_rlw)
    saved = []
    monkeypatch.setattr(gl, "save_rating", lambda *a, **k: saved.append(a) or ("", []),
                        raising=False)
    monkeypatch.setattr(gl, "HAS_TRACKER", True)
    app = _App({"game_mode": "PRACTICETOOL", "champion": "Ahri"})
    gl.GameLifecycleManager(app).on_game_end()
    assert saved == []
    assert app.written


# ---------------------------------------------------------- S144-T-1263

@pytest.mark.parametrize("mode", _MODE_CORPUS, ids=repr)
def test_prefilter_matches_authoritative_gate(mode):
    """Excluded here iff performance_tracker.is_valid_match rejects the mode
    (game_seconds held well past its 180 s floor so only the mode decides)."""
    gate_rejects = not pt.is_valid_match({"game_mode": mode, "game_seconds": 9999})
    assert (mode in theme.EXCLUDED_MODES) is gate_rejects


def test_case_and_prefix_variants_are_excluded():
    for mode in ("practicetool", "Tutorial_Module_2", "TUTORIAL_MODULE_4", "PRACTICE"):
        assert mode in theme.EXCLUDED_MODES, mode
    for mode in ("CLASSIC", "ARAM", "", " PRACTICETOOL", "XTUTORIAL"):
        assert mode not in theme.EXCLUDED_MODES, mode


def test_members_match_performance_tracker():
    assert isinstance(theme.EXCLUDED_MODES, frozenset)
    assert set(theme.EXCLUDED_MODES) == pt._EXCLUDED_MODES
    assert len(theme.EXCLUDED_MODES) == 5


# ---------------------------------------------------------- S144-T-1264

def test_public_surface_is_only_the_read_names():
    public = {n for n in vars(theme) if n.isupper() and not n.startswith("_")}
    assert public == {"EXCLUDED_MODES", "TAB_COLORS"}


def test_no_competing_grade_colors():
    assert not hasattr(theme, "GRADE_COLORS")
    assert set(pt.GRADE_COLORS) == {"S", "A", "B", "C", "D", "F"}


# ---------------------------------------------------------- S144-T-1265

def test_tab_colors_read_only():
    before = dict(theme.TAB_COLORS)
    with pytest.raises(TypeError):
        theme.TAB_COLORS["JADE"] = "#000000"
    with pytest.raises(TypeError):
        del theme.TAB_COLORS["SR"]
    assert dict(theme.TAB_COLORS) == before
    assert set(before) == {"ARAM", "SR", "ARENA", "BRAWL", "TFT"}
    assert "JADE" not in theme.TAB_COLORS
