"""Lane 8 true-audit of dashboard/routes_ds_knobs.py (GET /api/ds-knobs).

Findings (s144 true-audit cycle 327, provisional ids S144-T-936..941):

  * S144-T-936 - a finite but huge fight_length (1e308) made the ranker's
    effective_score overflow to inf, so the reply carried the bare token
    ``Infinity`` (browser JSON.parse rejects it) and was cached. Fixed: the
    knob is clamped to (0, _FIGHT_LENGTH_MAX_S] and a row with a non-finite
    figure is dropped before it is serialized.
  * S144-T-937 - target_armor / target_mr / budget took any finite magnitude
    and echoed it back (target_armor 1e+300, a 301-digit budget); the float
    parse also took non-ASCII digits. Fixed: resists clamp to
    [0, _RESIST_MAX], a budget above _BUDGET_MAX reads as uncapped, and the
    knob parsers take ASCII text only.
  * S144-T-938 - champion was never checked: a 5000-character or markup value
    reached the engine and the log line, and a well-formed unknown champion
    answered 503 "DS engine compute failed" for a caller error. Fixed: an
    ASCII DDragon-id shape check (400 "champion invalid") and a snapshot
    membership check (400 "unknown champion"), both fixed text.
  * S144-T-939 - mode was upper-cased with Unicode rules, so U+017F (long s)
    followed by "r" read as SR. Fixed: ASCII first, as routes_damage_mix.
  * S144-T-940 - a junk item id ("abc", fullwidth digits) counted as an owned
    slot, so six junk ids answered build_complete. Fixed: 400 "items invalid".
  * S144-T-941 - the cache age and elapsed_ms ran on the wall clock: a clock
    step back kept an entry fresh past its TTL and gave a negative
    elapsed_ms. Fixed: time.monotonic() for ages, time.perf_counter() for
    elapsed_ms.

Most tests swap ``_compute`` for a fake so they stay fast and patch-stable;
the row-filter and membership tests swap ``rank_items`` / ``_get_snapshot``
because those checks live inside ``_compute``. One live-snapshot test proves
the clamp keeps a real ranker reply strict JSON.
"""
from __future__ import annotations

import json
import types
from urllib.parse import quote

import pytest

from dashboard import routes_ds_knobs as rt


class _H:
    def __init__(self, path: str) -> None:
        self.path = path
        self.status: int | None = None
        self.body: bytes | None = None

    def _send(self, status: int, body: bytes, ctype: str) -> None:
        self.status = status
        self.body = body

    def strict(self) -> dict:
        def _bad(token: str):
            raise ValueError(f"non-standard JSON token {token}")
        return json.loads(self.body.decode("utf-8"), parse_constant=_bad)


def _do(query: str) -> _H:
    h = _H("/api/ds-knobs?" + query)
    rt._serve_ds_knobs(h)
    return h


@pytest.fixture(autouse=True)
def _clean():
    rt._reset_caches()
    yield
    rt._reset_caches()


@pytest.fixture
def fake_compute(monkeypatch):
    calls: list[dict] = []

    def _fake(champion, mode, items, level, armor_override, mr_override,
              budget, fight_length=None):
        calls.append({
            "champion": champion, "mode": mode, "items": list(items),
            "level": level, "armor": armor_override, "mr": mr_override,
            "budget": budget, "fight_length": fight_length,
        })
        return {"ok": True, "champion": champion, "knobs": {
            "target_armor": armor_override, "target_mr": mr_override,
            "budget": budget, "fight_length": fight_length, "level": level,
            "mode": mode}, "rows": [], "count": 0}

    monkeypatch.setattr(rt, "_compute", _fake)
    return calls


# ---------------------------------------------------------------- T-936


def _row(item_id, delta, new, gold, eff):
    return types.SimpleNamespace(item_id=item_id, item_name="N" + item_id,
                                 delta_dps=delta, new_dps=new, gold=gold,
                                 effective_score=eff)


