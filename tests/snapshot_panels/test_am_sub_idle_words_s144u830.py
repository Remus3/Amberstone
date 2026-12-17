"""
tests/snapshot_panels/test_am_sub_idle_words_s144u830.py
S144-U-830 (s144 uiux): between games, the Active Match sub-line says where
the player is in words, never "CLIENT - phase - - waiting for in-game data".

THE DEFECT. MEASURED headless on the prior tree (/#active-match, 1920x920,
the mock server's /api/state set per case). renderActiveMatch's non-live
branch (web/js/panels/active_match.js) printed
`${mode.toUpperCase()} - phase ${phase} - waiting for in-game data`:
  - with no lcu block served (the plain ui_mock page, a closed client) it
    read "CLIENT - phase - - waiting for in-game data": the internal mode
    key "client" (no game mode at all) and the "-" placeholder of a phase it
    never read, so the line carried a doubled dash;
  - with a served phase it printed the raw LCU enum: "CLIENT - phase Lobby
    - ...", "SR - phase ChampSelect - ...", "SR - phase EndOfGame - waiting
    for in-game data" (after the game it is the NEXT game it waits for);
  - the static first paint in web/index.html read "scaffold <U+00B7>
    waiting for in-game data": a build word and a non-ASCII glyph.

THE FIX. amIdleSubLine(mode, phase) (active_match.js): a game mode prefix
only for a real game mode (SR / ARAM / ARENA / BRAWL / TFT, as the live
line and the header pill name it), the phase in words, and the tail
"waiting for the next game" after a game, "waiting for in-game data"
otherwise. An unread phase adds no words; an unknown phase reads "Between
games". The static first paint reads "Waiting for in-game data".

WHAT IS MEASURED (headless Chromium, the painted #am-sub text):
  - each served (mode_key, lcu.phase) pair paints the expected words;
  - no painted line carries "phase", "CLIENT", a bare "-" segment or a
    CamelCase LCU enum, and each keeps one line at 1920x920;
  - with scripts off, the static first paint is the ASCII words.
"""
import re

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_WAIT = "waiting for in-game data"
_NEXT = "waiting for the next game"

# (served mode_key, served lcu.phase or None for no lcu block, painted line)
_CASES = (
    ("client", None, "Waiting for in-game data"),
    ("client", "None", "Not in a game - " + _WAIT),
    ("client", "Lobby", "In the lobby - " + _WAIT),
    ("client", "Matchmaking", "In queue - " + _WAIT),
    ("client", "ReadyCheck", "Match found - " + _WAIT),
    ("sr", "ChampSelect", "SR - Champ select - " + _WAIT),
    ("aram", "GameStart", "ARAM - Game loading - " + _WAIT),
    ("sr", "EndOfGame", "SR - Game over - " + _NEXT),
    ("arena", "WaitingForStats", "ARENA - Game over, stats loading - " + _NEXT),
)

# Anchor: an empty case list would make every check below vacuous.
assert len(_CASES) >= 9

_ENUM = re.compile(r"\b[A-Z][a-z]+[A-Z][A-Za-z]*\b")

_READ = """() => {
  const e = document.getElementById("am-sub");
  if (!e) return null;
  // A served ChampSelect / GameStart phase routes the page to another view
  // (the phase-driven view router), which hides this section. Show it for
  // the measure only, so the one-line check reads a laid-out line.
  const sec = document.getElementById("view-active-match");
  const wasHidden = sec.hidden;
  const prevDisplay = sec.style.display;
  sec.hidden = false;
  if (getComputedStyle(sec).display === "none") sec.style.display = "block";
  const lh = parseFloat(getComputedStyle(e).lineHeight);
  const out = {text: e.textContent.replace(/\\s+/g, " ").trim(),
               lines: Math.round(e.getBoundingClientRect().height / lh)};
  sec.hidden = wasHidden;
  sec.style.display = prevDisplay;
  return out;
}"""


def _state(mode_key, phase):
    data = {"mode_key": mode_key, "coach": {}}
    if phase is not None:
        data["lcu"] = {"phase": phase}
    return data


@pytest.fixture(scope="module")
def painted(mock_server, pw_browser):
    got = {}
    errors: list[str] = []
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    try:
        for mode_key, phase, want in _CASES:
            mock_server._store["data"] = _state(mode_key, phase)
            page = ctx.new_page()
            page.add_init_script(_WS_STUB)
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(mock_server.url + "/#active-match",
                      wait_until="domcontentloaded", timeout=15_000)
            # The view router has run, so a state envelope has landed.
            page.wait_for_function("!!document.body.dataset.view",
                                   timeout=10_000)
            try:
                page.wait_for_function(
                    "(document.getElementById('am-sub')?.textContent || '')"
                    f".trim() === {want!r}", timeout=6_000)
            except Exception:  # noqa: BLE001 - the read below reports it
                pass
            # Let a further state tick land, so a line that the next poll
            # would repaint is not read as the settled one.
            page.wait_for_timeout(700)
            got[(mode_key, phase)] = page.evaluate(_READ)
            page.close()
    finally:
        ctx.close()
        mock_server._store["data"] = {}
    assert not errors, f"page errors: {errors[:3]}"
    return got


@pytest.mark.parametrize(("mode_key", "phase", "want"), _CASES)
def test_idle_sub_line_names_the_phase_in_words(painted, mode_key, phase,
                                                want):
    got = painted[(mode_key, phase)]
    assert got, (mode_key, phase)
    assert got["text"] == want, got
    assert got["lines"] == 1, got


@pytest.mark.parametrize(("mode_key", "phase", "want"), _CASES)
def test_idle_sub_line_carries_no_code_words(painted, mode_key, phase, want):
    text = painted[(mode_key, phase)]["text"]
    assert text, (mode_key, phase)
    assert "phase" not in text.lower(), text
    assert "client" not in text.lower(), text
    assert " - - " not in text and not text.endswith(" -"), text
    assert all(seg.strip() not in ("", "-") for seg in text.split(" - ")), text
    assert not _ENUM.search(text), text


def test_static_first_paint_is_plain_ascii_words(mock_server, pw_browser):
    ctx = pw_browser.new_context(
        java_script_enabled=False, viewport={"width": 1920, "height": 920})
    try:
        page = ctx.new_page()
        page.goto(mock_server.url + "/", wait_until="domcontentloaded",
                  timeout=15_000)
        text = page.locator("#am-sub").text_content()
    finally:
        ctx.close()
    text = (text or "").strip()
    assert text == "Waiting for in-game data", text
    assert text.isascii(), text
    assert "scaffold" not in text.lower(), text
