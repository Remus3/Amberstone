"""
tests/snapshot_panels/test_build_insights_wpa_spoken.py
S144-U-406 (s144 uiux): the four Build Insights WPA tables (Items, Skills,
Runes, Spells) speak their values. Each table is named, a WPA cell says its
signed residual in words with its unit and its sample confidence, a rune's
slot badge says "keystone" / "minor", the takeaway rail's "+9.56pp" says
"plus 9.56 percentage points", and a column sort no longer rewrites (so
no longer re-announces) the aria-live takeaway rail.

WHY. web/js/panels/build_insights.js painted the WPA cell as a signed number
with a CSS ::before triangle (build_insights.css, content "\\25B2 " /
"\\25BC ") beside a 5-segment confidence bar of empty spans whose only words
were a title=. MEASURED on the prior tree (Playwright aria snapshot,
/?ui_mock=1#build-insights, 1920x920): every table an unnamed "table"; a WPA
cell read "<up triangle>+9.56" (the glyph is spoken "black up-pointing
triangle", the number has no unit, the confidence is silent); a rune slot
read "KEY" / "MIN" (spelled, and "MIN" is "minute"); the rail read "+9.56pp"
("p p"). _render rewrote the rail's innerHTML on EVERY render, a sort
included, and the rail is aria-live="polite", so each sort click re-read the
unchanged takeaway.

Fix: the table is aria-label "Win probability added per item" (per
champion skill max / per rune / per summoner spell). The painted value and
the bar stay drawn and aria-hidden beside ONE visually hidden run ("plus 9.56
percentage points, high confidence"; "minus 7.56 ..., good confidence"; a
zero residual "0.00 percentage points"; a non-number "not available"); the
bar's title stays for the mouse. The slot badge's KEY / MIN stay painted and
aria-hidden beside a hidden "keystone" / "minor". The rail's "+9.56pp" stays
painted and aria-hidden beside "plus 9.56 percentage points". The rail is
written only when its HTML changes.

Drive path: /?ui_mock=1#build-insights, each tab opened through its real tab
button (the recipe of test_snowball_elasticity_spoken).
"""
import json
import re

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_VIEWPORTS = [(1920, 920), (923, 1280), (400, 800), (360, 800)]
_IDS = [f"{w}x{h}" for w, h in _VIEWPORTS]
# The CSS ::before status glyphs (build_insights.css up / down triangle).
_UP, _DN = chr(0x25B2), chr(0x25BC)

_TABS = {
    "items": ("bi-table-mount", "build_insights.json"),
    "skills": ("bi-skill-table-mount", "build_insights_skill.json"),
    "runes": ("bi-rune-table-mount", "rune_wpa.json"),
    "spells": ("bi-spell-table-mount", "summspell_wpa.json"),
}

_READ = """(key) => {
  const mount = document.getElementById(
    {items: 'bi-table-mount', skills: 'bi-skill-table-mount',
     runes: 'bi-rune-table-mount', spells: 'bi-spell-table-mount'}[key]);
  const rail = document.getElementById('bi-summary-' + key);
  const vis = (el) => {
    const c = el.cloneNode(true);
    c.querySelectorAll('.bi-sr').forEach((n) => n.remove());
    return c.textContent.replace(/\\s+/g, ' ').trim();
  };
  const srs = (el) => [...el.querySelectorAll('.bi-sr')]
    .map((n) => n.textContent);
  const hid = (el) => [...el.querySelectorAll('[aria-hidden="true"]')]
    .map((n) => n.textContent);
  const tbl = mount.querySelector('table.bi-table');
  const rows = [...mount.querySelectorAll('tbody tr')].map((tr) => {
    const w = tr.querySelector('td.bi-c-wpa');
    const val = w.querySelector('.bi-wpa-val');
    const conf = w.querySelector('.bi-conf');
    const slot = tr.querySelector('.bi-slot-badge');
    return {
      wpaVis: vis(w), wpaSr: srs(w), wpaHidden: hid(w),
      glyph: getComputedStyle(val, '::before').content,
      segs: conf.querySelectorAll('.bi-seg').length,
      on: conf.querySelectorAll('.bi-seg.is-on').length,
      confTitle: conf.getAttribute('title'),
      slot: slot ? {vis: vis(slot), sr: srs(slot), hidden: hid(slot),
                    title: slot.getAttribute('title')} : null,
    };
  });
  const pps = rail ? [...rail.querySelectorAll('.bi-sum-pp')].map((p) => ({
    vis: vis(p), sr: srs(p), hidden: hid(p),
    size: getComputedStyle(p).fontSize,
  })) : [];
  const srBoxes = [...document.querySelectorAll('#view-build-insights .bi-sr')]
    .filter((n) => n.getClientRects().length)
    .map((n) => {
      const b = n.getBoundingClientRect();
      return [b.width, b.height, getComputedStyle(n).position];
    });
  return {
    name: tbl ? tbl.getAttribute('aria-label') : null,
    rows, pps, srBoxes,
    overflow: document.documentElement.scrollWidth
              - document.documentElement.clientWidth,
    viewOverflow: (() => {
      const v = document.getElementById('view-build-insights');
      return v.scrollWidth - v.clientWidth;
    })(),
  };
}"""


