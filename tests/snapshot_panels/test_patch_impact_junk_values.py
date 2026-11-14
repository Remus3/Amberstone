"""
tests/snapshot_panels/test_patch_impact_junk_values.py
S144-U-422 (s144 uiux): the Session view PATCH card never paints NaN,
"[object Object]", a false count or markup from a payload value that is
not a number or not text, and a null champion row no longer takes the
whole card down to "Patch impact unavailable.".

WHY. web/js/panels/patch_impact.js read the payload raw (MEASURED on the
prior tree with the node cases in patch_impact.test.mjs, red 12 / 35):
- a win rate "abc" painted "NaN%", true painted "1%";
- games went through "| 0", so "abc" painted "0g", -3 "-3g" and 1e10
  wrapped to "1410065408g";
- a play share "abc" put "abc% of your games this mode" in the tooltip;
- a name that is an object painted "[object Object]";
- n_matches / changed_items went through "| 0" and the mode was escaped
  as String(object), so the caption read "0 [object Object] matches";
- a null champion row threw in _chips, the fetch's catch painted the
  degraded "Patch impact unavailable." over every real row;
- the repaint key read only champion_id, games and change_count, so a
  refetch that moved only a win rate kept the stale number on screen.

Fix: one reader per value (_finite / _count / _text / _patch / _list, the
champ_benchmarks.js U-421 pattern); a junk win rate or games count is the
dim "-" spoken "not available"; a junk share is left out; a junk name is
"-" / "unknown champion"; non-object rows are skipped; an unreadable
caption count is left out; one is singular; the repaint key is the
painted card.

Drive path: /?ui_mock=1#session with /api/patch-impact routed (the recipe
of test_patch_impact_row_spoken).
"""
import json

from tests.snapshot_panels.conftest import _WS_STUB

# Synthetic champions (DDragon champion ids / names, no game, match or
# player id anywhere).
_JINX = {
    "champion_id": 222, "champion": "Jinx", "name": "Jinx",
    "games": 81, "wins": 53, "winrate": 65.1, "play_share": 4.0,
    "change_count": 1,
    "champion_changes": [{"field": "stats.attackdamage", "old": 59,
                          "new": 57}],
    "ability_changes": [], "build_changes": [], "item_changes": [],
}
_JUNK = {
    "champion_id": 18, "champion": {"x": 1}, "name": {"x": 1},
    "games": 1e10, "wins": "abc", "winrate": "abc", "play_share": "abc",
    "change_count": "abc",
    "champion_changes": [None, {"field": {"x": 1}, "old": {"x": 1},
                                "new": None}],
    "ability_changes": "abc", "build_changes": {"length": 3},
    "item_changes": [{"name": None, "fields": "ad"}],
}
_PATCH = {
    "ok": True, "mode": {"x": 1}, "old_patch": ["16.13.1"],
    "new_patch": "16.14.1", "n_matches": "<b>9</b>", "changed_items": 1,
    "reason": None, "champions": [None, _JINX, 7, _JUNK],
}

_READ = """() => {
  const host = document.getElementById('patch-impact-card');
  const vis = (el) => {
    const c = el.cloneNode(true);
    c.querySelectorAll('.pi-sr').forEach((n) => n.remove());
    return c.textContent.replace(/\\s+/g, ' ').trim();
  };
  const rows = [...host.querySelectorAll('.pi-row')].map((row) => ({
    painted: vis(row),
    run: row.querySelector('.pi-sr').textContent,
    titles: [...row.querySelectorAll('[title]')]
      .map((n) => n.getAttribute('title')),
    wrClass: row.querySelector('.pi-wr').className,
    h: Math.round(row.getBoundingClientRect().height),
  }));
  const cap = host.querySelector('.pi-caption');
  return {
    rows,
    head: vis(host.querySelector('.session-card-head')),
    caption: cap ? vis(cap) : null,
    capSr: cap ? [...cap.querySelectorAll('.pi-sr')]
      .map((n) => n.textContent) : null,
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
    page.route("**/api/patch-impact", lambda r: r.fulfill(
        status=200, content_type="application/json", body=json.dumps(body)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1#session",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector("#patch-impact-card .pi-caption",
                               state="visible", timeout=10_000)
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    return r, errors


def test_a_null_row_no_longer_takes_the_card_down(mock_server, pw_browser):
    r, errors = _read(mock_server, pw_browser, _PATCH)
    assert "unavailable" not in r["html"], r["html"][:400]
    assert len(r["rows"]) == 2, r["rows"]
    assert r["rows"][0]["run"].startswith("Jinx, 81 games, "), r["rows"]
    assert not errors, errors[:3]


def test_junk_values_paint_no_false_value(mock_server, pw_browser):
    r, errors = _read(mock_server, pw_browser, _PATCH)
    junk = r["rows"][1]
    # The painted cells abut with no whitespace: name "-", games, the dim
    # win-rate "-", then the chips; no share tooltip on the name cell.
    assert junk["painted"] == "-10000000000g-2 stat1 item", junk
    assert "pi-dim" in junk["wrClass"], junk
    assert junk["run"] == (
        "unknown champion, 10000000000 games, win rate not available, "
        "2 stat changes, 1 item change"), junk
    for bad in ("NaN", "object Object", "1410065408", "undefined",
                "null", "abc"):
        assert bad not in r["html"], (bad, r["html"])
    assert junk["titles"] == ["value: - -> -\nvalue: - -> -",
                              "unknown item: stats"], junk["titles"]
    # A junk row is no taller than a real one (no wrap from a long value).
    assert junk["h"] == r["rows"][0]["h"], r["rows"]
    assert not errors, errors[:3]


def test_caption_and_head_drop_unreadable_values(mock_server, pw_browser):
    r, errors = _read(mock_server, pw_browser, _PATCH)
    assert r["bold"] == 0, r["html"]
    assert r["head"] == "PATCH 16.14.1from -", r["head"]
    assert r["caption"].startswith(
        "Snapshot diff x your own matches. 1 item changed "
        "patch-wide;"), r["caption"]
    assert r["capSr"] == ["crossed with"], r["capSr"]
    assert r["capFs"] == "16px", r["capFs"]
    assert r["overflow"] == 0, r["overflow"]
    assert not errors, errors[:3]
