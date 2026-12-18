"""
tests/snapshot_panels/test_tft_overlay_active_match.py
The in-game overlay (?overlay=1) half of the TFT Active Match audit path
(session 134, lane uiux, RM-897; re-pinned to the S134 N9 field, RM-941).

test_tft_ui_mock_active_match.py pins the ?ui_mock=1&mode=tft|tft_live page at
the 1920 dashboard width. This file pins what the same audit page paints under
?overlay=1, which must be the field a LIVE TFT overlay shows.

History:
- RM-897 (first headless render, 2026-10-25): the overlay mock painted the
  BUILD widget that a live TFT overlay hides, because body[data-mode] stayed
  unset. main.js now stamps the fixture's mode through setMode() and onHealth
  holds it against the no-game "client" downgrade.
- RM-941 (2026-10-25): S134 N9 (web/js/lib/overlay_tft.js +
  overlay_layout.js) then made a TFT match show ONLY the TFT widget set
  (w-tft-hud / w-tft-board / w-tft-lobby + the launcher), keyed on
  body[data-ovx-game], which renderTftOverlay stamps from /api/state.mode_key.
  The audit page's /api/state is empty, so it stamped "lol" over the tft
  data-mode and the audit painted the League field instead: the 210x713 DS
  fight-model pane w-ovds and the League CALL card w-call, and no TFT widget
  at all - a field no live TFT overlay ever shows (measured on a headless
  render of both fixtures). main.js now feeds renderTftOverlay a state built
  from the TFT fixture (mode_key "tft" + the fixture's coach / liveclient) on
  landing, and on every state tick while the mock is up.

Drive path: /?ui_mock=1&mode=<tft|tft_live>&overlay=1 with an empty
/api/state, at the 1080p design viewport and at 2560x1440 with ovscale=1.333
(the pseudo-screen scale, docs/UI_CAPTURE_RECIPES.md). The live-payload half
of the N9 contract is test_overlay_tft_view.py.
"""
import json
import sys

import pytest

from tests.snapshot_panels import _webfont_stub
from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_overlay_tft_view import _VISIBLE_WIDGETS_JS

# The field a live TFT overlay shows with no opponent rows (the lobby widget
# is data-gated), per test_overlay_tft_view.py. s182 S4: the ui_mock page also
# paints the Comp Book card (w-tft-planner) from web/data/ui_mock/tft_compbook.json.
_TFT_FIELD = {"w-launcher", "w-tft-hud", "w-tft-board", "w-tft-planner"}

# League panes the TFT field must not paint.
_LEAGUE_PANES = (
    "#am-pane-ovds",
    "#view-active-match .am-pane-call",
    "#view-active-match .am-pane-build",
)

# League-only text, plus the SR leftovers the real TFT payload carries.
_LOL_ONLY = (
    "DS engine ranks",
    "WARDS",
    "MIA",
    "waiting for live data",
    "FAIR FIGHT",
)

# Vitals cell text per fixture. tft = the no-feed placeholder (empty coach);
# tft_live = the HUD read at round 4-2 (active_match_tft_live.json note). The
# fixture carries no standing / players_alive, so PLACE and ALIVE stay "-".
_VITALS = {
    "tft": {"hp": "-", "place": "-", "alive": "-",
            "stage": "-", "level": "-", "gold": "-"},
    "tft_live": {"hp": "100", "place": "-", "alive": "-",
                 "stage": "4-2", "level": "8", "gold": "57"},
}

# (viewport, extra query) - the 1080p design field and the 1440p pseudo-screen.
_SCALES = {
    "1080p": ({"width": 1920, "height": 1080}, ""),
    "1440p": ({"width": 2560, "height": 1440}, "&ovscale=1.333"),
}

_WAIT_TFT_FIELD = (
    "() => { const h = document.getElementById('ovt-hud');"
    " return !!h && !h.hidden && h.classList.contains('ovx-widget')"
    " && document.body.classList.contains('ovx-ready')"
    " && document.body.dataset.ovxGame === 'tft'; }"
)

