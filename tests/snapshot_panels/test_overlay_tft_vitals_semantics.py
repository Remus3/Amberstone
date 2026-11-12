"""
tests/snapshot_panels/test_overlay_tft_vitals_semantics.py
S144-U-386 (s144 uiux): the overlay TFT Vitals widget (#ovt-hud, rendered
by web/js/lib/overlay_tft.js) is a description list of label / value
pairs, a value the feed does not carry is spoken "not available", and the
head clock says it is the game clock. The overlay twin of S144-U-383 (the
Active Match TFT stat strip).

WHY. _buildHud drew the six vitals (HP / PLACE / ALIVE / STAGE / LEVEL /
GOLD) as a div grid of label span + value span cells inside the panel's
role="group" "TFT vitals", and the head clock as a bare span, so a screen
reader heard one run of words with no boundary between one vital and the
next, an unknown value as a bare "-", and the clock as an unlabelled time.

MEASURED headless on the prior tree (mock server, the live TFT overlay
route ?overlay=1 at 1920x1080 and 2560x1440 ovscale 1.333, the real
QA match-3 payloads in tests/snapshot_panels/fixtures/tft_overlay_*.json):
Playwright's aria snapshot of the widget was one line each,
  sentinel: group "TFT vitals": TFT Vitals ROUND FEED 0:25 HP - PLACE -
            ALIVE - STAGE - LEVEL - GOLD -
  live:     ... ROUND FEED 14:10 HP 96 PLACE #2 ALIVE 8 STAGE - LEVEL -
            GOLD -
  feed:     ... ROUND FEED 28:24 HP 96 PLACE #1 ALIVE 7 STAGE 5-2 LEVEL 9
            GOLD 41

Fix: the grid is a <dl> (each cell a <div> holding one <dt> label, the
<dd> value and a second, visually hidden <dd> "not available" shown only
while the value is the "-" placeholder, which is then aria-hidden), so a
screen reader hears each term with its value. The head clock is
aria-hidden and a visually hidden span beside it reads "game clock
<time>" or "game clock not available". Every render pass sets the words
on the same nodes, so a value landing or clearing moves them with it.
The paint is unchanged: the .ovt-val text a test or a user reads is still
"-" or the value, and every box is the same before and after.
"""
import copy

import pytest

from tests.snapshot_panels.test_overlay_tft_view import _fixture, _open, _wait_tft

_LABELS = ["HP", "PLACE", "ALIVE", "STAGE", "LEVEL", "GOLD"]

# Per vitals cell: tags, the visible value, the hidden words and their box.
_READ = """() => {
  const h = document.getElementById('ovt-hud');
  const g = h.querySelector('.ovt-grid');
  const cells = [...g.querySelectorAll('.ovt-cell')].map((c) => {
    const lab = c.querySelector('.ovt-lab');
    const val = c.querySelector('.ovt-val');
    const sr = c.querySelector('.ovt-sr');
    const cr = c.getBoundingClientRect();
    const lr = lab.getBoundingClientRect();
    const vr = val.getBoundingClientRect();
    const srr = sr ? sr.getBoundingClientRect() : null;
    return {
      key: c.dataset.k, cellTag: c.tagName, parentTag: c.parentElement.tagName,
      labTag: lab.tagName, valTag: val.tagName, srTag: sr ? sr.tagName : null,
      label: lab.textContent, value: val.textContent,
      valHidden: val.getAttribute('aria-hidden'),
      sr: sr ? sr.textContent : null, srShown: sr ? !sr.hidden : null,
      srBox: srr ? [srr.width, srr.height] : null,
      srPos: sr ? getComputedStyle(sr).position : null,
      empty: c.classList.contains('is-empty'),
      valMargin: getComputedStyle(val).margin,
      labMargin: getComputedStyle(lab).margin,
      labLeft: lr.left - cr.left, valLeft: vr.left - cr.left,
    };
  });
  const t = h.querySelector('.ovt-head .ovt-time');
  const ts = h.querySelector('.ovt-head .ovt-sr');
  const tsr = ts ? ts.getBoundingClientRect() : null;
  return {
    gridTag: g.tagName, gridRole: g.getAttribute('role'),
    gridMargin: getComputedStyle(g).margin,
    panelRole: h.getAttribute('role'), panelName: h.getAttribute('aria-label'),
    cells,
    clock: t.textContent, clockHidden: t.getAttribute('aria-hidden'),
    clockWords: ts ? ts.textContent : null,
    clockBox: tsr ? [tsr.width, tsr.height] : null,
  };
}"""

