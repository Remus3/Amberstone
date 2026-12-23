"""
tests/snapshot_panels/test_champ_select_personal_build_whole_text.py
S144-U-305 (s144 uiux): the champ-select personal best-build card
(#csv-personal-build, web/js/panels/personal_build.js, styled in
web/css/panels/personal_build.css) shows every word it writes, at every
window size, wrapping inside the card instead of ellipsising.

MEASURED headless before the fix (/?ui_mock=1&mode=sr#champ-select, the
served /api/personal-build fixture, a four-item usual build):
- 1920x920 baseline: the "Usual" line (.pbw-usual-build) was cut by 66 px,
  so "Berserker's Greaves" never showed.
- 1366x768: usual line cut by 239 px, the head's "items you win with
  (baseline 52% / 42g)" (.pbw-head-sub) by 6 px, "Lord Dominik's Regards"
  (.pbw-item, now .pbw-row-name since S144-U-314) by 7 px.
- 1280x720: usual line 266 px, head 33 px, two item names 7 and 34 px.
- 380x800: usual line 334 px, head 101 px, all five item names 20-102 px.
None of the three carries a title, so the cut text could not be read at
all (the RM-1766 / RM-1767 ellipsis contract needs the whole text in a
title). The view section scrolls (#view-champ-select overflow-y auto), so a
wrapped line costs a scroll, never a lost word.

RULING: the three lines wrap (white-space normal, overflow-wrap anywhere),
as the TFT board unit names do since S144-U-300. The item name was then
.pbw-item, a class the Post Game Review build strip (pgr_build_wpa.js) also
uses for its icon cells; S144-U-314 renamed it .pbw-row-name.

The long payload is synthetic (DDragon catalogue item ids and names, no
game data): a six-item usual build, the shape a finished SR game records.

RM-2218: the long payload is painted by hand on a page that still renders
champ select itself (any card's answer does that), and such a render hides
the card again: its cache was just reset. So the paint and the read are one
synchronous step; as two evaluate() calls the read could see a hidden card.
Since S144-U-1104 such a render draws the card's waiting room (placeholder
rows, aria-busy) for 15 s before it hides it; either way the long paint is
gone, and that is what the positive control reads.
"""
import pytest

from tests.snapshot_panels.conftest import (
    _WS_STUB,
    LIVE_RERENDER_CHURN_JS,
)

_VPS = [(1920, 920), (1366, 768), (1280, 720), (920, 1280), (380, 800)]
_IDS = [f"{w}x{h}" for w, h in _VPS]
_SHEET = ("*, *::before, *::after { transition: none !important;"
          " animation: none !important; }")


def _item(iid, name, games, lift, boots=False):
    return {"item_id": iid, "name": name, "games": games,
            "wins": games // 2, "win_rate": 0.5 + lift,
            "adj_win_rate": 0.5 + lift, "lift": lift, "is_boots": boots}


_LONG_ITEMS = [
    _item(3031, "Infinity Edge", 31, 0.07),
    _item(3036, "Lord Dominik's Regards", 22, 0.04),
    _item(3046, "Phantom Dancer", 19, 0.03),
    _item(3139, "Mercurial Scimitar", 11, -0.02),
    _item(3072, "Bloodthirster", 17, -0.03),
    _item(3006, "Berserker's Greaves", 40, 0.0, boots=True),
]
_LONG = {
    "champion": "Jinx", "champion_id": 222, "mode": "sr", "games": 48,
    "win_rate": 0.54, "baseline_win_rate": 0.54, "confidence": "ok",
    "items": _LONG_ITEMS,
    "most_common_build": [3006, 3031, 3036, 3046, 3139, 3072],
}
_USUAL = {
    "served": "Usual Infinity Edge, Kraken Slayer, Rapid Firecannon,"
              " Berserker's Greaves",
    "long": "Usual Berserker's Greaves, Infinity Edge, Lord Dominik's"
            " Regards, Phantom Dancer, Mercurial Scimitar, Bloodthirster",
}
_ROWS = {"served": 5, "long": 6}

