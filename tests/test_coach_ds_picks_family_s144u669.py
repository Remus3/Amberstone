"""
tests/test_coach_ds_picks_family_s144u669.py
S144-U-669 (lane uiux, s144): the coach-emitted daemon_slayer_picks carry
the engine's unique-passive family, so the Active Match "Daemon Slayer"
row can drop a 2nd / 3rd same-family item when it falls back to them.

web/js/panels/active_match.js _renderAmBuildBody family-dedupes the LIVE
row before display (_bmFamilyDedupe). Its family authority is the engine
unique_passive_key, read as ``family`` off each pick row (there is NO
client family-literal map - core/build_order.py no-double rule, Settled).
/api/ds-preview forwards it (dashboard/routes_state.py, BATCH A + RM-870),
but the coach picks every coach writes (coach_integration/
archetype_dispatch.py _build_display_rows -> daemon_slayer_picks) dropped
it. So whenever the row fell back to the coach picks (the ds-preview
rerank unavailable or not landed yet, and no Meta / Ultimate order rows
to borrow a family from), it drew every Last Whisper item the engine
ranked. MEASURED headless at 1920x920 on #active-match with the recorded
served ARAM Mayhem row (tests/snapshot_panels/fixtures/aram_served.json):
Lord Dominik's Regards, Runaan's Hurricane, Mortal Reminder, Terminus,
Serylda's Grudge - three last_whisper items in one five-tile row.

The fix forwards the engine value under both names, exactly as
/api/ds-preview ships it: ``unique_passive_key`` and ``family`` ("" when
the row has none), so the key set stays identical for every row, scorer
and mode (tests/test_cross_mode_ds_p1l6.py).
"""
from __future__ import annotations

import math

import pytest

from coach_integration.archetype_dispatch import _build_display_rows

# Every scorer the dispatcher can name (tests/test_ds_pick_consumption_p1l11.py).
_SCORERS = ["dps", "ehp", "hybrid", "ability", "burst", "hps", "onhit"]


def _row(item_id: str, name: str, upk, delta: float = 10.0) -> dict:
    row = {"item_id": item_id, "item_name": name, "delta": delta,
           "delta_dps": delta, "hybrid_delta_pct": delta / 100.0,
           "gold": 3000}
    if upk is not _ABSENT:
        row["unique_passive_key"] = upk
    return row


_ABSENT = object()


@pytest.mark.parametrize("scorer", _SCORERS)
def test_engine_family_is_forwarded_under_both_names(scorer):
    rows = _build_display_rows(
        [_row("3036", "Lord Dominik's Regards", "last_whisper"),
         _row("3085", "Runaan's Hurricane", "")], scorer)
    assert rows[0]["family"] == "last_whisper"
    assert rows[0]["unique_passive_key"] == "last_whisper"
    assert rows[1]["family"] == ""
    assert rows[1]["unique_passive_key"] == ""


@pytest.mark.parametrize(
    "upk", [_ABSENT, None, "", 0, math.nan, ["x"]],
    ids=["absent", "none", "empty", "zero", "nan", "list"])
def test_absent_or_junk_family_reads_as_no_family(upk):
    (row,) = _build_display_rows([_row("3302", "Terminus", upk)], "dps")
    assert row["family"] == ""
    assert row["unique_passive_key"] == ""


def test_key_set_is_the_same_with_and_without_a_family():
    rows = _build_display_rows(
        [_row("3033", "Mortal Reminder", "last_whisper"),
         _row("3302", "Terminus", _ABSENT)], "dps")
    assert set(rows[0]) == set(rows[1])
    assert {"family", "unique_passive_key"} <= set(rows[0])


def test_legacy_fields_are_unchanged():
    (row,) = _build_display_rows(
        [_row("6694", "Serylda's Grudge", "last_whisper", 130.594)], "dps")
    assert row["id"] == "6694"
    assert row["name"] == "Serylda's Grudge"
    assert row["delta_dps"] == 130.59
    assert row["delta"] == 130.59
    assert row["gold"] == 3000
    assert row["scorer"] == "dps"