# S144-U-1026: the Comp Book card is the last TFT widget up. Its book is a fetch
# of its own, and a ResizeObserver then fits its names to the slot in the frame
# that first draws it (overlay_tft_comps.js _watchFit). A read between the two
# gets no card, or one 11 to 14 px too tall; neither is ever drawn. Two frames
# after the card is shown, that frame is over.
_CARD_SHOWN = (
    "() => { const w = document.getElementById('ovt-planner');"
    " const c = w && w.querySelector('.ovc-card');"
    " return !!c && !w.hidden && !c.hidden; }"
)
_TWO_FRAMES = (
    "() => new Promise((r) =>"
    " requestAnimationFrame(() => requestAnimationFrame(() => r(true))))"
)


def wait_comp_book_fitted(page) -> None:
    """Return once the Comp Book pick card is shown and fitted to its slot."""
    page.wait_for_function(_CARD_SHOWN, timeout=10_000)
    page.evaluate("() => document.fonts.ready.then(() => true)")
    page.evaluate(_TWO_FRAMES)


_VITALS_JS = """() => Object.fromEntries(Array.from(
  document.querySelectorAll('#ovt-hud .ovt-cell[data-k]')).map(c =>
  [c.dataset.k, c.querySelector('.ovt-val').textContent]))"""


def _open(pw_browser, mock_server, mode: str, scale: str = "1080p",
          health: list | None = None, states: list | None = None,
          init: str | None = None):
    viewport, extra = _SCALES[scale]
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport=viewport)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    if init is not None:
        page.add_init_script(init)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    if health is not None:
        # A no-game box's health.json: mode client, no mode flags. Carrying
        # rc_version makes the footer version check (main.js fetchRcVersion)
        # fetch it once only, so every later /api/health is the HTTP
        # fallback poll's, the one that hands it to onHealth.
        def _health(route):
            health.append(route.request.url)
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps({"rc_version": "test", "mode": "client",
                                 "alive": True, "has_game": False}),
            )
        page.route("**/api/health", _health)
    if states is not None:
        # The empty no-game /api/state, counted: each one reaches
        # renderTftOverlay through the HTTP fallback site in main.js.
        def _state(route):
            states.append(route.request.url)
            route.fulfill(status=200, content_type="application/json",
                          body="{}")
        page.route("**/api/state", _state)
    page.goto(
        mock_server.url + f"/?ui_mock=1&mode={mode}&overlay=1{extra}",
        wait_until="domcontentloaded",
        timeout=15_000,
    )
    page.wait_for_function(
        "(document.getElementById('am-sub')?.dataset.amState || '')"
        " === 'live'",
        timeout=10_000,
    )
    page.wait_for_function(_WAIT_TFT_FIELD, timeout=10_000)
    wait_comp_book_fitted(page)
    return ctx, page, errors


# s182 C4c (verifier finding 5a): the served coach advice of the tft_round row
# (bare item name included) must reach no painted node of the overlay page
# EXCEPT the Comp Book card, whose carry items legitimately name "Void Staff"
# (R1). The scan reads the whole page with only the card taken out of layout
# (the overlay card .ovc-root and the dashboard card section.tft-compbook).
_ROUND_ADVICE = ("roll 50g", "Tanks wide", "Void Staff", "Rakan2 A1", "pivot to",
                 "HP>78 safe", "Bramble on Diana")
_COMPBOOK_CARDS = ".ovc-root, section.tft-compbook"
_TEXT_OUTSIDE_JS = (
    "(skipSel) => { const skip = Array.from(document.querySelectorAll(skipSel));"
    " const prev = skip.map(e => e.style.display);"
    " skip.forEach(e => { e.style.display = 'none'; });"
    " try { return document.body.innerText; }"
    " finally { skip.forEach((e, i) => { e.style.display = prev[i]; }); } }"
)
_PLANT_JS = (
    "([where, text]) => { const host = where === 'card'"
    " ? document.querySelector('.ovc-root') : document.getElementById('ovt-board');"
    " if (!host) return false;"
    " const d = document.createElement('div'); d.className = 'c4c-plant';"
    " d.textContent = text; host.appendChild(d); return true; }"
)


def _text_outside_card(page) -> str:
    return page.evaluate(_TEXT_OUTSIDE_JS, _COMPBOOK_CARDS)


def _league_panes_painted(page) -> list[str]:
    return [sel for sel in _LEAGUE_PANES if page.locator(sel).is_visible()]


