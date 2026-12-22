"""
tests/snapshot_panels/test_build_owned_late_index_s144u608.py
S144-U-608 (s144 uiux): the Daemon Slayer row's recipe count shows when the
item NAME index lands after the row's last render, on a name-only inventory.

THE DEFECT. web/js/panels/active_match.js resolves the owned inventory once
per render (_amOwnedItemIds). The liveclient block's ids win; when it has
none (no server owned_item_ids and no roster row for the active player), the
coach payload's display NAMES are resolved to ids through the items index
(web/js/lib/items_index.js ITEMS), which loads ASYNC from
/data/items_index.json and announces rc:items-ready. A render before the
index landed got NO owned ids, so _dsIcon's componentProgress (an id test)
counted no owned components. _renderAmBuildBody's idempotency signature
(data-am-build-sig) holds the owned display names, not the owned ids, and
active_match.js had no rc:items-ready listener, so once the index landed the
next tick resolved the ids but short-circuited on an unchanged signature: no
count, no ring, no "components owned" in the icon's accessible name, until
an unrelated input moved the signature (S144-U-607 FUTURE (a)).

THE FIX. The signature carries the owned ids, and active_match.js listens
once for rc:items-ready and repaints every BUILD pane from its newest
inputs with the owned ids re-resolved (the S144-U-607 repaint path). A
focused item icon keeps its focus (S144-U-361).

Headless: the S144-U-603 setup (sr ui_mock fixture plus B. F. Sword and
Last Whisper in the coach's item names, the real DDragon recipes, an
/api/build-plan marking the picks next / swap / partial / future), with the
liveclient block's owned ids and the active player's roster items emptied
(a name-only inventory), and the /data/items_index.json request HELD until
the row has rendered and its signature has stayed unchanged for a while,
then answered with the shipped index. The Lord Dominik's Regards icon is
focused before the answer.
"""
import json
import time
from pathlib import Path

import pytest

from tests._timing_budget import fleet_test_guard
from tests.snapshot_panels._repaint_clock import RepaintClock
from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_build_recipe_late_dict_s144u607 import (
    _FOCUS_LDR,
    _PIPS_SHOWN,
    _READ,
    _RELEASE_BY_S,
    _ROW_READY,
    _SIG,
    _STEADY_MS,
)
from tests.snapshot_panels.test_build_recipe_pip_s144u603 import (
    _DS_PREVIEW,
    _EXPECT,
    _ITEMS,
    _PLAN,
    _fixture_body,
    _fulfil_with,
)

_REPO = Path(__file__).resolve().parents[2]
_INDEX = _REPO / "web" / "data" / "items_index.json"

_CASES = [
    ("dash", (1920, 920), "/?ui_mock=1&mode=sr#active-match"),
    ("overlay", (1920, 1080), "/?ui_mock=1&mode=sr&overlay=1"),
]
_IDS = [f"{s}-{v[0]}x{v[1]}" for s, v, _ in _CASES]


def _name_only_body():
    # The S144-U-603 body keeps the two components in the coach's item
    # names; the liveclient block loses every id channel _amLiveclientOwnedIds
    # reads (the server list and the active player's roster items), so the
    # inventory resolves through the items index alone.
    data = json.loads(_fixture_body())
    lc = data["liveclient"]
    lc["owned_item_ids"] = []
    me = lc["activePlayer"]["summonerName"]
    for p in lc["allPlayers"]:
        if p["summonerName"] == me:
            p["items"] = []
    names = data["coach"]["items"]
    assert "B. F. Sword" in names and "Last Whisper" in names, names
    return json.dumps(data)


@pytest.fixture(scope="module")
def measured():
    return {}


