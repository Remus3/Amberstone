"""
tests/snapshot_panels/test_am_sub_live_words_s144u832.py
S144-U-832 (s144 uiux): while a game is live, the Active Match sub-line
names the mode, the champion and the clock, never the raw LCU enum
"phase InProgress"; and the line carries data-am-state, the stamp tests and
tools wait on instead of the painted words.

THE DEFECT. MEASURED headless on the prior tree (?ui_mock=1&mode=<m>
#active-match, 1920x920). renderActiveMatch's live branch
(web/js/panels/active_match.js) printed
`${MODE} - ${champ} - ${time} - phase ${phase}`, so every live line ended
in the LCU gameflow enum: "SR - Jinx - 18:42 - phase InProgress",
"ARAM - Ziggs - 9:47 - phase InProgress". The no-feed fallback model
(amLiveFallbackModel) did the same: "TFT - stage 4-2 - phase InProgress",
"TFT - phase InProgress - live data unavailable". S144-U-830 had already
put the between-games line into words; the live line was the one left.
About 59 snapshot waits read that enum out of the painted text as their
"the live render has landed" signal, which is why it had stayed.

THE FIX. amLiveSubLine(mode, champion, clock): the mode, then the
champion and the clock that are present; without a clock the line says
"Game in progress" in words. The TFT fallback drops the enum; with no
stage and no placement it says "Game in progress". #am-sub carries
data-am-state="live" on both live paths and "idle" between games, and the
snapshot waits read that attribute.

WHAT IS MEASURED (headless Chromium, the painted #am-sub):
  - each ui_mock live fixture paints the expected words, on one line, at
    the 16 px floor, with no page overflow at 1920x920, and with
    data-am-state "live";
  - no painted live line carries "phase", "InProgress", a CamelCase enum or
    a bare "-" segment;
  - a served between-games phase stamps data-am-state "idle".
"""
import re

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

# (ui_mock mode, painted line). Each line is the fixture's own champion and
# clock (web/data/ui_mock/active_match_<m>.json: SR game_time_s 1122, ARAM
# 738, Arena 444, Mayhem 9:47, complete 31:20, Brawl 11:00).
_CASES = (
    ("sr", "SR - Jinx - 18:42"),
    ("aram", "ARAM - Senna - 12:18"),
    ("arena", "ARENA - Jinx - 7:24"),
    ("arena_live", "ARENA - Vayne - 18:27"),
    # S144-U-892: the Mayhem feed (gameMode KIWI) names its game.
    ("mayhem", "ARAM MAYHEM - Ziggs - 9:47"),
    ("complete", "SR - Jinx - 31:20"),
    # S144-U-894: the brawl fixture is a URF feed (gameMode URF).
    ("brawl", "URF - Smolder - 11:00"),
    ("tft", "TFT - Game in progress - live data unavailable"),
    ("tft_live", "TFT - stage 4-2"),
)

# Anchor: an empty case list would make every check below vacuous.
assert len(_CASES) >= 9

_ENUM = re.compile(r"\b[A-Z][a-z]+[A-Z][A-Za-z]*\b")

_READ = """() => {
  const e = document.getElementById("am-sub");
  if (!e) return null;
  const lh = parseFloat(getComputedStyle(e).lineHeight);
  return {text: e.textContent.replace(/\\s+/g, " ").trim(),
          state: e.dataset.amState === undefined ? null : e.dataset.amState,
          lines: Math.round(e.getBoundingClientRect().height / lh),
          // 5-phase audit reads: no page overflow, the --fs-xs floor.
          fits: document.documentElement.scrollWidth <= window.innerWidth,
          fontPx: parseFloat(getComputedStyle(e).fontSize)};
}"""


@pytest.fixture(scope="module")
def painted(mock_server, pw_browser):
    got = {}
    errors: list[str] = []
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    try:
        for mode, want in _CASES:
            page = ctx.new_page()
            page.add_init_script(_WS_STUB)
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#active-match",
                      wait_until="domcontentloaded", timeout=15_000)
            # Wait on the painted words, not on the stamp under test, so the
            # prior tree (no stamp) is measured too and fails on the read.
            try:
                page.wait_for_function(
                    "(document.getElementById('am-sub')?.textContent || '')"
                    f".trim().indexOf({want.split(' - ')[0] + ' - '!r}) === 0",
                    timeout=10_000)
            except Exception:  # noqa: BLE001 - the read below reports it
                pass
            page.wait_for_timeout(500)
            got[mode] = page.evaluate(_READ)
            page.close()
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    return got


@pytest.mark.parametrize(("mode", "want"), _CASES)
def test_live_sub_line_names_the_game_in_words(painted, mode, want):
    got = painted[mode]
    assert got, mode
    assert got["text"] == want, got
    assert got["lines"] == 1, got
    assert got["fits"], got
    assert got["fontPx"] >= 16, got


@pytest.mark.parametrize(("mode", "want"), _CASES)
def test_live_sub_line_carries_no_enum_or_bare_dash(painted, mode, want):
    text = painted[mode]["text"]
    assert "phase" not in text.lower(), text
    assert "InProgress" not in text, text
    assert not _ENUM.search(text), text
    assert "-" not in [seg.strip() for seg in text.split(" - ")], text
    assert " - - " not in text, text


@pytest.mark.parametrize(("mode", "want"), _CASES)
def test_live_sub_line_is_stamped_live(painted, mode, want):
    assert painted[mode]["state"] == "live", painted[mode]


@pytest.mark.parametrize("phase", ["ChampSelect", "EndOfGame"])
def test_between_games_sub_line_is_stamped_idle(mock_server, pw_browser, phase):
    mock_server._store["data"] = {"mode_key": "sr", "coach": {},
                                  "lcu": {"phase": phase}}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    try:
        page.goto(mock_server.url + "/#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(document.getElementById('am-sub')?.textContent || '')"
            ".indexOf('SR - ') === 0", timeout=10_000)
        got = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
        mock_server._store["data"] = {}
    assert got["state"] == "idle", got
    assert "InProgress" not in got["text"], got