_READ = """(state) => {
  const b = document.getElementById('csv-personal-build');
  const body = b.closest('.csv-card-body');
  const box = b.getBoundingClientRect();
  // S144-U-1022 put each usual name in its own part, so the line that holds
  // them is named here: both the line and its parts are read.
  const lines = [...b.querySelectorAll('*')]
    .filter((e) => e.matches('.pbw-usual-build') || [...e.childNodes].some(
      (n) => n.nodeType === 3 && n.textContent.trim()))
    .filter((e) => e.checkVisibility())
    .map((e) => {
      const cs = getComputedStyle(e);
      const r = e.getBoundingClientRect();
      return {cls: e.className, text: e.textContent.trim().slice(0, 60),
              inline: cs.display === 'inline',
              cut: e.scrollWidth - e.clientWidth,
              left: r.left - box.left, right: box.right - r.right};
    });
  const rows = [...b.querySelectorAll('.pbw-row')].map((row) => {
    const g = (s) => row.querySelector(s).getBoundingClientRect();
    return {item: g('.pbw-row-name').left, bar: g('.pbw-bar').width,
            lift: g('.pbw-lift').width,
            nameH: g('.pbw-row-name').height};
  });
  return {
    state, hidden: b.hidden, lines, rows,
    usual: (b.querySelector('.pbw-usual-build') || {}).textContent || '',
    head: (b.querySelector('.pbw-head-sub') || {}).textContent || '',
    over: body.getBoundingClientRect().right - box.right,
    pageOverflow: document.documentElement.scrollWidth - window.innerWidth,
  };
}"""


_PAINT_AND_READ_LONG = """async (p) => {
  const m = await import('/js/panels/personal_build.js');
  m._resetPersonalBuild();
  m.renderPersonalBuild(document.getElementById('csv-personal-build'), p);
  return (""" + _READ + """)('long');
}"""

# Renders champ select as soon as the long payload is on the page, the way
# any card's answer does: the module's own re-render event, with its frame
# wait run at once. The module keeps ONE frame pending and drops an event that
# comes while it waits, so the waiting frames are run, whoever asked for them
# (RM-2218: with only the event's own frame run, a render the page had already
# asked for left this control with nothing to see).
_REPAINT_AFTER_LONG = """const frames = new Map();
const ask = window.requestAnimationFrame.bind(window);
const drop = window.cancelAnimationFrame.bind(window);
window.requestAnimationFrame = (f) => {
  const id = ask((t) => { frames.delete(id); f(t); });
  frames.set(id, f);
  return id;
};
window.cancelAnimationFrame = (id) => { frames.delete(id); drop(id); };
addEventListener('DOMContentLoaded', () => {
  const b = document.getElementById('csv-personal-build');
  const mo = new MutationObserver(() => {
    if (!b.textContent.includes('Bloodthirster')) return;
    mo.disconnect();
    document.dispatchEvent(new Event('rc:champion-tags-ready'));
    for (const [id, f] of [...frames]) {
      window.cancelAnimationFrame(id);
      f(performance.now());
    }
    // Hidden (the card keeps its markup) or redrawn as the waiting room.
    window.__longUndoneByRepaint = b.hidden
      || !b.textContent.includes('Bloodthirster');
  });
  mo.observe(b, {childList: true, subtree: true});
});"""


def _measure(mock_server, pw_browser, vp, init=None, churn_ms=0):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": vp[0], "height": vp[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    if init:
        page.add_init_script(init)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/minimap-crop*",
               lambda r: r.fulfill(status=404, body=""))
    out = {}
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#champ-select",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "() => document.querySelectorAll("
            "'#csv-personal-build .pbw-row').length === 5", timeout=10_000)
        page.add_style_tag(content=_SHEET)
        page.evaluate("() => document.fonts.ready")
        if churn_ms:
            page.evaluate(LIVE_RERENDER_CHURN_JS, churn_ms)
        out["served"] = page.evaluate(_READ, "served")
        # RM-2228: paint and read in ONE task. The live champ-select loop
        # re-renders on its own clock (measured: a render 113 ms after a
        # hand paint hides the card, the cache _resetPersonalBuild emptied
        # has no payload, then the refetch repaints the served 5-row
        # payload), so a read in a later call saw the served rows hidden or
        # painted over on a slow CI shard. Nothing can interleave between
        # the paint and the read after the import has resolved.
        out["long"] = page.evaluate(_PAINT_AND_READ_LONG, _LONG)
        out["repainted"] = page.evaluate("window.__longUndoneByRepaint")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return out


