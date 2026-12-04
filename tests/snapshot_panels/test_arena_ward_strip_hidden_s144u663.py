"""
tests/snapshot_panels/test_arena_ward_strip_hidden_s144u663.py
S144-U-663 (session 144, lane uiux): the Active Match ward-heat strip is
not drawn in an Arena game, and its route is not polled there.

THE DEFECT. The MAP pane's ward-heat strip (#am-ward-heat, web/js/panels/
ward_heat.js) draws TOP / JG / MID / BOT ward counts for both teams from
/api/ward-heat. The producer (core/ward_producer.py) only records a
placement for the items in WARD_ITEM_IDS (Warding Totem 3340, Farsight
3363, Control Ward 2055), and DDragon marks every one of them unavailable
on map 30 (Arena): maps["30"] is False in the current DS items.json. An
Arena player carries Arcane Sweeper (3348), which reveals and places
nothing, and Arena has no lanes. So in an Arena game the strip could
never hold a count: it read "no wards yet" for the whole game, a promise
the mode cannot keep, and polled /api/ward-heat every 4 s for nothing.
Measured headless on the recorded Arena row (fixtures/arena_served.json)
with a liveclient block: #am-ward-heat displayed "no wards yet" at 18:28.
R30 (LEDGER, "hide the ARAM ward-heat lane strip") hid it in ARAM for
the same reason (one lane) and kept SR / Arena; this measures the Arena
half of that scope as wrong.

THE FIX. _renderWardHeatTick (web/js/panels/active_match.js) hides the
strip and returns before the fetch in Arena as it does in ARAM. SR keeps
the strip and its poll (positive control).

Reverses if: a ward item the producer tracks becomes Arena-legal, or the
producer starts tracking an Arena-legal ward item (the first test fails).
"""
import copy
import json
from pathlib import Path

from core.ward_producer import WARD_ITEM_IDS
from tests.snapshot_panels.conftest import _WS_STUB

_HERE = Path(__file__).parent
_ROOT = _HERE.parent.parent
_SERVED = _HERE / "fixtures" / "arena_served.json"
_LIVE = _ROOT / "web" / "data" / "ui_mock" / "active_match_arena_live.json"
_ARENA_MAP = "30"


def _current_items() -> dict:
    ver = (_ROOT / "data" / "daemon_slayer" / "current.txt").read_text(
        encoding="utf-8").strip()
    doc = json.loads((_ROOT / "data" / "daemon_slayer" / ver / "items.json")
                     .read_text(encoding="utf-8"))
    return doc.get("data", doc)


def _served_live() -> dict:
    """The recorded Arena row plus its own game's liveclient block (the
    served-shape twin, S144-U-668 / S144-U-673), as a live tick."""
    d = json.loads(_SERVED.read_text(encoding="utf-8"))
    out = copy.deepcopy(d)
    out["liveclient"] = json.loads(_LIVE.read_text(encoding="utf-8"))["liveclient"]
    return out


def _render(pw_browser, mock_server, data, query=""):
    mock_server._store["data"] = data
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list = []
    asked: list = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.on("request", lambda req: asked.append(req.url)
            if "/api/ward-heat" in req.url else None)
    try:
        page.goto(mock_server.url + "/" + query + "#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(document.getElementById('am-sub')?.textContent || '')"
            ".indexOf('InProgress') >= 0"
            " && document.querySelector('#view-active-match .am-map-shell')",
            timeout=10_000)
        # Two state ticks: long enough for a poll the tick would issue.
        page.wait_for_timeout(1500)
        got = page.evaluate(
            "() => { const w = document.getElementById('am-ward-heat');"
            " return { display: getComputedStyle(w).display,"
            "  visible: w.checkVisibility(),"
            "  text: (w.textContent || '').trim() }; }")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return got, asked


def test_no_tracked_ward_item_is_arena_legal():
    items = _current_items()
    assert WARD_ITEM_IDS, "the producer tracks no ward item"
    for iid in WARD_ITEM_IDS:
        row = items.get(str(iid))
        assert row is not None, f"ward item {iid} absent from items.json"
        assert row["maps"].get(_ARENA_MAP) is False, (
            f"ward item {iid} ({row.get('name')}) is Arena-legal: the strip"
            " can fill in Arena, so S144-U-663's hide must be re-measured")


def test_served_arena_row_hides_the_strip_and_never_polls(mock_server,
                                                          pw_browser):
    got, asked = _render(pw_browser, mock_server, _served_live())
    assert got["display"] == "none", got
    assert not got["visible"], got
    assert asked == [], asked


def test_ui_mock_arena_hides_the_strip(mock_server, pw_browser):
    mock_server._store["data"] = {}
    got, asked = _render(pw_browser, mock_server, {},
                         query="?ui_mock=1&mode=arena")
    assert got["display"] == "none", got
    assert asked == [], asked


def test_sr_keeps_the_strip_and_its_poll(mock_server, pw_browser):
    got, asked = _render(pw_browser, mock_server, {},
                         query="?ui_mock=1&mode=sr")
    assert got["display"] != "none", got
    assert got["visible"], got
    assert got["text"] == "no wards yet", got
    assert asked, "SR stopped polling /api/ward-heat"
