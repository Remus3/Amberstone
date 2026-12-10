"""
tests/snapshot_panels/test_ds_relscore_onland_latest_build.py
S144-U-443 (s144 uiux): the Active Match DS relative-power card
(web/js/panels/ds_relscore.js renderDsRelscore, the .ds-relscore card)
repaints off its LATEST build when a /api/ds-relscore answer lands, and every
card asking for one open key is repainted.

THE DEFECT (measured on the prior module, red in
web/js/panels/ds_relscore_onland.test.mjs, 7 of 9): renderDsRelscore handed
fetchDsRelscore a closure over the cs of the render that STARTED the
request, and the owned items are part of the cache key, so when the answer
for the build the player held before buying an item landed after the answer
for the current build, the card painted the older build's ranking over the
current one (and an older build's failure painted "relative power not
available" over the current rows); and the in-flight slot kept only the
FIRST caller's onLand, so a second card asking while the request was open
stayed on "resolving relative power...".

THE FIX: every distinct onLand handed in while a key is open is called once
on settle, and each card hands in one stable repaint that reads its latest
cs. Same shape as fetchDsKnobs (S144-U-438).

The 5-phase audit rides on the same render (1920x1080 viewport): STRUCTURE
(one row per landed answer, the current build's row, no sideways overflow),
TYPOGRAPHY (the item name keeps the card's own computed size, at least
16 px, same on both cards), HIT-TARGETS (no control added to the rows),
HIERARCHY (the card names the current build's best item, not a stale one).
Synthetic values only: no game, match or player id.
"""
from tests.snapshot_panels._champ_names import wait_for_champ_names
from tests.snapshot_panels.conftest import _WS_STUB

# Real /api/ds-relscore shape (ok / champion / rows / count), synthetic
# values; champion 222 = Jinx, the same synthetic lock as
# test_ds_knobs_onland_latest_build.py.
_ROWS = """(name, id) => ({
  ok: true, champion: "Jinx",
  rows: [{ item_id: id, name: name, delta_dps: 210, score_pct: 100,
           gold: 3400 }],
  count: 1,
})"""

# Two fresh cards beside the real one (same class, so the page CSS applies),
# a fetch wrapper that holds every /api/ds-relscore request until released,
# and the module reset so nothing the page mounted is cached.
_SETUP = """async () => {
  const k = await import('/js/panels/ds_relscore.js');
  k._resetDsRelscore();
  const real = document.getElementById('csv-ds-relscore');
  for (const id of ['u443-a', 'u443-b']) {
    const d = document.createElement('div');
    d.className = real.className || 'ds-relscore';
    d.id = id;
    d.hidden = true;
    real.parentElement.appendChild(d);
  }
  window.__u443 = [];
  const orig = window.fetch.bind(window);
  window.fetch = (url, opts) => {
    if (String(url).includes('/api/ds-relscore')) {
      return new Promise((resolve) => {
        window.__u443.push({ url: String(url), resolve });
      });
    }
    return orig(url, opts);
  };
}"""

_RENDER = """async ([id, items]) => {
  const k = await import('/js/panels/ds_relscore.js');
  k.renderDsRelscore(document.getElementById(id),
                     { my_champion: 222, queue_id: 420, my_owned_items: items });
  return window.__u443.map((r) => r.url);
}"""

# s187 CI fix (Linux runner, first push): the page's OWN ds-relscore card
# (the mock state owns items 3006,3087,3085) keeps rendering on its poll and
# asks /api/ds-relscore for its own build at some moment after _SETUP. The
# wrapper queues that request into window.__u443 too, so on a slow runner it
# landed between this test's renders and shifted every index (release [1]
# then settled the wrong request and the card stayed on "resolving relative
# power..."). Every settle below therefore picks its request by the build it
# asked for (the `items` query value, "" = no owned items), never by queue
# position; a stray request from the real card is simply never settled.
_PICK = """(want) => window.__u443.findIndex((r) => !r.done
  && (new URL(r.url, location.origin).searchParams.get('items') || '') === want)"""

_RELEASE = """async ([want, name, id]) => {
  const make = """ + _ROWS + """;
  const body = make(name, id);
  const i = (""" + _PICK + """)(want);
  if (i < 0) throw new Error('no open request for items=' + want);
  window.__u443[i].done = true;
  window.__u443[i].resolve({ ok: true, status: 200,
                             json: async () => body });
  for (let n = 0; n < 5; n++) await new Promise((r) => setTimeout(r, 0));
}"""