@pytest.mark.parametrize("mode", ["tft", "tft_live"])
def test_tft_overlay_mock_paints_the_live_tft_field(
    mode, mock_server, pw_browser
):
    """STRUCTURE + ASCII: the audit page paints the TFT widget set a live TFT
    overlay shows, with the fixture's vitals, and none of the League panes."""
    ctx, page, errors = _open(pw_browser, mock_server, mode)
    try:
        assert page.evaluate("document.body.dataset.shell") == "overlay"
        assert page.evaluate("document.body.dataset.view") == "active-match"
        assert page.evaluate("document.body.dataset.mode") == "tft"
        assert page.evaluate("document.body.dataset.ovxGame") == "tft"
        visible = page.evaluate(_VISIBLE_WIDGETS_JS)
        assert set(visible) == _TFT_FIELD, sorted(visible)
        assert _league_panes_painted(page) == []
        assert page.evaluate(_VITALS_JS) == _VITALS[mode]
        assert page.eval_on_selector("#ovt-lobby", "e => e.hidden"), (
            "lobby is data-gated and the fixture has no opponent rows"
        )
        assert page.eval_on_selector(
            "#ovt-hud", "e => getComputedStyle(e).position") == "fixed"
        painted = page.evaluate(
            "() => ['ovt-hud', 'ovt-board'].map(i =>"
            " document.getElementById(i).innerText).join(' ')"
        )
        assert all(ord(c) < 128 for c in painted), painted
        for needle in _LOL_ONLY:
            assert needle not in painted, (
                f"League text {needle!r} on the TFT overlay field ({mode})"
            )
        assert page.evaluate(
            "document.documentElement.scrollWidth"
            " <= document.documentElement.clientWidth"
        ), f"horizontal overflow in the TFT overlay ({mode})"
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [{mode}]: {errors[:3]}"


@pytest.mark.parametrize("scale", sorted(_SCALES))
def test_tft_overlay_mock_states_share_one_geometry(
    scale, mock_server, pw_browser
):
    """NO-REFLOW: the TFT widgets sit in the same boxes whether the feed is
    absent (tft) or present (tft_live), so the feed landing changes text only."""
    boxes = {}
    for mode in ("tft", "tft_live"):
        ctx, page, errors = _open(pw_browser, mock_server, mode, scale)
        try:
            boxes[mode] = {k: [round(v) for v in r] for k, r in
                           page.evaluate(_VISIBLE_WIDGETS_JS).items()}
        finally:
            page.close()
            ctx.close()
        assert not errors, f"JS errors [{mode} {scale}]: {errors[:3]}"
    assert set(boxes["tft"]) == _TFT_FIELD, boxes
    assert all(r[2] > r[0] and r[3] > r[1] for r in boxes["tft"].values())
    assert boxes["tft"] == boxes["tft_live"], json.dumps(boxes)


# S144-U-1026: the Comp Book fetch answered 600 ms late, so the card is shown
# long after the vitals are. Without the opener's own wait that gap is a few
# ms wide, which is why the geometry test above was red on about half its runs.
_LATE_BOOK = """(() => {
  const real = window.fetch;
  window.fetch = (url, ...rest) => String(url).includes('tft_compbook.json')
    ? new Promise((ok) => setTimeout(ok, 600)).then(() => real(url, ...rest))
    : real(url, ...rest);
})()"""


@pytest.mark.parametrize("scale", sorted(_SCALES))
def test_the_opener_returns_a_shown_and_fitted_comp_book_card(
    scale, mock_server, pw_browser
):
    """S144-U-1026: a card that lands late is still read shown and fitted."""
    ctx, page, errors = _open(pw_browser, mock_server, "tft", scale, init=_LATE_BOOK)
    try:
        assert set(page.evaluate(_VISIBLE_WIDGETS_JS)) == _TFT_FIELD
        m = page.evaluate(
            "(sel) => { const w = document.querySelector(sel);"
            " return { over: w.scrollHeight - w.clientHeight,"
            "          cut: w.querySelectorAll('.ovc-cut:not([hidden])').length }; }",
            _PLANNER)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    # cut >= 1: this comp has more names than the slot holds in the stub font,
    # so an unfitted card would run over - the check cannot pass idle
    assert m["over"] <= 0, m
    assert m["cut"] >= 1, m