# Every box of the widget, rounded to 0.01 px, for the no-reflow check.
_BOXES = """() => {
  const r = (e) => { const b = e.getBoundingClientRect();
    return [b.left, b.top, b.width, b.height].map((v) => Math.round(v * 100) / 100); };
  const h = document.getElementById('ovt-hud');
  const out = {hud: r(h)};
  for (const s of ['.ovt-head', '.ovt-title', '.ovt-src', '.ovt-grid'])
    out[s] = r(h.querySelector(s));
  // The clock's width follows its text ("0:25" / "28:24"); its row does not.
  const t = r(h.querySelector('.ovt-time'));
  out['.ovt-time'] = [t[1], t[3]];
  for (const c of h.querySelectorAll('.ovt-cell'))
    out[c.dataset.k] = [r(c), r(c.querySelector('.ovt-lab')), r(c.querySelector('.ovt-val'))];
  return out;
}"""

def _no_clock(st):
    st = copy.deepcopy(st)
    for o in (st.get("liveclient") or {}, st.get("coach") or {}):
        for k in ("game_time", "game_time_s"):
            o.pop(k, None)
    return st


def _view(mock_server, pw_browser, data, viewport=(1920, 1080), query="?overlay=1"):
    ctx, page, errors = _open(pw_browser, mock_server, data, viewport=viewport, query=query)
    _wait_tft(page)
    return ctx, page, errors


@pytest.fixture
def sentinel(mock_server, pw_browser):
    ctx, page, errors = _view(mock_server, pw_browser, _fixture("tft_overlay_sentinel"))
    try:
        yield page, errors
    finally:
        page.close()
        ctx.close()
        mock_server._store["data"] = {}


@pytest.fixture
def feed(mock_server, pw_browser):
    ctx, page, errors = _view(mock_server, pw_browser, _fixture("tft_overlay_feed"))
    try:
        yield page, errors
    finally:
        page.close()
        ctx.close()
        mock_server._store["data"] = {}


def _pairs(snap):
    """The (role, text) lines of a Playwright aria snapshot, YAML quotes
    dropped (a bare number is written quoted: definition: "9")."""
    out = []
    for line in snap.splitlines():
        role, _, text = line.strip().lstrip("- ").partition(": ")
        out.append((role, text.strip().strip('"')))
    return out


def _ax(page, selector):
    """Chromium's own accessibility nodes under `selector` (CDP), ignored
    ones out; Playwright's aria snapshot does not model a <dl>."""
    cdp = page.context.new_cdp_session(page)
    root = cdp.send("DOM.getDocument", {"depth": 0})["root"]["nodeId"]
    node = cdp.send("DOM.querySelector", {"nodeId": root, "selector": selector})["nodeId"]
    assert node, f"no node {selector}"

    def under(**query):
        found = cdp.send("Accessibility.queryAXTree", {"nodeId": node, **query})["nodes"]
        return [n for n in found if not n.get("ignored")]

    return under


def _names(nodes):
    return [(n.get("name") or {}).get("value") for n in nodes]


def test_the_vitals_are_a_description_list_in_the_named_group(feed):
    page, errors = feed
    r = page.evaluate(_READ)
    assert r["panelRole"] == "group" and r["panelName"] == "TFT vitals"
    assert r["gridTag"] == "DL", r["gridTag"]
    # The panel already names the group; a role on the list would override
    # its description-list semantics.
    assert r["gridRole"] is None
    assert r["gridMargin"] == "0px", "the list keeps no UA block margin"
    cells = r["cells"]
    assert [c["key"] for c in cells] == ["hp", "place", "alive", "stage", "level", "gold"]
    assert [c["cellTag"] for c in cells] == ["DIV"] * 6
    assert [c["parentTag"] for c in cells] == ["DL"] * 6
    assert [c["labTag"] for c in cells] == ["DT"] * 6
    assert [c["valTag"] for c in cells] == ["DD"] * 6
    assert [c["srTag"] for c in cells] == ["DD"] * 6
    assert [c["label"] for c in cells] == _LABELS
    for c in cells:
        # dt / dd keep no UA indent or margin: the value lines up with its label.
        assert c["valMargin"] == "0px" and c["labMargin"] == "0px", c
        assert c["valLeft"] == c["labLeft"], c
    assert not errors, errors[:3]


def test_a_known_value_is_read_with_its_term(feed):
    page, _ = feed
    snap = page.locator("#ovt-hud .ovt-grid").aria_snapshot()
    want = []
    for label, value in zip(_LABELS, ["96", "#1", "7", "5-2", "9", "41"]):
        want += [("term", label), ("definition", value)]
    assert _pairs(snap) == want, snap
    r = page.evaluate(_READ)
    # No hidden words while every value is known.
    assert [c["srShown"] for c in r["cells"]] == [False] * 6
    assert [c["valHidden"] for c in r["cells"]] == [None] * 6


