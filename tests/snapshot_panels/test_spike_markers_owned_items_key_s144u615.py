"""
tests/snapshot_panels/test_spike_markers_owned_items_key_s144u615.py
S144-U-615 (s144 uiux): the Active Match power-spike strip asks again, and
repaints its DPS figures, when the operator's owned items change at the same
level and finished-item count.

THE DEFECT. web/js/panels/spike_markers.js keyed its client cache on
(champion, level, finished-item count, mode) while fetchSpikeMarkers sends
the owned item ids and dashboard/routes_spike_markers.py keys its own cache
on the SORTED ids (_cache_key). Buying a component (or swapping one finished
item for another) at the same level kept the same client key, so
active_match.js _renderSpikeMarkersFromCtx read the old answer and never
asked: each cell's dps_at stayed the DPS of the previous build. Its sibling:
the strip's sig-dedup (_signature) read only kind / threshold / crossed /
next, so even a fresh answer whose dps_at or label moved would not repaint.

THE FIX. The client key carries the sorted owned ids, as the backend's does;
getCachedSpikeMarkers takes the ids, and the render signature carries each
cell's rounded dps_at and label.

Headless: the sr ui_mock fixture (Jinx, level 11, owned 3006 / 3087 / 3085:
two finished items). /api/spike-markers answers from its own query, with a
dps_at that depends on the owned-id count. The strip paints answer A; the
test then re-runs renderActiveMatch from the fixture with a Long Sword
(1036, 350 g, not finished) added: same level, same finished count. A final
CONTROL step moves the level to 12, which changes the key on every version,
so a red run cannot come from a module instance the test did not reach.
"""
import json
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_REPO = Path(__file__).resolve().parents[2]
_JS = _REPO / "web" / "js" / "panels" / "spike_markers.js"
_AM = _REPO / "web" / "js" / "panels" / "active_match.js"
_QUERY = "/?ui_mock=1&mode=sr#active-match"

# Each cell's text-first read: row tag, threshold, state and DPS figure.
_READ = """() => {
  const el = document.getElementById('am-spike-markers');
  if (!el) return null;
  return {
    hidden: !!el.hidden,
    cells: [...el.querySelectorAll('.spm-cell')].map((c) => ({
      mark: (c.querySelector('.spm-mark') || {}).textContent || '',
      state: c.dataset.spmState || '',
      dps: (c.querySelector('.spm-dps') || {}).textContent || '',
    })),
  };
}"""

# Re-run the Active Match render from the fixture the page loaded, with the
# owned ids and the coach level replaced (the same call main.js makes).
_RERENDER = """async ([ids, level]) => {
  const am = await import('/js/panels/active_match.js');
  const r = await fetch('/data/ui_mock/active_match_sr.json');
  const d = await r.json();
  const lc = d.liveclient;
  lc.owned_item_ids = ids;
  const coach = Object.assign({}, d.coach, { level: level });
  am.renderActiveMatch(coach, {
    mode: d.mode || 'sr', lcuPhase: d.phase || 'InProgress', liveclient: lc,
  });
  return true;
}"""


def _dps_for(n_items, threshold):
    # A DPS figure that moves with the owned-id count (the backend threads
    # the ids into the DS curve for dps_at).
    return 100.0 + 10.0 * n_items + threshold


def _markers_for(level, item_count, n_items):
    # The /api/spike-markers shape (dashboard/routes_spike_markers.py).
    marks = []
    for kind, thr, label, have in (
            ("level", 6, "R unlock", level),
            ("level", 11, "R rank 2", level),
            ("level", 16, "R rank 3", level),
            ("item", 1, "1st item", item_count),
            ("item", 2, "2nd item", item_count),
            ("item", 3, "3rd item", item_count)):
        marks.append({"kind": kind, "threshold": thr, "label": label,
                      "crossed": have >= thr, "next": False,
                      "dps_at": _dps_for(n_items, thr)})
    nxt = None
    for m in marks:
        if not m["crossed"]:
            m["next"] = True
            nxt = {"kind": m["kind"], "threshold": m["threshold"],
                   "label": m["label"]}
            break
    return {"ok": True, "champion": "Jinx", "level": level,
            "markers": marks, "next": nxt, "count": len(marks)}