def test_tft_overlay_round_feed_paints_the_lobby_widget(mock_server, pw_browser):
    """RM-944: ?mode=tft_round (a verbatim recorded row of the S134
    standalone-client shape) is the one fixture with opponent rows, so it is
    the only audit path that shows the data-gated lobby widget and a filled
    board. The served coach advice strings must not reach the field (B4)."""
    ctx, page, errors = _open(pw_browser, mock_server, "tft_round")
    try:
        page.wait_for_function(
            "() => { const l = document.getElementById('ovt-lobby');"
            " return !!l && !l.hidden; }",
            timeout=10_000,
        )
        visible = page.evaluate(_VISIBLE_WIDGETS_JS)
        assert set(visible) == _TFT_FIELD | {"w-tft-lobby"}, sorted(visible)
        assert _league_panes_painted(page) == []
        assert page.evaluate(_VITALS_JS) == {
            "hp": "78", "place": "#5", "alive": "8",
            "stage": "3-5", "level": "7", "gold": "21",
        }
        painted = page.evaluate(
            "() => ['ovt-hud', 'ovt-board', 'ovt-lobby'].map(i =>"
            " document.getElementById(i).innerText).join(' ')"
        )
        assert all(ord(c) < 128 for c in painted), painted
        for unit in ("Yunara", "Rakan", "Fiddlesticks"):
            assert unit in painted, f"board unit {unit!r} missing"
        outside = _text_outside_card(page)
        assert "Yunara" in outside, "the scoped scan lost the field"
        for needle in _LOL_ONLY + _ROUND_ADVICE:
            assert needle not in painted, (
                f"{needle!r} on the TFT overlay field (tft_round)"
            )
        for needle in _ROUND_ADVICE:
            assert needle not in outside, (
                f"{needle!r} painted on the overlay page outside the Comp Book card"
            )
        assert page.evaluate(
            "document.documentElement.scrollWidth"
            " <= document.documentElement.clientWidth"
        ), "horizontal overflow in the TFT overlay (tft_round)"
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [tft_round]: {errors[:3]}"


def test_tft_overlay_mock_field_survives_health_and_state_polls(
    mock_server, pw_browser
):
    """The audit page has no game behind it: the HTTP fallback poll's
    /api/health reports "client" (the RM-897 downgrade, held by onHealth) and
    its /api/state carries no mode_key, which re-stamped data-ovx-game "lol"
    on every tick before RM-941. Wait until both polls have run after the
    fixture landed, then re-assert the TFT field."""
    health: list[str] = []
    states: list[str] = []
    ctx, page, errors = _open(pw_browser, mock_server, "tft_live",
                              health=health, states=states)
    try:
        landed_states = len(states)
        # One /api/health is the version check's; any second one is the
        # fallback poll's, and the fixture had already landed by then.
        for _ in range(80):
            if len(health) >= 2 and len(states) > landed_states:
                break
            page.wait_for_timeout(250)
        assert len(health) >= 2, f"no fallback /api/health poll: {health}"
        assert len(states) > landed_states, f"no later /api/state: {states}"
        # Both handlers run after the response body is parsed; let them settle.
        page.wait_for_timeout(500)
        assert page.evaluate("document.body.dataset.mode") == "tft"
        assert page.evaluate("document.body.dataset.ovxGame") == "tft"
        assert set(page.evaluate(_VISIBLE_WIDGETS_JS)) == _TFT_FIELD
        assert _league_panes_painted(page) == []
        assert page.evaluate(_VITALS_JS) == _VITALS["tft_live"]
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


_HEAD_JS = """() => ['ovt-hud', 'ovt-board', 'ovt-lobby'].map(i => {
  const el = document.getElementById(i);
  const head = el.querySelector('.ovt-head');
  const t = head.querySelector('.ovt-time');
  const hr = el.querySelector(':scope > .ovx-handle').getBoundingClientRect();
  const tr = t.getBoundingClientRect();
  const wr = el.getBoundingClientRect();
  const cs = getComputedStyle(t);
  return {
    id: i,
    text: t.textContent,
    times: head.querySelectorAll('.ovt-time').length,
    overflow: head.scrollWidth - head.clientWidth,
    covered: Math.min(hr.right, tr.right) - Math.max(hr.left, tr.left) > 0.5
      && Math.min(hr.bottom, tr.bottom) - Math.max(hr.top, tr.top) > 0.5,
    inside: tr.left >= wr.left - 0.5 && tr.right <= wr.right + 0.5,
    size: parseFloat(cs.fontSize),
    visible: tr.width > 0 && tr.height > 0 && cs.visibility !== 'hidden',
    height: head.getBoundingClientRect().height,
  };
})"""