def test_an_absent_value_is_spoken_not_available(sentinel):
    page, _ = sentinel
    snap = page.locator("#ovt-hud .ovt-grid").aria_snapshot()
    want = []
    for label in _LABELS:
        want += [("term", label), ("definition", "not available")]
    assert _pairs(snap) == want, snap
    under = _ax(page, "#ovt-hud")
    assert _names(under(role="term")) == _LABELS
    # No "-" reaches the tree under the widget; six "not available" do.
    assert under(accessibleName="-") == []
    words = [n for n in under(role="StaticText")
             if (n.get("name") or {}).get("value") == "not available"]
    assert len(words) == 6, words


def test_an_absent_value_still_paints_its_dash_and_the_words_are_hidden(sentinel):
    page, _ = sentinel
    r = page.evaluate(_READ)
    for c in r["cells"]:
        assert c["value"] == "-" and c["empty"], c
        assert c["valHidden"] == "true", c
        assert c["sr"] == "not available" and c["srShown"], c
        # Visually hidden: a 1x1 clipped box out of flow.
        assert c["srPos"] == "absolute", c
        assert c["srBox"] == [1, 1], c


def test_the_head_clock_says_it_is_the_game_clock(feed):
    page, _ = feed
    r = page.evaluate(_READ)
    assert r["clock"] == "28:24"
    assert r["clockHidden"] == "true"
    assert r["clockWords"] == "game clock 28:24"
    assert r["clockBox"] == [1, 1]
    snap = page.locator("#ovt-hud .ovt-head").aria_snapshot()
    assert "game clock 28:24" in snap, snap
    assert "28:24" not in snap.replace("game clock 28:24", ""), snap


def test_an_unknown_clock_is_spoken_not_available(mock_server, pw_browser):
    ctx, page, errors = _view(mock_server, pw_browser, _no_clock(_fixture("tft_overlay_feed")))
    try:
        r = page.evaluate(_READ)
        assert r["clock"] == "-", r["clock"]
        assert r["clockWords"] == "game clock not available"
        under = _ax(page, "#ovt-hud")
        assert under(accessibleName="-") == []
    finally:
        page.close()
        ctx.close()
        mock_server._store["data"] = {}
    assert not errors, errors[:3]


def test_the_words_follow_a_value_landing_and_clearing(feed):
    """The render pass runs on every state tick: the same nodes carry the
    words when a value clears and drop them when it lands again."""
    page, errors = feed
    sentinel = _fixture("tft_overlay_sentinel")
    feed_st = _fixture("tft_overlay_feed")
    got = page.evaluate(
        """async ([a, b]) => {
          const mod = await import('/js/lib/overlay_tft.js');
          const h = document.getElementById('ovt-hud');
          const val = h.querySelector('.ovt-cell[data-k="gold"] .ovt-val');
          const sr = h.querySelector('.ovt-cell[data-k="gold"] .ovt-sr');
          const read = () => [val.textContent, val.getAttribute('aria-hidden'), !sr.hidden,
            h.querySelector('.ovt-head .ovt-sr').textContent];
          const out = [read()];
          mod.renderTftOverlay(a);
          out.push(read());
          mod.renderTftOverlay(b);
          out.push(read());
          const same = val === h.querySelector('.ovt-cell[data-k="gold"] .ovt-val')
            && sr === h.querySelector('.ovt-cell[data-k="gold"] .ovt-sr');
          return {out, same};
        }""",
        [sentinel, feed_st],
    )
    assert got["same"], "the render pass rebuilt the cell"
    assert got["out"] == [
        ["41", None, False, "game clock 28:24"],
        ["-", "true", True, "game clock 0:25"],
        ["41", None, False, "game clock 28:24"],
    ], got["out"]
    assert not errors, errors[:3]


@pytest.mark.parametrize("name", ["tft_overlay_sentinel", "tft_overlay_live", "tft_overlay_feed"])
@pytest.mark.parametrize("vp,query", [((1920, 1080), "?overlay=1"),
                                      ((2560, 1440), "?overlay=1&ovscale=1.333")])
def test_the_paint_is_unchanged(name, vp, query, mock_server, pw_browser):
    """NO-REFLOW: every box of the widget is the one the feed payload draws
    at the same size (the clock's row, not its text width), so the hidden
    words and the placeholder state move nothing."""
    boxes = {}
    for n in (name, "tft_overlay_feed"):
        ctx, page, errors = _view(mock_server, pw_browser, _fixture(n), viewport=vp, query=query)
        try:
            page.evaluate("() => document.fonts.ready.then(() => true)")
            boxes[n] = page.evaluate(_BOXES)
        finally:
            page.close()
            ctx.close()
            mock_server._store["data"] = {}
        assert not errors, errors[:3]
    assert boxes[name] == boxes["tft_overlay_feed"], (boxes[name], boxes["tft_overlay_feed"])
