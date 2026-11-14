"""
tests/snapshot_panels/test_playstyle_labels_junk_values.py
S144-U-423 (s144 uiux): the Session view PLAYSTYLE card never paints NaN,
"[object Object]", a false count, a false win rate or markup from a
payload value that is not a number or not text, and a null champion row
no longer takes the whole card down to "Playstyle labels unavailable.".

WHY. web/js/panels/playstyle_labels.js read the payload raw (MEASURED on
the prior tree with the node cases in playstyle_labels.test.mjs, red
8 / 17):
- a win rate "abc" painted "NaN%", true painted "100%", "" painted a
  red "0%";
- games went through "| 0", so "abc" painted "0g", -3 "-3g" and 1e10
  wrapped to "1410065408g";
- a name that is an object painted "[object Object]";
- a label tag "constructor" looked up the tone table's prototype and
  wrote "function Object() { [native code] }" into the chip's class=;
- a baseline with one junk average painted "your norm: NaN/...";
- n went through "| 0", so "<b>9</b>" read "n=0";
- a null champion row threw in the filter, and the fetch's catch painted
  the degraded "Playstyle labels unavailable." over every real row;
- the repaint key read only n, champion ids and tags, so a refetch that
  moved only a win rate or a games count kept the stale number on
  screen.

Fix: one reader per value (_finite / _count / _text / _list / _isRow, the
patch_impact.js U-422 pattern); a junk win rate (or one outside 0..1) is
the dim "-"; a junk games count is "-"; a junk name falls to the id, then
"-"; a label with no text tag is skipped; the tone table is read by own
key only; the norm chip shows only when all four averages read; an
unreadable n is left out; non-object rows are skipped; one more champion
is singular; the repaint key is the painted card.

Drive path: /?ui_mock=1#session with /api/playstyle-labels routed (the
recipe of test_patch_impact_junk_values).
"""
import json

from tests.snapshot_panels.conftest import _WS_STUB

# Synthetic champions (DDragon champion ids / names, no game, match or
# player id anywhere).
_TRIST = {
    "champion_id": 18, "champion_name": "Tristana", "games": 151,
    "wins": 90, "wr": 0.5948, "kda_cv": 0.799,
    "labels": [{"tag": "high-variance",
                "verdict": "coinflip games - swings hard",
                "basis": "kda_cv", "value": 0.799}],
}
_JUNK = {
    "champion_id": {"x": 1}, "champion_name": {"x": 1}, "games": 1e10,
    "wins": "abc", "wr": "abc", "kda_cv": "abc",
    "labels": [None, {"tag": {"x": 1}}, {"tag": "constructor",
                                         "verdict": {"x": 1}},
               {"tag": "death-prone", "verdict": "dies more"}],
}
_BODY = {
    "ok": True, "n": "<b>9</b>", "overall_wr": "abc",
    "baseline": {"kills": "abc", "deaths": 9.71, "assists": 18.45,
                 "kda_ratio": 3.41},
    "champions": [None, _TRIST, 7, {"champion_id": 22, "labels": "abc"},
                  _JUNK],
}

_READ = """() => {
  const host = document.getElementById('playstyle-labels-card');
  const rows = [...host.querySelectorAll('.pl-row')].map((row) => ({
    text: row.textContent.replace(/\\s+/g, ' ').trim(),
    chips: [...row.querySelectorAll('.pl-chip')].map((n) => n.className),
    wrClass: row.querySelector('.pl-wr').className,
    h: Math.round(row.getBoundingClientRect().height),
  }));
  const cap = host.querySelector('.pl-caption');
  return {
    rows,
    head: host.querySelector('.session-card-head').textContent.trim(),
    caption: cap ? cap.textContent.replace(/\\s+/g, ' ').trim() : null,
    capFs: cap ? getComputedStyle(cap).fontSize : null,
    bold: host.querySelectorAll('b').length,
    html: host.innerHTML,
    overflow: document.documentElement.scrollWidth
              - document.documentElement.clientWidth,
  };
}"""


def _read(mock_server, pw_browser, body):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/playstyle-labels*", lambda r: r.fulfill(
        status=200, content_type="application/json", body=json.dumps(body)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1#session",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector("#playstyle-labels-card .pl-caption",
                               state="visible", timeout=10_000)
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    return r, errors


def test_a_null_row_no_longer_takes_the_card_down(mock_server, pw_browser):
    r, errors = _read(mock_server, pw_browser, _BODY)
    assert "unavailable" not in r["html"], r["html"][:400]
    # Junk sorts first here: 1e10 games is a readable (large) count.
    assert [x["text"][:8] for x in r["rows"]] == ["-1000000", "Tristana"], (
        r["rows"])
    assert r["rows"][1]["text"] == "Tristana151g59%high-variance", r["rows"]
    assert not errors, errors[:3]


def test_junk_values_paint_no_false_value(mock_server, pw_browser):
    r, errors = _read(mock_server, pw_browser, _BODY)
    junk = r["rows"][0]
    assert junk["text"] == "-10000000000g-constructordeath-prone", junk
    assert "pl-dim" in junk["wrClass"], junk
    assert junk["chips"] == ["pl-chip pl-dim", "pl-chip pl-bad"], junk
    for bad in ("NaN", "object Object", "1410065408", "undefined",
                "null", "abc", "native code"):
        assert bad not in r["html"], (bad, r["html"])
    # A junk row is no taller than a real one (no wrap from a long value).
    assert junk["h"] == r["rows"][1]["h"], r["rows"]
    assert not errors, errors[:3]


def test_head_and_caption_drop_unreadable_values(mock_server, pw_browser):
    r, errors = _read(mock_server, pw_browser, _BODY)
    assert r["bold"] == 0, r["html"]
    assert r["head"] == "PLAYSTYLE", r["head"]
    assert r["caption"].startswith(
        "Self-relative labels over your own games - each champ vs YOUR "
        "cross-champion norm"), r["caption"]
    assert r["capFs"] == "16px", r["capFs"]
    assert r["overflow"] == 0, r["overflow"]
    assert not errors, errors[:3]
