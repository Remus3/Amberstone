"""
tests/snapshot_panels/test_op_score_arc_semantics.py
S144-U-396 (s144 uiux): the Build Insights OP Score tab's line shape tags are
a named list of one tag per line, and its "-" no-chart sentinel is spoken
"not available".

WHY. web/js/panels/op_score.js _arcHtml drew the shape tag row as a bare
<div aria-label="line shape tags"> of two chip spans. A div has the generic
role, which ARIA 1.2 does not allow to be named, so the name never reached
a screen reader and the two tags ran together as loose words with no
boundary ("Wins Snowball Losses Ramping"). _html drew the "no line to plot"
state (games tracked, but every minute of both series too thin to trust) as
a bare "-", read as "dash" or skipped.

Fix: the row carries role list and the name "Line shape tags", each chip
role listitem, so a screen reader hears two tags, each with its plain-
language read (the chip's title) as its description. A listitem takes no
name from its content, so Chromium MEASURED would name the chip by its
title alone ("Started ahead and pulled further in front.", the visible
"Wins Snowball" dropped from the name); the chip therefore labels itself
(aria-labelledby its own id), which gives name = the visible text and keeps
the title as the description and the whole-chip hover tooltip. The "-" keeps its
visible dash (aria-hidden) beside a visually hidden "not available"
(.op-sr). The paint is unchanged: same boxes, same type, same visible text.

Drive path: /?ui_mock=1#build-insights, OP Score opened through its real
tab button (the recipe of test_build_insights_chart_text_contrast).
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_FIXTURE = Path(__file__).resolve().parents[2] / "web/data/ui_mock/op_score.json"
_VIEWPORTS = [(1920, 920), (923, 1280)]
_IDS = [f"{w}x{h}" for w, h in _VIEWPORTS]
# S144-U-953: the loading line wears .op-empty too (.op-empty.op-loading), so a
# wait for the answered empty state names it apart from the loading one.
_EMPTY = "#bi-opscore-mount .op-empty:not(.op-loading)"

_READ = """() => {
  const host = document.getElementById('bi-opscore-mount');
  const row = host.querySelector('.op-arc');
  const empty = host.querySelector('.op-empty');
  const vis = (el) => {
    const c = el.cloneNode(true);
    c.querySelectorAll('.op-sr').forEach((n) => n.remove());
    return c.textContent.replace(/\\s+/g, ' ').trim();
  };
  const sr = empty ? empty.querySelector('.op-sr') : null;
  const srr = sr ? sr.getBoundingClientRect() : null;
  const er = empty ? empty.getBoundingClientRect() : null;
  return {
    row: row ? {
      tag: row.tagName, role: row.getAttribute('role'),
      name: row.getAttribute('aria-label'),
      display: getComputedStyle(row).display,
      h: row.getBoundingClientRect().height,
      chips: [...row.querySelectorAll('.op-arc-chip')].map((c) => {
        const r = c.getBoundingClientRect();
        return { role: c.getAttribute('role'), text: vis(c), id: c.id,
                 labelledby: c.getAttribute('aria-labelledby'),
                 title: c.getAttribute('title'),
                 x: Math.round(r.left), w: r.width, h: r.height };
      }),
    } : null,
    empty: empty ? {
      text: vis(empty), h: er.height,
      sr: sr ? sr.textContent : null,
      srBox: srr ? [srr.width, srr.height] : null,
      srPos: sr ? getComputedStyle(sr).position : null,
      dashHidden: [...empty.querySelectorAll('[aria-hidden="true"]')]
        .map((n) => n.textContent),
    } : null,
    overflow: host.scrollWidth - host.clientWidth,
  };
}"""


def _open(mock_server, pw_browser, body=None, width=1920, height=920):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": width, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    if body is not None:
        page.route(
            "**/data/ui_mock/op_score.json",
            lambda route: route.fulfill(status=200, content_type="application/json",
                                        body=json.dumps(body)),
        )
    page.goto(mock_server.url + "/?ui_mock=1#build-insights",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_selector("#bi-tabs .bi-tab[data-bi-tab='opscore']", timeout=10_000)
    page.click("#bi-tabs .bi-tab[data-bi-tab='opscore']")
    page.wait_for_selector("#bi-opscore-mount .op-modes", timeout=10_000)
    return ctx, page, errors


def _thin():
    """The stock fixture with every minute of both series too thin to plot:
    games are tracked, but no line can be drawn (the "-" state)."""
    body = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    for row in body["minutes"]:
        row["win_avg"] = None
        row["loss_avg"] = None
    body["arc"] = {"win": None, "loss": None}
    return body


@pytest.fixture
def stock(mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser)
    try:
        page.wait_for_selector("#bi-opscore-mount .op-arc", timeout=10_000)
        yield page, errors
    finally:
        page.close()
        ctx.close()


def test_the_shape_tags_are_a_named_list(stock):
    page, errors = stock
    r = page.evaluate(_READ)["row"]
    assert r is not None
    assert r["role"] == "list", r
    assert r["name"] == "Line shape tags", r
    assert [c["role"] for c in r["chips"]] == ["listitem", "listitem"], r
    # S144-U-568: the stock ARAM mock is the measured payload, both lines
    # Ramping (was the invented Snowball / Ramping).
    assert [c["text"] for c in r["chips"]] == ["Wins Ramping", "Losses Ramping"]
    # Each chip labels itself; the read stays on the chip as its tooltip.
    assert [c["id"] for c in r["chips"]] == ["op-arc-win", "op-arc-loss"], r
    assert [c["labelledby"] for c in r["chips"]] == ["op-arc-win", "op-arc-loss"]
    assert [c["title"] for c in r["chips"]] == [
        "Grew into the game; strongest in the later frames.",
        "Grew into the game; strongest in the later frames.",
    ]
    assert page.evaluate(
        "() => ['op-arc-win', 'op-arc-loss'].map("
        "(i) => document.querySelectorAll('#' + i).length)") == [1, 1]
    assert not errors, errors[:3]


def test_the_accessibility_tree_holds_one_item_per_tag(stock):
    page, _ = stock
    snap = page.locator("#bi-opscore-mount .op-arc").aria_snapshot()
    lines = [ln.strip() for ln in snap.splitlines()]
    assert lines == [
        '- list "Line shape tags":',
        '- listitem "Wins Ramping"',
        '- listitem "Losses Ramping"',
    ], snap


def test_chromium_reads_each_tag_with_its_plain_language_read(stock):
    """Playwright's snapshot drops descriptions; Chromium's own tree (CDP)
    carries the list name and each item's title as its description."""
    page, _ = stock
    cdp = page.context.new_cdp_session(page)
    nodes = cdp.send("Accessibility.getFullAXTree")["nodes"]

    def val(n, key):
        return (n.get(key) or {}).get("value")

    lists = [val(n, "name") for n in nodes
             if val(n, "role") == "list" and not n.get("ignored")
             and val(n, "name") == "Line shape tags"]
    assert lists == ["Line shape tags"], lists
    items = [(val(n, "name"), val(n, "description")) for n in nodes
             if val(n, "role") == "listitem" and not n.get("ignored")
             and (val(n, "name") or "").startswith(("Wins ", "Losses "))]
    assert items == [
        ("Wins Ramping", "Grew into the game; strongest in the later frames."),
        ("Losses Ramping", "Grew into the game; strongest in the later frames."),
    ], items


