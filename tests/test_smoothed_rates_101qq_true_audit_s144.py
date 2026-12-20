"""True-audit regressions for core/smoothed_rates_101qq.py.

S144-T-3225: a display name ("Kai'Sa") resolves like its DDragon name.
S144-T-3228: a live champion outside the static id map is reachable by name.
S144-T-3229: the dated static seed never replaces a live snapshot.
S144-T-3230: junk numbers and a junk id map never break or skew a load.
S144-T-3231: the solo rank is a real median.
"""
from __future__ import annotations

import json
import math
import time

import pytest

from core import smoothed_rates_101qq as S101
from tests._timing_budget import fleet_test_guard


def _row(c1: object, c2: object, wr: object = 0.55, **over: object) -> dict:
    row = {
        "championid1": c1, "championid2": c2, "doublewinrate": wr,
        "iwinrate1": 0.5, "iwinrate2": 0.5, "itemp1": "4.00%", "irank": 1,
    }
    row.update(over)
    return row


def _join() -> None:
    t = S101._REFRESH_THREAD
    if t is not None:
        t.join(fleet_test_guard.budget(30))
        assert not t.is_alive()


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setenv("RC_DUO_SYNERGY_LIVE", "1")
    monkeypatch.setattr(S101, "_live_data_rows", lambda: None)
    S101._reset_cache()
    yield
    _join()
    S101._reset_cache()


def _serve(monkeypatch, rows: object) -> None:
    monkeypatch.setattr(S101, "_live_data_rows", lambda: rows)


def _refresh_after(monkeypatch, ttls: float) -> None:
    at = time.monotonic() + S101._LIVE_TTL_S * ttls
    monkeypatch.setattr(S101, "_clock", lambda: at)
    S101.coverage()
    _join()


# -- S144-T-3225 ------------------------------------------------------


@pytest.mark.parametrize(("display", "ddragon"), [
    ("Kai'Sa", "Kaisa"), ("Tahm Kench", "TahmKench"),
    ("Miss Fortune", "MissFortune"), ("Vel'Koz", "Velkoz"),
    ("  miss fortune ", "MissFortune"),
])
def test_display_name_resolves_like_the_ddragon_name(display, ddragon):
    want = S101._resolve_id(ddragon)
    assert want
    assert S101._resolve_id(display) == want


def test_display_names_reach_the_public_lookups():
    plain = S101.top_duos_for_sup("TahmKench")
    assert plain
    assert S101.top_duos_for_sup("Tahm Kench") == plain
    bot = plain[0].bot
    assert S101.pair_synergy(bot, "Tahm Kench") == S101.pair_synergy(
        bot, "TahmKench")


@pytest.mark.parametrize("junk", ["", "   ", "'", "&", "Nobody", None])
def test_junk_names_still_resolve_to_zero(junk):
    assert S101._resolve_id(junk) == 0


# -- S144-T-3228 ------------------------------------------------------


def test_live_champion_outside_the_map_is_reachable(monkeypatch):
    # 62 (Wukong) and 20 (Nunu & Willump) are in DDragon, not in the id map.
    _serve(monkeypatch, [_row("62", "20", 0.58)])
    assert S101.source() == "live"
    rec = S101.pair_synergy("Wukong", "Nunu & Willump")
    assert rec is not None
    assert (rec.bot, rec.sup) == ("MonkeyKing", "Nunu")
    assert S101.pair_synergy("MonkeyKing", "Nunu") == rec
    assert [d.sup for d in S101.top_duos_for_bot("Wukong")] == ["Nunu"]
    assert [p.champ for p in S101.top_solo_picks("bot")] == ["MonkeyKing"]
    assert [p.champ for p in S101.top_solo_picks("sup")] == ["Nunu"]


# -- S144-T-3229 ------------------------------------------------------


def test_static_seed_does_not_replace_a_live_snapshot(monkeypatch):
    _serve(monkeypatch, [_row("22", "147", 0.61)])
    assert S101.source() == "live"
    _serve(monkeypatch, None)
    _refresh_after(monkeypatch, 4)

    assert S101.source() == "live"
    assert S101.pair_synergy("Ashe", "Seraphine").doublewinrate == 0.61
    health = S101.health()
    assert health["degraded"] is True
    assert health["source"] == "stale:live"
    assert health["age_s"] >= S101._LIVE_TTL_S
    assert health["failed_refreshes"] == 1

    # The kept snapshot waits one TTL; a recovered source then lands.
    _serve(monkeypatch, [_row("22", "147", 0.63)])
    _refresh_after(monkeypatch, 8)
    assert S101.pair_synergy("Ashe", "Seraphine").doublewinrate == 0.63
    assert S101.health()["degraded"] is False


