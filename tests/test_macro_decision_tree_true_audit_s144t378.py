"""True-audit regressions for core/macro_decision_tree.py (s144 cycle 378).

The tree runs on every live SR coaching tick (dashboard/_deterministic_coaching.py
``_compute_uncached`` -> ``build_macro_context`` -> ``evaluate``) and owns the
first advisory slot. Findings pinned here:

- S144-T-1248: a rule whose predicate held but whose emit returned a non-dict
  ended the whole walk (the next rule never ran), contradicting the documented
  "a broken rule is skipped, the rest of the registry still runs"; a dict that
  is not a ``{tag, line, eta_s, kind="macro"}`` callout was returned verbatim.
- S144-T-1249: the objective-danger emit fabricated a "Drake UP now" callout
  (eta 0.0) when no objective was live, through an ``or ("dragon", 0.0)``
  fallback.
- S144-T-1250: the ward gate read the RAW mode, while the registry lookup read
  the normalised one, so the "client" / "game" SR spellings ran the SR rules
  but told the player "group up or back off" instead of "ward the pit".
- S144-T-1251: a raising rule was skipped silently - no log line ever named
  it, so a broken rule stayed broken invisibly; and a non-str zone raised out
  of the gank rule instead of reading as "not a gank zone".
"""
from __future__ import annotations

import json
import logging
import math

import pytest

import core.macro_decision_tree as tree
from core.macro_context import EnemyFog, MacroContext, build_macro_context
from core.macro_decision_tree import MACRO_RULE_REGISTRY, MacroRule, evaluate

_LOGGER = "core.macro_decision_tree"

# Two enemies MIA 20s near the river: enough for both SR rules.
_RIVER_MIA = {
    "a": {"missing_for_s": 20.0, "last_seen_zone": "bot_river"},
    "b": {"missing_for_s": 20.0, "last_seen_zone": "top_river"},
}
# Dragon taken at 600 -> next drake 900, 40s out at 860.
_DRAKE_AT_900 = [{"name": "dragon", "killer_team": "CHAOS",
                  "down_at_s": 600.0, "dragon_type": "infernal"}]


@pytest.fixture(autouse=True)
def _fresh_throttle(monkeypatch):
    """Every test starts with an empty warn-throttle table."""
    monkeypatch.setattr(tree, "_last_warn_at", {}, raising=False)


def _gank_ctx() -> MacroContext:
    """Laning phase, no objective in the window, two river MIA: only the gank
    rule's predicate holds."""
    ctx = build_macro_context("sr", 400.0, enemies=_RIVER_MIA,
                              objective_events=[])
    assert ctx.phase == "early"
    assert tree._soonest_objective(ctx) is None
    return ctx


def _with_first_rule(monkeypatch, rule: MacroRule) -> None:
    monkeypatch.setitem(MACRO_RULE_REGISTRY, "sr",
                        (rule, *MACRO_RULE_REGISTRY["sr"]))


# --- S144-T-1248: a broken emit is skipped, the walk continues ------------


@pytest.mark.parametrize("bad_out", [None, [], "Drake", 0, ("tag", "line")])
def test_non_dict_emit_does_not_end_the_walk(monkeypatch, bad_out) -> None:
    _with_first_rule(monkeypatch,
                     MacroRule("bad", lambda c: True, lambda c: bad_out))
    out = evaluate(_gank_ctx())
    assert isinstance(out, dict)
    assert out["tag"] == "macro_gank_warning"


