"""
tests/test_coach_policy_disabled_flag_s144u678.py
S144-U-678 (lane uiux, s144): the served coach row says when live coaching
is switched off by policy (config/feature_flags.json, core/feature_policy.py).

While a mode's live_coaching is "disable", its coach writes the neutral
placeholder (core/feature_policy.py _SR_DISABLED_PAYLOAD: action "COACHING
DISABLED", immediate "Live coaching is currently disabled by policy.") and
stops ticking. While a game is live the server blanks action / immediate /
next (B4, dashboard/_state_builder.py LIVE_SUPPRESSED_FIELDS), so the served
row carried nothing that said coaching was off: the Active Match CALL pane
read "waiting for coach tick..." (no clock) or "running - live calls are off
in game" (a clock from a ticked coach) - both claim a coach that is running.

dashboard/_state_builder.py _mark_policy_disabled asks the policy authority
(core.feature_policy.is_allowed, hot-reloaded, read per build) and marks the
served copy with coaching_disabled = True. It is computed per request, never
written into the coach artifact, so a coach that resumes never inherits a
stale flag through its read-merge-write (coach_integration/_coach.py).
"""
from pathlib import Path

import core.feature_policy as fp
from dashboard import _state_builder as sb

_SRC = Path(sb.__file__).read_text(encoding="utf-8")


def _policy(monkeypatch, off: set[str], asked: list | None = None):
    def _is_allowed(mode, feature):
        if asked is not None:
            asked.append((mode, feature))
        return not (feature == "live_coaching" and mode in off)
    monkeypatch.setattr(fp, "is_allowed", _is_allowed)


def test_allowed_mode_returns_the_row_unmarked(monkeypatch):
    _policy(monkeypatch, off=set())
    coach = {"mode": "arena", "game_time_s": 444.0}
    out = sb._mark_policy_disabled(coach, "arena")
    assert out is coach
    assert "coaching_disabled" not in out


def test_disabled_mode_marks_a_copy(monkeypatch):
    _policy(monkeypatch, off={"aram"})
    coach = {"mode": "aram", "action": None, "immediate": None}
    out = sb._mark_policy_disabled(coach, "aram")
    assert out is not coach
    assert out["coaching_disabled"] is True
    assert "coaching_disabled" not in coach, "the input row was mutated"
    assert {k: v for k, v in out.items() if k != "coaching_disabled"} == coach


def test_each_policed_mode_is_asked_by_its_own_key(monkeypatch):
    asked: list = []
    _policy(monkeypatch, off={"sr", "aram", "arena", "brawl", "tft"}, asked=asked)
    for mk in ("sr", "aram", "arena", "brawl", "tft"):
        assert sb._mark_policy_disabled({}, mk)["coaching_disabled"] is True
    assert asked == [(m, "live_coaching")
                     for m in ("sr", "aram", "arena", "brawl", "tft")]


def test_sr_coach_modes_ask_the_sr_policy(monkeypatch):
    """Jade (RM-141) and the legacy "game" key reuse the SR coach, which
    core/sr_aram_worker.py gates on is_allowed("sr", "live_coaching")."""
    asked: list = []
    _policy(monkeypatch, off={"sr"}, asked=asked)
    for mk in ("jade", "game", "JADE "):
        assert sb._mark_policy_disabled({}, mk)["coaching_disabled"] is True
    assert asked == [("sr", "live_coaching")] * 3


def test_client_and_unknown_modes_are_never_marked(monkeypatch):
    asked: list = []
    _policy(monkeypatch, off={"sr", "aram", "arena", "brawl", "tft"}, asked=asked)
    for mk in ("client", "", None, "none", "lobby"):
        assert "coaching_disabled" not in sb._mark_policy_disabled({}, mk)
    assert asked == [], "a mode with no coach asked the policy"


def test_non_dict_rows_pass_through(monkeypatch):
    _policy(monkeypatch, off={"sr"})
    for row in (None, [], "x", 3):
        assert sb._mark_policy_disabled(row, "sr") is row


def test_real_policy_default_marks_nothing():
    """No policy file override in tests: every mode allows (the shipped
    config/feature_flags.json and the module default), so no row is marked."""
    for mk in ("sr", "aram", "arena", "brawl", "tft", "jade"):
        assert "coaching_disabled" not in sb._mark_policy_disabled({}, mk)


def test_the_builder_marks_the_served_row_after_b4():
    """The mark is applied to the SERVED copy, after the B4 sweep, so it is
    never the input of a shadow writer and B4 cannot blank it."""
    b4 = _SRC.index("coach = suppress_live_directives(coach, _gate_health")
    ret = _SRC.index('"coach_source": coach_file,')
    mark = _SRC.index('"coach": _mark_policy_disabled(coach, mode_key),')
    assert b4 < ret < mark
    assert _SRC.count("_mark_policy_disabled(") == 2  # the def and the one call
    assert "coaching_disabled" not in sb.LIVE_SUPPRESSED_FIELDS
