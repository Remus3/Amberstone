"""
core/theme.py - mode constants shared with the frozen app/ package.

Two names, each with a measured reader:

  EXCLUDED_MODES  app/_game_lifecycle.py on_game_end: ``gm not in
                  EXCLUDED_MODES`` decides whether a finished game's
                  performance rating is saved. ``gm`` is the raw Live Client
                  ``gameMode`` (game_reader/snapshot_normalizer.py stores it
                  unconverted) and the test runs OUTSIDE any try, so membership
                  here must never raise.
  TAB_COLORS      pinned by tests/test_state_builder_jade_mode_file.py (RM-141:
                  no jade tab until a live game proves the mode).

Both are immutable: a module constant is process-wide state, and this module
is in ops/rc_dev_runtime.py SAFE_RELOAD_MODULES.

s144 true-audit (S144-T-1264): the module used to call itself the single
source of truth for colors, fonts, zone geometry and grade colors. It defined
no fonts; its GRADE_COLORS disagreed with the one the rating pipeline renders
(performance_tracker.GRADE_COLORS); and every other color / zone constant had
no reader (the tkinter panels that used them, ui/, are gone). Those names were
removed. Dashboard colors live in web/css.
"""
from __future__ import annotations

from types import MappingProxyType

# -- Excluded game modes (no performance rating saved) ------------------------

_EXCLUDED_PREFIXES = ("TUTORIAL", "PRACTICE")


class _ExcludedModes(frozenset):
    """The canonical upper-case mode names, with a membership test that
    applies performance_tracker.is_valid_match's mode rule and never raises.

    ``mode in EXCLUDED_MODES`` is True iff ``mode`` is text whose upper-case
    form is a member or starts with TUTORIAL / PRACTICE - the same rule as
    the authoritative gate (no strip, as there). Anything that is not text is
    NOT excluded, so save_rating (which the caller wraps in a try) decides,
    as it already did for None. S144-T-1262: a container gameMode used to
    raise TypeError (unhashable) here and abort on_game_end before the
    coaching fields were blanked; S144-T-1263: the case / prefix rule used to
    differ from the gate's.
    """

    __slots__ = ()

    def __contains__(self, mode: object) -> bool:
        if not isinstance(mode, str):
            return False
        folded = mode.upper()
        return frozenset.__contains__(self, folded) or folded.startswith(_EXCLUDED_PREFIXES)


EXCLUDED_MODES = _ExcludedModes({
    "PRACTICETOOL", "TUTORIAL",
    "TUTORIAL_MODULE_1", "TUTORIAL_MODULE_2", "TUTORIAL_MODULE_3",
})

# -- Tab colors per mode (read-only, S144-T-1265) -----------------------------

TAB_COLORS = MappingProxyType({
    "ARAM":  "#44FF88",
    "SR":    "#4A9EFF",
    "ARENA": "#FFA84A",
    "BRAWL": "#FF4A6A",
    "TFT":   "#FFD700",
})
