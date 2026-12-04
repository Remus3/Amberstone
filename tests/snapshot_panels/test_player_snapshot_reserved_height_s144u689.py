"""S144-U-689: the empty player-snapshot card holds the graded card's height.

The empty card (`player_snapshot.js` `_emptyHtml`, "-" sentinel plus a
message) said it was a reserved-height card, and player_snapshot.css said
it had the populated card's min-height, but it was 118 px tall against a
graded card of 528 px (measured 2026-12-04, headless Chromium, PGR at
1920x1080). Since S144-U-688 the PGR dial can grade live, so a grade that
lands after the empty paint moved everything below the card by about
410 px (feedback_no_reflow_on_data_absence; spec
docs/superpowers/specs/2026-07-04-player-snapshot-card-design.md section 6:
"reserved slot, `-` sentinel, NO reflow").

The empty card now stacks an invisible, inert copy of the graded layout
(`.ps-reserve`) under the message, so its height equals the graded card's
by construction at any width and font - no pixel constant to drift. The
header row holds one name line whatever header fields a model carries, so
a named and a nameless graded card are the same height too.

Headless Chromium through the snapshot harness: the PGR page on the
?ui_mock=1 SR fixture (graded by a stubbed rubric, empty without a rewind
key), the Home SR tab (a stubbed graded and empty /api/player-snapshot
model), and the bare component at a companion width.
"""
from __future__ import annotations

import json
from pathlib import Path

from tests.snapshot_panels.test_home_snapshot_card import (
    _SNAPSHOT_MODEL as _HOME_MODEL,
)
from tests.snapshot_panels.test_home_snapshot_card import _open_home
from tests.snapshot_panels.test_player_snapshot_view import (
    _EMPTY_MODEL,
    _FULL_MODEL,
)

ROOT = Path(__file__).resolve().parent.parent.parent
PGR_FIXTURE = ROOT / "web" / "data" / "ui_mock" / "last_match_sr.json"

_RUBRIC = {
    "ok": True, "match_id": "MOCK_9003", "role": "MIDDLE",
    "total_score": 61.0, "percentile_grade": "B",
    "components": {"kda": 2.0, "cs_per_min": 1.0, "obj_participation": 0.5,
                   "vision": 0.4, "dpm": 1.5},
    "weights_used": {"kda": 1.5, "cs_per_min": 1.2, "obj_participation": 0.8,
                     "vision_score": 0.5, "damage_per_min": 1.0},
}

_LANDED = (
    "document.querySelector('#lm-mode-tag') && "
    "document.querySelector('#lm-mode-tag').textContent.trim() !== '-' && "
    "document.querySelector('#lm-mode-tag').textContent.trim() !== ''"
)

# Rounding slack only: the two cards must be the same box.
_TOL_PX = 1.0


def _height(page, sel: str) -> float:
    return page.eval_on_selector(sel, "el => el.getBoundingClientRect().height")


def _pgr_height(mock_server, pw_browser, width: int, graded: bool) -> float:
    from tests.snapshot_panels.conftest import _WS_STUB

    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": width, "height": 1080})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/post-game-rubric**", lambda r: r.fulfill(
        status=200, content_type="application/json", body=json.dumps(_RUBRIC)))
    page.route("**/api/post-game-wpa**", lambda r: r.fulfill(
        status=404, content_type="application/json", body='{"ok": false}'))
    if not graded:
        doc = json.loads(PGR_FIXTURE.read_text(encoding="utf-8"))
        doc["match"].pop("match_id", None)
        body = json.dumps(doc)
        page.route("**/data/ui_mock/last_match_sr.json", lambda r: r.fulfill(
            status=200, content_type="application/json", body=body))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(_LANDED, timeout=10_000)
        if graded:
            page.wait_for_function(
                "(document.querySelector('#pgr-snapshot-card .ps-dial-label')"
                " || {}).textContent === 'B'", timeout=10_000)
        else:
            page.wait_for_function(
                "(document.querySelector('#pgr-snapshot-card .ps-empty-msg')"
                " || {}).textContent === 'No grade yet'", timeout=10_000)
        h = _height(page, "#pgr-snapshot-card")
        assert errors == [], errors
        return h
    finally:
        ctx.close()


def _home_height(mock_server, pw_browser, empty: bool) -> float:
    ctx, page, errors = _open_home(pw_browser, mock_server)
    try:
        if empty:
            # _open_home stubs the graded model; a later route wins, and the
            # ARAM tab's fetch is the first to read it.
            page.route("**/api/player-snapshot*", lambda r: r.fulfill(
                status=200, content_type="application/json",
                body=json.dumps(_EMPTY_MODEL)))
            page.locator('.home-mode-tab[data-hmode="ARAM"]').click()
            page.wait_for_function(
                "(document.querySelector('#home-snapshot-card .ps-empty-msg')"
                " || {}).textContent === " + json.dumps(
                    _EMPTY_MODEL["dial"]["label"]), timeout=10_000)
        else:
            page.wait_for_function(
                "(document.querySelector('#home-snapshot-card .ps-dial-value')"
                " || {}).textContent === "
                + json.dumps(str(_HOME_MODEL["dial"]["value"])),
                timeout=10_000)
        h = _height(page, "#home-snapshot-card")
        assert errors == [], errors
        return h
    finally:
        ctx.close()


