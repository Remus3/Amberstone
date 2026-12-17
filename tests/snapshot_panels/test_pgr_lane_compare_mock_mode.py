"""
tests/snapshot_panels/test_pgr_lane_compare_mock_mode.py
S144-U-521 (s144 uiux, closes S144-U-519): the Post Game Review LANE
MATCHUP card draws the game the page draws, and hides on an ARAM / Arena
game even when no mode text is stored, in real headless Chromium.

WHY. web/js/panels/pgr_lane_compare.js renderPgrLaneCompare, under
?ui_mock=1, always fetched its own fixture web/data/ui_mock/
pgr_lane_compare.json (an SR Ashe game) and drew that instead of the
payload last_match.js passed in. Since the PGR mock dispatcher grew
per-mode fixtures (?mode=sr|aram|arena|brawl), every mock PGR showed an
Ashe lane card: on the SR mock it contradicted the hero (Ahri) and on the
ARAM, Arena and Brawl mocks it drew a lane matchup the page's own game
cannot have. The panel's mode gate read only the stored mode text, so a
payload with no mode text fell through to the participant-slot pairing
(pid +/- 5) and kill participation over team_id even on an Arena or ARAM
roster.

MEASURED live path (read-only, data/match_history.db): the store's mode
column holds only ARAM / ARENA / SR / TFT, so a live Arena game already
hides the card on "ARENA"; the S144-U-519 claim of a half-lobby KP on a
live Arena PGR is refuted for the live path. The empty-mode gate is the
defensive half: an enriched Arena (queue 1700 / 1710 / 1750, CHERRY,
map 30) or ARAM (queue 450 / 2400, ARAM / KIWI, map 12) game hides the
card whatever the mode text says.

Now, under ?ui_mock=1, the card draws the payload it is given when that
payload carries a found match, and fetches its own fixture only when it
does not (the audit path with no mode fixture and no live game).

Drive path: /?ui_mock=1&mode=<m>#last-match with the committed fixtures;
icon requests answer 404 so the test never reaches the DDragon CDN. The
empty-mode cases call the module with the ui_mock flag lifted. No game,
match or player id is used.
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_LANE = "pgr-lane-compare-mount"
_LANE_FIXTURE = "pgr_lane_compare.json"

_CARD = """(id) => {
  const h = document.getElementById(id);
  const t = (sel) => Array.from(h.querySelectorAll(sel))
    .map((n) => n.textContent.trim());
  const rows = Array.from(h.querySelectorAll('.plc-row')).map((r) => [
    r.querySelector('.plc-row-label').textContent.trim(),
    r.querySelector('.plc-val-mine').textContent.trim(),
    r.querySelector('.plc-val-opp').textContent.trim(),
  ]);
  return {
    hidden: h.hidden, html: h.innerHTML.length,
    names: t('.plc-name'), kda: t('.plc-kda'), rows,
  };
}"""

# 5-phase audit, STRUCTURE / TYPOGRAPHY on the open Build tab.
_AUDIT = """(id) => {
  const h = document.getElementById(id);
  const card = h.querySelector('.plc-card');
  const fs = (sel) => Array.from(h.querySelectorAll(sel))
    .map((n) => parseFloat(getComputedStyle(n).fontSize));
  const box = card.getBoundingClientRect();
  return {
    page: document.documentElement.scrollWidth
      - document.documentElement.clientWidth,
    card: card.scrollWidth - card.clientWidth,
    rows: Array.from(h.querySelectorAll('.plc-row'))
      .map((r) => r.scrollWidth - r.clientWidth),
    width: box.width, height: box.height,
    fonts: [].concat(fs('.plc-title'), fs('.plc-sub'), fs('.plc-name'),
                     fs('.plc-kda'), fs('.plc-row-label'), fs('.plc-val'),
                     fs('.plc-delta')),
  };
}"""

# Empty-mode payloads drawn with the ui_mock flag lifted (the live path).
_EMPTY_MODE = """async ([id, cases]) => {
  const l = await import('/js/panels/pgr_lane_compare.js');
  const load = async (n) =>
    (await fetch('/data/ui_mock/last_match_' + n + '.json')).json();
  const fx = { sr: await load('sr'), aram: await load('aram'),
               arena: await load('arena') };
  const flag = document.body.dataset.uiMock;
  delete document.body.dataset.uiMock;
  const out = {};
  try {
    for (const [name, base, edit] of cases) {
      const data = JSON.parse(JSON.stringify(fx[base]));
      data.match.mode = '';
      (0, eval)('(' + edit + ')')(data.match.enriched);
      l.renderPgrLaneCompare(data);
      const h = document.getElementById(id);
      out[name] = { hidden: h.hidden,
                    card: !!h.querySelector('.plc-card') };
    }
  } finally {
    document.body.dataset.uiMock = flag;
  }
  return out;
}"""

_KEEP = "(e) => {}"
_EMPTY_CASES = [
    # name, fixture, enriched edit
    ["sr", "sr", _KEEP],
    ["aram", "aram", _KEEP],
    ["arena", "arena", _KEEP],
    # The recorded live Arena shape: team_id is a 100 / 200 half.
    ["arena_live_halves", "arena", """(e) => {
      for (const r of e.roster) {
        const sub = r.team_id / 100;
        r.subteam_id = sub; r.subteam_placement = 0;
        r.team_id = sub <= 3 ? 100 : 200;
      }
      e.team_id = 100; }"""],
    # Each signal alone hides the card.
    ["arena_queue_only", "arena",
     "(e) => { delete e.game_mode; delete e.map_id; }"],
    ["arena_mode_only", "arena",
     "(e) => { delete e.queue_id; delete e.map_id; }"],
    ["arena_map_only", "arena",
     "(e) => { delete e.queue_id; delete e.game_mode; }"],
    ["aram_map_only", "aram",
     "(e) => { delete e.queue_id; delete e.game_mode; }"],
    ["mayhem_queue_only", "aram",
     "(e) => { e.queue_id = 2400; delete e.game_mode; delete e.map_id; }"],
    ["mayhem_kiwi_only", "aram",
     "(e) => { e.game_mode = 'KIWI'; delete e.queue_id; delete e.map_id; }"],
    # Junk signal types read as no signal (the SR control stays drawn).
    # S144-U-914: the queue is read by web/js/lib/queue_names.js queueIdOf (through
    # matchFamily), which takes a plain decimal string "450" as queue 450, as
    # the review's pill and chart do; "450.0" is still junk there.
    ["sr_junk_signals", "sr",
     "(e) => { e.queue_id = '450.0'; e.game_mode = ['ARAM']; e.map_id = null; }"],
]


def _render_lane_fixture(page):
    """Draw the no-match fallback and wait until IT is on the card.

    The fallback fetches the lane fixture and draws it in a promise the
    module does not return, and the SR page has already drawn its own card,
    so "a card is shown" held before the fixture landed: CI run 47295330423
    read the page's game (['SamplePlayer', 'ShadowStep'], 9/3/11) with the
    fixture fetch already sent. Wait for the card to CHANGE instead."""
    before = page.evaluate(
        "async (id) => { const h = document.getElementById(id);"
        " const before = h ? h.innerHTML : '';"
        " const l = await import('/js/panels/pgr_lane_compare.js');"
        " l.renderPgrLaneCompare({ found: false }); return before; }", _LANE)
    page.wait_for_function(
        "([id, before]) => { const h = document.getElementById(id);"
        " return h && !h.hidden && h.querySelector('.plc-card')"
        " && h.innerHTML !== before; }",
        arg=[_LANE, before], timeout=10_000)


def _open(mock_server, pw_browser, mode, viewport=(1920, 920)):
    # The mock server is session-scoped and its /api/state store outlives a
    # test: a live state another file left there (s180: test_overlay_tft_view
    # ._open) holds the last-match tabs hidden, and the Build tab click timed
    # out "element is not visible" on CI runs 47227470619 / 47497669412 /
    # 47227339630. Start from the empty state this page is written against.
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        viewport={"width": viewport[0], "height": viewport[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    lane_fetches: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.on("request", lambda req: lane_fetches.append(req.url)
            if _LANE_FIXTURE in req.url else None)
    def _empty_wpa(r):
        r.fulfill(status=200, content_type="application/json",
                  body='{"ok": true, "items": []}')

    page.route("**/api/item-wpa*", _empty_wpa)
    page.route("**/api/skill-wpa*", _empty_wpa)
    page.route("**/data/ddragon/**", lambda r: r.fulfill(status=404, body=""))
    page.route("https://ddragon.leagueoflegends.com/**",
               lambda r: r.fulfill(status=404, body=""))
    q = f"&mode={mode}" if mode else ""
    page.goto(mock_server.url + f"/?ui_mock=1{q}#last-match",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "(() => { const t = document.getElementById('lm-takeaway');"
        " const c = document.querySelectorAll('#lm-chart-list > .lm-chart-row');"
        " return c.length > 0 || (t && t.textContent.trim()); })()",
        timeout=10_000)
    page.wait_for_timeout(400)
    return ctx, page, errors, lane_fetches


@pytest.mark.parametrize("viewport", [(1920, 1080), (1920, 920)])
def test_sr_mock_card_draws_the_pages_own_game(
        mock_server, pw_browser, viewport):
    ctx, page, errors, fetches = _open(mock_server, pw_browser, "sr",
                                       viewport)
    try:
        card = page.evaluate(_CARD, _LANE)
        page.click(".lm-tab[data-tab='build']")
        page.wait_for_function(
            "(id) => { const c = document.querySelector('#' + id"
            " + ' .plc-card'); return c && c.getBoundingClientRect()"
            ".width > 0; }", arg=_LANE, timeout=10_000)
        audit = page.evaluate(_AUDIT, _LANE)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    # The fixture the page draws, not the lane fixture's Ashe game. S144-U-523
    # (closes S144-U-522): the SR mock roster follows the role-slot order the
    # pairing assumes, so the operator's Ahri (pid 3, MIDDLE) meets the enemy
    # mid laner Zed (pid 8), not the top laner Darius on pid 6.
    assert fetches == [], fetches
    assert card["hidden"] is False, card
    assert card["names"] == ["SamplePlayer", "ShadowStep"], card
    assert card["kda"] == ["9/3/11", "6/6/5"], card
    # Kill participation over each player's own team: (9 + 11) / 32 and
    # (6 + 5) / 20. S144-U-531: the mock carries the producer's Match-V5
    # timeline, so the card leads with the @10 snapshot folded onto the
    # roster (the operator trails on CS @10).
    assert card["rows"] == [
        ["Gold @10", "3,618", "3,439"], ["CS @10", "67", "82"],
        ["Gold", "13,100", "11,000"], ["CS", "198", "190"],
        ["Damage", "28,400", "22,400"], ["Kill part.", "63%", "55%"],
    ], card
    assert audit["page"] <= 0, audit
    assert audit["card"] <= 0 and max(audit["rows"]) <= 0, audit
    assert audit["width"] > 0 and audit["height"] > 0, audit
    assert min(audit["fonts"]) >= 16, audit


@pytest.mark.parametrize("mode", ["aram", "arena", "brawl"])
def test_non_lane_mock_draws_no_card_and_fetches_no_lane_fixture(
        mock_server, pw_browser, mode):
    ctx, page, errors, fetches = _open(mock_server, pw_browser, mode)
    try:
        card = page.evaluate(_CARD, _LANE)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert fetches == [], fetches
    assert card["hidden"] is True and card["html"] == 0, card


def test_mock_with_no_match_still_falls_back_to_the_lane_fixture(
        mock_server, pw_browser):
    ctx, page, errors, fetches = _open(mock_server, pw_browser, "sr")
    try:
        _render_lane_fixture(page)
        card = page.evaluate(_CARD, _LANE)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert len(fetches) == 1, fetches
    # The lane fixture's own game (the operator on pid 9 vs pid 4).
    assert card["hidden"] is False, card
    assert card["kda"] == ["5/11/10", "12/6/7"], card


def test_empty_mode_hides_on_aram_and_arena_signals(mock_server, pw_browser):
    ctx, page, errors, _ = _open(mock_server, pw_browser, "sr")
    try:
        out = page.evaluate(_EMPTY_MODE, [_LANE, _EMPTY_CASES])
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert set(out) == {c[0] for c in _EMPTY_CASES}, out
    for name in ("sr", "sr_junk_signals"):
        assert out[name] == {"hidden": False, "card": True}, (name, out)
    for name in set(out) - {"sr", "sr_junk_signals"}:
        assert out[name] == {"hidden": True, "card": False}, (name, out)
