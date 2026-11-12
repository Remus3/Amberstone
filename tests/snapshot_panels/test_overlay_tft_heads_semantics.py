"""
tests/snapshot_panels/test_overlay_tft_heads_semantics.py
S144-U-388 (s144 uiux): the overlay TFT Board and Lobby HP widget heads
(#ovt-board, #ovt-lobby, rendered by web/js/lib/overlay_tft.js) say what
their right-aligned slot holds, an unknown value is spoken "not available",
and an empty board leaves no empty list in the tree. The board and lobby
twin of S144-U-386 (the Vitals head clock and cells).

WHY. Each head painted its slot (.ovt-time) as a bare span inside the
panel's role="group", so a screen reader heard a unit count as a bare
fraction with no noun, an unknown count or round-file age as a bare "-",
and the board's 12 geometry slots, every one aria-hidden while the board
is unknown, as an empty list.

MEASURED headless on the prior tree (mock server, the live TFT overlay
route ?overlay=1 at 1920x1080, the real QA match-3 payloads in
tests/snapshot_panels/fixtures/tft_overlay_*.json), Playwright's aria
snapshot:
  sentinel: group "TFT board": text "Board -", then an empty "list"
  live:     group "TFT board": text "Board 7", then 7 listitems
  feed:     group "TFT board": text "Board 9/9", then 9 listitems
            group "TFT lobby HP": text "Lobby HP -", then 7 listitems

Fix: each head slot is aria-hidden and a visually hidden span beside it
(the .ovt-sr 1x1 clipped box S144-U-386 added) carries the words the
model builds: the board "9 of 9 units" / "7 units" / "1 unit" (count of
the level cap when the level is known), with ", as of <clock>" when the
round file carries its age, or "unit count not available"; the lobby
"as of <clock>" or "update time not available". The board's unit list is
aria-hidden while no slot holds a unit. The paint is unchanged: every
.ovt-time text a test or a user reads is the same, and every box is too.
"""
import copy

import pytest

from tests.snapshot_panels.test_overlay_tft_view import _fixture, _open, _wait_tft

_READ = """() => {
  const out = {};
  for (const id of ['ovt-board', 'ovt-lobby']) {
    const w = document.getElementById(id);
    const t = w.querySelector('.ovt-head .ovt-time');
    const s = w.querySelector('.ovt-head .ovt-sr');
    const sr = s ? s.getBoundingClientRect() : null;
    const list = w.querySelector('[role="list"]');
    out[id] = {
      hidden: w.hidden, name: w.getAttribute('aria-label'),
      paint: t.textContent, paintHidden: t.getAttribute('aria-hidden'),
      words: s ? s.textContent : null,
      srBox: sr ? [sr.width, sr.height] : null,
      srPos: s ? getComputedStyle(s).position : null,
      listHidden: list ? list.getAttribute('aria-hidden') : 'absent',
      slots: w.querySelectorAll('[role="listitem"]').length,
    };
  }
  return out;
}"""

# Every box of a widget, rounded to 0.01 px, for the no-reflow check.
_BOXES = """(id) => {
  const r = (e) => { const b = e.getBoundingClientRect();
    return [b.left, b.top, b.width, b.height].map((v) => Math.round(v * 100) / 100); };
  const w = document.getElementById(id);
  return [...w.querySelectorAll('*')].filter((e) => !e.classList.contains('ovt-sr')
    && !e.closest('.ovt-sr')).map((e) => [e.className, r(e)]).concat([['w', r(w)]]);
}"""


def _with_age(st, clock="17:27"):
    st = copy.deepcopy(st)
    st["liveclient"]["as_of"] = {"clock": clock}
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


@pytest.mark.parametrize("name,paint,words", [
    ("tft_overlay_feed", "9/9", "9 of 9 units"),
    ("tft_overlay_live", "7", "7 units"),
    ("tft_overlay_sentinel", "-", "unit count not available"),
])
def test_the_board_head_says_what_its_count_is(name, paint, words, mock_server, pw_browser):
    ctx, page, errors = _view(mock_server, pw_browser, _fixture(name))
    try:
        r = page.evaluate(_READ)["ovt-board"]
        assert r["name"] == "TFT board"
        # The paint is the same count; the screen reader hears the words.
        assert r["paint"] == paint and r["paintHidden"] == "true", r
        assert r["words"] == words, r
        assert r["srPos"] == "absolute" and r["srBox"] == [1, 1], r
        snap = page.locator("#ovt-board .ovt-head").aria_snapshot()
        assert words in snap, snap
        # The painted count is not read (each snapshot line opens with the
        # YAML "- " bullet, so the "-" placeholder is checked on the AX tree).
        assert paint not in snap.replace(words, "").replace("- ", ""), snap
        assert _ax(page, "#ovt-board")(accessibleName="-") == []
    finally:
        _close(ctx, page, mock_server)
    assert not errors, errors[:3]


def test_an_unknown_board_leaves_no_empty_list(mock_server, pw_browser):
    ctx, page, errors = _view(mock_server, pw_browser, _fixture("tft_overlay_sentinel"))
    try:
        r = page.evaluate(_READ)["ovt-board"]
        # The 12 geometry slots still paint; the list leaves the tree.
        assert r["slots"] == 12 and r["listHidden"] == "true", r
        snap = page.locator("#ovt-board").aria_snapshot()
        assert "list" not in snap, snap
        under = _ax(page, "#ovt-board")
        assert under(role="list") == [] and under(role="listitem") == []
    finally:
        _close(ctx, page, mock_server)
    assert not errors, errors[:3]


