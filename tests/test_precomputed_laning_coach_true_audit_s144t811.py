"""s144 true-audit cycle 811 - core/precomputed_laning_coach.py.

* The trigger names only a mana / ult state the caller really read. RC has no
  ult-cooldown feed, so every live tick passes ``ult_up=None``; the chip still
  said "ult up", below level 6 included.
* A malformed ``next_item`` costs the item text, not every chip.
* A non-finite number is an unreadable one: no raise, no "+nan" chip text.
* A cautious chip says "switch to B" only when the probed cell is a trade or an
  all-in, not when it is merely a softer hold.
"""
from __future__ import annotations

import math

import pytest

from core import precomputed_laning_coach as plc

_INF = math.inf
_NAN = math.nan
_HUGE = 10 ** 400  # float() raises OverflowError on it
_UNREADABLE = (_INF, -_INF, _NAN, _HUGE)
_IDS = ("inf", "-inf", "nan", "huge")


def _cell(swing=-0.10, recall="hold", *, my_rm=0.30, en_rm=0.30, **extra):
    return {
        "verdict": "x",
        "net_swing": swing,
        "pct_my_removed": my_rm,
        "pct_enemy_removed": en_rm,
        "economy": {"recall": recall, "next_spike": "first_item",
                    "gold_at_band": 1300.0},
        **extra,
    }


def _payload(cell, band="L6", **by_state):
    """One matchup; ``by_state`` overrides a ``<mana>__<cd>`` cell."""
    states = {
        mana: {cd: by_state.get(f"{mana}__{cd}", cell)
               for cd in ("all_up", "no_ult")}
        for mana in ("full", "low")
    }
    return {"scenarios": {"Annie": {"Caitlyn": {band: states}}}}


def _choices(level=6, payload=None, **kw):
    return plc.precomputed_choices(
        "Annie", "Caitlyn", level, payload=payload or _payload(_cell()), **kw)


# --- trigger ---------------------------------------------------------------
@pytest.mark.parametrize(("kwargs", "want"), [
    ({}, "Caitlyn, lvl 6"),
    ({"mana_fraction": 0.9}, "Caitlyn, full mana, lvl 6"),
    ({"mana_fraction": 0.1}, "Caitlyn, low mana, lvl 6"),
    ({"mana_fraction": _NAN}, "Caitlyn, lvl 6"),
    ({"mana_fraction": "nope"}, "Caitlyn, lvl 6"),
    ({"ult_up": True}, "Caitlyn, ult up, lvl 6"),
    ({"ult_up": False}, "Caitlyn, ult down, lvl 6"),
])
def test_trigger_names_only_a_state_the_caller_read(kwargs, want):
    out = _choices(**kwargs)
    assert [c.trigger for c in out] == [want, want]


def test_unknown_ult_below_level_six_never_reads_ult_up():
    out = _choices(3, _payload(_cell(), "L2"), mana_fraction=1.0)
    assert out[0].trigger == "Caitlyn, full mana, lvl 3"


def test_unknown_state_still_reads_the_full_rotation_cell():
    # Only the wording changed: the baseline lookup is the same cell.
    kill = _cell(0.3, en_rm=1.0)
    out = _choices(payload=_payload(_cell(), full__all_up=kill))
    assert out[0].label == "All-in Caitlyn"


# --- next_item -------------------------------------------------------------
@pytest.mark.parametrize("item", [
    ("Deathcap", None), ("Deathcap",), ("Deathcap", "n/a"),
    ("Deathcap", _INF), ("Deathcap", _NAN), ("Deathcap", True),
])
def test_item_without_a_readable_cost_keeps_both_chips(item):
    out = _choices(payload=_payload(_cell(recall="recall_now")), next_item=item)
    assert [c.label for c in out] == ["Hold and farm this window", "Recall now"]
    assert out[1].expected_outcome == "buy Deathcap toward first_item"


@pytest.mark.parametrize("item", [7, "Deathcap", (), ("", 3000), (None, 3000)])
def test_item_without_a_name_falls_back_to_the_banked_line(item):
    out = _choices(payload=_payload(_cell(recall="recall_now")), next_item=item)
    assert out[1].expected_outcome == "1300g banked; next spike first_item"