def test_kill_switch_still_moves_a_live_snapshot_to_the_seed(monkeypatch):
    _serve(monkeypatch, [_row("22", "147", 0.61)])
    assert S101.source() == "live"
    monkeypatch.setenv("RC_DUO_SYNERGY_LIVE", "0")
    _serve(monkeypatch, None)
    _refresh_after(monkeypatch, 4)
    assert S101.source() == "static"
    assert S101.health()["degraded"] is False


def test_static_snapshot_is_refreshed_by_static_and_by_live(monkeypatch):
    assert S101.source() == "static"
    _refresh_after(monkeypatch, 4)
    assert S101.source() == "static"
    assert S101.health()["degraded"] is False
    _serve(monkeypatch, [_row("22", "147", 0.61)])
    _refresh_after(monkeypatch, 8)
    assert S101.source() == "live"


# -- S144-T-3230 ------------------------------------------------------


@pytest.mark.parametrize("raw", [
    float("nan"), float("inf"), -float("inf"), "NaN%", "inf", "1e999%",
    pytest.param(10 ** 400, id="huge-int"), True, "-5%", -0.05, 4.78, "478%", "junk", None, [], {},
])
def test_unusable_play_rate_is_zero(raw):
    assert S101._parse_itemp(raw) == 0.0


@pytest.mark.parametrize(("raw", "want"), [
    ("4.78%", 0.0478), (" 4.78 % ", 0.0478), ("4.78", 0.0478),
    (0.0478, 0.0478), ("100%", 1.0), (0, 0.0),
])
def test_usable_play_rate_is_a_share(raw, want):
    assert math.isclose(S101._parse_itemp(raw), want)


def test_one_junk_play_rate_does_not_lose_the_live_rows(monkeypatch):
    _serve(monkeypatch, [_row("22", "147", 0.61, itemp1=10 ** 400),
                         _row("222", "147", 0.52)])
    assert S101.source() == "live"
    assert S101.coverage()["total_records"] == 2


@pytest.mark.parametrize("rate", [56.53, -0.1, "5653%", 1.0001])
def test_win_rate_outside_zero_to_one_drops_the_row(rate):
    names = {22: "Ashe", 147: "Seraphine"}
    assert S101._rows_to_records([_row("22", "147", rate)], names) == []


@pytest.mark.parametrize("rate", [0, 1, 0.0, 1.0, "100%"])
def test_win_rate_bounds_are_kept(rate):
    names = {22: "Ashe", 147: "Seraphine"}
    assert len(S101._rows_to_records([_row("22", "147", rate)], names)) == 1


@pytest.mark.parametrize("text", ["[]", "null", "3", '"x"', "{", "[" * 200000])
def test_junk_id_map_still_serves_the_seed(monkeypatch, tmp_path, text):
    path = tmp_path / "map.json"
    path.write_text(text, encoding="utf-8")
    monkeypatch.setattr(S101, "_ID_MAP_PATH", path)
    assert S101.source() == "static"
    assert S101.pair_synergy("Ashe", "Seraphine") is not None
    assert S101.top_solo_picks("bot")


def test_too_deep_seed_is_no_data_not_a_crash(monkeypatch, tmp_path):
    path = tmp_path / "seed.json"
    path.write_text("[" * 200000, encoding="utf-8")
    monkeypatch.setattr(S101, "_RECORDS_PATH", path)
    assert S101._build_snapshot()["records"] == []


# -- S144-T-3231 ------------------------------------------------------


def test_solo_rank_is_the_median_for_an_even_count(monkeypatch):
    _serve(monkeypatch, [_row("22", "147", irank=1),
                         _row("22", "111", irank=200)])
    pick, = S101.top_solo_picks("bot")
    assert pick.rank == 100.5


def test_snapshot_is_strict_json(monkeypatch):
    _serve(monkeypatch, [_row("22", "147", itemp1="NaN%")])
    pick, = S101.top_solo_picks("bot")
    json.dumps(vars(pick), allow_nan=False)