_FAIL = """async (want) => {
  const i = (""" + _PICK + """)(want);
  if (i < 0) throw new Error('no open request for items=' + want);
  window.__u443[i].done = true;
  window.__u443[i].resolve({ ok: false, status: 503,
                             json: async () => ({ ok: false }) });
  for (let n = 0; n < 5; n++) await new Promise((r) => setTimeout(r, 0));
}"""

_READ = """(id) => {
  const card = document.getElementById(id);
  const box = card.querySelector('#dsr-rows');
  const row = box ? box.querySelector('.dsr-row') : null;
  const empty = box ? box.querySelector('.dsr-empty') : null;
  const name = row ? (row.querySelector('.dsr-item') || row) : null;
  const cs = name ? getComputedStyle(name) : null;
  return {
    hidden: card.hidden,
    rows: box ? box.querySelectorAll('.dsr-row').length : -1,
    first: name ? name.textContent.trim() : null,
    empty: empty ? empty.textContent.trim() : null,
    size: cs ? parseFloat(cs.fontSize) : 0,
    boxOver: box ? box.scrollWidth - box.clientWidth : 0,
    cardOver: card.scrollWidth - card.clientWidth,
    pageOver: document.documentElement.scrollWidth
      - document.documentElement.clientWidth,
    controls: box
      ? box.querySelectorAll('button, a, input, select, [tabindex]').length
      : -1,
  };
}"""


def _open(mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 1080})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/?ui_mock=1&mode=sr#active-match",
              wait_until="domcontentloaded", timeout=15_000)
    wait_for_champ_names(page, [222])
    page.wait_for_function(
        "() => !!document.getElementById('csv-ds-relscore')", timeout=10_000)
    page.evaluate(_SETUP)
    return ctx, page, errors


def _audit(got):
    # STRUCTURE: one row, no sideways overflow.
    assert got["hidden"] is False and got["rows"] == 1, got
    assert got["boxOver"] <= 0 and got["cardOver"] <= 0, got
    assert got["pageOver"] <= 0, got
    # TYPOGRAPHY: body floor.
    assert got["size"] >= 16.0, got
    # HIT-TARGETS: the rows add no control.
    assert got["controls"] == 0, got


def test_an_older_build_answer_never_paints_over_the_current_build(
        mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser)
    try:
        page.evaluate(_RENDER, ["u443-a", []])
        urls = page.evaluate(_RENDER, ["u443-a", [3031]])
        # The current build's answer lands first, the older build's after.
        page.evaluate(_RELEASE, ["3031", "Mortal Reminder", "3033"])
        mid = page.evaluate(_READ, "u443-a")
        page.evaluate(_RELEASE, ["", "Infinity Edge", "3031"])
        got = page.evaluate(_READ, "u443-a")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    # the test's own two builds asked once each (a stray request from the
    # page's real card may sit beside them, see _PICK).
    assert sum("items=3031" in u for u in urls) == 1, urls
    assert sum("items=" not in u for u in urls) == 1, urls
    assert mid["first"] == "Mortal Reminder", mid
    # HIERARCHY: the current build's best item, not the older build's.
    assert got["first"] == "Mortal Reminder", got
    _audit(got)


def test_an_older_build_failure_never_paints_over_the_current_build(
        mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser)
    try:
        page.evaluate(_RENDER, ["u443-a", []])
        page.evaluate(_RENDER, ["u443-a", [3031]])
        page.evaluate(_RELEASE, ["3031", "Mortal Reminder", "3033"])
        page.evaluate(_FAIL, "")
        got = page.evaluate(_READ, "u443-a")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert got["empty"] is None, got
    assert got["first"] == "Mortal Reminder", got
    _audit(got)


def test_two_cards_on_one_open_key_both_paint_the_landed_rows(
        mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser)
    try:
        page.evaluate(_RENDER, ["u443-a", []])
        urls = page.evaluate(_RENDER, ["u443-b", []])
        before = page.evaluate(_READ, "u443-b")
        page.evaluate(_RELEASE, ["", "Bloodthirster", "3072"])
        a = page.evaluate(_READ, "u443-a")
        b = page.evaluate(_READ, "u443-b")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    # one request for the open key; both cards ride it (a stray request from
    # the page's real card carries its own items=, see _PICK).
    assert sum("items=" not in u for u in urls) == 1, urls
    assert before["empty"] == "resolving relative power...", before
    for got in (a, b):
        assert got["first"] == "Bloodthirster", got
        _audit(got)
    assert a["size"] == b["size"], (a, b)