def _fixture_heights(mock_server, pw_browser, width: int,
                     models: list[dict]) -> list[float]:
    from tests.snapshot_panels.conftest import _WS_STUB

    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": width, "height": 1080})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    try:
        page.goto(mock_server.url + "/?ui_mock=1",
                  wait_until="domcontentloaded", timeout=15_000)
        return page.evaluate(
            """async (models) => {
              const m = await import('/js/panels/player_snapshot.js');
              const out = [];
              for (const model of models) {
                const el = document.createElement('div');
                // Out of the body's flex column, which would shrink it.
                el.style.cssText = 'position:absolute;top:0;left:0;width:800px';
                document.body.appendChild(el);
                m.renderPlayerSnapshot(el, model);
                out.push(el.getBoundingClientRect().height);
                el.remove();
              }
              return out;
            }""",
            models,
        )
    finally:
        ctx.close()


def test_pgr_empty_card_holds_the_graded_height(mock_server, pw_browser):
    for width in (1920, 920):
        graded = _pgr_height(mock_server, pw_browser, width, graded=True)
        empty = _pgr_height(mock_server, pw_browser, width, graded=False)
        # Anchor: a real graded card. S144-U-691 gives the PGR card the
        # S144-U-690 wide grid from 1200 px of window up (about 261 px at
        # 1920, not the 529 px column), so the floor is 200.
        assert graded > 200, (width, graded)
        assert abs(empty - graded) <= _TOL_PX, (
            f"PGR at {width}: empty card {empty} px, graded {graded} px - "
            "a grade landing after the empty paint reflows the column")


def test_home_empty_card_holds_the_graded_height(mock_server, pw_browser):
    graded = _home_height(mock_server, pw_browser, empty=False)
    empty = _home_height(mock_server, pw_browser, empty=True)
    # Anchor: a real graded card, well above the 118 px the empty card
    # was before the reserve. S144-U-690 lays the card out as a grid at
    # 1920 wide (about 259 px, not the 527 px column), so the floor is 200.
    assert graded > 200, graded
    assert abs(empty - graded) <= _TOL_PX, (
        f"Home SR: empty card {empty} px, graded {graded} px")


def test_named_nameless_and_empty_cards_share_one_height(
        mock_server, pw_browser):
    nameless = json.loads(json.dumps(_FULL_MODEL))
    nameless["header"].update(name=None, rank_tier=None, rank_lp=None,
                              level=None, streak=None, result="win")
    named, unnamed, empty = _fixture_heights(
        mock_server, pw_browser, 920, [_FULL_MODEL, nameless, _EMPTY_MODEL])
    assert named > 300, named
    assert abs(named - unnamed) <= _TOL_PX, (named, unnamed)
    assert abs(empty - named) <= _TOL_PX, (empty, named)


def test_empty_card_reserve_is_invisible_inert_and_unfocusable(
        mock_server, pw_browser):
    from tests.snapshot_panels.conftest import _WS_STUB

    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 1080})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    try:
        page.goto(mock_server.url + "/?ui_mock=1",
                  wait_until="domcontentloaded", timeout=15_000)
        got = page.evaluate(
            """async ([empty, full]) => {
              const m = await import('/js/panels/player_snapshot.js');
              const el = document.createElement('div');
              el.id = 'ps-reserve-fixture';
              el.style.cssText = 'position:absolute;top:0;left:0;width:800px';
              document.body.appendChild(el);
              m.renderPlayerSnapshot(el, empty);
              const r = el.querySelector('.ps-reserve');
              const msg = el.querySelector('.ps-empty');
              const focusable = [...el.querySelectorAll(
                'button, a[href], [tabindex], input, select, textarea')];
              const cs = r ? getComputedStyle(r) : null;
              const card = el.getBoundingClientRect();
              const mb = msg.getBoundingClientRect();
              const out = {
                reserve: !!r,
                hidden: r && r.getAttribute('aria-hidden'),
                inert: !!(r && r.inert),
                visibility: cs && cs.visibility,
                pointer: cs && cs.pointerEvents,
                focusable_visible: focusable.filter(
                  (f) => getComputedStyle(f).visibility !== 'hidden'
                         && !f.closest('[inert]')).length,
                msg_text: msg.textContent,
                msg_visibility: getComputedStyle(msg).visibility,
                msg_mid_off: Math.abs((mb.top + mb.bottom) / 2
                                      - (card.top + card.bottom) / 2),
              };
              m.renderPlayerSnapshot(el, full);
              out.graded_reserve = el.querySelectorAll('.ps-reserve').length;
              out.graded_is_empty = el.classList.contains('ps-is-empty');
              return out;
            }""",
            [_EMPTY_MODEL, _FULL_MODEL],
        )
    finally:
        ctx.close()
    assert got["reserve"], got
    assert got["hidden"] == "true", got
    assert got["inert"] is True, got
    assert got["visibility"] == "hidden", got
    assert got["pointer"] == "none", got
    assert got["focusable_visible"] == 0, got
    assert got["msg_text"] == "-No SR games in the last 24h", got
    assert got["msg_visibility"] == "visible", got
    assert got["msg_mid_off"] <= 2, got
    assert got["graded_reserve"] == 0, got
    assert got["graded_is_empty"] is False, got