def test_a_known_board_keeps_its_list(mock_server, pw_browser):
    ctx, page, errors = _view(mock_server, pw_browser, _fixture("tft_overlay_live"))
    try:
        r = page.evaluate(_READ)["ovt-board"]
        assert r["listHidden"] is None, r
        under = _ax(page, "#ovt-board")
        assert len(under(role="list")) == 1
        assert len(under(role="listitem")) == 7
    finally:
        _close(ctx, page, mock_server)
    assert not errors, errors[:3]


def test_the_lobby_head_says_its_age_is_not_available(mock_server, pw_browser):
    ctx, page, errors = _view(mock_server, pw_browser, _fixture("tft_overlay_feed"))
    try:
        r = page.evaluate(_READ)["ovt-lobby"]
        assert r["hidden"] is False and r["name"] == "TFT lobby HP"
        assert r["paint"] == "-" and r["paintHidden"] == "true", r
        assert r["words"] == "update time not available", r
        assert r["srPos"] == "absolute" and r["srBox"] == [1, 1], r
        snap = page.locator("#ovt-lobby .ovt-head").aria_snapshot()
        assert "update time not available" in snap, snap
        assert _ax(page, "#ovt-lobby")(accessibleName="-") == []
    finally:
        _close(ctx, page, mock_server)
    assert not errors, errors[:3]


def test_both_heads_speak_the_round_file_age(mock_server, pw_browser):
    ctx, page, errors = _view(mock_server, pw_browser, _with_age(_fixture("tft_overlay_feed")))
    try:
        r = page.evaluate(_READ)
        assert r["ovt-board"]["paint"] == "9/9 - as of 17:27"
        assert r["ovt-board"]["words"] == "9 of 9 units, as of 17:27"
        assert r["ovt-lobby"]["paint"] == "as of 17:27"
        assert r["ovt-lobby"]["words"] == "as of 17:27"
    finally:
        _close(ctx, page, mock_server)
    assert not errors, errors[:3]


def test_one_unit_is_singular(mock_server, pw_browser):
    ctx, page, errors = _view(mock_server, pw_browser, _fixture("tft_overlay_live"))
    try:
        got = page.evaluate(
            """async () => {
              const mod = await import('/js/lib/overlay_tft.js');
              const m = (lc, c) => mod.tftOverlayModel(
                {mode_key: 'tft', liveclient: lc, coach: c || {}}).board.words;
              return [
                m({standing: 3, board_str: 'Ahri*2'}),
                m({standing: 3, board_str: 'Ahri*2'}, {level: 3}),
                m({standing: 3, board_str: ''}, {level: 2}),
                m({standing: -1, board_str: ''}),
                m({standing: 3, board_str: 'Ahri*1'}, {level: 1}),
                m({standing: 3, board_str: 'Ahri*1, Shen*1, Zed*1'}, {level: 1}),
              ];
            }""")
        assert got == ["1 unit", "1 of 3 units", "0 of 2 units", "unit count not available",
                       "1 of 1 unit", "3 of 1 units"], got
    finally:
        _close(ctx, page, mock_server)
    assert not errors, errors[:3]


def test_the_words_follow_the_data_landing_and_clearing(mock_server, pw_browser):
    """The render pass runs on every state tick: the same nodes carry the
    words, and the list leaves and rejoins the tree, as the board clears
    and lands again."""
    feed = _with_age(_fixture("tft_overlay_feed"))
    ctx, page, errors = _view(mock_server, pw_browser, feed)
    try:
        got = page.evaluate(
            """async ([a, b]) => {
              const mod = await import('/js/lib/overlay_tft.js');
              const w = document.getElementById('ovt-board');
              const sr = w.querySelector('.ovt-head .ovt-sr');
              const list = w.querySelector('[role="list"]');
              const read = () => [sr.textContent, list.getAttribute('aria-hidden')];
              const out = [read()];
              mod.renderTftOverlay(a);
              out.push(read());
              mod.renderTftOverlay(b);
              out.push(read());
              const same = sr === w.querySelector('.ovt-head .ovt-sr')
                && list === w.querySelector('[role="list"]');
              return {out, same};
            }""",
            [_fixture("tft_overlay_sentinel"), feed],
        )
        assert got["same"], "the render pass rebuilt the head or the list"
        assert got["out"] == [
            ["9 of 9 units, as of 17:27", None],
            ["unit count not available", "true"],
            ["9 of 9 units, as of 17:27", None],
        ], got["out"]
    finally:
        _close(ctx, page, mock_server)
    assert not errors, errors[:3]


@pytest.mark.parametrize("vp,query", [((1920, 1080), "?overlay=1"),
                                      ((2560, 1440), "?overlay=1&ovscale=1.333")])
def test_the_hidden_words_move_no_box(vp, query, mock_server, pw_browser):
    """NO-REFLOW: with the words removed from the tree, every other box of
    both widgets is the one drawn with them in it."""
    ctx, page, errors = _view(mock_server, pw_browser, _with_age(_fixture("tft_overlay_feed")),
                              viewport=vp, query=query)
    try:
        page.evaluate("() => document.fonts.ready.then(() => true)")
        before = {i: page.evaluate(_BOXES, i) for i in ("ovt-board", "ovt-lobby")}
        page.evaluate("() => document.querySelectorAll('.ovt-head .ovt-sr')"
                      ".forEach((e) => { e.style.display = 'none'; })")
        after = {i: page.evaluate(_BOXES, i) for i in ("ovt-board", "ovt-lobby")}
        assert before == after
        assert len(before["ovt-board"]) > 12, "anchor: the board drew its slots"
    finally:
        _close(ctx, page, mock_server)
    assert not errors, errors[:3]