@pytest.fixture
def fake_ranker(monkeypatch):
    import agents.daemon_slayer.rank as rank_mod
    rows: list = []

    def _rank_items(snapshot, **kw):
        return types.SimpleNamespace(ranked=list(rows))

    monkeypatch.setattr(rank_mod, "rank_items", _rank_items)
    monkeypatch.setattr(rt, "_get_snapshot",
                        lambda: types.SimpleNamespace(champions={"Champ": {}}))
    return rows


def test_t936_huge_fight_length_is_clamped(fake_compute):
    h = _do("champion=Champ&fight_length=1e308")
    assert h.status == 200
    assert fake_compute[-1]["fight_length"] == rt._FIGHT_LENGTH_MAX_S


def test_t936_in_range_fight_length_passes_through(fake_compute):
    _do("champion=Champ&fight_length=12.5")
    assert fake_compute[-1]["fight_length"] == 12.5


def test_t936_non_finite_row_is_dropped(fake_ranker):
    inf = float("inf")
    nan = float("nan")
    fake_ranker.extend([
        _row("3031", 10.0, 20.0, 3400, inf),
        _row("3032", nan, 20.0, 3400, 1.0),
        _row("3033", 10.0, inf, 3400, 1.0),
        _row("3034", 10.0, 20.0, nan, 1.0),
        _row("3035", 5.0, 15.0, 3000, 2.0),
    ])
    h = _do("champion=Champ")
    body = h.strict()
    assert h.status == 200
    assert [r["item_id"] for r in body["rows"]] == ["3035"]
    assert body["count"] == 1


def test_t936_all_rows_non_finite_reads_no_rows(fake_ranker):
    fake_ranker.append(_row("3031", float("inf"), 20.0, 3400, 1.0))
    h = _do("champion=Champ")
    body = h.strict()
    assert body["ok"] is False
    assert body["reason"] == "no_rows"


def test_t936_live_ranker_reply_is_strict_json_at_huge_fight_length():
    h = _do("champion=Caitlyn&fight_length=1e308")
    assert h.status == 200
    body = h.strict()
    assert body["knobs"]["fight_length"] == rt._FIGHT_LENGTH_MAX_S


# ---------------------------------------------------------------- T-937


@pytest.mark.parametrize(("raw", "want"), [
    ("1e300", 1000.0), ("-1e300", 0.0), ("-5", 0.0), ("80", 80.0),
    ("0", 0.0), ("1000", 1000.0),
])
def test_t937_resist_override_is_clamped(fake_compute, raw, want):
    _do(f"champion=Champ&target_armor={raw}&target_mr={raw}")
    assert fake_compute[-1]["armor"] == want
    assert fake_compute[-1]["mr"] == want


def test_t937_huge_budget_reads_uncapped(fake_compute):
    _do("champion=Champ&budget=1e300")
    assert fake_compute[-1]["budget"] is None


def test_t937_budget_at_cap_is_kept(fake_compute):
    _do(f"champion=Champ&budget={rt._BUDGET_MAX}")
    assert fake_compute[-1]["budget"] == rt._BUDGET_MAX


@pytest.mark.parametrize("raw", [
    chr(0x0668) + chr(0x0660),   # Arabic-Indic 80
    chr(0xFF18) + chr(0xFF10),   # fullwidth 80
])
def test_t937_non_ascii_digits_are_not_a_number(raw):
    assert rt._parse_float(raw) is None
    assert rt._parse_budget(raw) is None
    assert rt._parse_level(raw) == rt._DEFAULT_LEVEL


# ---------------------------------------------------------------- T-938


@pytest.mark.parametrize("raw", [
    "A" * 5000, "<img src=x>", "Cait lyn", "1Caitlyn", "Caitlyn;", "Cait" + chr(0x0131) + "yn",
])
def test_t938_malformed_champion_is_400_before_the_engine(fake_compute, raw):
    h = _do("champion=" + quote(raw))
    assert h.status == 400
    body = h.strict()
    assert body == {"ok": False, "error": "champion invalid"}
    assert fake_compute == []


