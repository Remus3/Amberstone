"""
tests/snapshot_panels/test_champ_benchmarks_cell_spoken.py
S144-U-397 (s144 uiux): the Build Insights Benchmarks table speaks its
cells. An absent stat is "not available", not a bare "-"; a stat's p25-p75
spread is "spread 4 to 6", not "4-6"; and a stat whose spread is missing
one bound paints no broken range.

WHY. web/js/panels/champ_benchmarks.js _statCell painted an absent stat
(the shape body's row Brand has no gold_at_15) as a bare "-" in its cell,
read as "dash" or skipped. MEASURED on the prior tree (Playwright aria
snapshot, /?ui_mock=1#build-insights, Benchmarks tab, 1920x920): the cell
read `cell "-"`. A present stat painted its median over the p25-p75 spread
"4-6", so the cell read `cell "5 4-6"`: two numbers run together and a
range a screen reader speaks as "4 minus 6" or "4 dash 6". The route
(dashboard/routes_champ_benchmarks.py, its module docstring) serves a
present-but-bad p25 / p75 as null beside a good p50, and _fmt turns that
null into "-", so the cell painted "--6" under its median.

Fix: the absent "-" stays painted and aria-hidden beside a visually hidden
"not available" (.cb-sr, a 1px clipped absolute box); the spread stays
painted "4-6", aria-hidden, beside a hidden "spread 4 to 6"; a spread with
a missing bound paints no range and its tooltip says "spread not
available". The p25 / p75 / n tooltip stays the cell's description.

Drive path: /?ui_mock=1#build-insights, Benchmarks opened through its real
tab button (the recipe of test_op_score_arc_semantics).
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

# S144-U-570: the ?ui_mock=1 fixture is now the measured route payload
# (104 SR rows, every stat present), so the shapes these cases speak about
# (an absent stat, whole-number spreads) come from a test-owned body that
# every page here is served, never from the stock mock.
_FIXTURE = (Path(__file__).resolve().parents[2]
            / "tests/fixtures/champ_benchmarks_shapes.json")
_VIEWPORTS = [(1920, 920), (923, 1280)]
_IDS = [f"{w}x{h}" for w, h in _VIEWPORTS]

_READ = """() => {
  const host = document.getElementById('bi-bench-mount');
  const vis = (el) => {
    const c = el.cloneNode(true);
    c.querySelectorAll('.cb-sr').forEach((n) => n.remove());
    return c.textContent.replace(/\\s+/g, ' ').trim();
  };
  const rows = [...host.querySelectorAll('tbody tr')].map((tr) => {
    const r = tr.getBoundingClientRect();
    return {
      champ: tr.querySelector('.cb-champ-name').textContent, h: r.height,
      cells: [...tr.querySelectorAll('td.cb-stat')].map((td) => {
        const sr = td.querySelector('.cb-sr');
        const sb = sr ? sr.getBoundingClientRect() : null;
        return {
          text: vis(td), title: td.getAttribute('title'),
          sr: sr ? sr.textContent : null,
          srBox: sb ? [sb.width, sb.height] : null,
          srPos: sr ? getComputedStyle(sr).position : null,
          hidden: [...td.querySelectorAll('[aria-hidden="true"]')]
            .map((n) => n.textContent),
          range: (td.querySelector('.cb-range') || {}).textContent || null,
          rangeDisplay: td.querySelector('.cb-range')
            ? getComputedStyle(td.querySelector('.cb-range')).display : null,
        };
      }),
    };
  });
  return {rows, overflow: document.documentElement.scrollWidth
                           - document.documentElement.clientWidth,
          srCount: host.querySelectorAll('.cb-sr').length};
}"""


def _open(mock_server, pw_browser, body=None, width=1920, height=920):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": width, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    if body is None:
        body = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    if body is not None:
        page.route(
            "**/data/ui_mock/champ_benchmarks.json",
            lambda route: route.fulfill(status=200, content_type="application/json",
                                        body=json.dumps(body)),
        )
    page.goto(mock_server.url + "/?ui_mock=1#build-insights",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_selector("#bi-tabs .bi-tab[data-bi-tab='bench']", timeout=10_000)
    page.click("#bi-tabs .bi-tab[data-bi-tab='bench']")
    page.wait_for_selector("#bi-bench-mount .cb-modes", timeout=10_000)
    return ctx, page, errors


def _row(r, champ):
    hits = [x for x in r["rows"] if x["champ"] == champ]
    assert len(hits) == 1, [x["champ"] for x in r["rows"]]
    return hits[0]


@pytest.fixture
def stock(mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser)
    try:
        page.wait_for_selector("#bi-bench-mount .cb-table", timeout=10_000)
        yield page, errors
    finally:
        page.close()
        ctx.close()


def test_the_absent_stat_is_spoken_not_available(stock):
    page, errors = stock
    r = page.evaluate(_READ)
    brand = _row(r, "Brand")
    gold15 = brand["cells"][2]
    assert gold15["text"] == "-", gold15
    assert gold15["hidden"] == ["-"], gold15
    assert gold15["sr"] == "not available", gold15
    assert gold15["srPos"] == "absolute", gold15
    assert gold15["srBox"][0] <= 1 and gold15["srBox"][1] <= 1, gold15
    assert gold15["title"] is None, gold15
    assert not errors, errors[:3]


def test_every_present_stat_speaks_its_spread(stock):
    page, _ = stock
    r = page.evaluate(_READ)
    body = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    keys = body["metrics"]
    present = 0
    for src, got in zip(body["rows"], r["rows"], strict=True):
        assert got["champ"] == src["champion"]
        for key, cell in zip(keys, got["cells"], strict=True):
            stat = src["stats"].get(key)
            if stat is None:
                continue
            present += 1
            lo, hi = (f"{stat[k]:g}" for k in ("p25", "p75"))
            assert cell["range"] == f"{lo}-{hi}", cell
            assert cell["hidden"] == [f"{lo}-{hi}"], cell
            assert cell["sr"] == f"spread {lo} to {hi}", cell
            assert cell["srBox"][0] <= 1 and cell["srBox"][1] <= 1, cell
            assert cell["text"] == f"{stat['p50']:g}{lo}-{hi}", cell
            assert cell["title"] == f"p25 {lo} - p75 {hi}, n={stat['n']}", cell
    assert present == 24, present
    assert r["srCount"] == 25, r["srCount"]


def test_the_accessibility_tree_reads_words_not_dashes(stock):
    page, _ = stock
    snap = page.locator("#bi-bench-mount table").aria_snapshot()
    lines = [ln.strip() for ln in snap.splitlines()]
    assert '- cell "5 spread 4 to 6"' in lines, snap
    assert '- cell "3290 spread 3040 to 3510"' in lines, snap
    assert '- cell "not available"' in lines, snap
    assert '- cell "-"' not in lines, snap
    # No cell name holds a dash (the "- " prefix is the snapshot's own).
    names = [ln[len("- cell "):] for ln in lines if ln.startswith("- cell ")]
    assert len(names) == 35, names
    assert not [n for n in names if "-" in n], names


def test_chromium_keeps_the_tooltip_as_the_description(stock):
    page, _ = stock
    cdp = page.context.new_cdp_session(page)
    nodes = cdp.send("Accessibility.getFullAXTree")["nodes"]

    def val(n, key):
        return (n.get(key) or {}).get("value")

    cells = [(val(n, "name"), val(n, "description")) for n in nodes
             if val(n, "role") == "cell" and not n.get("ignored")]
    assert ("5 spread 4 to 6", "p25 4 - p75 6, n=42") in cells, cells
    assert ("not available", None) in cells or ("not available", "") in cells
    assert not [c for c in cells if c[0] in ("-", "")], cells


@pytest.mark.parametrize(("width", "height"), _VIEWPORTS, ids=_IDS)
def test_the_table_paints_as_before(mock_server, pw_browser, width, height):
    ctx, page, errors = _open(mock_server, pw_browser, width=width, height=height)
    try:
        page.wait_for_selector("#bi-bench-mount .cb-table", timeout=10_000)
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    # Every row one height (the median over its spread, two lines), the
    # spread still its own block line, and no page scroll sideways.
    assert len({round(x["h"], 2) for x in r["rows"]}) == 1, r["rows"]
    assert {c["rangeDisplay"] for x in r["rows"] for c in x["cells"]
            if c["range"]} == {"block"}
    assert r["overflow"] <= 0, r["overflow"]
    assert not errors, errors[:3]


def test_a_spread_missing_a_bound_paints_no_broken_range(mock_server, pw_browser):
    body = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    body["rows"][0]["stats"]["cs_at_10"]["p25"] = None
    body["rows"][0]["stats"]["gold_at_10"]["p75"] = None
    ctx, page, errors = _open(mock_server, pw_browser, body=body)
    try:
        page.wait_for_selector("#bi-bench-mount .cb-table", timeout=10_000)
        r = page.evaluate(_READ)
        snap = page.locator("#bi-bench-mount table").aria_snapshot()
    finally:
        page.close()
        ctx.close()
    jinx = _row(r, "Jinx")
    for cell, p50 in zip(jinx["cells"][:2], ("5", "3520"), strict=True):
        assert cell["text"] == p50, cell
        assert cell["range"] is None and cell["sr"] is None, cell
        assert cell["title"] == "spread not available, n=42", cell
    assert '- cell "5"' in [ln.strip() for ln in snap.splitlines()], snap
    assert "--" not in "".join(c["text"] for c in jinx["cells"])
    assert not errors, errors[:3]


def test_the_empty_and_degraded_states_carry_no_hidden_text(mock_server, pw_browser):
    """The worded states are already words: only cells gain spoken forms."""
    body = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    body["n"] = 0
    body["rows"] = []
    ctx, page, errors = _open(mock_server, pw_browser, body=body)
    try:
        page.wait_for_selector("#bi-bench-mount .cb-empty", timeout=10_000)
        r = page.evaluate(_READ)
        text = page.locator("#bi-bench-mount .cb-empty").inner_text()
    finally:
        page.close()
        ctx.close()
    assert text.startswith("No SR benchmark data yet"), text
    assert r["srCount"] == 0 and r["rows"] == [], r
    assert not errors, errors[:3]
