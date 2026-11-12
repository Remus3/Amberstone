"""
tests/snapshot_panels/test_champ_select_pickban_keyboard.py
The champ select PICK / BAN recommendation cells are keyboard controls
(s144 lane uiux, S144-U-320).

MEASURED headless before the fix (/?ui_mock=1&mode=sr#champ-select,
1920x920, the champ_select_sr fixture plus a synthetic pickban-recs
payload): every clickable .csv-pb168-pick / .csv-pb168-ban cell was a bare
<div> - tabIndex -1, no role, no key handler, no :focus-visible rule - so
setting a pick or ban intent (the set_pick_intent / set_ban_intent LCU
command the click fires) was mouse-only. _csvRenderPickBan also rebuilds
both rows through innerHTML on every champ select render, so a focused
cell would be thrown to <body> by the next repaint (lane doc section 6,
trap 2).

Contract pinned here:
  - a clickable cell (a real champId, and for picks only outside a ban
    round) is role=button, tabindex=0, aria-pressed=false until chosen,
    and names its action ("Pick <name>" / "Ban <name>");
  - an inert cell (a padded slot, champId 0, or a pick during a ban round)
    is not a control: no role, no tabindex, never reached by Tab;
  - Tab walks the clickable pick cells in row order;
  - Enter on a focused pick and Space on a focused ban send the same LCU
    command as the click, mark the cell chosen (is-selected and
    aria-pressed=true) and clear the others in its row; a held key does
    not re-send;
  - a keyboard-focused cell draws the one system ring INSET (the RM-971 /
    RM-1137 chooser precedent - the cell clips its own overflow), and a
    chosen cell keeps its pick / ban ring under it, an inset 4 px ring
    since S144-U-339 (an outer ring was cut by the card body's clip);
  - focus survives a champ select repaint (same champion, new node), and
    a repaint never steals focus that was elsewhere.
"""

import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_champ_select_pickban_display_names import (
    _NO_MOTION,
    _fixture,
    _recs,
)

_PICK = "#csv-picks-target .csv-pb168-pick"
_BAN = "#csv-pickban-body .csv-pb168-ban"

# The payload has landed once the first served ban (KogMaw, 96) is drawn;
# before that the ban row shows the role placeholders.
_READY = (
    "() => document.querySelectorAll("
    "'#csv-picks-target .csv-pb168-pick').length === 4"
    " && !!document.querySelector("
    "'#csv-pickban-body .csv-pb168-ban[data-ban-id=\"96\"]')"
)

_CELLS = r"""(sel) => [...document.querySelectorAll(sel)].map((c) => ({
  id: c.dataset.pickId || c.dataset.banId || null,
  role: c.getAttribute('role'),
  tab: c.tabIndex,
  pressed: c.getAttribute('aria-pressed'),
  label: c.getAttribute('aria-label'),
  clickable: c.classList.contains('is-clickable'),
  selected: c.classList.contains('is-selected'),
}))"""

_INSET_RING = """() => {
  const probe = document.createElement('div');
  probe.style.boxShadow = 'inset var(--focus-ring)';
  document.body.appendChild(probe);
  const ring = getComputedStyle(probe).boxShadow;
  probe.remove();
  return ring;
}"""

_ACTIVE = """() => {
  const a = document.activeElement;
  if (!a || a === document.body) return {tag: 'BODY'};
  const cs = getComputedStyle(a);
  return {tag: a.tagName, pick: a.dataset.pickId || null,
          ban: a.dataset.banId || null,
          visible: a.matches(':focus-visible'), shadow: cs.boxShadow,
          outline: cs.outlineStyle,
          marked: a.dataset.preRepaint === '1'};
}"""

# A real repaint: mark the live cells, fire the champ select re-render
# trigger (the lol-descriptions land clears the section sig and schedules
# one rAF render, which rebuilds both P&B rows), then wait until the cell
# under `sel` is a NEW node.
_REPAINT = """async (sel) => {
  const old = document.querySelector(sel);
  document.querySelectorAll('.csv-pb168-cell').forEach(
    (c) => { c.dataset.preRepaint = '1'; });
  document.dispatchEvent(new Event('rc:lol-descriptions-ready'));
  const t0 = performance.now();
  while (performance.now() - t0 < 5000) {
    await new Promise((r) => requestAnimationFrame(r));
    const now = document.querySelector(sel);
    if (now && now !== old && !now.dataset.preRepaint) return true;
  }
  return false;
}"""


def _thin_recs():
    """Two real picks, three real bans, no last-in-queue and no struggle:
    pick slots 3 - 4 and the struggle ban are padded (champId 0)."""
    doc = _recs()
    doc["performance_picks"] = doc["performance_picks"][:2]
    doc["last_in_queue"] = None
    doc["struggle_ban"] = None
    return doc


