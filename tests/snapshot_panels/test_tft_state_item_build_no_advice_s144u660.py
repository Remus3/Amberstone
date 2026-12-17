"""
tests/snapshot_panels/test_tft_state_item_build_no_advice_s144u660.py
S144-U-660 (lane uiux, s144): a real TFT /api/state row never reaches the
League Item Build panel.

The snapshot fixture tests/snapshot_panels/fixtures/tft.json was invented
(state-coverage shaped: a "Roll down to 0 gold" action, star glyphs, no lcu
block), so no test had ever driven the dashboard's /api/state path with a
TFT row the backend really serves. It is now that row: run 20261025-162857
row 52 (0-based) of the session 134 TFT QA recorder (stage 3-5, game clock
18:06), with coach + liveclient exactly as
web/data/ui_mock/active_match_tft_round.json carries them (its one
re-derivation: the RM-946 item name "BF Sword" for the served
"Component BF Sword"), the lcu block cut to the fields a renderer reads (no
game id, summoner id, port or timestamp) and the screen_read block dropped.

MEASURED on that row before the fix: main.js onState calls
renderItemBuild(p) on every envelope, and web/js/panels/item_build.js read
p.items as the OWNED item list. A TFT coach's `items` is an advice sentence
("BF Sword+Guinsoos on Yunara (AP carry), Bramble on Diana (tank), Guinsoos
on Karma (support)"), so it was split on commas into three League item
tiles in #ib-owned, and "Bramble on Diana (tank)" even resolved to Bramble
Vest with an "800g" caption. A live-game imperative (B4) sat in the DOM -
tile text, title, img alt and the strip's data-tiles-sig - hidden only by
the <main> view pin, the class RM-896 removed from #rn-action. TFT has no
League item build: the panel now reads a TFT payload as empty.

The fixture-shape cases are pure Python; the DOM cases drive the real
/api/state path (SSE envelope) in headless Chromium.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_FIXTURE = Path(__file__).parent / "fixtures" / "tft.json"

# Fragments of the served TFT coach `items` advice. None may reach the DOM.
_ITEMS_ADVICE = (
    "Guinsoos on Yunara",
    "Bramble on Diana",
    "Guinsoos on Karma",
    "(AP carry)",
    "(tank)",
    "(support)",
)

_DOM_HITS_JS = """(needles) => {
  const hits = [];
  const text = document.body.textContent;
  for (const n of needles) if (text.indexOf(n) >= 0) hits.push('text:' + n);
  for (const el of document.querySelectorAll('*')) {
    for (const at of el.attributes) {
      for (const n of needles) {
        if (at.value.indexOf(n) >= 0) {
          hits.push((el.id || el.tagName) + '@' + at.name + ':' + n);
        }
      }
    }
  }
  return hits;
}"""


def _load() -> dict:
    return json.loads(_FIXTURE.read_text(encoding="utf-8"))


def _keys(o):
    if isinstance(o, dict):
        for k, v in o.items():
            yield k
            yield from _keys(v)
    elif isinstance(o, list):
        for v in o:
            yield from _keys(v)


def test_fixture_is_ascii_lf():
    raw = _FIXTURE.read_bytes()
    assert all(b < 128 for b in raw), "non-ASCII byte in tft.json"
    assert b"\r" not in raw, "CR in tft.json"


def test_fixture_is_the_served_standalone_row():
    d = _load()
    assert d["mode_key"] == "tft"
    assert d["tft_context"] == {
        "active": True, "phase": "match", "queue_id": 1090,
        "source": "standalone",
    }
    assert d["lcu"]["phase"] == "InProgress"
    assert d["lcu"]["game_queue_id"] == 1090
    lc = d["liveclient"]
    assert lc["source"] == "tft_standalone" and lc["live_api"] is False
    c = d["coach"]
    assert c["mode"] == "tft"
    assert c["stage_round"] == "3-5"
    assert (c["level"], c["gold"], c["health"]) == (7, 21, 78)
    # As served: the live imperatives are null, the TFT advice strings ride
    # along. The advice is what the DOM cases below look for.
    assert c["action"] is None and c["immediate"] is None
    for frag in _ITEMS_ADVICE:
        assert frag in c["items"], frag
    assert len(c["tft_board"]) == 7 and len(c["tft_players"]) == 8


def test_fixture_carries_no_real_identifier():
    d = _load()
    banned = {"game_id", "summoner_id", "puuid", "gameName", "tagLine",
              "riot_id", "lcu_port", "matchId", "match_id"}
    assert not (set(_keys(d)) & banned), set(_keys(d)) & banned
    # The SAME row the ui_mock round twin carries (one source of truth).
    twin = json.loads((Path(__file__).resolve().parents[2] / "web" / "data"
                       / "ui_mock" / "active_match_tft_round.json")
                      .read_text(encoding="utf-8"))
    assert d["coach"] == twin["coach"]
    assert d["liveclient"] == twin["liveclient"]


def _open(pw_browser, mock_server, fixture: str, route: str):
    mock_server.set_fixture(fixture)
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/" + route, wait_until="domcontentloaded",
              timeout=15_000)
    page.wait_for_function(
        f"document.body.dataset.mode === '{fixture}'"
        " && document.getElementById('ib-owned')?.dataset.tilesSig"
        " !== undefined",
        timeout=10_000,
    )
    return ctx, page, errors


@pytest.mark.parametrize("route", ["#active-match", "?overlay=1#active-match"])
def test_tft_row_paints_no_owned_item_tiles(route, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, "tft", route)
    try:
        assert page.locator("#item-build .item-tile").count() == 0
        assert page.evaluate(
            "document.getElementById('ib-owned').textContent.trim()"
        ) == "-"
        assert page.evaluate(_DOM_HITS_JS, list(_ITEMS_ADVICE)) == []
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [tft {route}]: {errors[:3]}"


def test_league_owned_items_still_paint(mock_server, pw_browser):
    # Control: the gate is TFT-only. The ARAM fixture's items_display
    # ("BotRK, Phantom Drive") still paints two owned tiles.
    ctx, page, errors = _open(pw_browser, mock_server, "aram", "#active-match")
    try:
        page.wait_for_function(
            "document.querySelectorAll('#ib-owned .item-tile').length === 2",
            timeout=10_000,
        )
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [aram]: {errors[:3]}"
