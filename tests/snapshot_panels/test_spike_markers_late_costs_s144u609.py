"""
tests/snapshot_panels/test_spike_markers_late_costs_s144u609.py
S144-U-609 (s144 uiux): the Active Match power-spike strip counts the
operator's finished items when the item COST table lands after the strip's
last render, and it paints the moment its /api/spike-markers answer lands.

THE DEFECT. web/js/panels/active_match.js _renderSpikeMarkersFromCtx counts
finished items with _amCompletedItemCount, which reads ITEM_COSTS
(web/js/lib/items_index.js), loaded ASYNC from /data/items_costs.json and
announced by rc:item-costs-ready. A render before the table landed counted
0 finished items, asked /api/spike-markers for item_count=0 and drew the
ITEMS row with no pip crossed. active_match.js had no rc:item-costs-ready
listener, so the strip kept the 0 count until a later, CHANGED state
envelope re-ran renderActiveMatch (the SSE stream gate drops an identical
one; a quiet stream sends none). Its sibling: the strip
called fetchSpikeMarkers with onLand=null, so the backend answer itself
painted nothing until such a tick either (S144-U-608 FUTURE (a)).

THE FIX. active_match.js keeps the strip's newest (ctx, p, ownedIds),
re-runs the strip render from them on rc:item-costs-ready, and passes that
replay as fetchSpikeMarkers' onLand.

Headless: the sr ui_mock fixture (Jinx, level 11, owned 3006 / 3087 / 3085;
3087 and 3085 cost >= 2000 in the shipped table, 3006 does not), with
/api/spike-markers answered from its own item_count, and the
/data/items_costs.json request HELD until the strip has stayed unchanged for
a while, then answered with the shipped table. No state tick follows the
fixture's render (the WS is stubbed, the mock SSE sends one envelope and the
/api/state poll is refused). On HEAD the HTTP poll's next envelope, about
4 s in, was what painted the strip: a bounded lag while envelopes change,
a permanent one while they do not.
"""
import json
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from tests._timing_budget import fleet_test_guard
from tests.snapshot_panels.conftest import _WS_STUB

_REPO = Path(__file__).resolve().parents[2]
_COSTS = _REPO / "web" / "data" / "items_costs.json"
_JS = _REPO / "web" / "js" / "panels" / "active_match.js"

_STEADY_MS = 2500
_RELEASE_BY_S = 12.0

_CASES = [
    ("dash", (1920, 920), "/?ui_mock=1&mode=sr#active-match"),
]
_IDS = [f"{s}-{v[0]}x{v[1]}" for s, v, _ in _CASES]

# The strip's text-first read: each cell's row tag, threshold and state.
_READ = """() => {
  const el = document.getElementById('am-spike-markers');
  if (!el) return null;
  const rows = [...el.querySelectorAll('.spm-row')].map((r) => ({
    tag: (r.querySelector('.spm-row-tag') || {}).textContent || '',
    cells: [...r.querySelectorAll('.spm-cell')].map((c) => ({
      mark: (c.querySelector('.spm-mark') || {}).textContent || '',
      state: c.dataset.spmState || '',
    })),
  }));
  return {
    hidden: !!el.hidden,
    display: el.style.display,
    rows: rows,
    next: (el.querySelector('.spm-next') || {}).textContent || '',
  };
}"""

_SIG = """() => {
  const el = document.getElementById('am-spike-markers');
  return el ? (el.hidden ? 'H' : 'V') + el.innerHTML : '';
}"""

_ITEMS_CROSSED_2 = """() => {
  const el = document.getElementById('am-spike-markers');
  if (!el) return false;
  return [...el.querySelectorAll('.spm-row')].some((r) =>
    ((r.querySelector('.spm-row-tag') || {}).textContent || '') === 'ITEMS'
    && r.querySelectorAll('.spm-cell[data-spm-state="crossed"]').length === 2);
}"""


