"""
tests/snapshot_panels/test_am_sub_mayhem_words_s144u892.py
S144-U-892 (s144 uiux): while an ARAM Mayhem game is live, the Active Match
sub-line names it "ARAM MAYHEM", never plain "ARAM".

THE DEFECT. MEASURED headless on the prior tree (?ui_mock=1&mode=mayhem
#active-match, 1920x920): #am-sub read "ARAM - Ziggs - 9:47". RC folds
ARAM Mayhem (Live Client gameData.gameMode KIWI, queue 2400) into its ARAM
mode (core/game_snapshot.py), and amLiveSubLine (web/js/panels/
active_match.js) printed only that folded mode, so the one line that says
which game is running named the wrong one; champ select had just shown
the MAYHEM badge (web/js/panels/champ_select.js _csvResolveRole) and the
Replay queue list says "ARAM Mayhem" (web/js/panels/dev.js).

THE FIX. renderActiveMatch passes the feed's own gameMode
(liveclient.game_mode, the derived dashboard/_liveclient.py field) to
amLiveSubLine, which refines the mode word ONLY where RC folded the mode:
aram + KIWI reads "ARAM MAYHEM". A plain ARAM game, a missing gameMode and
every mode RC did not fold read as before.

WHAT IS MEASURED (headless Chromium, the painted #am-sub, 1920x920):
  - the Mayhem audit page reads "ARAM MAYHEM - Ziggs - 9:47", on one line,
    at the 16 px floor, no page overflow, data-am-state "live";
  - the same page with the fixture's game_mode served as "ARAM" reads
    "ARAM - Ziggs - 9:47" (the word comes from the feed, not the URL flag),
    and with game_mode removed reads the same;
  - the plain ARAM audit page still reads "ARAM - Senna - 12:18";
  - the LIVE path (served /api/state: mode_key aram, lcu InProgress, the
    Mayhem fixture's liveclient) reads "ARAM MAYHEM - ...", and with the
    liveclient's game_mode "ARAM" reads "ARAM - ...".
"""
import copy
import json
from pathlib import Path

import pytest

from tests.snapshot_panels._route_match import on_path
from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
_MAYHEM = ROOT / "web" / "data" / "ui_mock" / "active_match_aram_mayhem.json"
_MAYHEM_PATH = "/data/ui_mock/active_match_aram_mayhem.json"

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


def _mayhem() -> dict:
    return json.loads(_MAYHEM.read_text(encoding="utf-8"))


def _paint(pw_browser, url: str, mayhem_body: dict | None = None) -> dict:
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    errors: list[str] = []
    try:
        page = ctx.new_page()
        page.add_init_script(_WS_STUB)
        page.on("pageerror", lambda err: errors.append(str(err)))
        if mayhem_body is not None:
            body = json.dumps(mayhem_body)
            page.route(
                on_path(_MAYHEM_PATH),
                lambda route: route.fulfill(
                    status=200, content_type="application/json", body=body),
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


def test_fixture_is_a_mayhem_game():
    # Premise: the audit fixture really is the KIWI feed under RC's aram mode.
    d = _mayhem()
    assert d["mode"] == "aram"
    assert d["liveclient"]["game_mode"] == "KIWI"


def test_mayhem_audit_page_names_aram_mayhem(mock_server, pw_browser):
    mock_server._store["data"] = {}
    got = _paint(pw_browser,
                 mock_server.url + "/?ui_mock=1&mode=mayhem#active-match")
    _assert_line(got, "ARAM MAYHEM - Ziggs - 9:47")


@pytest.mark.parametrize("game_mode", ["ARAM", None])
def test_mayhem_page_without_kiwi_reads_aram(mock_server, pw_browser,
                                             game_mode):
    mock_server._store["data"] = {}
    body = _mayhem()
    if game_mode is None:
        body["liveclient"].pop("game_mode", None)
    else:
        body["liveclient"]["game_mode"] = game_mode
    got = _paint(pw_browser,
                 mock_server.url + "/?ui_mock=1&mode=mayhem#active-match",
                 mayhem_body=body)
    _assert_line(got, "ARAM - Ziggs - 9:47")


def test_plain_aram_audit_page_keeps_aram(mock_server, pw_browser):
    mock_server._store["data"] = {}
    got = _paint(pw_browser,
                 mock_server.url + "/?ui_mock=1&mode=aram#active-match")
    _assert_line(got, "ARAM - Senna - 12:18")


def _live_row(game_mode: str) -> dict:
    row = json.loads(
        (FIXTURES / "tft_live_s134_client.json").read_text(encoding="utf-8"))
    row["mode_key"] = "aram"
    row["health"] = dict(row["health"], mode="aram", aram_mode=True)
    lc = copy.deepcopy(_mayhem()["liveclient"])
    lc["game_mode"] = game_mode
    row["liveclient"] = lc
    row["lcu"] = dict(row.get("lcu") or {}, phase="InProgress")
    row["coach"] = dict(row["coach"], mode="aram", champion="Ziggs")
    return row


@pytest.mark.parametrize(("game_mode", "want"), [
    ("KIWI", "ARAM MAYHEM - Ziggs - 9:47"),
    ("ARAM", "ARAM - Ziggs - 9:47"),
])
def test_live_path_names_the_feed_game(mock_server, pw_browser, game_mode,
                                       want):
    mock_server._store["data"] = _live_row(game_mode)
    got = _paint(pw_browser, mock_server.url + "/#active-match")
    _assert_line(got, want)