@pytest.mark.parametrize("scale", ["1080p", "1440p"])
def test_tft_overlay_round_feed_heads_carry_the_as_of(scale, mock_server, pw_browser):
    """RM-953: the board, HP and lobby of the standalone client come from
    its per-round file, rewritten at combat start and on eliminations only.
    The dashboard reads
    "as of 17:27" for this recorded row; the overlay painted the same rows
    under the 18:06 game clock with no age. The board head now reads its count
    plus the as-of, the lobby head carries the as-of, and the vitals clock
    stays the game clock. Each head fits its widget and clears the drag
    handle at the design field and at the pseudo-screen scale."""
    ctx, page, errors = _open(pw_browser, mock_server, "tft_round", scale)
    try:
        page.wait_for_function(
            "() => { const l = document.getElementById('ovt-lobby');"
            " return !!l && !l.hidden"
            " && (l.querySelector('.ovt-time')?.textContent || '') !== ''; }",
            timeout=10_000,
        )
        heads = {h["id"]: h for h in page.evaluate(_HEAD_JS)}
        assert heads["ovt-hud"]["text"] == "18:06"
        assert heads["ovt-board"]["text"] == "7/7 - as of 17:27"
        assert heads["ovt-lobby"]["text"] == "as of 17:27"
        for i, h in heads.items():
            assert h["times"] == 1, f"{i}: one right-aligned head slot"
            assert h["visible"], f"{i}: head clock not painted: {h}"
            assert h["overflow"] <= 0, f"{i}: head row overflows by {h['overflow']}px"
            assert not h["covered"], f"{i}: drag handle covers the head text"
            assert h["inside"], f"{i}: head text leaves the widget: {h}"
        # one type size for every head slot (the injected .ovt-time rule)
        assert len({h["size"] for h in heads.values()}) == 1, heads
        assert len({h["height"] for h in heads.values()}) == 1, heads
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [tft_round {scale}]: {errors[:3]}"


def test_tft_overlay_lobby_head_holds_its_height_without_an_as_of(
    mock_server, pw_browser
):
    """RM-953 audit MUST-FIX (no reflow on data absence): a lobby whose
    payload carries no round-file age (the real tft_overlay_feed row) keeps
    the head height it has with the age. Measured before the fix: 18px empty,
    21px with "as of 17:27", so the field shifted 3px whenever the age landed
    or cleared. The empty slot reads "-", like the vitals clock and the
    board count when they are unknown (a no-break space would hold the box
    too, but every painted byte on this field is ASCII)."""
    from tests.snapshot_panels.test_overlay_tft_view import (
        _fixture,
        _open as _open_live,
        _wait_tft,
    )

    ctx, page, errors = _open_live(pw_browser, mock_server, _fixture("tft_overlay_feed"))
    try:
        _wait_tft(page)
        page.wait_for_function(
            "() => !document.getElementById('ovt-lobby').hidden", timeout=10_000)
        heads = {h["id"]: h for h in page.evaluate(_HEAD_JS)}
        assert heads["ovt-lobby"]["text"] == "-", heads["ovt-lobby"]
        assert heads["ovt-board"]["text"] == "9/9", "no age, no suffix"
        assert heads["ovt-lobby"]["height"] == heads["ovt-hud"]["height"], heads
        assert heads["ovt-lobby"]["overflow"] <= 0
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [tft_overlay_feed]: {errors[:3]}"


def _open_round(pw_browser, mock_server):
    ctx, page, errors = _open(pw_browser, mock_server, "tft_round")
    page.wait_for_function(
        "() => { const l = document.getElementById('ovt-lobby');"
        " return !!l && !l.hidden && !!document.querySelector('.ovc-root'); }",
        timeout=10_000,
    )
    return ctx, page, errors