def _open(mock_server, pw_browser, recs=None, ban_round=False):
    body = json.dumps(recs if recs is not None else _recs())
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_NO_MOTION)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    sent: list[dict] = []

    def _cmd(route):
        # Only the intent commands; the page also syncs item sets here.
        try:
            doc = json.loads(route.request.post_data or "{}")
        except ValueError:
            doc = {"raw": route.request.post_data}
        if doc.get("cmd") in ("set_pick_intent", "set_ban_intent", None):
            sent.append(doc)
        route.fulfill(status=200, body='{"ok": true}', content_type="application/json")

    doc = _fixture()
    if ban_round:
        doc["champ_select"]["active_round"] = {"type": "ban", "cell_ids": [2]}
    page.route(
        "**/data/ui_mock/champ_select_sr.json*",
        lambda r: r.fulfill(status=200, body=json.dumps(doc), content_type="application/json"),
    )
    page.route(
        "**/api/champ-select/pickban-recs*", lambda r: r.fulfill(status=200, body=body, content_type="application/json")
    )
    page.route("**/api/lcu-cmd*", _cmd)
    page.route("**/api/minimap-crop*", lambda r: r.fulfill(status=404, body=""))
    page.goto(mock_server.url + "/?ui_mock=1&mode=sr#champ-select", wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(_READY, timeout=12_000)
    page.wait_for_timeout(300)
    return ctx, page, errors, sent


def _focus(page, sel):
    # A real key press first, so a programmatic focus matches
    # :focus-visible the way it does after Tab.
    page.keyboard.press("Shift")
    page.evaluate("(s) => document.querySelector(s).focus()", sel)


def _close(ctx, page, errors):
    try:
        assert not errors, f"JS errors: {errors[:3]}"
    finally:
        page.close()
        ctx.close()


def test_clickable_cells_are_named_buttons(mock_server, pw_browser):
    ctx, page, errors, _ = _open(mock_server, pw_browser)
    try:
        picks = page.evaluate(_CELLS, _PICK)
        bans = page.evaluate(_CELLS, _BAN)
        names = page.evaluate(
            "(s) => [...document.querySelectorAll(s)].map((c) => c.querySelector('.csv-pb168-name').textContent)",
            _PICK + ", " + _BAN,
        )
    finally:
        _close(ctx, page, errors)
    cells = picks + bans
    assert len(picks) == 4 and len(bans) == 4, (picks, bans)
    assert all(c["clickable"] for c in cells), cells
    for c in cells:
        assert c["role"] == "button", c
        assert c["tab"] == 0, c
        assert c["pressed"] == "false", c
    assert [c["label"] for c in picks] == [f"Pick {n}" for n in names[:4]]
    assert [c["label"] for c in bans] == [f"Ban {n}" for n in names[4:]]


def test_padded_cells_are_not_controls(mock_server, pw_browser):
    ctx, page, errors, _ = _open(mock_server, pw_browser, recs=_thin_recs())
    try:
        picks = page.evaluate(_CELLS, _PICK)
        bans = page.evaluate(_CELLS, _BAN)
    finally:
        _close(ctx, page, errors)
    assert [c["clickable"] for c in picks] == [True, True, False, False]
    assert [c["clickable"] for c in bans] == [True, True, True, False]
    inert = picks[2:] + bans[3:]
    for c in inert:
        assert c["role"] is None and c["tab"] == -1, c
        assert c["pressed"] is None and c["label"] is None, c
    for c in picks[:2] + bans[:3]:
        assert c["role"] == "button" and c["tab"] == 0, c


def test_picks_in_a_ban_round_are_not_controls(mock_server, pw_browser):
    ctx, page, errors, _ = _open(mock_server, pw_browser, ban_round=True)
    try:
        picks = page.evaluate(_CELLS, _PICK)
        bans = page.evaluate(_CELLS, _BAN)
    finally:
        _close(ctx, page, errors)
    assert picks and all(not c["clickable"] and c["role"] is None and c["tab"] == -1 for c in picks), picks
    assert all(c["role"] == "button" and c["tab"] == 0 for c in bans), bans


def test_tab_walks_the_pick_row_in_order(mock_server, pw_browser):
    ctx, page, errors, _ = _open(mock_server, pw_browser)
    try:
        ids = [c["id"] for c in page.evaluate(_CELLS, _PICK)]
        _focus(page, _PICK)
        seen = [page.evaluate(_ACTIVE)["pick"]]
        for _ in range(3):
            page.keyboard.press("Tab")
            seen.append(page.evaluate(_ACTIVE)["pick"])
    finally:
        _close(ctx, page, errors)
    assert seen == ids, (seen, ids)


# The fixture is a pick round, where the BAN row is collapsed (RC2 E4,
# display: none) and so out of reach; the ban cases run in a ban round,
# where the PICK cells are inert instead.
_KINDS = {
    "pick": (_PICK, False, "set_pick_intent"),
    "ban": (_BAN, True, "set_ban_intent"),
}


@pytest.mark.parametrize(
    "kind,key",
    [("pick", "Enter"), ("pick", " "), ("ban", "Enter"), ("ban", " ")],
    ids=["pick-enter", "pick-space", "ban-enter", "ban-space"],
)
def test_enter_and_space_choose_like_a_click(kind, key, mock_server, pw_browser):
    sel, ban_round, cmd = _KINDS[kind]
    ctx, page, errors, sent = _open(mock_server, pw_browser, ban_round=ban_round)
    try:
        ids = [c["id"] for c in page.evaluate(_CELLS, sel)]
        _focus(page, f"{sel}:nth-child(2)")
        page.keyboard.press(key)
        page.wait_for_timeout(200)
        cells = page.evaluate(_CELLS, sel)
        active = page.evaluate(_ACTIVE)
        scroll = page.evaluate("window.scrollY")
    finally:
        _close(ctx, page, errors)
    assert sent == [{"cmd": cmd, "championId": int(ids[1])}], sent
    assert [c["selected"] for c in cells] == [False, True, False, False]
    assert [c["pressed"] for c in cells] == ["false", "true", "false", "false"]
    assert active[kind] == ids[1], active
    assert scroll == 0, "the key scrolled the page"


def test_a_held_key_does_not_resend(mock_server, pw_browser):
    ctx, page, errors, sent = _open(mock_server, pw_browser)
    try:
        _focus(page, _PICK)
        page.evaluate(
            "(s) => { const c = document.querySelector(s);"
            " for (const repeat of [false, true, true]) c.dispatchEvent("
            "new KeyboardEvent('keydown', {key: 'Enter', repeat,"
            " bubbles: true, cancelable: true})); }",
            _PICK,
        )
        page.wait_for_timeout(200)
    finally:
        _close(ctx, page, errors)
    assert len(sent) == 1, sent


def test_focused_cell_draws_the_inset_ring(mock_server, pw_browser):
    ctx, page, errors, _ = _open(mock_server, pw_browser, ban_round=True)
    try:
        ring = page.evaluate(_INSET_RING)
        _focus(page, _BAN)
        plain = page.evaluate(_ACTIVE)
        page.keyboard.press("Enter")
        chosen = page.evaluate(_ACTIVE)
        good = page.evaluate(
            "() => { const p = document.createElement('div');"
            " p.style.boxShadow = 'inset 0 0 0 4px var(--bad)';"
            " document.body.appendChild(p);"
            " const s = getComputedStyle(p).boxShadow; p.remove(); return s; }"
        )
    finally:
        _close(ctx, page, errors)
    assert ring.startswith("inset") or " inset" in ring, ring
    assert plain["visible"] is True, plain
    assert plain["shadow"] == ring, (plain, ring)
    assert chosen["visible"] is True, chosen
    assert chosen["shadow"] == f"{ring}, {good}", (chosen, ring, good)


@pytest.mark.parametrize("kind,nth", [("pick", 3), ("ban", 2)], ids=["pick", "ban"])
def test_focus_survives_a_repaint(kind, nth, mock_server, pw_browser):
    base, ban_round, _cmd = _KINDS[kind]
    sel = f"{base}:nth-child({nth})"
    ctx, page, errors, _ = _open(mock_server, pw_browser, ban_round=ban_round)
    try:
        _focus(page, sel)
        before = page.evaluate(_ACTIVE)
        rebuilt = page.evaluate(_REPAINT, sel)
        after = page.evaluate(_ACTIVE)
    finally:
        _close(ctx, page, errors)
    assert rebuilt, "the P&B rows never rebuilt"
    assert before["tag"] == "DIV", before
    assert after["tag"] == "DIV", after
    assert after["marked"] is False, "focus is on a stale node"
    assert (after["pick"], after["ban"]) == (before["pick"], before["ban"])


def test_a_repaint_never_steals_focus(mock_server, pw_browser):
    ctx, page, errors, _ = _open(mock_server, pw_browser)
    try:
        page.evaluate(
            "() => { const b = document.createElement('button');"
            " b.id = 'pbk-outside'; b.textContent = 'x';"
            " document.body.appendChild(b); b.focus(); }"
        )
        rebuilt = page.evaluate(_REPAINT, _PICK)
        active = page.evaluate("() => document.activeElement.id")
    finally:
        _close(ctx, page, errors)
    assert rebuilt
    assert active == "pbk-outside", active
