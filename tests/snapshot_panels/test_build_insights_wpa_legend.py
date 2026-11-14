"""
tests/snapshot_panels/test_build_insights_wpa_legend.py
S144-U-410 (s144 uiux): each Build Insights WPA table (Items, Skills, Runes,
Spells) shows a visible key that says what "WPA", "Expected WP" and the
confidence bar mean, so a keyboard or touch user can learn the terms too.

WHY. S144-U-407 gave the two acronym headers a mouse hover (an <abbr
title>) and a screen-reader expansion, but nothing VISIBLE defines them.
MEASURED on the prior tree (/?ui_mock=1#build-insights, 1920x920, all four
WPA tabs): the only definitions are the abbr titles and the 5-segment bar's
title ("sample confidence (n)"). A title is shown on mouse hover only: Tab
onto the WPA sort button shows nothing, and a touch screen has no hover. The
Skills, Runes and Spells captions say "win-rate residual" and never name
WPA; the Items caption says "Win Rate minus Expected WP" without expanding
either term. So a keyboard or touch user saw "WPA" and "Expected WP" with no
way to learn them, and a bar with no label at all.

Fix (web/js/panels/build_insights.js _tableHtml, build_insights.css
.bi-legend): a <p class="bi-legend"> rendered with the table, just above
it, in every WPA tab: "WPA = win probability added: Win Rate minus Expected
WP (expected win probability), in percentage points. The bar beside each
WPA value is its sample confidence." It is plain visible text (no hover, no
aria-hidden), dim like the tab captions, at the --fs-xs floor. It is drawn
only with a table: the loading, empty and failed states have no WPA column,
so they have no key. It adds no intrinsic width (width 0 / min-width 100%),
so it never widens the mount past the table (the RM-1777 narrow-scroll
contract), and it is sticky at the mount's left edge, so it stays in view
while the table scrolls sideways.

Drive path: the test_build_insights_wpa_spoken recipe (each tab opened
through its real tab button).
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_build_insights_wpa_spoken import _TABS, _open

_LEGEND = ("WPA = win probability added: Win Rate minus Expected WP "
           "(expected win probability), in percentage points. The bar "
           "beside each WPA value is its sample confidence.")

_READ = """(mount) => {
  const m = document.getElementById(mount);
  const lg = m.querySelectorAll('.bi-legend');
  const p = lg[0] || null;
  const t = m.querySelector('table.bi-table');
  if (!p) return {count: 0};
  const cs = getComputedStyle(p);
  const r = p.getBoundingClientRect();
  const tr = t.getBoundingClientRect();
  const hidden = (el) => {
    for (let n = el; n; n = n.parentElement) {
      if (n.getAttribute && n.getAttribute('aria-hidden') === 'true')
        return true;
    }
    return false;
  };
  return {
    count: lg.length,
    tag: p.tagName,
    text: p.textContent.replace(/\\s+/g, ' ').trim(),
    beforeTable: !!(p.compareDocumentPosition(t)
                    & Node.DOCUMENT_POSITION_FOLLOWING),
    above: r.bottom <= tr.top + 0.5,
    ariaHidden: hidden(p),
    title: p.getAttribute('title'),
    fs: parseFloat(cs.fontSize),
    color: cs.color,
    capColor: getComputedStyle(document.querySelector(
      '#view-build-insights .bi-caption')).color,
    w: r.width, h: r.height, top: r.top,
    vh: window.innerHeight,
    lines: Math.round(r.height / parseFloat(cs.lineHeight)),
  };
}"""


@pytest.mark.parametrize("key", list(_TABS))
def test_each_wpa_table_shows_a_visible_key(mock_server, pw_browser, key):
    ctx, page, errors = _open(mock_server, pw_browser, key=key)
    try:
        r = page.evaluate(_READ, _TABS[key][0])
        assert r["count"] == 1, r
        assert r["tag"] == "P", r
        assert r["text"] == _LEGEND, r
        assert r["beforeTable"] and r["above"], r
        # Visible to everyone: no hover-only title, not hidden from AT.
        assert r["title"] is None and not r["ariaHidden"], r
        assert r["w"] > 200 and r["h"] > 0, r
        # On screen at the 1920x920 baseline without a scroll.
        assert r["top"] >= 0 and r["top"] + r["h"] <= r["vh"], r
        # The --fs-xs floor, dim like the tab captions.
        assert r["fs"] >= 16, r
        assert r["color"] == r["capColor"], r
        assert not errors, errors[:3]
    finally:
        page.close()
        ctx.close()


def test_the_key_names_the_terms_the_table_paints(mock_server, pw_browser):
    # The key defines exactly the painted header words and the bar.
    ctx, page, errors = _open(mock_server, pw_browser)
    try:
        heads = page.evaluate(
            "() => [...document.querySelectorAll("
            "'#bi-table-mount thead abbr')].map((a) => a.textContent)")
        assert heads == ["WPA", "Expected WP"], heads
        assert page.locator("#bi-table-mount .bi-conf").count() > 0
        text = page.text_content("#bi-table-mount .bi-legend")
        for term in ("WPA = win probability added",
                     "Expected WP (expected win probability)",
                     "Win Rate", "sample confidence"):
            assert term in text, (term, text)
        assert not errors, errors[:3]
    finally:
        page.close()
        ctx.close()


def test_a_sort_keeps_one_key(mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser)
    try:
        page.click("#bi-table-mount th.bi-c-wpa .bi-sort-btn")
        page.click("#bi-table-mount th.bi-c-n .bi-sort-btn")
        r = page.evaluate(_READ, "bi-table-mount")
        assert r["count"] == 1 and r["text"] == _LEGEND, r
        assert r["beforeTable"], r
        assert not errors, errors[:3]
    finally:
        page.close()
        ctx.close()


def _open_state(mock_server, pw_browser, status, body):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route(
        "**/data/ui_mock/build_insights.json",
        lambda route: route.fulfill(status=status,
                                    content_type="application/json",
                                    body=json.dumps(body)),
    )
    page.goto(mock_server.url + "/?ui_mock=1#build-insights",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_selector("#bi-table-mount .bi-empty:not(:empty)",
                           timeout=10_000)
    page.wait_for_function(
        "!/loading/.test(document.querySelector('#bi-table-mount')"
        ".textContent)", timeout=10_000)
    return ctx, page, errors


@pytest.mark.parametrize(("status", "body", "word"), [
    (200, {"ok": True, "items": []}, "No item data yet"),
    (500, {"ok": False}, "unavailable"),
], ids=["empty", "failed"])
def test_no_key_without_a_table(mock_server, pw_browser, status, body, word):
    ctx, page, errors = _open_state(mock_server, pw_browser, status, body)
    try:
        assert word in page.text_content("#bi-table-mount")
        assert page.locator("#bi-table-mount table").count() == 0
        assert page.locator("#bi-table-mount .bi-legend").count() == 0
        assert not errors, errors[:3]
    finally:
        page.close()
        ctx.close()


_NARROW = """(mount) => {
  const m = document.getElementById(mount);
  const p = m.querySelector('.bi-legend');
  const t = m.querySelector('table.bi-table');
  const before = p.getBoundingClientRect().left - m.getBoundingClientRect()
    .left;
  m.scrollLeft = m.scrollWidth;
  const after = p.getBoundingClientRect().left - m.getBoundingClientRect()
    .left;
  const pr = p.getBoundingClientRect();
  const mr = m.getBoundingClientRect();
  return {
    sl: m.scrollLeft, sw: m.scrollWidth, cw: m.clientWidth,
    tableW: t.getBoundingClientRect().width,
    before, after,
    pR: pr.right, mR: mr.left + m.clientLeft + m.clientWidth,
    pScroll: [p.scrollWidth, p.clientWidth],
  };
}"""


@pytest.mark.parametrize(("w", "h"), [(1000, 900), (640, 900), (360, 740)])
def test_the_key_never_widens_the_mount_and_stays_in_view(
        mock_server, pw_browser, w, h):
    ctx, page, errors = _open(mock_server, pw_browser, key="runes",
                              width=w, height=h)
    try:
        r = page.evaluate(_NARROW, _TABS["runes"][0])
        # The mount is exactly as wide as its table needs: the key adds no
        # width of its own (it wraps instead).
        assert abs(r["sw"] - max(r["cw"], round(r["tableW"]))) <= 1, r
        assert r["pScroll"][0] <= r["pScroll"][1] + 1, r
        # Scrolled to the table's far end, the key has not moved out.
        assert abs(r["after"] - r["before"]) <= 1, r
        assert r["pR"] <= r["mR"] + 1, r
        assert not errors, errors[:3]
    finally:
        page.close()
        ctx.close()