@pytest.fixture(scope="module")
def measured():
    return {}


def _get(measured, mock_server, pw_browser, vp):
    if vp not in measured:
        measured[vp] = _measure(mock_server, pw_browser, vp)
    return measured[vp]


@pytest.mark.parametrize("state", ["served", "long"])
@pytest.mark.parametrize("vp", _VPS, ids=_IDS)
def test_personal_build_card_shows_every_word(
        measured, mock_server, pw_browser, vp, state):
    got = _get(measured, mock_server, pw_browser, vp)[state]
    assert not got["hidden"]
    # Anchors: the card painted this payload (an empty read would pass).
    assert len(got["rows"]) == _ROWS[state], got["rows"]
    assert " ".join(got["usual"].split()) == _USUAL[state], got["usual"]
    assert "items you win with (baseline" in got["head"], got["head"]
    boxes = [ln for ln in got["lines"] if not ln["inline"]]
    seen = {c for ln in boxes for c in ln["cls"].split()}
    for want in ("pbw-head-sub", "pbw-usual-build", "pbw-usual-item", "pbw-row-name"):
        assert want in seen, (want, sorted(seen))
    cut = [(ln["cls"], ln["text"], ln["cut"]) for ln in boxes
           if ln["cut"] > 0]
    assert not cut, (vp, state, cut)
    # Every line stays inside the card, and the card inside its pane.
    out = [(ln["cls"], ln["text"], round(ln["left"], 1),
            round(ln["right"], 1))
           for ln in got["lines"] if ln["left"] < -0.5 or ln["right"] < -0.5]
    assert not out, (vp, state, out)
    assert got["over"] >= -0.5, got["over"]
    assert got["pageOverflow"] <= 0, got["pageOverflow"]


@pytest.mark.parametrize("vp", _VPS, ids=_IDS)
def test_personal_build_rows_keep_their_columns(
        measured, mock_server, pw_browser, vp):
    # STRUCTURE control: a wrapped item name grows its own row downward
    # only; the names still start on one x and the bar and lift columns
    # keep their fixed widths (72 px, 32 px).
    for state in ("served", "long"):
        rows = _get(measured, mock_server, pw_browser, vp)[state]["rows"]
        assert len({round(r["item"], 1) for r in rows}) == 1, (state, rows)
        assert {round(r["bar"]) for r in rows} == {72}, (state, rows)
        assert {round(r["lift"]) for r in rows} == {32}, (state, rows)


def test_a_page_render_after_the_paint_does_not_reach_the_read(
        mock_server, pw_browser):
    out = _measure(mock_server, pw_browser, (1280, 720), _REPAINT_AFTER_LONG)
    # Positive control: the page did render, and that took the long paint
    # off the card (hid it, or since S144-U-1104 drew its waiting room).
    assert out["repainted"] is True, out["repainted"]
    got = out["long"]
    assert not got["hidden"]
    assert len(got["rows"]) == _ROWS["long"], got["rows"]
    assert " ".join(got["usual"].split()) == _USUAL["long"], got["usual"]
    assert {round(r["bar"]) for r in got["rows"]} == {72}, got["rows"]


def test_personal_build_card_read_survives_a_live_rerender(
        mock_server, pw_browser):
    # RM-2228: the live champ-select loop re-renders on its own clock (a
    # fetch or description cache landing), and a render with no cached
    # payload for the champion HIDES this card. The test paints the long
    # payload by hand, so a read in a later call lost to a re-render on a
    # slow CI shard (every row 0, hidden true). Re-render the view every
    # 20 ms and the long card must still read whole.
    got = _measure(mock_server, pw_browser, (1280, 720), churn_ms=20)["long"]
    assert not got["hidden"]
    assert len(got["rows"]) == _ROWS["long"], got["rows"]
    assert " ".join(got["usual"].split()) == _USUAL["long"], got["usual"]
    assert {round(r["bar"]) for r in got["rows"]} == {72}, got["rows"]
    assert {round(r["lift"]) for r in got["rows"]} == {32}, got["rows"]
