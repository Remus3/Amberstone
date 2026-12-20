"""S144-Q-521 / -522: SCREEN READ sends a prompt that fits the live mode.

The one prompt was written for League ("read the minimap ... lane state,
recall timing"), so the button was hidden in TFT, and ARAM and Arena were
asked about recalls, lanes and objectives they do not have. The worker now
asks which mode is live and picks the prompt for it.

The SDK, the frame and the budget are faked; the reader, the prompt choice
and the mode lookup are the real ones. What Sonnet answers to these prompts
is NOT covered: that needs a paid call on a live frame.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from dashboard import _screen_read, _state_builder

# Words only one of the prompts may hold.
_MARKERS = {
    "sr": ("minimap", "recall timing", "lane state", "objective timers"),
    "tft": ("teamfight tactics", "bench", "active traits"),
    "aram": ("howling abyss", "health packs", "cannot recall"),
    "arena": ("arena", "anvil", "the ring"),
}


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


def _kind(prompt: str) -> str:
    """Return the one mode this prompt fits; fail when it mixes two."""
    low = prompt.lower()
    hits = {k: [w for w in words if w in low] for k, words in _MARKERS.items()}
    hits = {k: found for k, found in hits.items() if found}
    assert len(hits) == 1, hits
    kind, found = hits.popitem()
    assert found == list(_MARKERS[kind])
    return kind


@pytest.mark.parametrize(("mode", "kind"), [
    ("tft", "tft"), ("sr", "sr"), ("aram", "aram"), ("arena", "arena"),
    ("brawl", "sr"), ("client", "sr"), ("", "sr"),
    # health.json's own "mode" value is passed on unchecked.
    (None, "sr"), (["aram"], "sr")])
def test_each_mode_sends_its_own_prompt(sent, mode, kind):
    out = _screen_read.run_screen_read(mode_key=mode)
    assert out["status"] == "ok", out
    assert len(sent) == 1
    assert _kind(sent[0]) == kind


@pytest.mark.parametrize(("health", "lcu", "standalone", "kind"), [
    ({"tft_mode": True}, None, False, "tft"),
    # The standalone Unreal client raises no health flag.
    ({"mode": "client"}, {"phase": "InProgress"}, True, "tft"),
    # A TFT lobby: the page already shows its TFT view.
    ({"mode": "client"}, {"lobby": {"queue_id": 1100}}, False, "tft"),
    ({"has_game": True}, None, False, "sr"),
    ({"aram_mode": True}, None, False, "aram"),
    ({"arena_mode": True}, None, False, "arena"),
    # A running League game wins over a TFT queue the LCU still reports.
    ({"has_game": True}, {"lobby": {"queue_id": 1100}}, False, "sr"),
    ({}, None, False, "sr"),
])
def test_the_worker_asks_which_game_is_live(sent, live, health, lcu,
                                            standalone, kind):
    docs = live(health, lcu, standalone)
    _screen_read._worker(requested_ts=7.0)
    assert [d["status"] for d in docs] == ["ok"], docs
    assert docs[0]["requested_ts"] == 7.0
    assert len(sent) == 1
    assert _kind(sent[0]) == kind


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
    assert _kind(sent[0]) == "sr"
    assert "mode lookup failed" in caplog.text


def test_one_reader_choice_does_not_leak_into_the_next(sent):
    modes = ["tft", "sr", "aram", "arena", "sr"]
    for mode in modes:
        _screen_read.run_screen_read(mode_key=mode)
    assert [_kind(p) for p in sent] == modes


@pytest.mark.parametrize("mode", ["tft", "sr", "aram", "arena"])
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


@pytest.mark.parametrize(("mode", "extra"), [
    ("aram", ()), ("arena", ("recall",)),
    ("tft", ("recall", "league of legends", "mana bars"))])
def test_no_mode_is_asked_for_what_it_lacks(sent, mode, extra):
    """None of the three has a jungle, wards or epic monsters."""
    _screen_read.run_screen_read(mode_key=mode)
    low = sent[0].lower()
    assert [w for w in ("objective", "jungle", "ward", "dragon", "baron",
                        "vision", "lane", *extra) if w in low] == []


@pytest.mark.parametrize(("mode", "kept"), [
    ("sr", True), ("aram", False), ("arena", False), ("tft", False)])
def test_an_open_shop_is_a_live_game_where_shopping_is_a_decision(
        sent, mode, kept):
    """ARAM shops while dead and Arena between rounds, so a shop is no menu."""
    _screen_read.run_screen_read(mode_key=mode)
    off_game = sent[0].split("not a live game (", 1)[1].split(")", 1)[0]
    assert ("shop" in off_game) is kept, off_game
    assert "lobby" in off_game


@pytest.mark.parametrize("mode", ["aram", "arena"])
def test_augments_and_items_come_from_the_screen(sent, mode):
    _screen_read.run_screen_read(mode_key=mode)
    assert "you can read on the screen, never from memory" in sent[0]


def test_the_aram_prompt_allows_for_an_augment_that_grants_recall(sent):
    """ARAM Mayhem shares this mode key and has such an augment."""
    _screen_read.run_screen_read(mode_key="aram")
    assert "cannot recall to heal or shop unless an augment" in sent[0]