def test_overlay_advice_scan_catches_advice_planted_outside_the_card(
    mock_server, pw_browser
):
    """POSITIVE control (s182 C4c): advice painted on the field outside the
    Comp Book card fails the scoped scan, reworded forms included."""
    ctx, page, errors = _open_round(pw_browser, mock_server)
    try:
        for text in ("AP carry item (Void Staff/Rabadon)", "Void Staff, Rabadon"):
            page.evaluate(
                "() => document.querySelectorAll('.c4c-plant').forEach(e => e.remove())"
            )
            assert page.evaluate(_PLANT_JS, ["board", text]) is True
            outside = _text_outside_card(page)
            assert any(n in outside for n in _ROUND_ADVICE), (
                f"planted advice {text!r} escaped the overlay scan"
            )
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [tft_round]: {errors[:3]}"


def test_overlay_advice_scan_ignores_the_item_name_inside_the_card(
    mock_server, pw_browser
):
    """NEGATIVE control (s182 C4c): the item name inside the Comp Book card is
    its own carry item and passes; a whole-page read does see it."""
    ctx, page, errors = _open_round(pw_browser, mock_server)
    try:
        assert page.evaluate(_PLANT_JS, ["card", "Void Staff"]) is True
        assert "Void Staff" in page.evaluate("document.body.innerText")
        outside = _text_outside_card(page)
        assert "Void Staff" not in outside
        assert "Yunara" in outside, "the scoped scan lost the field"
        assert page.evaluate(
            "getComputedStyle(document.querySelector('.ovc-root')).display"
        ) != "none", "the scan must restore the card"
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [tft_round]: {errors[:3]}"


# s182 C5 (audit M1 + M2): a worst-case Comp Book - a 2-line-length label, 9 of
# the longest unit names on the late board and the longest item names - must
# still fit the planner slot without clipping, and its payload text (unit names,
# carry items, trait targets) must read at >= 13px. The old card clipped ~13-20px
# at 11px; this pins the fix.
_WORST_BOOK = {
    "ok": True, "status": "ready", "set_id": 19, "live": False, "frozen": False,
    "book": {
        "set_id": 19, "version": "c5worst001",
        "selected_comp_id": "c5-worst",
        "comps": (
            [{
                "comp_id": "c5-worst", "origin": "operator", "source_label": "PINNED",
                "label": "Arcanist Bodyguard Sniper Reroll Line XX",
                "inferred": True,
                "sample": {"games": 7, "avg_placement": 3.2, "insufficient": False},
                "units": {f"DA_WC_{i}": {"name": n, "cost": 5} for i, n in enumerate(
                    ["Gwen Prestige", "Fiddlesticks", "Tahm Kench", "Miss Fortune",
                     "Twisted Fate", "Xin Zhao", "Nunu Willump", "Aurelion Sol",
                     "Renata Glasc"])},
                "boards": {"early": [f"DA_WC_{i}" for i in range(4)],
                           "mid": [f"DA_WC_{i}" for i in range(6)],
                           "late": [f"DA_WC_{i}" for i in range(9)]},
                "carry": {"unit_api": "DA_WC_7", "name": "Aurelion Sol", "cost": 5,
                          "item_names": ["Gargoyle Stoneplate", "Guinsoo's Rageblade",
                                         "Rabadon's Deathcap"],
                          "items": ["a", "b", "c"], "items_source": "computed",
                          "item_sources": ["computed", "computed", "computed"]},
                "trait_targets": [{"trait": "Arcanist", "count": 4},
                                  {"trait": "Bodyguard", "count": 2},
                                  {"trait": "Sniper", "count": 2}],
            }]
            + [{"comp_id": f"c5-f{i}", "origin": "solver", "source_label": "UNTESTED",
                "label": f"Filler comp {i}", "units": {}, "boards": {},
                "carry": {"unit_api": "x"}, "trait_targets": []}
               for i in range(11)]
        ),
    },
}

_PLANNER = ".ovx-widget[data-ovx-id='w-tft-planner']"
_FIT_JS = (
    "(sel) => { const w = document.querySelector(sel);"
    " const px = (q) => Array.from(document.querySelectorAll(q))"
    "   .map(e => parseFloat(getComputedStyle(e).fontSize));"
    " const names = px('.ovc-stage-names'), items = px('.ovc-item'), tr = px('.ovc-traits');"
    " return { clip: w.scrollHeight - w.clientHeight,"
    "   minName: names.length ? Math.min(...names) : null,"
    "   minItem: items.length ? Math.min(...items) : null,"
    "   minTrait: tr.length ? Math.min(...tr) : null }; }"
)


