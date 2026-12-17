"""
tests/snapshot_panels/test_am_sub_brawl_words_s144u894.py
S144-U-894 (s144 uiux): while a URF / ARURF / One for All / Nexus Blitz /
Ultimate Spellbook game is live, the Active Match sub-line names that game,
never RC's internal "BRAWL".

THE DEFECT. MEASURED headless on the prior tree (?ui_mock=1&mode=brawl
#active-match, 1920x920): #am-sub read "BRAWL - Smolder - 11:00" for a URF
feed. RC folds the rotating modes (Live Client gameData.gameMode URF /
ARURF / ONEFORALL / NEXUSBLITZ / ULTBOOK / GAMEMODEX) into its own
MODE_BRAWL (core/game_snapshot.py mode_from_game_mode_string), and
amLiveSubLine (web/js/panels/active_match.js) printed only that folded
mode. "BRAWL" is not the game the player queued for, and it is the name of
a DIFFERENT Riot mode that RC must never touch (core/game_snapshot.py
FORBIDDEN_GAME_MODES; the NAME COLLISION note there), so the one line that
says which game is running named the wrong one.

MEASURED that these tokens are real: data/rewind_history.db (read-only,
2026-12-16) holds game_mode URF (queues 900, 740, 1900), ULTBOOK (1400),
NEXUSBLITZ (1300) and ONEFORALL (1020) rows. The words are the repo's own
names for those queues (web/js/lib/queue_names.js QUEUE_NAMES, which
replaced champ_select.js _CSV_QUEUE_NAMES in S144-U-901: "URF", "One for
All", "Nexus Blitz", "Ultimate Spellbook"), upper-cased
like every other mode word on the line.

THE FIX. amLiveSubLine's fold map gains a brawl row: URF, ARURF, ONEFORALL,
NEXUSBLITZ and ULTBOOK read "URF", "ARURF", "ONE FOR ALL", "NEXUS BLITZ"
and "ULTIMATE SPELLBOOK". GAMEMODEX (no game name RC tracks), a missing
gameMode and any other token keep "BRAWL", as before.

WHAT IS MEASURED (headless Chromium, the painted #am-sub, 1920x920):
  - the brawl audit page (its fixture is a URF feed) reads
    "URF - Smolder - 11:00", on one line, at the 16 px floor, no page
    overflow, data-am-state "live";
  - the same page with the fixture's game_mode served as each other token
    reads that token's word, and GAMEMODEX / no game_mode read "BRAWL";
  - the LIVE path (served /api/state: mode_key brawl, lcu InProgress, the
    brawl fixture's liveclient) reads the token's word;
  - the longest line ("ULTIMATE SPELLBOOK - ...") stays one line at the
    920 px companion width too.
"""
import copy
import json
from pathlib import Path

import pytest

from core.game_snapshot import MODE_BRAWL, mode_from_game_mode_string
from tests.snapshot_panels._route_match import on_path
from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
_BRAWL = ROOT / "web" / "data" / "ui_mock" / "active_match_brawl.json"
_BRAWL_PATH = "/data/ui_mock/active_match_brawl.json"

# (feed gameMode, painted mode word). None = the field is absent.
_WORDS = (
    ("URF", "URF"),
    ("ARURF", "ARURF"),
    ("ONEFORALL", "ONE FOR ALL"),
    ("NEXUSBLITZ", "NEXUS BLITZ"),
    ("ULTBOOK", "ULTIMATE SPELLBOOK"),
    ("GAMEMODEX", "BRAWL"),
    (None, "BRAWL"),
)
# Anchor: an empty case list would make every check below vacuous.
assert len(_WORDS) >= 7

_READ = """() => {
  const e = document.getElementById("am-sub");
  if (!e) return null;
  const lh = parseFloat(getComputedStyle(e).lineHeight);
  return {text: e.textContent.replace(/\\s+/g, " ").trim(),
          state: e.dataset.amState === undefined ? null : e.dataset.amState,
          lines: Math.round(e.getBoundingClientRect().height / lh),
          fits: document.documentElement.scrollWidth <= window.innerWidth,
          fontPx: parseFloat(getComputedStyle(e).fontSize)};
}"""

_WAIT_LIVE = ("(document.getElementById('am-sub')?.dataset.amState || '')"
              " === 'live'")


