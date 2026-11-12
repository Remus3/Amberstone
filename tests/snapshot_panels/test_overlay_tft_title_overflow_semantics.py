"""
tests/snapshot_panels/test_overlay_tft_title_overflow_semantics.py
S144-U-389 (s144 uiux): the overlay TFT widgets (#ovt-hud, #ovt-board,
#ovt-lobby, rendered by web/js/lib/overlay_tft.js) are not named twice,
and the Board widget's "+N more" overflow slot is named like the unit
chips beside it. S144-U-388 FUTURE (1) and (2).

WHY. Each widget is a role="group" whose aria-label names it ("TFT
vitals", "TFT board", "TFT lobby HP"), and its head paints a title span
("TFT Vitals", "Board", "Lobby HP") that stayed in the tree, so a screen
reader announced the group by name and then read the same name again as
the first line inside it. On a board of more than 12 units the 12th slot
paints "+N more"; every unit chip is a listitem named "<unit>, <n> star",
but the overflow slot had no name and was read by its painted "+N more"
(a bare plus sign, no noun).

MEASURED headless on the prior tree (mock server, the live TFT overlay
route ?overlay=1 at 1920x1080, the real QA match-3 payload
tests/snapshot_panels/fixtures/tft_overlay_feed.json, its board widened
to 14 units for the overflow), Chromium's accessibility tree: a StaticText
"TFT VITALS" / "BOARD" / "LOBBY HP" (the painted, uppercased case) as the
first text under each named group, the aria snapshot of each head opening
"TFT Vitals ..." / "Board ..." / "Lobby HP ...", and the 12th listitem
named "" (a listitem takes no name from its content) whose only text is
"+3 more".

Fix: each head title is aria-hidden (the group's aria-label already
carries the name, with the TFT prefix), and the overflow slot carries
aria-label "<n> more units" ("1 more unit" singular), set by the same
render pass that paints it and dropped when the board shrinks back to 12
or fewer. Nothing painted changes.
"""
import copy

import pytest

from tests.snapshot_panels.test_overlay_tft_view import _fixture, _open, _wait_tft

_EXTRA = ["Kindred", "Lux", "Nami", "Sona", "Zed"]


def _wide(n_extra):
    """The feed payload (9 real units) widened by `n_extra` units, on both
    the structured board and board_str, with the level as the unit cap."""
    st = copy.deepcopy(_fixture("tft_overlay_feed"))
    lc = st["liveclient"]
    add = [{"name": n, "star": 1, "items": []} for n in _EXTRA[:n_extra]]
    lc["board"] = lc["board"] + add
    lc["board_str"] = ", ".join(f"{u['name']}*{u['star']}" for u in lc["board"])
    lc["board_size"] = len(lc["board"])
    return st


def _view(mock_server, pw_browser, data, viewport=(1920, 1080), query="?overlay=1"):
    ctx, page, errors = _open(pw_browser, mock_server, data, viewport=viewport, query=query)
    _wait_tft(page)
    if (data.get("liveclient") or {}).get("players"):
        page.wait_for_function(
            "() => !document.getElementById('ovt-lobby').hidden", timeout=10_000)
    return ctx, page, errors


def _close(ctx, page, mock_server):
    page.close()
    ctx.close()
    mock_server._store["data"] = {}


def _ax(page, selector):
    """Chromium's own accessibility nodes under `selector` (CDP), ignored
    ones out."""
    cdp = page.context.new_cdp_session(page)
    root = cdp.send("DOM.getDocument", {"depth": 0})["root"]["nodeId"]
    node = cdp.send("DOM.querySelector", {"nodeId": root, "selector": selector})["nodeId"]
    assert node, f"no node {selector}"

    def under(**query):
        found = cdp.send("Accessibility.queryAXTree", {"nodeId": node, **query})["nodes"]
        return [n for n in found if not n.get("ignored")]

    return under


_SLOT = """() => {
  const s = document.querySelectorAll('#ovt-board .ovt-unit')[11];
  return {paint: s.querySelector('.ovt-unit-name').textContent,
          label: s.getAttribute('aria-label'), hidden: s.getAttribute('aria-hidden')};
}"""


@pytest.mark.parametrize("wid,name,title", [
    ("ovt-hud", "TFT vitals", "TFT Vitals"),
    ("ovt-board", "TFT board", "Board"),
    ("ovt-lobby", "TFT lobby HP", "Lobby HP"),
])
def test_a_widget_title_is_not_read_after_its_group_name(
        wid, name, title, mock_server, pw_browser):
    ctx, page, errors = _view(mock_server, pw_browser, _fixture("tft_overlay_feed"))
    try:
        r = page.evaluate(
            """(id) => { const w = document.getElementById(id);
              const t = w.querySelector('.ovt-head .ovt-title');
              const b = t.getBoundingClientRect();
              return {name: w.getAttribute('aria-label'), text: t.textContent,
                      hidden: t.getAttribute('aria-hidden'), box: [b.width > 0, b.height > 0],
                      vis: getComputedStyle(t).visibility}; }""", wid)
        # The title still paints; only the tree drops it.
        assert r["text"] == title and r["box"] == [True, True] and r["vis"] == "visible", r
        assert r["name"] == name and r["hidden"] == "true", r
        under = _ax(page, f"#{wid}")
        assert len(under(role="group", accessibleName=name)) == 1
        # Chromium names the title's text node in its painted case ("TFT
        # VITALS", text-transform uppercase); the prior tree carried it here.
        texts = [n.get("name", {}).get("value") for n in under(role="StaticText")]
        assert texts, "anchor: the widget has text nodes"
        assert title.upper() not in texts and title not in texts, texts
        snap = page.locator(f"#{wid} .ovt-head").aria_snapshot()
        assert title not in snap, snap
    finally:
        _close(ctx, page, mock_server)
    assert not errors, errors[:3]