def _measure(mock_server, pw_browser, case):
    _surface, vp, query = case
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": vp[0], "height": vp[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    clock = RepaintClock(page)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    held: list = []
    # String-glob matchers, one call each (RM-1506).
    page.route("**/api/ds-preview", _fulfil_with(json.dumps(_DS_PREVIEW)))
    page.route("**/api/build-plan", _fulfil_with(json.dumps(_PLAN)))
    page.route("**/api/dictionary/items", _fulfil_with(json.dumps(_ITEMS)))
    # Held: answered below, once the row is steady.
    page.route("**/data/items_index.json*",
               lambda route, _request: held.append(route))
    page.route("**/data/ui_mock/active_match_sr.json*",
               _fulfil_with(_name_only_body()))
    out = {}
    try:
        t0 = time.monotonic()
        page.goto(mock_server.url + query, wait_until="domcontentloaded",
                  timeout=15_000)
        clock.wait(_ROW_READY, timeout=10_000, held=("/data/items_index.json",))
        # The page's own request limit counts page time, moved time included.
        t0 -= clock.moved_ms / 1000
        # Steady: the signature has not moved for _STEADY_MS.
        last, since = page.evaluate(_SIG), time.monotonic()
        while (time.monotonic() - since) * 1000 < _STEADY_MS:
            assert time.monotonic() - t0 < min(
                    fleet_test_guard.budget(_RELEASE_BY_S - 1), _RELEASE_BY_S - 1), (
                "the row never went steady before the release deadline")
            page.wait_for_timeout(250)
            cur = page.evaluate(_SIG)
            if cur != last:
                last, since = cur, time.monotonic()
        out["requests_held"] = len(held)
        out["index_ready_before"] = page.evaluate(
            "() => import('/js/lib/items_index.js').then((m) => m.ITEMS.ready)")
        out["focused"] = page.evaluate(_FOCUS_LDR)
        out["before"] = page.evaluate(_READ)
        out["released_at_s"] = time.monotonic() - t0
        body = _INDEX.read_text(encoding="utf-8")
        for route in held:
            route.fulfill(status=200, content_type="application/json",
                          body=body)
        try:
            page.wait_for_function(_PIPS_SHOWN, timeout=6_000)
        except Exception:  # noqa: BLE001 - read below; the tests judge it
            pass
        page.wait_for_timeout(300)
        out["index_ready_after"] = page.evaluate(
            "() => import('/js/lib/items_index.js').then((m) => m.ITEMS.ready)")
        out["after"] = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return out


def _get(measured, mock_server, pw_browser, case):
    # A failed measurement is kept too, so a red case costs one page load,
    # not one wait per test.
    if case not in measured:
        try:
            measured[case] = _measure(mock_server, pw_browser, case)
        except Exception as exc:  # noqa: BLE001 - re-raised per test below
            measured[case] = exc
    if isinstance(measured[case], Exception):
        raise measured[case]
    return measured[case]


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_premise_the_row_rendered_steady_before_the_index(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    # The index was asked for and held: the page had no index at the read.
    assert got["requests_held"] >= 1, got
    assert got["index_ready_before"] is False, got
    assert got["released_at_s"] < _RELEASE_BY_S, got["released_at_s"]
    before = got["before"]
    assert before and len(before["cells"]) == 5, before
    # Never vacuous: the plan bands are already on the row, the counts are
    # not (a name-only inventory needs the index to become ids).
    assert [c["band"] for c in before["cells"]] == [
        b for b, _p, _a in _EXPECT], before["cells"]
    assert not any(c["pip"] or c["ring"] for c in before["cells"]), before
    assert not any("components owned" in c["aria"]
                   for c in before["cells"]), before
    assert got["focused"] is True, got


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_count_and_ring_show_once_the_index_lands(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    assert got["index_ready_after"] is True, got
    after = got["after"]
    assert after and len(after["cells"]) == 5, after
    pips = [c["pip"] for c in after["cells"]]
    assert pips == [p for _b, p, _a in _EXPECT], (
        f"{case[0]}: counts after the items index landed {pips}")
    assert [c["ring"] for c in after["cells"]] == [
        p is not None for _b, p, _a in _EXPECT], after["cells"]
    assert [c["has_pip_class"] for c in after["cells"]] == [
        p is not None for _b, p, _a in _EXPECT], after["cells"]
    # The bands stay where they were.
    assert [c["band"] for c in after["cells"]] == [
        b for b, _p, _a in _EXPECT], after["cells"]


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_accessible_name_gains_the_count(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    for c, (_b, _p, words) in zip(got["after"]["cells"], _EXPECT):
        if words:
            assert words in c["aria"], c["aria"]
        else:
            assert "components owned" not in c["aria"], c["aria"]


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_a_focused_icon_keeps_focus_across_the_index_repaint(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    focus = got["after"]["focus"]
    assert focus, "focus fell to <body> when the items index landed"
    assert focus.startswith("Lord Dominik"), focus
    # Focus moved to the REPAINTED icon, the one that names its count.
    assert "1 of 2 components owned" in focus, focus


def test_source_active_match_listens_for_the_items_index():
    js = (_REPO / "web" / "js" / "panels" / "active_match.js").read_text(
        encoding="utf-8")
    assert 'addEventListener("rc:items-ready"' in js
