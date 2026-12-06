"""
tests/snapshot_panels/test_ds_knobs_onland_latest_build.py
S144-U-438 (s144 uiux): the dashboard Fight model card (web/js/panels/
ds_knobs.js renderDsKnobs, the .ds-knobs card) repaints off its LATEST
build when a /api/ds-knobs answer lands, and every card asking for one open
key is repainted.

THE DEFECT (measured headless on the prior module, red): the shared
fetchDsKnobs kept only the onLand of the FIRST caller for a key, so a second
card asking while the request was open stayed on "resolving fight
model..."; and renderDsKnobs handed in a closure over the cs of the render
that STARTED the request, so when the answer for the build the champion was
locked with landed after the answer for the current build (one item
bought), the card painted the older build's ranking over the current one.

THE FIX: every distinct onLand handed in while a key is open is called once
on settle, and each card hands in one stable repaint that reads its latest
cs (the overlay pane reads its latest envelope the same way).

The 5-phase audit rides on the same render (1920x1080 viewport): STRUCTURE
(one row list per card, the current build's rows, no sideways overflow),
TYPOGRAPHY (the row text keeps the card's own computed size, at least 16 px,
same on both cards), HIT-TARGETS (no control added to the rows), HIERARCHY
(the card names the current build's best item, not a stale one).
"""
from tests.snapshot_panels._champ_names import wait_for_champ_names
from tests.snapshot_panels.conftest import _WS_STUB

# Real /api/ds-knobs shape (ok / champion / knobs / rows / count), synthetic
# values; champion 222 = Jinx, the same synthetic lock as
# test_ds_knobs_fetch_failure.py.
_ROWS = """(name, id) => ({
  ok: true, champion: "Jinx",
  knobs: { target_armor: 80, target_mr: 50, budget: null },
  rows: [{ item_id: id, name: name, delta_dps: 21.4, new_dps: 210.0,
           gold: 3400, scorer: "dps" }],
  count: 1,
})"""

# Two fresh cards beside the real one (same class, so the page CSS applies),
# a fetch wrapper that holds every /api/ds-knobs request until released, and
# the module reset so nothing the page mounted is cached.
_SETUP = """async () => {
  const k = await import('/js/panels/ds_knobs.js');
  k._resetDsKnobs();
  const real = document.getElementById('csv-ds-knobs');
  for (const id of ['u438-a', 'u438-b']) {
    const d = document.createElement('div');
    d.className = 'ds-knobs';
    d.id = id;
    d.hidden = true;
    real.parentElement.appendChild(d);
  }
  // Park the page's own card: active_match.js re-renders #csv-ds-knobs on
  // its ticks with the fixture build (items=3006,3087,3085), and after the
  // reset that render asked again THROUGH the hold below, taking request
  // slot 0 (CI runs 47227470619 / 47295330423 / 47497669412; reproduced
  // locally by holding 6 s after this setup). With no element by that id
  // the page's cluster render skips the card.
  real.id = 'u438-parked';
  window.__u438 = [];
  const orig = window.fetch.bind(window);
  window.fetch = (url, opts) => {
    if (String(url).includes('/api/ds-knobs')) {
      return new Promise((resolve) => {
        window.__u438.push({ url: String(url), resolve });
      });
    }
    return orig(url, opts);
  };
}"""

_RENDER = """async ([id, items]) => {
  const k = await import('/js/panels/ds_knobs.js');
  k.renderDsKnobs(document.getElementById(id),
                  { my_champion: 222, queue_id: 420, my_owned_items: items });
  return window.__u438.map((r) => r.url);
}"""

_RELEASE = """async ([i, name, id]) => {
  const make = """ + _ROWS + """;
  const body = make(name, id);
  window.__u438[i].resolve({ ok: true, status: 200,
                             json: async () => body });
  for (let n = 0; n < 5; n++) await new Promise((r) => setTimeout(r, 0));
}"""

_READ = """(id) => {
  const card = document.getElementById(id);
  const box = card.querySelector('#dsk-rows');
  const row = box ? box.querySelector('.dsk-row') : null;
  const empty = box ? box.querySelector('.dsk-empty') : null;
  const name = row ? (row.querySelector('.dsk-name') || row) : null;
  const cs = row ? getComputedStyle(row) : null;
  return {
    hidden: card.hidden,
    rows: box ? box.querySelectorAll('.dsk-row').length : -1,
    first: name ? name.textContent.trim() : null,
    empty: empty ? empty.textContent.trim() : null,
    role: box ? box.getAttribute('role') : null,
    size: cs ? parseFloat(cs.fontSize) : 0,
    boxOver: box ? box.scrollWidth - box.clientWidth : 0,
    cardOver: card.scrollWidth - card.clientWidth,
    pageOver: document.documentElement.scrollWidth
      - document.documentElement.clientWidth,
    controls: box ? box.querySelectorAll('button, a, [tabindex]').length : -1,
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
    page.evaluate(_SETUP)
    return ctx, page, errors


def test_an_older_build_answer_never_paints_over_the_current_build(
        mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser)
    try:
        page.evaluate(_RENDER, ["u438-a", []])
        urls = page.evaluate(_RENDER, ["u438-a", [3031]])
        # The current build's answer lands first, the locked build's after.
        page.evaluate(_RELEASE, [1, "Mortal Reminder", "3033"])
        mid = page.evaluate(_READ, "u438-a")
        page.evaluate(_RELEASE, [0, "Infinity Edge", "3031"])
        got = page.evaluate(_READ, "u438-a")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert len(urls) == 2 and "items=3031" in urls[1], urls
    assert mid["first"] and mid["first"].startswith("Mortal Reminder"), mid
    # HIERARCHY: the current build's best item, not the locked build's.
    assert got["first"] and got["first"].startswith("Mortal Reminder"), got
    # STRUCTURE: one row list, no sideways overflow.
    assert got["hidden"] is False and got["rows"] == 1, got
    assert got["role"] == "list", got
    assert got["boxOver"] <= 0 and got["cardOver"] <= 0, got
    assert got["pageOver"] <= 0, got
    # TYPOGRAPHY: body floor.
    assert got["size"] >= 16.0, got
    # HIT-TARGETS: the rows add no control.
    assert got["controls"] == 0, got


def test_two_cards_on_one_open_key_both_paint_the_landed_rows(
        mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser)
    try:
        page.evaluate(_RENDER, ["u438-a", []])
        urls = page.evaluate(_RENDER, ["u438-b", []])
        before = page.evaluate(_READ, "u438-b")
        page.evaluate(_RELEASE, [0, "Bloodthirster", "3072"])
        a = page.evaluate(_READ, "u438-a")
        b = page.evaluate(_READ, "u438-b")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert len(urls) == 1, urls
    assert before["empty"] == "resolving fight model...", before
    for got in (a, b):
        assert got["first"] and got["first"].startswith("Bloodthirster"), got
        assert got["rows"] == 1 and got["role"] == "list", got
        assert got["boxOver"] <= 0 and got["cardOver"] <= 0, got
        assert got["size"] >= 16.0, got
        assert got["controls"] == 0, got
    assert a["size"] == b["size"], (a, b)