@pytest.mark.parametrize("bad_out", [
    {},
    {"tag": 1, "line": "x", "eta_s": None, "kind": "macro"},
    {"tag": "", "line": "x", "eta_s": None, "kind": "macro"},
    {"tag": "t", "line": None, "eta_s": None, "kind": "macro"},
    {"tag": "t", "line": "   ", "eta_s": None, "kind": "macro"},
    {"tag": "t", "line": "x", "eta_s": None, "kind": "macro_response"},
    {"tag": "t", "line": "x", "eta_s": None},
    {"tag": "t", "line": "x", "kind": "macro"},
    {"tag": "t", "line": "x", "eta_s": None, "kind": "macro", "extra": 1},
    {"tag": "t", "line": "x", "eta_s": float("nan"), "kind": "macro"},
    {"tag": "t", "line": "x", "eta_s": float("inf"), "kind": "macro"},
    {"tag": "t", "line": "x", "eta_s": True, "kind": "macro"},
    {"tag": "t", "line": "x", "eta_s": "40", "kind": "macro"},
    {"tag": "t", "line": "x", "eta_s": 10 ** 400, "kind": "macro"},
])
def test_malformed_callout_is_skipped_not_returned(monkeypatch,
                                                   bad_out) -> None:
    _with_first_rule(monkeypatch,
                     MacroRule("bad", lambda c: True, lambda c: bad_out))
    out = evaluate(_gank_ctx())
    assert out is not bad_out
    assert isinstance(out, dict)
    assert out["tag"] == "macro_gank_warning"


@pytest.mark.parametrize(("value", "ok"), [
    (None, True), (0, True), (-5.0, True), (60, True),
    (10 ** 400, False), (float("nan"), False), (float("-inf"), False),
    (False, False), ("1", False), ([], False),
])
def test_eta_shape(value, ok) -> None:
    assert tree._is_eta(value) is ok


def test_malformed_callout_alone_yields_none(monkeypatch) -> None:
    monkeypatch.setitem(MACRO_RULE_REGISTRY, "sr", (
        MacroRule("bad", lambda c: True, lambda c: {"tag": 1}),))
    assert evaluate(_gank_ctx()) is None


def test_valid_custom_callout_is_returned_as_a_copy(monkeypatch) -> None:
    shared = {"tag": "t", "line": "x", "eta_s": 3, "kind": "macro"}
    _with_first_rule(monkeypatch,
                     MacroRule("ok", lambda c: True, lambda c: shared))
    out = evaluate(_gank_ctx())
    assert out == shared
    out["line"] = "mutated"
    assert shared["line"] == "x"


def test_every_returned_callout_is_strict_json() -> None:
    ctx = build_macro_context("sr", 860.0, enemies=_RIVER_MIA,
                              objective_events=_DRAKE_AT_900)
    out = evaluate(ctx)
    assert out is not None
    json.dumps(out, allow_nan=False)
    assert set(out) == {"tag", "line", "eta_s", "kind"}


# --- S144-T-1249: no fabricated objective --------------------------------


def test_objective_emit_without_live_objective_returns_none() -> None:
    ctx = build_macro_context(
        "sr", 2000.0, enemies=_RIVER_MIA,
        objective_events=[{"name": "dragon", "killer_team": "CHAOS",
                           "down_at_s": 1990.0}])
    assert tree._soonest_objective(ctx) is None
    rule = MACRO_RULE_REGISTRY["sr"][0]
    assert rule.name == "objective_danger"
    assert rule.emit(ctx) is None


def test_objective_emit_reads_real_objective() -> None:
    ctx = build_macro_context("sr", 860.0, enemies=_RIVER_MIA,
                              objective_events=_DRAKE_AT_900)
    out = MACRO_RULE_REGISTRY["sr"][0].emit(ctx)
    assert out["eta_s"] == 40.0
    assert out["line"].startswith("Drake in 40s - 2 missing")


class _FlakyObjectiveCtx:
    """A duck context whose drake ETA is live for the predicate and gone by
    the time the emit reads it (a non-frozen context, a mutating feed)."""

    mode = "sr"
    phase = "early"
    next_baron_eta_s = None

    def __init__(self) -> None:
        self._reads = 0
        self.enemies = tuple(
            EnemyFog(champion=n, missing_for_s=20.0, last_seen_zone="bot_river")
            for n in ("a", "b"))

    @property
    def next_dragon_eta_s(self):
        self._reads += 1
        return 30.0 if self._reads == 1 else None

    def missing_enemies(self, min_missing_s: float = 0.0) -> tuple:
        return MacroContext.missing_enemies(self, min_missing_s)


def test_flaky_objective_falls_through_to_the_next_rule() -> None:
    out = evaluate(_FlakyObjectiveCtx())
    assert isinstance(out, dict)
    assert out["tag"] == "macro_gank_warning"
    assert "UP now" not in out["line"]


# --- S144-T-1250: the ward gate reads the canonical mode -------------------


