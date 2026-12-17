"""True-audit pins for /api/ds-statcheck (S144-T-2199..2204).

Each test is named for the weakness it pins. Most run against a fake
snapshot and a fake ``compute_dps`` that mimic the engine's lookups
(``DataSnapshot.champion`` / ``DataSnapshot.item`` raise ``KeyError`` on a
miss, case-sensitively); the clamp test runs the real engine, because the
measured failure (Vayne + Blade of the Ruined King + target_hp=1e308 -> a
fixed 500) is the engine's own arithmetic.
"""

from __future__ import annotations

import json
import logging
from types import SimpleNamespace
from typing import Any

import pytest

from dashboard import routes_ds_statcheck as R


class _WFile:
    def __init__(self) -> None:
        self.chunks: list[bytes] = []

    def write(self, b: bytes) -> None:
        self.chunks.append(b)


class _Handler:
    def __init__(self, path: str) -> None:
        self.path = path
        self.wfile = _WFile()
        self.status: int | None = None

    def send_response(self, code: int) -> None:
        self.status = code

    def send_header(self, k: str, v: str) -> None:
        pass

    def end_headers(self) -> None:
        pass


def _run(query: str) -> tuple[int, dict]:
    h = _Handler("/api/ds-statcheck?" + query)
    R._serve_ds_statcheck(h)
    return h.status or 0, json.loads(b"".join(h.wfile.chunks).decode("utf-8"))


_CHAMPS = {"Ahri": "Ahri", "Vayne": "Vayne"}
_ITEMS = {"3031": {}, "3153": {}, "1055": {}}


class _FakeSnap:
    patch = "16.99.1"
    champions = _CHAMPS
    items = _ITEMS

    def item(self, item_id: str) -> dict:
        rec = self.items.get(str(item_id))
        if rec is None:
            raise KeyError(f"Unknown item id: {item_id!r}")
        return rec


class _Calls:
    def __init__(self) -> None:
        self.n = 0
        self.kwargs: list[dict] = []


@pytest.fixture
def calls() -> _Calls:
    return _Calls()


@pytest.fixture
def fake_engine(monkeypatch: pytest.MonkeyPatch, calls: _Calls) -> _Calls:
    snap = _FakeSnap()

    def _dps(snapshot: object, **kw: object) -> SimpleNamespace:
        calls.n += 1
        calls.kwargs.append(dict(kw))
        champ = kw["champion_id"]
        if champ not in _CHAMPS:  # case-sensitive, like DataSnapshot.champion
            raise KeyError(f"Unknown champion id: {champ!r}")
        for i in kw["item_ids"]:
            snap.item(i)
        return SimpleNamespace(
            weighted_dps=100.0, stats={"ad": 60.0}, champion_name=champ,
            phase="sustained", avg_attack_dmg=1.0, raw_attack_dps=1.0,
            per_attack_on_hit_damage=0.0, mode_multiplier=1.0,
        )

    monkeypatch.setattr(R, "_load_engine", lambda: (snap, _dps))
    monkeypatch.setattr(R, "_cache_patch", lambda: "16.99.1")
    return calls


@pytest.fixture(autouse=True)
def _clear() -> Any:
    R._reset_caches()
    yield
    R._reset_caches()


# --- S144-T-2199: an unknown item id is not an unknown champion -----------


def test_unknown_item_is_reported_as_unknown_item_not_unknown_champion(
        fake_engine: _Calls) -> None:
    status, body = _run("champion=Ahri&items=3031,999999")
    assert status == 200
    assert body["ok"] is False
    assert body["error"] == "unknown item"
    assert "999999" not in json.dumps(body)  # RM-1370: no caller text echoed


def test_unknown_champion_still_reads_unknown_champion(fake_engine: _Calls) -> None:
    status, body = _run("champion=Nobody&items=3031")
    assert (status, body["ok"], body["error"]) == (200, False, "unknown champion")


def test_known_items_still_compute(fake_engine: _Calls) -> None:
    status, body = _run("champion=Ahri&items=3031,3153")
    assert status == 200 and body["ok"] is True
    assert body["inputs"]["items"] == ["3031", "3153"]


# --- S144-T-2200: items are shaped and capped ----------------------------


@pytest.mark.parametrize("items", [
    "3031,abc",
    "3031,%3Cscript%3E",
    "3031,123456789",          # nine digits: no DDragon id is that long
    "%D9%A1%D9%A0",            # Arabic-Indic digits pass str.isdigit
    ",".join(["3031"] * 7),    # a build holds at most six items
])
def test_bad_item_list_is_a_fixed_400_and_never_computed(
        fake_engine: _Calls, items: str) -> None:
    status, body = _run("champion=Ahri&items=" + items)
    assert status == 400
    assert body == {"ok": False, "error": "unsupported items",
                    "max_items": R._MAX_ITEMS}
    assert fake_engine.n == 0


def test_a_3000_token_item_list_is_refused_and_not_cached(fake_engine: _Calls) -> None:
    status, _ = _run("champion=Ahri&items=" + ",".join(["3031"] * 3000))
    assert status == 400
    assert fake_engine.n == 0
    assert R._CACHE == {}


def test_six_items_and_blank_tokens_are_accepted(fake_engine: _Calls) -> None:
    status, body = _run("champion=Ahri&items=3031,,3031,3031, ,3031,3031,3031")
    assert status == 200 and body["ok"] is True
    assert len(body["inputs"]["items"]) == 6


# --- S144-T-2201: the cache key does not fold case the engine does not fold