def _markers_for(level, item_count):
    # The /api/spike-markers shape (dashboard/routes_spike_markers.py): level
    # spikes 6 / 11 / 16 and item spikes 1 / 2 / 3, crossed at or past the
    # live value, the first uncrossed one NEXT.
    marks = []
    for kind, thr, label, have in (
            ("level", 6, "R unlock", level),
            ("level", 11, "R rank 2", level),
            ("level", 16, "R rank 3", level),
            ("item", 1, "1st item", item_count),
            ("item", 2, "2nd item", item_count),
            ("item", 3, "3rd item", item_count)):
        marks.append({"kind": kind, "threshold": thr, "label": label,
                      "crossed": have >= thr, "next": False})
    nxt = None
    for m in marks:
        if not m["crossed"]:
            m["next"] = True
            nxt = {"kind": m["kind"], "threshold": m["threshold"],
                   "label": m["label"]}
            break
    return {"ok": True, "champion": "Jinx", "level": level,
            "markers": marks, "next": nxt, "count": len(marks)}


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
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    held: list = []
    asked: list = []

    def _spike(route, request):
        q = parse_qs(urlparse(request.url).query)
        level = int((q.get("level") or ["0"])[0])
        count = int((q.get("item_count") or ["-1"])[0])
        asked.append({"level": level, "item_count": count,
                      "items": (q.get("items") or [""])[0]})
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(_markers_for(level, max(count, 0))))

    # String-glob matchers, one call each (RM-1506).
    page.route("**/api/spike-markers*", _spike)
    # A quiet stream: the HTTP fallback poll (main.js pollIfStale) would
    # re-run renderActiveMatch every 2 s from 4 s on and hide the gap behind
    # one envelope's lag. Live, an identical SSE envelope is dropped the same
    # way (makeStreamGate) while it keeps the poll suppressed.
    page.route("**/api/state", lambda route, _request: route.abort())
    # Held: answered below, once the strip is steady.
    page.route("**/data/items_costs.json*",
               lambda route, _request: held.append(route))
    out = {}
    try:
        t0 = time.monotonic()
        page.goto(mock_server.url + query, wait_until="domcontentloaded",
                  timeout=15_000)
        page.wait_for_function(
            "document.querySelector('#am-sub') && "
            "document.querySelector('#am-sub').dataset.amState"
            " === 'live'",
            timeout=10_000,
        )
        # Steady: the strip has not moved for _STEADY_MS.
        last, since = page.evaluate(_SIG), time.monotonic()
        while (time.monotonic() - since) * 1000 < _STEADY_MS:
            assert time.monotonic() - t0 < min(
                    fleet_test_guard.budget(_RELEASE_BY_S - 1), _RELEASE_BY_S - 1), (
                "the strip never went steady before the release deadline")
            page.wait_for_timeout(250)
            cur = page.evaluate(_SIG)
            if cur != last:
                last, since = cur, time.monotonic()
        out["costs_held"] = len(held)
        out["costs_ready_before"] = page.evaluate(
            "() => import('/js/lib/items_index.js')"
            ".then((m) => m.ITEM_COSTS.ready)")
        out["asked_before"] = list(asked)
        out["before"] = page.evaluate(_READ)
        out["released_at_s"] = time.monotonic() - t0
        body = _COSTS.read_text(encoding="utf-8")
        for route in held:
            route.fulfill(status=200, content_type="application/json",
                          body=body)
        try:
            page.wait_for_function(_ITEMS_CROSSED_2, timeout=6_000)
        except Exception:  # noqa: BLE001 - read below; the tests judge it
            pass
        page.wait_for_timeout(300)
        out["costs_ready_after"] = page.evaluate(
            "() => import('/js/lib/items_index.js')"
            ".then((m) => m.ITEM_COSTS.ready)")
        out["asked_after"] = list(asked)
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


def _row(read, tag):
    for r in (read or {}).get("rows") or []:
        if r["tag"] == tag:
            return r["cells"]
    return None


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_premise_the_strip_was_asked_before_the_costs(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    # The table was asked for and held: the page had no costs at the read.
    assert got["costs_held"] >= 1, got
    assert got["costs_ready_before"] is False, got
    assert got["released_at_s"] < _RELEASE_BY_S, got["released_at_s"]
    # Never vacuous: the strip asked the backend for the live champion's
    # level with the owned ids, and the pre-cost count was 0.
    assert got["asked_before"], got
    first = got["asked_before"][0]
    assert first["level"] == 11, first
    assert first["item_count"] == 0, first
    assert set(first["items"].split(",")) == {"3006", "3087", "3085"}, first


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_strip_paints_when_its_answer_lands(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    before = got["before"]
    assert before and before["hidden"] is False, before
    assert before["display"] != "none", before
    lvl = _row(before, "LVL")
    assert [c["state"] for c in lvl or []] == [
        "crossed", "crossed", "next"], before


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_items_row_counts_the_finished_items_once_the_costs_land(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    assert got["costs_ready_after"] is True, got
    # The strip asked again with the real count: 3087 and 3085 are finished,
    # the 1100g boots are not.
    counts = [a["item_count"] for a in got["asked_after"]]
    assert 2 in counts, counts
    items = _row(got["after"], "ITEMS")
    assert [c["state"] for c in items or []] == [
        "crossed", "crossed", "future"], got["after"]


def test_source_active_match_listens_for_the_item_costs():
    js = _JS.read_text(encoding="utf-8")
    assert 'addEventListener("rc:item-costs-ready"' in js