def _brawl() -> dict:
    return json.loads(_BRAWL.read_text(encoding="utf-8"))


def _paint(pw_browser, url: str, body: dict | None = None,
           viewport: tuple[int, int] = (1920, 920)) -> dict:
    ctx = pw_browser.new_context(
        viewport={"width": viewport[0], "height": viewport[1]})
    errors: list[str] = []
    try:
        page = ctx.new_page()
        page.add_init_script(_WS_STUB)
        page.on("pageerror", lambda err: errors.append(str(err)))
        if body is not None:
            served = json.dumps(body)
            page.route(
                on_path(_BRAWL_PATH),
                lambda route: route.fulfill(
                    status=200, content_type="application/json", body=served),
            )
        page.goto(url, wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(_WAIT_LIVE, timeout=10_000)
        page.wait_for_timeout(300)
        got = page.evaluate(_READ)
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    return got


def _assert_line(got: dict, want: str) -> None:
    assert got, want
    assert got["text"] == want, got
    assert got["state"] == "live", got
    assert got["lines"] == 1, got
    assert got["fits"], got
    assert got["fontPx"] >= 16, got


def _body(game_mode: str | None) -> dict:
    body = _brawl()
    if game_mode is None:
        body["liveclient"].pop("game_mode", None)
    else:
        body["liveclient"]["game_mode"] = game_mode
    return body


def test_fixture_is_a_urf_feed_under_rc_brawl():
    # Premise: the audit fixture really is a URF feed under RC's brawl mode.
    d = _brawl()
    assert d["mode"] == "brawl"
    assert d["liveclient"]["game_mode"] == "URF"


@pytest.mark.parametrize("game_mode", [g for g, _ in _WORDS if g])
def test_every_named_token_is_one_rc_folds_into_brawl(game_mode):
    # Premise: the server routes each token to MODE_BRAWL, so the word only
    # ever refines a mode RC folded.
    assert mode_from_game_mode_string(game_mode) == MODE_BRAWL


def test_brawl_audit_page_names_urf(mock_server, pw_browser):
    mock_server._store["data"] = {}
    got = _paint(pw_browser,
                 mock_server.url + "/?ui_mock=1&mode=brawl#active-match")
    _assert_line(got, "URF - Smolder - 11:00")


@pytest.mark.parametrize(("game_mode", "word"), _WORDS)
def test_brawl_page_names_the_feed_game(mock_server, pw_browser, game_mode,
                                        word):
    mock_server._store["data"] = {}
    got = _paint(pw_browser,
                 mock_server.url + "/?ui_mock=1&mode=brawl#active-match",
                 body=_body(game_mode))
    _assert_line(got, f"{word} - Smolder - 11:00")


def test_longest_word_stays_one_line_at_companion_width(mock_server,
                                                        pw_browser):
    mock_server._store["data"] = {}
    got = _paint(pw_browser,
                 mock_server.url + "/?ui_mock=1&mode=brawl#active-match",
                 body=_body("ULTBOOK"), viewport=(920, 1280))
    _assert_line(got, "ULTIMATE SPELLBOOK - Smolder - 11:00")


def _live_row(game_mode: str) -> dict:
    row = json.loads(
        (FIXTURES / "tft_live_s134_client.json").read_text(encoding="utf-8"))
    row["mode_key"] = "brawl"
    row["health"] = dict(row["health"], mode="brawl", brawl_mode=True,
                         tft_mode=False, aram_mode=False, arena_mode=False)
    lc = copy.deepcopy(_brawl()["liveclient"])
    lc["game_mode"] = game_mode
    row["liveclient"] = lc
    row["lcu"] = dict(row.get("lcu") or {}, phase="InProgress")
    row["coach"] = dict(row["coach"], mode="brawl", champion="Smolder")
    return row


@pytest.mark.parametrize(("game_mode", "want"), [
    ("ONEFORALL", "ONE FOR ALL - Smolder - 11:00"),
    ("NEXUSBLITZ", "NEXUS BLITZ - Smolder - 11:00"),
    ("GAMEMODEX", "BRAWL - Smolder - 11:00"),
])
def test_live_path_names_the_feed_game(mock_server, pw_browser, game_mode,
                                       want):
    mock_server._store["data"] = _live_row(game_mode)
    got = _paint(pw_browser, mock_server.url + "/#active-match")
    _assert_line(got, want)