def _open(mock_server, pw_browser, key="items", body=None, width=1920,
          height=920):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": width, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    mount, fixture = _TABS[key]
    if body is not None:
        page.route(
            f"**/data/ui_mock/{fixture}",
            lambda route: route.fulfill(status=200,
                                        content_type="application/json",
                                        body=json.dumps(body)),
        )
    page.goto(mock_server.url + "/?ui_mock=1#build-insights",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_selector(f"#bi-tabs .bi-tab[data-bi-tab='{key}']",
                           timeout=10_000)
    page.click(f"#bi-tabs .bi-tab[data-bi-tab='{key}']")
    page.wait_for_selector(f"#{mount} tbody tr", timeout=10_000)
    return ctx, page, errors


def _read(mock_server, pw_browser, key="items", body=None, width=1920,
          height=920):
    ctx, page, errors = _open(mock_server, pw_browser, key=key, body=body,
                              width=width, height=height)
    try:
        r = page.evaluate(_READ, key)
        snap = page.locator(f"#bi-pane-{key}").aria_snapshot()
    finally:
        page.close()
        ctx.close()
    return r, snap, errors


def _lines(snap):
    return [ln.strip() for ln in snap.splitlines()]


def _row(n, wpa, **extra):
    base = {"n": n, "observed_winrate": 0.5 + wpa, "expected_winrate": 0.5,
            "wpa": wpa, "wpa_shrunk": wpa * n / (n + 5)}
    base.update(extra)
    return base


# Items: a strong positive (n=107 -> 5 segments, high), a good-confidence
# negative (n=21 -> 4 segments), a thin row (n=6 -> 3 segments, low), an
# exact zero, a residual that rounds to "-0.00", and a non-number.
_ITEMS = {"ok": True, "min_n": 5, "items": [
    _row(107, 0.0956, item_id=1001, name="Test Item A"),
    _row(21, -0.0756, item_id=1002, name="Test Item B"),
    _row(6, 0.0312, item_id=1003, name="Test Item C"),
    _row(40, 0.0, item_id=1004, name="Test Item D"),
    _row(40, -0.00001, item_id=1005, name="Test Item E"),
]}


def test_each_wpa_table_is_named(mock_server, pw_browser):
    want = {
        "items": "Win probability added per item",
        "skills": "Win probability added per champion skill max",
        "runes": "Win probability added per rune",
        "spells": "Win probability added per summoner spell",
    }
    for key, name in want.items():
        r, snap, errors = _read(mock_server, pw_browser, key=key)
        assert r["name"] == name, (key, r["name"])
        assert f'- table "{name}":' in _lines(snap), snap
        assert not errors, errors[:3]


def test_a_wpa_cell_speaks_its_residual_and_confidence(mock_server, pw_browser):
    r, snap, errors = _read(mock_server, pw_browser, body=_ITEMS)
    assert [x["wpaSr"] for x in r["rows"]] == [
        ["plus 9.56 percentage points, high confidence"],
        ["plus 3.12 percentage points, low confidence"],
        ["0.00 percentage points, good confidence"],
        ["0.00 percentage points, good confidence"],
        ["minus 7.56 percentage points, good confidence"],
    ], r["rows"]
    lines = _lines(snap)
    assert ('- cell "plus 9.56 percentage points, high confidence"'
            in lines), snap
    assert ('- cell "minus 7.56 percentage points, good confidence"'
            in lines), snap
    assert not errors, errors[:3]


def test_no_triangle_glyph_or_bare_signed_number_reaches_the_tree(
        mock_server, pw_browser):
    for key in _TABS:
        _, snap, errors = _read(mock_server, pw_browser, key=key)
        assert _UP not in snap and _DN not in snap, (key, snap)
        for ln in _lines(snap):
            if ln.startswith("- cell "):
                cell = ln[len("- cell "):].strip('"')
                assert not cell.startswith(("+", "-")), (key, ln)
        assert not re.search(r"\dpp\b", " ".join(_lines(snap))), snap
        assert not errors, errors[:3]


def test_the_painted_wpa_cell_is_unchanged(mock_server, pw_browser):
    r, _, errors = _read(mock_server, pw_browser, body=_ITEMS)
    rows = r["rows"]
    assert [x["wpaVis"] for x in rows] == [
        "+9.56", "+3.12", "+0.00", "-0.00", "-7.56"], rows
    assert [x["wpaHidden"] for x in rows] == [
        ["+9.56", ""], ["+3.12", ""], ["+0.00", ""], ["-0.00", ""],
        ["-7.56", ""]], rows
    assert [x["on"] for x in rows] == [5, 3, 4, 4, 4], rows
    assert {x["segs"] for x in rows} == {5}, rows
    assert [x["confTitle"] for x in rows] == [
        "sample confidence (107)", "sample confidence (6)",
        "sample confidence (40)", "sample confidence (40)",
        "sample confidence (21)"], rows
    # The redundant status glyph still paints (WCAG 1.4.1), with CSS alt
    # text "" after it (S144-U-968), so it is drawn and never read.
    assert rows[0]["glyph"].replace(" ", "") == f'"{_UP}"/""', rows[0]
    assert rows[-1]["glyph"].replace(" ", "") == f'"{_DN}"/""', rows[-1]
    assert not errors, errors[:3]


def test_a_non_number_residual_is_not_available(mock_server, pw_browser):
    body = {"ok": True, "min_n": 5, "items": [
        _row(30, 0.05, item_id=1001, name="Test Item A"),
        dict(_row(30, 0.0, item_id=1002, name="Test Item B"), wpa="x"),
    ]}
    r, _, errors = _read(mock_server, pw_browser, body=body)
    srs = [x["wpaSr"] for x in r["rows"]]
    # n=30 -> 4 segments -> "good". S144-U-408: the paint is now the "-"
    # sentinel (test_build_insights_junk_values.py), no longer "NaN".
    assert ["not available, good confidence"] in srs, srs
    assert not errors, errors[:3]


def test_every_tab_speaks_its_stock_rows(mock_server, pw_browser):
    first = {
        # S144-U-563: the measured item payload's top WPA row (Hexoptics
        # C44, n 42).
        "items": "plus 9.40 percentage points, good confidence",
        # S144-U-564: the measured skill payload's top WPA row (Renata
        # Glasc W, n 29).
        "skills": "plus 17.05 percentage points, good confidence",
        # S144-U-562: the measured rune payload's top WPA row (Time Warp
        # Tonic, n 110).
        "runes": "plus 8.76 percentage points, high confidence",
        "spells": "plus 4.43 percentage points, high confidence",
    }
    for key, want in first.items():
        r, _, errors = _read(mock_server, pw_browser, key=key)
        assert r["rows"][0]["wpaSr"] == [want], (key, r["rows"][0])
        assert all(len(x["wpaSr"]) == 1 for x in r["rows"]), (key, r["rows"])
        assert not errors, errors[:3]


def test_a_rune_slot_badge_says_keystone_or_minor(mock_server, pw_browser):
    r, snap, errors = _read(mock_server, pw_browser, key="runes")
    slots = [x["slot"] for x in r["rows"]]
    # S144-U-562: the measured payload's top row is a minor rune, so the
    # keystone half is read off every KEY row, like the minor half.
    keys = [s for s in slots if s["vis"] == "KEY"]
    assert keys, slots
    for s in keys:
        assert s == {"vis": "KEY", "sr": ["keystone"], "hidden": ["KEY"],
                     "title": "keystone"}, s
    minor = [s for s in slots if s["vis"] == "MIN"]
    assert minor, slots
    for s in minor:
        assert s == {"vis": "MIN", "sr": ["minor"], "hidden": ["MIN"],
                     "title": "minor"}, s
    lines = _lines(snap)
    assert '- cell "keystone"' in lines and '- cell "minor"' in lines, snap
    assert '- cell "KEY"' not in lines and '- cell "MIN"' not in lines, snap
    assert not errors, errors[:3]


def test_the_takeaway_rail_speaks_its_residual(mock_server, pw_browser):
    r, snap, errors = _read(mock_server, pw_browser)
    # S144-U-563: the measured item payload's shrunk-strongest (Overlord's
    # Bloodmail) and shrunk-weakest (Chempunk Chainsword) rows.
    assert [p["vis"] for p in r["pps"]] == ["+9.17pp", "-8.11pp"], r["pps"]
    assert [p["hidden"] for p in r["pps"]] == [["+9.17pp"], ["-8.11pp"]]
    assert [p["sr"] for p in r["pps"]] == [
        ["plus 9.17 percentage points"], ["minus 8.11 percentage points"]]
    flat = " ".join(_lines(snap))
    assert "plus 9.17 percentage points" in flat, snap
    assert "+9.17pp" not in flat, snap
    assert not errors, errors[:3]


def test_a_sort_does_not_rewrite_the_live_rail(mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser, body=_ITEMS)
    try:
        page.wait_for_selector("#bi-summary-items .bi-sum-block",
                               timeout=10_000)
        page.evaluate("""() => {
          window.__biMuts = 0;
          const rail = document.getElementById('bi-summary-items');
          rail.querySelector('.bi-sum-block').__biMark = 1;
          new MutationObserver((ms) => { window.__biMuts += ms.length; })
            .observe(rail, {childList: true, subtree: true,
                            characterData: true});
        }""")
        for col in ("n", "observed_winrate", "wpa", "wpa"):
            page.click(f"#bi-table-mount th[data-sort='{col}'] .bi-sort-btn")
        page.wait_for_timeout(150)
        out = page.evaluate("""() => ({
          muts: window.__biMuts,
          mark: document.querySelector('#bi-summary-items .bi-sum-block')
            .__biMark,
          sort: document.querySelector('#bi-table-mount th[aria-sort]')
            .getAttribute('data-sort'),
        })""")
        # Positive control: a different payload DOES rewrite the rail.
        body = json.loads(json.dumps(_ITEMS))
        body["items"][0]["name"] = "Test Item Z"
        page.unroute("**/data/ui_mock/build_insights.json")
        page.route(
            "**/data/ui_mock/build_insights.json",
            lambda route: route.fulfill(status=200,
                                        content_type="application/json",
                                        body=json.dumps(body)),
        )
        page.evaluate("""() => {
          const m = document.getElementById('bi-min-n');
          m.value = '21'; m.dispatchEvent(new Event('input'));
        }""")
        page.wait_for_timeout(700)
        after = page.evaluate("() => window.__biMuts")
    finally:
        page.close()
        ctx.close()
    assert out["sort"] == "wpa", out
    assert out["muts"] == 0 and out["mark"] == 1, out
    assert after > 0, after
    assert not errors, errors[:3]


@pytest.mark.parametrize(("width", "height"), _VIEWPORTS, ids=_IDS)
def test_the_hidden_words_paint_nothing(mock_server, pw_browser, width,
                                        height):
    r, _, errors = _read(mock_server, pw_browser, key="runes", width=width,
                         height=height)
    # One per WPA cell, one per slot badge, one per rail figure, plus the
    # two acronym headers (S144-U-407: WPA, Expected WP).
    assert len(r["srBoxes"]) == 2 * len(r["rows"]) + len(r["pps"]) + 2, r
    for w, h, pos in r["srBoxes"]:
        assert w <= 1 and h <= 1 and pos == "absolute", r["srBoxes"]
    # A clipped box stays inside the table's own scroll range: neither the
    # page nor the view scrolls sideways (the mount is its containing block).
    assert r["overflow"] <= 0, r["overflow"]
    assert r["viewOverflow"] <= 1, r["viewOverflow"]
    assert not errors, errors[:3]