# S144-U-837: the worst case has TWO badge rows. PINNED + INFERRED keeps the
# sample beside its badges; OWN-HISTORY + INFERRED on a thin sample ("only 2
# games") has no room there, so .ovc-id wraps the sample WHOLE to its own line
# (S144-U-835) and that line is the card's tallest form.
_WORST_SOURCES = {
    "pinned": {"origin": "operator", "source_label": "PINNED",
               "sample": {"games": 7, "avg_placement": 3.2, "insufficient": False}},
    "own_thin": {"origin": "own", "source_label": "OWN-HISTORY",
                 "sample": {"games": 2, "avg_placement": 4.5, "insufficient": True}},
}
assert len(_WORST_SOURCES) == 2


def _worst_book(src: str) -> dict:
    book = json.loads(json.dumps(_WORST_BOOK))
    book["book"]["comps"][0].update(json.loads(json.dumps(_WORST_SOURCES[src])))
    return book


# RM-2212: the hosted Linux runner draws the stub's 13 px text at whole 7 px
# advances, where Windows draws 6.37. The "*calc" key then dropped under the
# last carry item, the card grew 15 px and the slot clipped 5 (CI run
# 50034256033; CI's driver and Chromium 159 do not clip on Windows). 538 units is 6.99 px at 13 px: on Windows it gives the runner's
# widths (measured on the old CSS: the same clip of 5 in the same two cases).
# 560 units is 4 percent wider again, the slack this card keeps. Off Windows
# the host's own advance already rounds up, so the face is left alone.
_ADVANCES = {"host": None, "linux7px": 538, "wider": 560}


@pytest.mark.parametrize("face", sorted(_ADVANCES))
@pytest.mark.parametrize("src", sorted(_WORST_SOURCES))
def test_overlay_comp_card_fits_the_slot_on_a_wider_face(
        src, face, mock_server, pw_browser, monkeypatch):
    """RM-2212: the PASSIVE card keeps real slack for wider text."""
    if _ADVANCES[face] and sys.platform == "win32":
        monkeypatch.setattr(_webfont_stub, "ADVANCE", _ADVANCES[face])
    test_overlay_comp_card_fits_the_slot_and_reads_at_13px(
        False, src, mock_server, pw_browser)


@pytest.mark.parametrize("src", sorted(_WORST_SOURCES))
@pytest.mark.parametrize("active", [False, True])
def test_overlay_comp_card_fits_the_slot_and_reads_at_13px(active, src, mock_server, pw_browser):
    """M1 + M2 measured: the planner widget never clips (scrollHeight <=
    clientHeight) and every unit name / item / trait target reads at >= 13px,
    PASSIVE and ACTIVE, on the worst case the model allows."""
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 1080})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    mock_server._store["data"] = {}
    page.route(
        "**/data/ui_mock/tft_compbook.json",
        lambda route: route.fulfill(status=200, content_type="application/json",
                                    body=json.dumps(_worst_book(src))),
    )
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=tft&overlay=1",
                  wait_until="domcontentloaded", timeout=15_000)
        if active:
            page.evaluate("() => document.documentElement.classList.add('rc-shell-active')")
        page.wait_for_function(_WAIT_TFT_FIELD, timeout=10_000)
        page.wait_for_function(
            "(sel) => { const w = document.querySelector(sel);"
            " return !!w && !w.hidden && w.querySelector('.ovc-root'); }",
            arg=_PLANNER, timeout=10_000)
        page.evaluate("() => document.fonts.ready.then(() => true)")
        page.wait_for_timeout(120)
        m = page.evaluate(_FIT_JS, _PLANNER)
        assert m["clip"] <= 0, f"the planner clips by {m['clip']}px (active={active}): {m}"
        for key in ("minName", "minItem", "minTrait"):
            if m[key] is not None:
                assert m[key] >= 13, f"{key} is {m[key]}px, under the 13px floor (active={active})"
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors (active={active}): {errors[:3]}"