@pytest.mark.parametrize("mode", ["sr", "SR", " sr ", "classic", "CLASSIC",
                                  "client", "game", "Client", "GAME"])
def test_every_sr_spelling_says_ward(mode) -> None:
    ctx = build_macro_context(mode, 860.0, enemies=_RIVER_MIA,
                              objective_events=_DRAKE_AT_900)
    out = evaluate(ctx)
    assert out is not None, mode
    assert out["tag"] == "macro_objective_danger"
    assert "ward the pit" in out["line"], mode


@pytest.mark.parametrize("mode", [None, "", "tft", "aram", "kiwi", "arena",
                                  "cherry", 7, ["sr"]])
def test_non_sr_mode_never_says_ward(mode) -> None:
    assert tree._objective_action(mode) == "group up or back off"


def test_canonical_mode_table() -> None:
    assert tree._canonical_mode("client") == "sr"
    assert tree._canonical_mode(" GAME ") == "sr"
    assert tree._canonical_mode("KIWI") == "aram"
    assert tree._canonical_mode("cherry") == "arena"
    assert tree._canonical_mode("tft") is None
    assert tree._canonical_mode(None) is None
    assert tree._canonical_mode(b"sr") is None


# --- S144-T-1251: a broken rule is logged, throttled, without its text -----


def test_raising_rule_is_logged_once_per_window(monkeypatch, caplog) -> None:
    secret = "payload-text-that-must-not-be-logged"  # rc-credential-scan: allow-fixture

    def boom(_ctx):
        raise ValueError(secret)

    _with_first_rule(monkeypatch, MacroRule("exploder", boom, boom))
    caplog.set_level(logging.WARNING, logger=_LOGGER)
    for _ in range(5):
        out = evaluate(_gank_ctx())
        assert out["tag"] == "macro_gank_warning"
    rows = [r for r in caplog.records if r.name == _LOGGER]
    assert len(rows) == 1
    msg = rows[0].getMessage()
    assert "exploder" in msg
    assert "ValueError" in msg
    assert secret not in msg


def test_malformed_callout_is_logged(monkeypatch, caplog) -> None:
    _with_first_rule(monkeypatch,
                     MacroRule("shape", lambda c: True, lambda c: {"tag": 1}))
    caplog.set_level(logging.WARNING, logger=_LOGGER)
    evaluate(_gank_ctx())
    rows = [r for r in caplog.records if r.name == _LOGGER]
    assert len(rows) == 1
    assert "shape" in rows[0].getMessage()


def test_declining_emit_is_not_logged(monkeypatch, caplog) -> None:
    _with_first_rule(monkeypatch,
                     MacroRule("decline", lambda c: True, lambda c: None))
    caplog.set_level(logging.WARNING, logger=_LOGGER)
    evaluate(_gank_ctx())
    assert [r for r in caplog.records if r.name == _LOGGER] == []


def test_two_broken_rules_each_logged(monkeypatch, caplog) -> None:
    def boom(_ctx):
        raise KeyError("k")

    monkeypatch.setitem(MACRO_RULE_REGISTRY, "sr", (
        MacroRule("first", boom, boom),
        MacroRule("second", boom, boom),
        *MACRO_RULE_REGISTRY["sr"]))
    caplog.set_level(logging.WARNING, logger=_LOGGER)
    evaluate(_gank_ctx())
    msgs = [r.getMessage() for r in caplog.records if r.name == _LOGGER]
    assert len(msgs) == 2
    assert "first" in msgs[0]
    assert "second" in msgs[1]


def test_throttle_window_reopens(monkeypatch, caplog) -> None:
    def boom(_ctx):
        raise RuntimeError("x")

    _with_first_rule(monkeypatch, MacroRule("again", boom, boom))
    caplog.set_level(logging.WARNING, logger=_LOGGER)
    evaluate(_gank_ctx())
    # Age the stamp past the window: the next failure logs again.
    tree._last_warn_at["again"] -= tree._WARN_EVERY_S + 1.0
    evaluate(_gank_ctx())
    rows = [r for r in caplog.records if r.name == _LOGGER]
    assert len(rows) == 2