def test_cached_answer_is_not_served_to_a_case_variant_the_engine_rejects(
        fake_engine: _Calls) -> None:
    status, body = _run("champion=Ahri")
    assert body["ok"] is True
    status, body = _run("champion=ahri")
    # Cold, "ahri" is an engine miss; the reply must not depend on whether
    # "Ahri" was asked first.
    assert (status, body["ok"], body["error"]) == (200, False, "unknown champion")


def test_identical_request_still_hits_the_cache(fake_engine: _Calls) -> None:
    _run("champion=Ahri")
    _, body = _run("champion=Ahri")
    assert body["cached"] is True
    assert fake_engine.n == 1


# --- S144-T-2202: champion token is shaped before the engine sees it -------


@pytest.mark.parametrize("champ", [
    "A" * 33,
    "Kai%27Sa%3Cb%3E",
    "%D9%A1%D9%A0%D9%A3",      # Arabic-Indic 103
    "%C2%B2",                  # superscript two
    "Ahri%00",
])
def test_unshaped_champion_is_an_unknown_champion_without_an_engine_call(
        fake_engine: _Calls, champ: str) -> None:
    status, body = _run("champion=" + champ)
    assert (status, body["ok"], body["error"]) == (200, False, "unknown champion")
    assert fake_engine.n == 0
    assert R._CACHE == {}


def test_thirty_two_alnum_characters_still_reach_the_engine(fake_engine: _Calls) -> None:
    _run("champion=" + "A" * 32)
    assert fake_engine.n == 1


# --- S144-T-2203: target stats are clamped to finite, game-sized ranges ----


def test_resist_and_hp_overrides_are_clamped_before_the_engine(fake_engine: _Calls) -> None:
    status, body = _run("champion=Ahri&target_armor=-1e300&target_mr=1e300"
                        "&target_hp=1e308&target_bonus_hp=-5")
    assert status == 200 and body["ok"] is True
    kw = fake_engine.kwargs[0]
    assert kw["target_armor"] == 0.0
    assert kw["target_mr"] == R._RESIST_MAX
    assert kw["target_max_hp"] == R._HP_MAX
    assert kw["target_bonus_hp"] == 0.0
    inp = body["inputs"]
    assert (inp["target_armor"], inp["target_mr"]) == (0.0, R._RESIST_MAX)
    assert (inp["target_hp"], inp["target_bonus_hp"]) == (R._HP_MAX, 0.0)


def test_in_range_overrides_pass_through_unchanged(fake_engine: _Calls) -> None:
    _run("champion=Ahri&target_armor=80&target_mr=45.5&target_hp=3000"
         "&target_bonus_hp=1200")
    kw = fake_engine.kwargs[0]
    assert (kw["target_armor"], kw["target_mr"]) == (80.0, 45.5)
    assert (kw["target_max_hp"], kw["target_bonus_hp"]) == (3000.0, 1200.0)


def test_huge_target_hp_with_a_percent_hp_item_answers_instead_of_500() -> None:
    # Measured on the real engine before the fix: 500 {"error": "internal
    # error"} (the DPS came back inf and the strict dump refused it).
    status, body = _run("champion=Vayne&items=3153&target_hp=1e308")
    assert status == 200
    assert body["ok"] is True
    assert body["inputs"]["target_hp"] == R._HP_MAX


# --- S144-T-2204: a failed enemy-stat curve is logged and not called "auto"


def test_failed_enemy_curve_is_logged_and_labelled_default(
        fake_engine: _Calls, monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture) -> None:
    import coach_integration.enemy_stats as es

    def _boom(*a: object, **k: object) -> object:
        raise ValueError("curve table torn")

    monkeypatch.setattr(es, "compute_enemy_stats", _boom)
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        status, body = _run("champion=Ahri&target_mr=40")
    assert status == 200 and body["ok"] is True
    inp = body["inputs"]
    assert (inp["target_armor"], inp["armor_source"]) == (0.0, "default")
    assert (inp["target_mr"], inp["mr_source"]) == (40.0, "override")
    assert any("enemy-stat curve" in r.getMessage() for r in caplog.records)


def test_non_finite_curve_value_falls_back_instead_of_500(
        fake_engine: _Calls, monkeypatch: pytest.MonkeyPatch) -> None:
    import coach_integration.enemy_stats as es

    monkeypatch.setattr(es, "compute_enemy_stats",
                        lambda *a, **k: SimpleNamespace(armor=float("nan"), mr=50.0))
    status, body = _run("champion=Ahri")
    assert status == 200 and body["ok"] is True
    inp = body["inputs"]
    assert (inp["target_armor"], inp["armor_source"]) == (0.0, "default")
    assert (inp["target_mr"], inp["mr_source"]) == (50.0, "auto")


def test_unexpected_curve_error_is_not_swallowed(
        fake_engine: _Calls, monkeypatch: pytest.MonkeyPatch) -> None:
    import coach_integration.enemy_stats as es

    def _boom(*a: object, **k: object) -> object:
        raise RuntimeError("a real bug")

    monkeypatch.setattr(es, "compute_enemy_stats", _boom)
    status, body = _run("champion=Ahri")
    assert (status, body) == (500, {"ok": False, "error": "internal error"})


def test_working_curve_still_reads_auto(fake_engine: _Calls) -> None:
    _, body = _run("champion=Ahri&mode=ARAM")
    inp = body["inputs"]
    assert inp["armor_source"] == inp["mr_source"] == "auto"
    assert inp["target_armor"] > 0 and inp["target_mr"] > 0