# --- non-finite numbers ----------------------------------------------------
@pytest.mark.parametrize("bad", _UNREADABLE, ids=_IDS)
def test_state_mappers_treat_a_non_finite_number_as_unknown(bad):
    assert plc.band_for_level(bad) == plc.band_for_level(None)
    assert plc.item_state_for(bad) == plc.item_state_for(None)
    assert plc.mana_state_for(bad) == plc.mana_state_for(None)
    assert plc.laning_trigger("Caitlyn", bad) == "Caitlyn"


def test_a_bool_is_not_a_level_a_count_or_a_fraction():
    assert plc.laning_trigger("Caitlyn", True) == "Caitlyn"
    assert plc.item_state_for(True) == "none"
    assert plc.mana_state_for(False) == "full"


@pytest.mark.parametrize("bad", _UNREADABLE, ids=_IDS)
def test_laning_band_reads_a_non_finite_scalar_as_malformed(bad):
    assert plc.laning_band(_cell(bad)) == "even"
    assert plc.laning_band(_cell(0.2, my_rm=bad)) == "trade"
    assert plc.laning_band(_cell(0.2, en_rm=bad)) == "trade"


@pytest.mark.parametrize("bad", _UNREADABLE, ids=_IDS)
def test_a_non_finite_cell_keeps_its_chips_and_prints_no_nan(bad):
    cell = _cell(bad, "back_soon", my_rm=bad, en_rm=bad, cc_threat={
        "threat_verdict": "punish_now", "enemy_threat_spell": "E",
        "enemy_cc_s": bad})
    cell["economy"]["gold_at_band"] = bad
    out = _choices(payload=_payload(cell))
    assert [c.key for c in out] == ["A", "B", "C"]
    assert out[0].confidence == "mid"
    assert out[0].expected_outcome == (
        "net swing +0.00; you remove 0% of Caitlyn, they remove 0% of you")
    assert out[1].expected_outcome == "gold banked; next spike first_item"
    assert "~0.00s" in out[2].expected_outcome


@pytest.mark.parametrize("cell", [None, [], "x", 3])
def test_laning_band_of_a_non_dict_is_even(cell):
    assert plc.laning_band(cell) == "even"


@pytest.mark.parametrize("comp", [7, "Caitlyn", {"Caitlyn": 1}, True])
def test_resolve_enemy_of_a_non_list_comp_is_none(comp):
    assert plc.resolve_enemy("Annie", comp, payload=_payload(_cell())) is None


# --- rebranch --------------------------------------------------------------
_TRADE = _cell(0.15)
_EVEN = _cell(0.0)
_HOLD = _cell(-0.10)
_BACK = _cell(-0.40)


@pytest.mark.parametrize(("now", "then", "when"), [
    (_BACK, _HOLD, ""),
    (_BACK, _EVEN, ""),
    (_HOLD, _EVEN, ""),
    (_BACK, _TRADE, "when your ult comes up"),
    (_HOLD, _TRADE, "when your ult comes up"),
    (_EVEN, _TRADE, "when your ult comes up"),
])
def test_ult_rebranch_needs_a_cell_that_really_trades(now, then, when):
    out = _choices(payload=_payload(now, full__all_up=then),
                   mana_fraction=1.0, ult_up=False)
    assert out[0].rebranch_when == when
    assert out[0].rebranch_to == ("B" if when else "")


@pytest.mark.parametrize(("then", "when"), [
    (_HOLD, ""), (_EVEN, ""), (_TRADE, "after you back to full mana"),
])
def test_mana_rebranch_needs_a_cell_that_really_trades(then, when):
    out = _choices(payload=_payload(_BACK, full__all_up=then),
                   mana_fraction=0.1, ult_up=True)
    assert out[0].rebranch_when == when


# --- an unexpected error is logged, not only swallowed ----------------------
@pytest.mark.parametrize(("call", "empty"), [
    ("precomputed_choices", []), ("resolve_band", None)])
def test_an_unexpected_error_degrades_and_is_logged(
        monkeypatch, caplog, call, empty):
    def _boom(*_a, **_k):
        raise RuntimeError("table reader broke")

    monkeypatch.setattr(plc, "lookup", _boom)
    with caplog.at_level("DEBUG", logger="rc.precomputed_laning_coach"):
        got = getattr(plc, call)("Annie", "Caitlyn", 6, payload=_payload(_HOLD))
    assert got == empty
    assert "table reader broke" in caplog.text
