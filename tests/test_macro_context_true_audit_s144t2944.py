"""Second true-audit pass on core/macro_context.py (S144-T-2944, S144-T-2947).

S144-T-2944: after a Dragon Soul or an Elder take the pit spawns Elder, yet
  the context still timed an elemental drake, so the macro tree told an SR
  player "Drake in 50s" about a drake that never comes - and that row hid a
  real Baron inside the same window.
S144-T-2947: a take stamped after the clock (a missing clock reads 0.0) gave
  an ETA counted from a clock that cannot be right. The served callouts drop
  that row; the context now reads None too.
"""
from __future__ import annotations

import itertools

import pytest

from core.event_callouts import next_callouts
from core.macro_context import build_macro_context
from core.macro_decision_tree import evaluate

FOG = [{"champion": c, "visible": False, "is_dead": False,
        "missing_for_s": 20.0, "last_seen_zone": ""} for c in ("Jinx", "Vi")]


def _drake(t, side, kind="infernal"):
    return {"name": "dragon", "killer_team": side, "down_at_s": t,
            "dragon_type": kind}


def _takes(*sides):
    return [_drake(330.0 + 310.0 * i, s) for i, s in enumerate(sides)]


def _ctx(gt, events):
    return build_macro_context("sr", gt, enemies=FOG, objective_events=events)


SOUL = _takes("ally", "ally", "ally", "ally")  # 4th take at 1260.0


@pytest.mark.parametrize("side", ["ally", "enemy"])
def test_no_drake_eta_after_a_secured_soul(side):
    ctx = _ctx(1510.0, _takes(*[side] * 4))
    assert ctx.next_dragon_eta_s is None
    assert evaluate(ctx) is None


@pytest.mark.parametrize("kind", ["elder", "Elder", " ELDER "])
def test_no_drake_eta_after_any_elder_take(kind):
    # Two attributed drakes only: the Elder take alone proves the soul.
    events = [*_takes("ally", "enemy"), _drake(890.0, "ally", kind)]
    assert _ctx(900.0, events).next_dragon_eta_s is None


def test_a_secured_soul_no_longer_hides_the_baron():
    events = [*SOUL, {"name": "baron", "killer_team": "enemy",
                      "down_at_s": 1205.0}]
    row = evaluate(_ctx(1510.0, events))  # phantom drake 50 s, Baron 55 s
    assert row is not None
    assert row["line"].startswith("Baron in 55s")


@pytest.mark.parametrize("sides", [
    ("ally", "enemy", "ally", "enemy"),
    ("ally", "ally", "ally"),
    ("ally", "ally", "ally", "enemy"),
    ("ally", "ally", "ally", None),
])
def test_drake_eta_is_kept_without_a_soul(sides):
    events = _takes(*sides)
    last = events[-1]["down_at_s"]
    # A recent Baron take keeps the Baron ETA out of the danger window.
    events.append({"name": "baron", "killer_team": "ally",
                   "down_at_s": last + 200.0})
    ctx = _ctx(last + 250.0, events)
    assert ctx.next_dragon_eta_s == 50.0
    assert evaluate(ctx)["line"].startswith("Drake in 50s")


def test_baron_eta_is_untouched_by_a_soul():
    assert _ctx(1510.0, SOUL).next_baron_eta_s == 1200.0 - 1510.0


@pytest.mark.parametrize(("name", "field"), [
    ("dragon", "next_dragon_eta_s"), ("baron", "next_baron_eta_s")])
def test_a_take_after_the_clock_gives_no_eta(name, field):
    events = [{"name": name, "killer_team": "ally", "down_at_s": 1300.0}]
    assert getattr(_ctx(0.0, events), field) is None
    assert getattr(_ctx(1297.0, events), field) is None


def test_a_fresh_take_a_fraction_ahead_of_the_whole_second_clock_counts():
    # The served clock truncates to whole seconds; event times do not.
    assert _ctx(700.0, [_drake(700.9, "ally")]).next_dragon_eta_s == (
        pytest.approx(300.9))


def test_drake_eta_agrees_with_the_served_callout_row():
    """Every 0-5 take history: context ETA == the served dragon row's ETA."""
    checked = absent = 0
    for n in range(6):
        for sides in itertools.product(("ally", "enemy", None), repeat=n):
            for elder in (False, True):
                events = _takes(*sides)
                gt = 330.0 + 310.0 * n
                if elder:
                    events.append(_drake(gt, "ally", "elder"))
                for clock in (gt + 10.0, gt - 320.0):
                    rows = [r for r in next_callouts(
                                "sr", clock, 1, 0, max_n=99,
                                objective_events=events)
                            if r["tag"] == "dragon"]
                    want = rows[0]["eta_s"] if rows else None
                    got = _ctx(clock, events).next_dragon_eta_s
                    assert got == want, (sides, elder, clock)
                    checked += 1
                    absent += want is None
    assert checked == 4 * sum(3 ** n for n in range(6))
    assert 0 < absent < checked