def _dps_cells(read):
    return [c["dps"] for c in (read or {}).get("cells") or []]


def _expect(n_items):
    return [str(round(_dps_for(n_items, t))) for t in (6, 11, 16, 1, 2, 3)]


def _wait_dps(page, n_items, timeout_s=6.0):
    want = _expect(n_items)
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout_s:
        if _dps_cells(page.evaluate(_READ)) == want:
            return True
        page.wait_for_timeout(150)
    return False


@pytest.fixture(scope="module")
def measured(mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    asked: list = []

    def _spike(route, request):
        q = parse_qs(urlparse(request.url).query)
        level = int((q.get("level") or ["0"])[0])
        count = int((q.get("item_count") or ["-1"])[0])
        items = [s for s in (q.get("items") or [""])[0].split(",") if s]
        asked.append({"level": level, "item_count": count, "items": items})
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(
                          _markers_for(level, max(count, 0), len(items))))

    # String-glob matchers, one call each (RM-1506).
    page.route("**/api/spike-markers*", _spike)
    # A quiet stream: no poll re-render behind the test's own calls.
    page.route("**/api/state", lambda route, _request: route.abort())
    out = {}
    try:
        page.goto(mock_server.url + _QUERY, wait_until="domcontentloaded",
                  timeout=15_000)
        page.wait_for_function(
            "document.querySelector('#am-sub') && "
            "document.querySelector('#am-sub').textContent"
            ".indexOf('InProgress') >= 0",
            timeout=10_000,
        )
        out["a_ok"] = _wait_dps(page, 3, timeout_s=10.0)
        out["a"] = page.evaluate(_READ)
        out["asked_a"] = [dict(a) for a in asked]

        n0 = len(asked)
        page.evaluate(_RERENDER, [["3006", "3087", "3085", "1036"], 11])
        out["b_ok"] = _wait_dps(page, 4)
        out["b"] = page.evaluate(_READ)
        out["asked_b"] = [dict(a) for a in asked[n0:]]

        n1 = len(asked)
        page.evaluate(_RERENDER, [["3006", "3087", "3085", "1036"], 12])
        page.wait_for_timeout(1500)
        out["asked_control"] = [dict(a) for a in asked[n1:]]
    finally:
        page.close()
        ctx.close()
    out["errors"] = errors
    return out


def test_premise_answer_a_painted_with_its_dps(measured):
    assert not measured["errors"], measured["errors"][:3]
    assert measured["asked_a"], measured
    first = measured["asked_a"][0]
    assert first["level"] == 11, first
    assert sorted(first["items"]) == ["3006", "3085", "3087"], first
    assert measured["a_ok"] is True, measured["a"]
    assert measured["a"]["hidden"] is False, measured["a"]


def test_control_the_test_reaches_the_page_module(measured):
    # Level 12 is a new key on every version: an ask here proves the
    # re-render call drives the same strip the page painted.
    asks = measured["asked_control"]
    assert any(a["level"] == 12 for a in asks), asks


def test_a_component_buy_at_the_same_level_asks_with_the_new_ids(measured):
    asks = measured["asked_b"]
    assert any(sorted(a["items"]) == ["1036", "3006", "3085", "3087"]
               and a["level"] == 11 and a["item_count"] == 2
               for a in asks), asks


def test_the_strip_shows_the_new_builds_dps(measured):
    assert measured["b_ok"] is True, (measured["b"], _expect(4))


def test_source_client_key_and_signature_carry_the_ids_and_dps():
    js = _JS.read_text(encoding="utf-8")
    assert "export function getCachedSpikeMarkers(champion, level, itemCount, mode, itemIds)" in js
    sig = js.split("function _signature", 1)[1].split("\n}\n", 1)[0]
    assert "_dpsText(m)" in sig
    am = _AM.read_text(encoding="utf-8")
    assert "getCachedSpikeMarkers(champ, level, itemCount, spkMode, items)" in am
