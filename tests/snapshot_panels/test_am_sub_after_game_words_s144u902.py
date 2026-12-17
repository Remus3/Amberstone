"""
tests/snapshot_panels/test_am_sub_after_game_words_s144u902.py
S144-U-902 (s144 uiux): after a URF / One for All / Ultimate Spellbook /
ARAM Mayhem game, the Active Match sub-line keeps naming the game that just
ended, never RC's folded "BRAWL" or plain "ARAM".

THE DEFECT. While the game runs, the sub-line names it from the Live Client
feed's gameMode (S144-U-892 / S144-U-894: "URF - Smolder - 11:00"). At
EndOfGame the :2999 feed is gone (served liveclient null) and, when the
player has left the post-game lobby, the LCU block carries no queue id, so
amIdleSubLine (web/js/panels/active_match.js) had only RC's folded mode and
the same game read "BRAWL - Game over - waiting for the next game" seconds
after it read "URF - ...". "BRAWL" is a different Riot mode RC never touches
(core/game_snapshot.py FORBIDDEN_GAME_MODES).

THE FIX. renderActiveMatch latches the feed's gameMode while the phase is
InProgress (amLiveGameModeLatch, same mode only; a feed blink, a Reconnect
and an LCU phase blink keep it; any phase that starts a new game releases
it) and amIdleSubLine takes it fourth: in the after-game phases only, and
only where RC folded that mode (web/js/lib/mode_words.js foldedModeWord), it names
the game; else the queue word (S144-U-899), else the mode word.

WHAT IS MEASURED (headless Chromium, one page per sequence, the served
/api/state moved from step to step, the painted #am-sub at 1920x920): the
line after each step, controls included (GAMEMODEX keeps BRAWL, a lobby in
between releases the latch, a changed mode is never renamed).
"""
import copy
import json
from pathlib import Path

import pytest

from core.game_snapshot import (MODE_ARAM, MODE_BRAWL,
                                mode_from_game_mode_string)
from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
_BRAWL = ROOT / "web" / "data" / "ui_mock" / "active_match_brawl.json"

_NEXT = "waiting for the next game"
_WAIT = "waiting for in-game data"


def _live(mode_key: str, game_mode: str | None) -> dict:
    """A served live row: the s134 real-shape envelope, a brawl feed."""
    row = json.loads(
        (FIXTURES / "tft_live_s134_client.json").read_text(encoding="utf-8"))
    row["mode_key"] = mode_key
    row["health"] = dict(row["health"], mode=mode_key,
                         brawl_mode=mode_key == "brawl", tft_mode=False,
                         aram_mode=mode_key == "aram", arena_mode=False)
    lc = copy.deepcopy(
        json.loads(_BRAWL.read_text(encoding="utf-8"))["liveclient"])
    if game_mode is None:
        lc.pop("game_mode", None)
    else:
        lc["game_mode"] = game_mode
    row["liveclient"] = lc
    row["lcu"] = {"phase": "InProgress"}
    row["coach"] = dict(row["coach"], mode=mode_key, champion="Smolder")
    return row


def _idle(mode_key: str, phase: str, lobby_queue: int | None = None) -> dict:
    """A served between-games row: no feed; no lobby unless named."""
    lcu: dict = {"phase": phase}
    if lobby_queue is not None:
        lcu["lobby"] = {"queue_id": lobby_queue, "is_custom": False}
    return {"mode_key": mode_key, "coach": {}, "liveclient": None, "lcu": lcu}