def test_warn_table_is_bounded(monkeypatch) -> None:
    for i in range(tree._WARN_TABLE_MAX + 50):
        tree._warn_rule(f"rule{i}", "boom")
    assert len(tree._last_warn_at) <= tree._WARN_TABLE_MAX


def test_broken_log_sink_never_raises(monkeypatch) -> None:
    def broken(*_a, **_k):
        raise OSError("sink gone")

    monkeypatch.setattr(tree._log, "warning", broken)
    tree._warn_rule("x", "boom")


def test_non_str_rule_name_is_logged_safely(monkeypatch, caplog) -> None:
    def boom(_ctx):
        raise ValueError("v")

    _with_first_rule(monkeypatch, MacroRule(["not", "a", "name"], boom, boom))
    caplog.set_level(logging.WARNING, logger=_LOGGER)
    out = evaluate(_gank_ctx())
    assert out["tag"] == "macro_gank_warning"
    rows = [r for r in caplog.records if r.name == _LOGGER]
    assert len(rows) == 1
    msg = rows[0].getMessage()
    assert "<unnamed>" in msg
    assert "['not'" not in msg


class _HostileRule:
    """A rule object whose ``name`` property raises and whose predicate
    raises: the walk must still reach the next rule."""

    @property
    def name(self):
        raise RuntimeError("no name")

    def predicate(self, _ctx):
        raise ValueError("boom")

    def emit(self, _ctx):  # pragma: no cover - never reached
        return None


def test_hostile_rule_name_does_not_stop_the_walk(monkeypatch,
                                                  caplog) -> None:
    _with_first_rule(monkeypatch, _HostileRule())
    caplog.set_level(logging.WARNING, logger=_LOGGER)
    out = evaluate(_gank_ctx())
    assert isinstance(out, dict)
    assert out["tag"] == "macro_gank_warning"
    msgs = [r.getMessage() for r in caplog.records if r.name == _LOGGER]
    assert msgs == ["macro rule <unnamed> skipped (ValueError)"]


def test_long_rule_name_is_clipped(monkeypatch, caplog) -> None:
    def boom(_ctx):
        raise ValueError("v")

    _with_first_rule(monkeypatch, MacroRule("r" * 500, boom, boom))
    caplog.set_level(logging.WARNING, logger=_LOGGER)
    evaluate(_gank_ctx())
    msg = next(r.getMessage() for r in caplog.records if r.name == _LOGGER)
    assert "r" * 80 in msg
    assert "r" * 81 not in msg


@pytest.mark.parametrize("zone", [None, 5, ["river"], {"river": 1}, b"river"])
def test_non_str_zone_is_not_a_gank_zone(zone) -> None:
    assert tree._is_gank_zone(zone) is False


@pytest.mark.parametrize("zone", ["bot_river", "TOP_RIVER", "blue_top_jungle",
                                  "dragon_pit", "baron_pit"])
def test_gank_zone_vocabulary_unchanged(zone) -> None:
    assert tree._is_gank_zone(zone) is True


@pytest.mark.parametrize("zone", ["", "mid", "top_lane", "bot_lane",
                                  "red_base", "blue_mid"])
def test_lane_and_base_zones_are_not_gank_zones(zone) -> None:
    assert tree._is_gank_zone(zone) is False


# --- characterization: valid contexts behave exactly as before -------------


def test_operator_scenario_line_unchanged() -> None:
    ctx = build_macro_context("sr", 860.0, enemies=_RIVER_MIA,
                              objective_events=_DRAKE_AT_900)
    assert evaluate(ctx) == {
        "tag": "macro_objective_danger",
        "line": "Drake in 40s - 2 missing, ward the pit and group",
        "eta_s": 40.0,
        "kind": "macro",
    }


def test_gank_line_unchanged() -> None:
    assert evaluate(_gank_ctx()) == {
        "tag": "macro_gank_warning",
        "line": "2 missing near river/jungle - care ganks, hug tower",
        "eta_s": None,
        "kind": "macro",
    }


def test_up_now_inside_grace() -> None:
    ctx = build_macro_context(
        "sr", 902.0, enemies=_RIVER_MIA, objective_events=_DRAKE_AT_900)
    out = evaluate(ctx)
    assert out["line"].startswith("Drake UP now")
    assert math.isclose(out["eta_s"], -2.0)
