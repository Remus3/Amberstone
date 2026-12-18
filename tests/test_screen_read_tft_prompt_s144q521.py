"""S144-Q-521: the SCREEN READ button sends a TFT prompt in a TFT game.

The one prompt was written for League ("read the minimap ... lane state,
recall timing"), so the button was hidden in TFT. The worker now asks which
mode is live and picks the prompt for it.

The SDK, the frame and the budget are faked; the reader, the prompt choice
and the mode lookup are the real ones. What Sonnet answers to the TFT
prompt is NOT covered: that needs a paid call on a live TFT frame.
"""
from __future__ import annotations

import re
from types import SimpleNamespace

import pytest

from dashboard import _screen_read, _state_builder

_TFT_ONLY = ("teamfight tactics", "bench", "active traits")
_LEAGUE_ONLY = ("league of legends", "minimap", "lane", "recall", "mana bars",
                "objective", "jungle", "ward", "vision")


@pytest.fixture
def sent(monkeypatch):
    """Return the prompt texts that reach the (fake) Sonnet client."""
    import anthropic

    from core import cost_tracker
    from modes import shared_vision

    prompts: list[str] = []

    def _create(**kw):
        prompts.append(kw["messages"][0]["content"][1]["text"])
        return SimpleNamespace(
            content=[SimpleNamespace(text='{"note": "x"}')], usage=None)

    monkeypatch.setattr(shared_vision, "_capture_screen", lambda: "aGVsbG8=")
    monkeypatch.setattr(cost_tracker, "get_tracker", lambda: SimpleNamespace(
        allow_call=lambda: True, record_call=lambda **_kw: None))
    monkeypatch.setattr(anthropic, "Anthropic", lambda **_kw: SimpleNamespace(
        messages=SimpleNamespace(create=_create)))
    monkeypatch.setattr(_screen_read, "_build_reader",
                        lambda: _screen_read.ScreenReadVision("k"))
    return prompts


@pytest.fixture
def live(monkeypatch):
    """Set what the mode lookup sees: health flags and the LCU snapshot."""
    docs: list[dict] = []
    monkeypatch.setattr(_screen_read, "_write", docs.append)

    def _set(health, lcu=None, standalone=False):
        monkeypatch.setattr(_state_builder, "read_json",
                            lambda rel: health if rel.endswith("health.json") else {})
        monkeypatch.setattr(_state_builder, "_read_lcu_snapshot",
                            lambda: lcu or {})
        monkeypatch.setattr(_state_builder, "standalone_tft_live",
                            lambda snap: standalone and bool(snap))
        return docs

    return _set


def _is_tft(prompt: str) -> bool:
    low = prompt.lower()
    tft = [w for w in _TFT_ONLY if w in low]
    league = [w for w in _LEAGUE_ONLY if re.search(rf"\b{w}", low)]
    assert bool(tft) != bool(league), (tft, league)
    if tft:
        assert len(tft) == len(_TFT_ONLY), tft
    return bool(tft)


@pytest.mark.parametrize(("mode", "tft"), [
    ("tft", True), ("sr", False), ("aram", False), ("arena", False),
    ("brawl", False), ("client", False), ("", False)])
def test_each_mode_sends_its_own_prompt(sent, mode, tft):
    out = _screen_read.run_screen_read(mode_key=mode)
    assert out["status"] == "ok", out
    assert len(sent) == 1
    assert _is_tft(sent[0]) is tft


@pytest.mark.parametrize(("health", "lcu", "standalone", "tft"), [
    ({"tft_mode": True}, None, False, True),
    # The standalone Unreal client raises no health flag.
    ({"mode": "client"}, {"phase": "InProgress"}, True, True),
    # A TFT lobby: the page already shows its TFT view.
    ({"mode": "client"}, {"lobby": {"queue_id": 1100}}, False, True),
    ({"has_game": True}, None, False, False),
    ({"aram_mode": True}, None, False, False),
    # A running League game wins over a TFT queue the LCU still reports.
    ({"has_game": True}, {"lobby": {"queue_id": 1100}}, False, False),
    ({}, None, False, False),
])
def test_the_worker_asks_which_game_is_live(sent, live, health, lcu,
                                            standalone, tft):
    docs = live(health, lcu, standalone)
    _screen_read._worker(requested_ts=7.0)
    assert [d["status"] for d in docs] == ["ok"], docs
    assert docs[0]["requested_ts"] == 7.0
    assert len(sent) == 1
    assert _is_tft(sent[0]) is tft


def test_the_mode_matches_what_api_state_serves(live, monkeypatch):
    """The page shows the button by mode_key, so both must come out the same."""
    monkeypatch.setattr(_state_builder, "liveclient_summary", dict)
    monkeypatch.setattr(_state_builder, "get_team_context", lambda *_a, **_k: None)
    seen = []
    for health, standalone in (({"tft_mode": True}, False), ({}, True),
                               ({"arena_mode": True}, False), ({}, False)):
        live(health, {"phase": "InProgress"}, standalone)
        seen.append(_state_builder.current_mode_key())
        assert seen[-1] == _state_builder.build_state()["mode_key"], health
    assert seen == ["tft", "tft", "arena", "client"]


def test_a_failed_mode_lookup_still_reads_with_the_league_prompt(
        sent, live, monkeypatch, caplog):
    docs = live({"tft_mode": True})

    def _boom(_rel):
        raise OSError("locked")

    monkeypatch.setattr(_state_builder, "read_json", _boom)
    _screen_read._worker(requested_ts=1.0)
    assert [d["status"] for d in docs] == ["ok"], docs
    assert len(sent) == 1
    assert not _is_tft(sent[0])
    assert "mode lookup failed" in caplog.text


def test_one_reader_choice_does_not_leak_into_the_next(sent):
    for mode in ("tft", "sr", "tft"):
        _screen_read.run_screen_read(mode_key=mode)
    assert [_is_tft(p) for p in sent] == [True, False, True]


@pytest.mark.parametrize("mode", ["tft", "sr"])
def test_every_prompt_keeps_the_shared_rules(sent, mode):
    """One line of JSON, advice only, and an honest answer off a live game."""
    _screen_read.run_screen_read(mode_key=mode)
    text = sent[0]
    assert '{"note": "<your one-liner>"}' in text
    assert "22 words" in text
    assert "key presses" in text
    assert "not a live game" in text
    assert text.isascii()


def test_the_tft_prompt_rests_on_the_screen_not_on_memory(sent):
    """A set rotates, and the player may be scouting someone else's board."""
    _screen_read.run_screen_read(mode_key="tft")
    text = sent[0]
    assert "you can read on the screen" in text
    assert "another player's board" in text