# (name, [(served row, painted line after it)]) - each sequence is one page.
_SEQS = (
    ("ultbook_end", [
        (_live("brawl", "ULTBOOK"), "ULTIMATE SPELLBOOK - Smolder - 11:00"),
        (_idle("brawl", "EndOfGame"), "ULTIMATE SPELLBOOK - Game over - " + _NEXT),
    ]),
    ("oneforall_stats", [
        (_live("brawl", "ONEFORALL"), "ONE FOR ALL - Smolder - 11:00"),
        (_idle("brawl", "WaitingForStats"),
         "ONE FOR ALL - Game over, stats loading - " + _NEXT),
        (_idle("brawl", "EndOfGame"), "ONE FOR ALL - Game over - " + _NEXT),
    ]),
    ("mayhem_end", [
        (_live("aram", "KIWI"), "ARAM MAYHEM - Smolder - 11:00"),
        (_idle("aram", "EndOfGame"), "ARAM MAYHEM - Game over - " + _NEXT),
    ]),
    # a feed blink mid-game keeps the word the game was named by
    ("urf_feed_blink", [
        (_live("brawl", "URF"), "URF - Smolder - 11:00"),
        (_live("brawl", None), "BRAWL - Smolder - 11:00"),
        (_idle("brawl", "EndOfGame"), "URF - Game over - " + _NEXT),
    ]),
    # controls: no game name RC tracks; a lobby releases the latch; a
    # changed mode is never renamed by the last game's word
    ("gamemodex_end", [
        (_live("brawl", "GAMEMODEX"), "BRAWL - Smolder - 11:00"),
        (_idle("brawl", "EndOfGame"), "BRAWL - Game over - " + _NEXT),
    ]),
    ("lobby_releases", [
        (_live("brawl", "URF"), "URF - Smolder - 11:00"),
        (_idle("brawl", "Lobby"), "BRAWL - In the lobby - " + _WAIT),
        (_idle("brawl", "EndOfGame"), "BRAWL - Game over - " + _NEXT),
    ]),
    ("mode_change_not_renamed", [
        (_live("brawl", "URF"), "URF - Smolder - 11:00"),
        (_idle("sr", "EndOfGame"), "SR - Game over - " + _NEXT),
    ]),
)
# Anchor: an empty sequence list would make every check below vacuous.
assert len(_SEQS) >= 7
assert all(len(steps) >= 2 for _, steps in _SEQS)

_READ = """() => {
  const e = document.getElementById("am-sub");
  if (!e) return null;
  const sec = document.getElementById("view-active-match");
  const wasHidden = sec.hidden;
  const prevDisplay = sec.style.display;
  sec.hidden = false;
  if (getComputedStyle(sec).display === "none") sec.style.display = "block";
  const lh = parseFloat(getComputedStyle(e).lineHeight);
  const r = e.getBoundingClientRect();
  const out = {text: e.textContent.replace(/\\s+/g, " ").trim(),
               state: e.dataset.amState === undefined ? null : e.dataset.amState,
               lines: Math.round(r.height / lh),
               overflow: e.scrollWidth > e.clientWidth + 1,
               fontPx: parseFloat(getComputedStyle(e).fontSize)};
  sec.hidden = wasHidden;
  sec.style.display = prevDisplay;
  return out;
}"""


@pytest.fixture(scope="module")
def painted(mock_server, pw_browser):
    got: dict = {}
    errors: list[str] = []
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    try:
        for name, steps in _SEQS:
            page = ctx.new_page()
            page.add_init_script(_WS_STUB)
            page.on("pageerror", lambda err: errors.append(str(err)))
            got[name] = []
            for k, (row, want) in enumerate(steps):
                mock_server._store["data"] = row
                if k == 0:
                    page.goto(mock_server.url + "/#active-match",
                              wait_until="domcontentloaded", timeout=15_000)
                    page.wait_for_function("!!document.body.dataset.view",
                                           timeout=10_000)
                try:
                    page.wait_for_function(
                        "(document.getElementById('am-sub')?.textContent"
                        f" || '').trim() === {want!r}", timeout=8_000)
                except Exception:  # noqa: BLE001 - the read below reports it
                    pass
                # A further state tick lands, so the settled line is read.
                page.wait_for_timeout(700)
                got[name].append(page.evaluate(_READ))
            page.close()
    finally:
        ctx.close()
        mock_server._store["data"] = {}
    assert not errors, f"page errors: {errors[:3]}"
    return got


def test_feed_tokens_are_ones_rc_folds():
    # Premise: each live token is one the server folds into the served mode,
    # so the latched word only ever refines a mode RC folded.
    for tok in ("ULTBOOK", "ONEFORALL", "URF", "GAMEMODEX"):
        assert mode_from_game_mode_string(tok) == MODE_BRAWL, tok
    assert mode_from_game_mode_string("KIWI") == MODE_ARAM


@pytest.mark.parametrize("name", [n for n, _ in _SEQS])
def test_after_game_line_names_the_game_that_ended(painted, name):
    steps = dict(_SEQS)[name]
    lines = painted[name]
    assert len(lines) == len(steps), (name, lines)
    for (row, want), got in zip(steps, lines):
        assert got, (name, want)
        assert got["text"] == want, (name, row["lcu"], got)
        live = row["lcu"]["phase"] == "InProgress"
        assert got["state"] == ("live" if live else "idle"), (name, got)
        assert got["lines"] == 1, (name, got)
        assert not got["overflow"], (name, got)
        assert got["fontPx"] >= 16, (name, got)
        assert got["text"].isascii(), (name, got)