def test_t938_unknown_champion_is_400_not_503(fake_ranker):
    h = _do("champion=NotAChamp")
    assert h.status == 400
    assert h.strict() == {"ok": False, "error": "unknown champion"}


def test_t938_unknown_champion_is_not_cached(fake_ranker):
    _do("champion=NotAChamp")
    assert rt._CACHE == {}


def test_t938_known_champion_still_ranks(fake_ranker):
    fake_ranker.append(_row("3031", 5.0, 15.0, 3000, 2.0))
    h = _do("champion=Champ")
    assert h.status == 200
    assert h.strict()["ok"] is True


# ---------------------------------------------------------------- T-939


def test_t939_unicode_long_s_mode_is_refused(fake_compute):
    h = _do("champion=Champ&mode=" + quote(chr(0x017F) + "r"))
    assert h.status == 400
    assert h.strict()["error"] == "unsupported mode"
    assert fake_compute == []


def test_t939_ascii_lowercase_mode_still_upper_cases(fake_compute):
    _do("champion=Champ&mode=aram")
    assert fake_compute[-1]["mode"] == "ARAM"


# ---------------------------------------------------------------- T-940


@pytest.mark.parametrize("raw", [
    "abc,def,ghi,jkl,mno,pqr", "3031,abc", "".join(chr(0xFF10 + d) for d in (3, 0, 3, 1)),
    "3031,-1", "123456789",
])
def test_t940_junk_item_id_is_400(fake_compute, raw):
    h = _do("champion=Champ&items=" + quote(raw))
    assert h.status == 400
    assert h.strict() == {"ok": False, "error": "items invalid"}
    assert fake_compute == []


def test_t940_numeric_items_with_blanks_still_parse(fake_compute):
    _do("champion=Champ&items=3031,,3032")
    assert fake_compute[-1]["items"] == ["3031", "3032"]


def test_t940_junk_mode_still_wins_over_junk_items(fake_compute):
    h = _do("champion=Champ&mode=zzq&items=abc")
    assert h.strict()["error"] == "unsupported mode"


# ---------------------------------------------------------------- T-941


class _Clock:
    """A module-scoped stand-in for ``time``: the wall clock steps BACK an
    hour between calls while the monotonic clock advances one second."""

    def __init__(self) -> None:
        self.wall = 2_000_000_000.0
        self.mono = 1000.0

    def time(self) -> float:
        self.wall -= 3600.0
        return self.wall

    def monotonic(self) -> float:
        return self.mono

    def perf_counter(self) -> float:
        self.mono += 0.001
        return self.mono


def test_t941_wall_clock_step_back_never_gives_negative_elapsed(
        monkeypatch, fake_compute):
    monkeypatch.setattr(rt, "time", _Clock())
    h = _do("champion=Champ")
    assert h.strict()["elapsed_ms"] >= 0
    h2 = _do("champion=Champ")
    body = h2.strict()
    assert body["cached"] is True
    assert body["elapsed_ms"] >= 0


def test_t941_cache_expires_on_the_monotonic_clock(monkeypatch, fake_compute):
    clock = _Clock()
    monkeypatch.setattr(rt, "time", clock)
    _do("champion=Champ")
    clock.mono += rt._CACHE_TTL_S + 1.0
    h = _do("champion=Champ")
    assert h.strict()["cached"] is False
    assert len(fake_compute) == 2


def test_t941_cache_hit_inside_ttl(monkeypatch, fake_compute):
    clock = _Clock()
    monkeypatch.setattr(rt, "time", clock)
    _do("champion=Champ")
    clock.mono += rt._CACHE_TTL_S - 1.0
    assert _do("champion=Champ").strict()["cached"] is True
    assert len(fake_compute) == 1


def test_module_and_this_file_are_ascii_lf():
    import pathlib
    for p in (pathlib.Path(rt.__file__), pathlib.Path(__file__)):
        raw = p.read_bytes()
        assert raw.isascii(), p
        assert b"\r" not in raw, p