@pytest.mark.parametrize(("width", "height"), _VIEWPORTS, ids=_IDS)
def test_the_tag_row_paints_as_before(mock_server, pw_browser, width, height):
    ctx, page, errors = _open(mock_server, pw_browser, width=width, height=height)
    try:
        page.wait_for_selector("#bi-opscore-mount .op-arc", timeout=10_000)
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    row = r["row"]
    assert row["tag"] == "DIV" and row["display"] == "flex", row
    chips = row["chips"]
    # Two chips on one line, the same height, the win chip first.
    assert len({round(c["h"], 2) for c in chips}) == 1, chips
    assert chips[0]["x"] < chips[1]["x"], chips
    assert row["h"] == pytest.approx(chips[0]["h"], abs=0.5)
    assert r["overflow"] == 0
    assert not errors, errors[:3]


@pytest.mark.parametrize(("width", "height"), _VIEWPORTS, ids=_IDS)
def test_the_no_line_sentinel_is_spoken_not_available(mock_server, pw_browser,
                                                       width, height):
    ctx, page, errors = _open(mock_server, pw_browser, body=_thin(),
                              width=width, height=height)
    try:
        page.wait_for_selector(_EMPTY, timeout=10_000)
        r = page.evaluate(_READ)
        snap = page.locator(_EMPTY).aria_snapshot()
    finally:
        page.close()
        ctx.close()
    e = r["empty"]
    assert r["row"] is None, "a too-thin series draws no tag row"
    assert e["text"] == "-", e
    assert e["dashHidden"] == ["-"], e
    assert e["sr"] == "not available", e
    assert e["srPos"] == "absolute", e
    assert e["srBox"][0] <= 1 and e["srBox"][1] <= 1, e
    assert "not available" in snap and '- text: "-"' not in snap, snap
    assert r["overflow"] == 0
    assert not errors, errors[:3]


def test_the_empty_and_degraded_states_carry_no_hidden_text(mock_server, pw_browser):
    """The worded states ("Not enough ... games", "unavailable") are already
    words: only the bare dash gains the spoken form."""
    body = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    body["n_games"] = 0
    ctx, page, errors = _open(mock_server, pw_browser, body=body)
    try:
        page.wait_for_selector(_EMPTY, timeout=10_000)
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert r["empty"]["text"].startswith("Not enough ARAM games"), r
    assert r["empty"]["sr"] is None and r["empty"]["dashHidden"] == [], r
    assert not errors, errors[:3]


def test_one_readable_line_is_a_list_of_one(mock_server, pw_browser):
    """A too-thin loss series has no arc: the list holds the win tag only."""
    body = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    body["arc"]["loss"] = None
    ctx, page, errors = _open(mock_server, pw_browser, body=body)
    try:
        page.wait_for_selector("#bi-opscore-mount .op-arc", timeout=10_000)
        snap = page.locator("#bi-opscore-mount .op-arc").aria_snapshot()
    finally:
        page.close()
        ctx.close()
    assert [ln.strip() for ln in snap.splitlines()] == [
        '- list "Line shape tags":',
        '- listitem "Wins Ramping"',
    ], snap
    assert not errors, errors[:3]