def test_the_overflow_slot_is_named_like_the_unit_chips(mock_server, pw_browser):
    ctx, page, errors = _view(mock_server, pw_browser, _wide(5))
    try:
        r = page.evaluate(_SLOT)
        # 14 units: 11 chips and the 12th slot painting the other 3.
        assert r["paint"] == "+3 more", r
        assert r["label"] == "3 more units" and r["hidden"] is None, r
        under = _ax(page, "#ovt-board")
        items = under(role="listitem")
        assert len(items) == 12
        names = [n.get("name", {}).get("value") for n in items]
        assert names[0] == "Yunara, 2 star", names
        assert names[-1] == "3 more units", names
        assert all(names), names
    finally:
        _close(ctx, page, mock_server)
    assert not errors, errors[:3]


def test_the_overflow_name_follows_the_board(mock_server, pw_browser):
    """The render pass runs on every state tick: the same slot gains,
    changes and drops its name as the board grows past 12 and shrinks."""
    ctx, page, errors = _view(mock_server, pw_browser, _wide(5))
    try:
        got = page.evaluate(
            """async ([a, b, c]) => {
              const mod = await import('/js/lib/overlay_tft.js');
              const s = document.querySelectorAll('#ovt-board .ovt-unit')[11];
              const read = () => [s.querySelector('.ovt-unit-name').textContent,
                                  s.getAttribute('aria-label'), s.getAttribute('aria-hidden')];
              const out = [read()];
              for (const st of [a, b, c]) { mod.renderTftOverlay(st); out.push(read()); }
              return {out, same: s === document.querySelectorAll('#ovt-board .ovt-unit')[11]};
            }""",
            [_wide(4), _wide(3), _fixture("tft_overlay_feed")],
        )
        assert got["same"], "the render pass rebuilt the slot"
        assert got["out"] == [
            ["+3 more", "3 more units", None],
            ["+2 more", "2 more units", None],
            ["Nami", "Nami, 1 star", None],
            ["", None, "true"],
        ], got["out"]
    finally:
        _close(ctx, page, mock_server)
    assert not errors, errors[:3]


def test_the_overflow_words_count_their_units(mock_server, pw_browser):
    ctx, page, errors = _view(mock_server, pw_browser, _fixture("tft_overlay_feed"))
    try:
        got = page.evaluate(
            """async () => {
              const mod = await import('/js/lib/overlay_tft.js');
              const names = ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'I', 'J', 'K', 'L', 'M'];
              const b = (n) => mod.tftOverlayModel({mode_key: 'tft', liveclient: {
                standing: 3, board_str: names.slice(0, n).map((x) => x + '*1').join(', ')},
                coach: {}}).board;
              return [12, 13].map((n) => [b(n).overflow, b(n).overflowWords]);
            }""")
        assert got == [[0, ""], [2, "2 more units"]], got
        few = page.evaluate(
            """async () => { const w = (await import('/js/lib/overlay_tft.js')).overflowWords;
              return [w(1), w(0), w(-2), w(null), w('3')]; }""")
        assert few == ["1 more unit", "", "", "", ""], few
    finally:
        _close(ctx, page, mock_server)
    assert not errors, errors[:3]


@pytest.mark.parametrize("vp,query", [((1920, 1080), "?overlay=1"),
                                      ((2560, 1440), "?overlay=1&ovscale=1.333")])
def test_the_names_move_no_box(vp, query, mock_server, pw_browser):
    """NO-REFLOW: stripping every attribute this slice sets leaves every box
    of the three widgets where it was."""
    ctx, page, errors = _view(mock_server, pw_browser, _wide(5), viewport=vp, query=query)
    boxes = """() => { const r = (e) => { const b = e.getBoundingClientRect();
        return [b.left, b.top, b.width, b.height].map((v) => Math.round(v * 100) / 100); };
      return ['ovt-hud', 'ovt-board', 'ovt-lobby'].map((id) =>
        [...document.getElementById(id).querySelectorAll('*')].map(r)); }"""
    try:
        before = page.evaluate(boxes)
        page.evaluate("""() => {
          document.querySelectorAll('.ovt-head .ovt-title')
            .forEach((e) => e.removeAttribute('aria-hidden'));
          document.querySelectorAll('#ovt-board .ovt-unit')[11].removeAttribute('aria-label');
        }""")
        assert page.evaluate(boxes) == before
        assert len(before[1]) > 12, "anchor: the board drew its slots"
    finally:
        _close(ctx, page, mock_server)
    assert not errors, errors[:3]
