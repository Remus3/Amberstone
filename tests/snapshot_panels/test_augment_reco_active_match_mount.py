"""Active Match mount of the augment reco block.

tests/snapshot_panels/test_augment_reco_active_match_mount.py

s189-S4 follow-up: the ARAM Mayhem / Arena augment recommendation block
(#ib-aug-reco-block, web/js/panels/augment_reco.js) was orphaned. It sat in
#item-build inside the top-level <main>, which every view hides
(header.css `body[data-view=...] main { display: none }` for all 12
VIEW_IDS) and the overlay shell hides too (overlay.css `main > .panel`), so
the block rendered in no view - the same defect S144-U-255 fixed for the
gold-diff bar by moving it into the Active Match view.

Contract pinned here, the mock server's SSE fixtures at 1920x920 on
#active-match (the live path: main.js calls renderAugmentReco(p) on every
state envelope):
  - aram (Mayhem payload) and arena: the block lives inside
    #view-active-match, is displayed with a non-zero box, lies inside the
    window and inside its pane (not clipped by the pane), and has no
    sideways overflow;
  - sr (no aug_reco): the block is hidden (display: none);
  - hiding the block (an empty payload) moves no Active Match pane: the
    CALL / BUILD / MAP boxes are identical before and after;
  - aram and arena RESERVE the block's slot before any reco arrives (the
    operator's no-reflow-on-data-absence rule): the block shows an
    empty-state line at its populated height, so #am-map-body's top and
    height are the same before and after the reco lands, and after it
    clears again.
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB, FIXTURE_DIR

_MEASURE = """() => {
  const q = (s) => document.querySelector(s);
  const box = (e) => { const r = e.getBoundingClientRect();
    return {t: r.top, b: r.bottom, l: r.left, r: r.right, w: r.width, h: r.height}; };
  const blk = q('#ib-aug-reco-block');
  const pane = blk ? blk.closest('.am-pane') : null;
  const panes = {};
  for (const n of ['call', 'build', 'map']) {
    const e = q('#view-active-match .am-pane-' + n);
    panes[n] = e ? box(e) : null;
  }
  return {
    view: document.body.dataset.view,
    vh: innerHeight,
    inView: !!blk && !!blk.closest('#view-active-match'),
    display: blk ? getComputedStyle(blk).display : null,
    hidden: blk ? blk.hidden : null,
    box: blk ? box(blk) : null,
    pane: pane ? box(pane) : null,
    paneClass: pane ? pane.className : null,
    sideways: blk ? blk.scrollWidth - blk.clientWidth : null,
    rows: blk ? blk.querySelectorAll('#ib-aug-reco-list .ar-row').length : 0,
    mapBody: (() => { const e = q('#am-map-body'); if (!e) return null;
      const r = e.getBoundingClientRect(); return {t: r.top, h: r.height}; })(),
    empty: (() => { const e = blk && blk.querySelector('.ar-empty');
      return e && getComputedStyle(e).display !== 'none'
        && e.getBoundingClientRect().height > 0 ? e.innerText.trim() : null; })(),
    panes,
  };
}"""


def _open(pw_browser, mock_server, fixture):
    mock_server.set_fixture(fixture)
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/minimap-crop*", lambda r: r.fulfill(status=404, body=""))
    page.route("**/api/vision-state*", lambda r: r.fulfill(
        status=503, content_type="application/json", body="{}"))
    page.goto(mock_server.url + "/#active-match", wait_until="domcontentloaded",
              timeout=15_000)
    page.wait_for_function(
        "document.body.dataset.view === 'active-match'", timeout=10_000)
    return ctx, page, errors


def _settle(page):
    page.wait_for_timeout(900)
    page.evaluate("() => new Promise((r) => requestAnimationFrame("
                  "() => requestAnimationFrame(() => r())))")


@pytest.mark.parametrize("fixture", ["aram", "arena"])
def test_block_is_visible_in_the_active_match_view(fixture, mock_server,
                                                   pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, fixture)
    try:
        page.wait_for_function(
            "!document.querySelector('#ib-aug-reco-block')?.hidden",
            timeout=10_000)
        _settle(page)
        m = page.evaluate(_MEASURE)
        # Hiding the block (no reco) must not move any pane.
        page.evaluate("async () => { const mod = await import("
                      "'/js/panels/augment_reco.js');"
                      " mod.renderAugmentReco({aug_reco: []}); }")
        _settle(page)
        after = page.evaluate(_MEASURE)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert m["view"] == "active-match", m
    assert m["inView"], ("block is not inside #view-active-match", m)
    assert m["display"] != "none", m
    b = m["box"]
    assert b["w"] > 0 and b["h"] > 0, ("zero box", m)
    assert m["rows"] >= 1, m
    assert b["t"] >= 0 and b["b"] <= m["vh"] + 1, ("outside the window", m)
    p = m["pane"]
    assert p is not None, ("block is not in an .am-pane", m)
    assert b["t"] >= p["t"] - 1 and b["b"] <= p["b"] + 1, ("clipped by its pane", m)
    assert b["l"] >= p["l"] - 1 and b["r"] <= p["r"] + 1, ("clipped by its pane", m)
    assert m["sideways"] <= 1, ("sideways overflow", m)
    assert m["empty"] is None, ("empty-state line shows beside rows", m)
    # The reco cleared: aram / arena keep the slot with the empty-state line.
    assert after["display"] != "none", after
    assert after["empty"], ("no empty-state line in the reserved slot", after)
    assert after["mapBody"] == m["mapBody"], ("map body moved when the reco cleared",
                                              m["mapBody"], after["mapBody"])
    assert after["panes"] == m["panes"], ("a pane moved when the block hid",
                                          m["panes"], after["panes"])


_AUG_KEYS = ("aug_reco", "aug_reco_top", "aug_reco_top_score", "aug_reco_conf",
             "aug_reco_mode", "aug_reco_stage", "aug_reco_n_matches",
             "aug_reco_external")


@pytest.mark.parametrize("fixture", ["aram", "arena"])
def test_slot_is_reserved_before_the_reco_arrives(fixture, mock_server,
                                                  pw_browser):
    # The mode is live but the coach has stamped no reco yet; then it lands.
    data = json.loads((FIXTURE_DIR / f"{fixture}.json").read_text(encoding="utf-8"))
    coach = dict(data["coach"])
    reco = {k: coach.pop(k) for k in _AUG_KEYS if k in coach}
    reco["augment_select"] = coach.get("augment_select", True)
    assert reco.get("aug_reco"), "fixture lost its aug_reco rows"
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/minimap-crop*", lambda r: r.fulfill(status=404, body=""))
    page.route("**/api/vision-state*", lambda r: r.fulfill(
        status=503, content_type="application/json", body="{}"))
    mock_server._store["data"] = {**data, "coach": coach}
    try:
        page.goto(mock_server.url + "/#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "document.body.dataset.view === 'active-match'"
            f" && document.body.dataset.mode === '{fixture}'", timeout=10_000)
        _settle(page)
        before = page.evaluate(_MEASURE)
        page.evaluate("async (p) => { const mod = await import("
                      "'/js/panels/augment_reco.js'); mod.renderAugmentReco(p); }",
                      reco)
        _settle(page)
        landed = page.evaluate(_MEASURE)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert before["hidden"], before
    assert before["display"] != "none", ("slot not reserved before the reco", before)
    assert before["empty"], ("reserved slot has no empty-state line", before)
    assert landed["rows"] >= 1 and not landed["hidden"], landed
    assert landed["empty"] is None, landed
    assert landed["mapBody"] == before["mapBody"], (
        "map body moved when the reco arrived", before["mapBody"], landed["mapBody"])
    assert landed["box"]["h"] == before["box"]["h"], (before["box"], landed["box"])


def test_block_stays_hidden_without_a_reco(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, "sr")
    try:
        _settle(page)
        m = page.evaluate(_MEASURE)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert m["view"] == "active-match", m
    assert m["inView"], ("block is not inside #view-active-match", m)
    assert m["display"] == "none", m
