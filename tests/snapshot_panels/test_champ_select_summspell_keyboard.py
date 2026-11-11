"""
tests/snapshot_panels/test_champ_select_summspell_keyboard.py
The champ select summoner-spell EDIT toggle and its picker keep keyboard
focus (s144 lane uiux, S144-U-323).

MEASURED headless before the fix (/?ui_mock=1&mode=sr and &mode=aram
#champ-select, 1920x920, the champ_select_sr / champ_select_aram fixtures):
the EDIT / CLOSE toggle and the nine picker cells are real <button>s with a
:focus-visible ring, but every action rebuilds #csv-summspell-section
through innerHTML (_csvWireSummSpells rerender) and the MY PICK body is
rebuilt again on every champ select render (_csvRenderCentralPane), so:
  - Enter / Space on EDIT opened the picker and threw focus to <body>;
  - picking a spell from the keyboard sent set_summoner_spell, collapsed the
    picker and threw focus to <body>;
  - a champ select repaint threw a focused EDIT or picker cell to <body>
    (lane doc section 6, trap 2);
  - EDIT carried no aria-expanded, so its open / closed state was unnamed.

Contract pinned here, in SR and ARAM:
  - EDIT is aria-expanded false while closed; opened from the keyboard,
    focus stays on the toggle (now CLOSE, aria-expanded true,
    aria-controls naming the picker strip that is rendered), and Tab goes
    on into the picker; closing it from the keyboard keeps focus on EDIT;
  - picking a spell from the keyboard sends set_summoner_spell once,
    collapses the picker and hands focus back to EDIT;
  - Escape inside the open picker closes it without sending anything,
    hands focus back to EDIT and is consumed (Zen mode is not touched);
  - focus on EDIT or on a picker cell survives a champ select repaint (same
    control, new node); a repaint never steals focus that was elsewhere;
  - the mouse path is unchanged: a click on EDIT opens the picker.
"""

import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parents[2]
_MOCK = _ROOT / "web" / "data" / "ui_mock"

_SEC = "#view-champ-select #csv-summspell-section"
_READY = "() => !!document.querySelector('#view-champ-select #csv-summspell-section .csv-summspell-edit')"
_NO_MOTION = (
    "addEventListener('DOMContentLoaded', () => {"
    " const s = document.createElement('style');"
    " s.textContent = '*, *::before, *::after { transition: none"
    " !important; animation: none !important; }';"
    " document.head.appendChild(s); });"
)

_ACTIVE = """() => {
  const a = document.activeElement;
  if (!a || a === document.body) {
    return {tag: 'BODY', inSec: false, edit: false, spell: null, text: '',
            visible: false, marked: false};
  }
  const sec = document.querySelector('#view-champ-select #csv-summspell-section');
  const cs = getComputedStyle(a);
  return {tag: a.tagName,
          inSec: !!sec && sec.contains(a),
          edit: a.classList.contains('csv-summspell-edit'),
          spell: a.dataset.spellId || null,
          text: a.textContent.trim(),
          expanded: a.getAttribute('aria-expanded'),
          controls: a.getAttribute('aria-controls'),
          visible: a.matches(':focus-visible'),
          shadow: cs.boxShadow,
          marked: a.dataset.preRepaint === '1'};
}"""

_STATE = """() => {
  const sec = document.querySelector('#view-champ-select #csv-summspell-section');
  const edit = sec && sec.querySelector('.csv-summspell-edit');
  const strip = sec && sec.querySelector('#csv-summspell-strip');
  return {open: !!strip,
          cells: sec ? sec.querySelectorAll('.csv-summspell-cell').length : 0,
          text: edit ? edit.textContent.trim() : null,
          expanded: edit ? edit.getAttribute('aria-expanded') : null,
          controls: edit ? edit.getAttribute('aria-controls') : null,
          zen: document.body.dataset.zen || ''};
}"""

_RING = """() => {
  const p = document.createElement('div');
  p.style.boxShadow = 'var(--focus-ring)';
  document.body.appendChild(p);
  const s = getComputedStyle(p).boxShadow;
  p.remove();
  return s;
}"""

# A real repaint: mark the section's controls, fire the champ select
# re-render trigger (the lol-descriptions land clears the section sig and
# schedules one rAF render, which rebuilds the MY PICK body and the spell
# section with it), then wait until the EDIT toggle is a NEW node.
_REPAINT = """async () => {
  const q = () => document.querySelector('#view-champ-select #csv-summspell-section .csv-summspell-edit');
  const old = q();
  document.querySelectorAll('#view-champ-select #csv-summspell-section button')
    .forEach((b) => { b.dataset.preRepaint = '1'; });
  document.dispatchEvent(new Event('rc:lol-descriptions-ready'));
  const t0 = performance.now();
  while (performance.now() - t0 < 5000) {
    await new Promise((r) => requestAnimationFrame(r));
    const now = q();
    if (now && now !== old && !now.dataset.preRepaint) return true;
  }
  return false;
}"""

_MODES = ["sr", "aram"]


def _fixture(mode):
    return json.loads((_MOCK / f"champ_select_{mode}.json").read_text(encoding="utf-8"))


def _open(mock_server, pw_browser, mode, size=(1920, 920)):
    body = json.dumps(_fixture(mode))
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": size[0], "height": size[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_NO_MOTION)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    sent: list[dict] = []

    def _cmd(route):
        # Only the spell sets; the page also syncs item sets here.
        try:
            req = json.loads(route.request.post_data or "{}")
        except ValueError:
            req = {"raw": route.request.post_data}
        if req.get("cmd") == "set_summoner_spell":
            sent.append(req)
        route.fulfill(status=200, body='{"ok": true}', content_type="application/json")

    page.route(
        f"**/data/ui_mock/champ_select_{mode}.json*",
        lambda r: r.fulfill(status=200, body=body, content_type="application/json"),
    )
    page.route("**/api/lcu-cmd*", _cmd)
    page.route("**/api/minimap-crop*", lambda r: r.fulfill(status=404, body=""))
    page.goto(
        mock_server.url + f"/?ui_mock=1&mode={mode}#champ-select",
        wait_until="domcontentloaded",
        timeout=15_000,
    )
    page.wait_for_function(_READY, timeout=12_000)
    page.wait_for_timeout(300)
    return ctx, page, errors, sent


def _focus(page, selector):
    # A real key press first, so a programmatic focus matches
    # :focus-visible the way it does after Tab.
    page.keyboard.press("Shift")
    page.evaluate("(s) => document.querySelector(s).focus()", selector)


def _close(ctx, page, errors):
    try:
        assert not errors, f"JS errors: {errors[:3]}"
    finally:
        page.close()
        ctx.close()


def test_fixture_anchor():
    """Both fixtures still render the MY PICK pane the section lives in."""
    for mode in _MODES:
        cs = _fixture(mode)["champ_select"]
        assert int(cs["my_champion"]) > 0, mode


@pytest.mark.parametrize("mode", _MODES)
@pytest.mark.parametrize("key", ["Enter", " "], ids=["enter", "space"])
def test_edit_toggle_keeps_focus_and_names_its_state(mode, key, mock_server, pw_browser):
    ctx, page, errors, sent = _open(mock_server, pw_browser, mode)
    try:
        closed = page.evaluate(_STATE)
        _focus(page, f"{_SEC} .csv-summspell-edit")
        page.keyboard.press(key)
        page.wait_for_timeout(150)
        opened = page.evaluate(_STATE)
        on_close = page.evaluate(_ACTIVE)
        page.keyboard.press("Tab")
        into = page.evaluate(_ACTIVE)
        page.keyboard.press("Shift+Tab")
        page.keyboard.press(key)
        page.wait_for_timeout(150)
        shut = page.evaluate(_STATE)
        on_edit = page.evaluate(_ACTIVE)
    finally:
        _close(ctx, page, errors)
    assert closed["open"] is False and closed["expanded"] == "false", closed
    assert closed["controls"] is None, closed
    assert opened["open"] is True and opened["cells"] == 9, opened
    assert opened["text"] == "CLOSE" and opened["expanded"] == "true", opened
    assert opened["controls"] == "csv-summspell-strip", opened
    assert on_close["edit"] is True and on_close["text"] == "CLOSE", on_close
    assert on_close["visible"] is True, on_close
    assert into["spell"] is not None and into["inSec"] is True, into
    assert shut["open"] is False and shut["expanded"] == "false", shut
    assert on_edit["edit"] is True and on_edit["text"] == "EDIT", on_edit
    assert on_edit["visible"] is True, on_edit
    assert sent == [], sent


@pytest.mark.parametrize("mode", _MODES)
def test_picking_a_spell_hands_focus_back_to_edit(mode, mock_server, pw_browser):
    ctx, page, errors, sent = _open(mock_server, pw_browser, mode)
    try:
        _focus(page, f"{_SEC} .csv-summspell-edit")
        page.keyboard.press("Enter")
        page.wait_for_timeout(150)
        pick = page.evaluate(
            f"() => document.querySelector('{_SEC} .csv-summspell-cell:not(.is-selected)').dataset.spellId"
        )
        _focus(page, f"{_SEC} .csv-summspell-cell[data-spell-id='{pick}']")
        page.keyboard.press("Enter")
        page.wait_for_timeout(150)
        state = page.evaluate(_STATE)
        active = page.evaluate(_ACTIVE)
        scroll = page.evaluate("() => [window.scrollY, document.scrollingElement.scrollTop]")
    finally:
        _close(ctx, page, errors)
    assert sent == [{"cmd": "set_summoner_spell", "slot": 1, "spellId": int(pick)}], sent
    assert state["open"] is False and state["expanded"] == "false", state
    assert active["edit"] is True and active["text"] == "EDIT", active
    assert active["visible"] is True, active
    assert scroll == [0, 0], "the key scrolled the page"


@pytest.mark.parametrize("mode", _MODES)
def test_escape_closes_the_picker_and_hands_focus_back(mode, mock_server, pw_browser):
    ctx, page, errors, sent = _open(mock_server, pw_browser, mode)
    try:
        _focus(page, f"{_SEC} .csv-summspell-edit")
        page.keyboard.press("Enter")
        page.wait_for_timeout(150)
        _focus(page, f"{_SEC} .csv-summspell-cell:not(.is-selected)")
        page.keyboard.press("Escape")
        page.wait_for_timeout(150)
        state = page.evaluate(_STATE)
        active = page.evaluate(_ACTIVE)
    finally:
        _close(ctx, page, errors)
    assert state["open"] is False and state["expanded"] == "false", state
    assert state["zen"] == "", state
    assert active["edit"] is True and active["text"] == "EDIT", active
    assert sent == [], sent


@pytest.mark.parametrize("mode", _MODES)
def test_focused_controls_draw_the_ring(mode, mock_server, pw_browser):
    ctx, page, errors, _ = _open(mock_server, pw_browser, mode)
    try:
        ring = page.evaluate(_RING)
        _focus(page, f"{_SEC} .csv-summspell-edit")
        edit = page.evaluate(_ACTIVE)
        page.keyboard.press("Enter")
        page.wait_for_timeout(150)
        _focus(page, f"{_SEC} .csv-summspell-cell")
        cell = page.evaluate(_ACTIVE)
        # The ring is drawn outside the box; every cell keeps 2 px of the
        # MY PICK body's overflow-x clip free on both sides.
        room = page.evaluate(
            f"""() => {{
              const body = document.querySelector('{_SEC}').closest('.csv-card-body');
              const b = body.getBoundingClientRect();
              return [...document.querySelectorAll('{_SEC} .csv-summspell-cell, {_SEC} .csv-summspell-edit')]
                .map((c) => {{ const r = c.getBoundingClientRect();
                               return Math.min(r.left - b.left, b.right - r.right); }});
            }}"""
        )
    finally:
        _close(ctx, page, errors)
    assert edit["visible"] is True and edit["shadow"] == ring, (edit, ring)
    assert cell["visible"] is True and cell["shadow"] == ring, (cell, ring)
    assert room and min(room) >= 2, room


_FIT = f"""() => {{
  const sec = document.querySelector('{_SEC}');
  const b = sec.closest('.csv-card-body').getBoundingClientRect();
  const strip = sec.querySelector('#csv-summspell-strip').getBoundingClientRect();
  const cells = [...sec.querySelectorAll('.csv-summspell-cell')].map((c) => c.getBoundingClientRect());
  const ctl = [...cells, sec.querySelector('.csv-summspell-edit').getBoundingClientRect()];
  return {{
    room: Math.min(...ctl.map((r) => Math.min(r.left - b.left, b.right - r.right))),
    inStrip: cells.every((r) => r.left >= strip.left && r.right <= strip.right),
    minW: Math.min(...cells.map((r) => r.width)),
    minH: Math.min(...ctl.map((r) => r.height)),
    rows: new Set(cells.map((r) => Math.round(r.top))).size,
    count: cells.length,
    overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
  }};
}}"""


@pytest.mark.parametrize("size", [(1920, 920), (1366, 768), (1280, 720)], ids=["1920", "1366", "1280"])
@pytest.mark.parametrize("mode", _MODES)
def test_the_open_picker_fits_the_body(mode, size, mock_server, pw_browser):
    """MEASURED before: repeat(9, 1fr) tracks cannot shrink below a 44 px
    cell, so at 1280x720 the SR strip ran 7.75 px past the MY PICK body's
    overflow-x clip and cut the last cell and its ring."""
    ctx, page, errors, _ = _open(mock_server, pw_browser, mode, size)
    try:
        page.click(f"{_SEC} .csv-summspell-edit")
        page.wait_for_timeout(150)
        fit = page.evaluate(_FIT)
    finally:
        _close(ctx, page, errors)
    assert fit["count"] == 9, fit
    assert fit["room"] >= 2, fit
    assert fit["inStrip"] is True, fit
    assert fit["minW"] >= 44 and fit["minH"] >= 42, fit
    assert fit["overflow"] == 0, fit
    if size == (1920, 920):
        assert fit["rows"] == 1, fit


@pytest.mark.parametrize("mode", _MODES)
def test_focus_on_edit_survives_a_repaint(mode, mock_server, pw_browser):
    ctx, page, errors, _ = _open(mock_server, pw_browser, mode)
    try:
        _focus(page, f"{_SEC} .csv-summspell-edit")
        rebuilt = page.evaluate(_REPAINT)
        after = page.evaluate(_ACTIVE)
    finally:
        _close(ctx, page, errors)
    assert rebuilt, "the spell section never rebuilt"
    assert after["edit"] is True and after["marked"] is False, after


@pytest.mark.parametrize("mode", _MODES)
def test_focus_on_a_picker_cell_survives_a_repaint(mode, mock_server, pw_browser):
    ctx, page, errors, _ = _open(mock_server, pw_browser, mode)
    try:
        _focus(page, f"{_SEC} .csv-summspell-edit")
        page.keyboard.press("Enter")
        page.wait_for_timeout(150)
        spell = page.evaluate(f"() => document.querySelectorAll('{_SEC} .csv-summspell-cell')[4].dataset.spellId")
        _focus(page, f"{_SEC} .csv-summspell-cell[data-spell-id='{spell}']")
        rebuilt = page.evaluate(_REPAINT)
        after = page.evaluate(_ACTIVE)
        state = page.evaluate(_STATE)
    finally:
        _close(ctx, page, errors)
    assert rebuilt, "the spell section never rebuilt"
    assert state["open"] is True, state
    assert after["spell"] == spell and after["marked"] is False, after


def test_a_repaint_never_steals_focus(mock_server, pw_browser):
    ctx, page, errors, _ = _open(mock_server, pw_browser, "sr")
    try:
        page.evaluate(
            "() => { const b = document.createElement('button');"
            " b.id = 'ss-outside'; b.textContent = 'x';"
            " document.body.appendChild(b); b.focus(); }"
        )
        rebuilt = page.evaluate(_REPAINT)
        active = page.evaluate("() => document.activeElement.id")
    finally:
        _close(ctx, page, errors)
    assert rebuilt
    assert active == "ss-outside", active


def test_a_click_on_edit_still_opens_the_picker(mock_server, pw_browser):
    ctx, page, errors, _ = _open(mock_server, pw_browser, "sr")
    try:
        page.click(f"{_SEC} .csv-summspell-edit")
        page.wait_for_timeout(150)
        state = page.evaluate(_STATE)
    finally:
        _close(ctx, page, errors)
    assert state["open"] is True and state["expanded"] == "true", state


# S144-U-324: each picker cell names the slot Enter fills. MEASURED before
# (both fixtures, 1920x920): a cell's accessible name was its contents - the
# icon alt, the slot badge and the percent ("Flash D 95%", "Ignite 20%") - so
# nothing said a pick sets D (or F, after one pick), and the cell already on
# the OTHER slot, whose click is a silent no-op, read like any other control.
_CELLS = f"""() => {{
  const sec = document.querySelector('{_SEC}');
  const strip = sec.querySelector('#csv-summspell-strip');
  return {{
    role: strip.getAttribute('role'),
    group: strip.getAttribute('aria-label'),
    cells: [...sec.querySelectorAll('.csv-summspell-cell')].map((c) => ({{
      id: c.dataset.spellId,
      name: c.dataset.spellName,
      label: c.getAttribute('aria-label'),
      title: c.getAttribute('title'),
      disabled: c.getAttribute('aria-disabled'),
      badge: (c.querySelector('.csv-summspell-slot') || {{}}).textContent || '',
      pct: c.querySelector('.csv-summspell-pct').textContent.trim(),
      cursor: getComputedStyle(c).cursor,
    }})),
  }};
}}"""


def _open_picker(page):
    _focus(page, f"{_SEC} .csv-summspell-edit")
    page.keyboard.press("Enter")
    page.wait_for_timeout(150)
    return page.evaluate(_CELLS)


def _assert_names(seen, slot, other):
    assert seen["role"] == "group", seen
    assert seen["group"] == f"Summoner spells - a pick sets {slot}", seen
    assert len(seen["cells"]) == 9, seen
    blocked = [c for c in seen["cells"] if c["badge"] == other]
    assert len(blocked) == 1, seen
    for c in seen["cells"]:
        if c["badge"] == other:
            want = f"{c['name']}, already on {other} - pick another spell for {slot}"
            assert c["disabled"] == "true", c
            assert c["cursor"] == "default", c
        else:
            keep = ", already on it" if c["badge"] == slot else ""
            want = f"Set {slot} to {c['name']}{keep}, {c['pct']} recommended usage"
            assert c["disabled"] is None, c
            assert c["cursor"] == "pointer", c
        assert c["label"] == want, c
        assert c["title"] == want, c


@pytest.mark.parametrize("mode", _MODES)
def test_picker_cells_name_the_slot_they_set(mode, mock_server, pw_browser):
    ctx, page, errors, sent = _open(mock_server, pw_browser, mode)
    try:
        first = _open_picker(page)
        # The accessible name the browser computes, not just the attribute.
        free = next(c for c in first["cells"] if not c["badge"])
        named = page.get_by_role(
            "button", name=f"Set D to {free['name']}, {free['pct']} recommended usage", exact=True
        ).count()
        group = page.get_by_role("group", name="Summoner spells - a pick sets D", exact=True).count()
        # A pick sets D; reopened, the picker now names F.
        _focus(page, f"{_SEC} .csv-summspell-cell[data-spell-id='{free['id']}']")
        page.keyboard.press("Enter")
        page.wait_for_timeout(150)
        second = _open_picker(page)
    finally:
        _close(ctx, page, errors)
    assert named == 1 and group == 1, (named, group)
    _assert_names(first, "D", "F")
    assert sent == [{"cmd": "set_summoner_spell", "slot": 1, "spellId": int(free["id"])}], sent
    _assert_names(second, "F", "D")
    on_d = next(c for c in second["cells"] if c["badge"] == "D")
    assert on_d["id"] == free["id"], second


@pytest.mark.parametrize("mode", _MODES)
def test_the_cell_on_the_other_slot_is_a_named_no_op(mode, mock_server, pw_browser):
    """The cell on the other slot stays focusable (aria-disabled, never the
    disabled attribute) and Enter on it sends nothing and keeps focus."""
    ctx, page, errors, sent = _open(mock_server, pw_browser, mode)
    try:
        seen = _open_picker(page)
        other = next(c for c in seen["cells"] if c["badge"] == "F")
        _focus(page, f"{_SEC} .csv-summspell-cell[data-spell-id='{other['id']}']")
        page.keyboard.press("Enter")
        page.wait_for_timeout(150)
        active = page.evaluate(_ACTIVE)
        state = page.evaluate(_STATE)
    finally:
        _close(ctx, page, errors)
    assert other["disabled"] == "true", other
    assert sent == [], sent
    assert state["open"] is True, state
    assert active["spell"] == other["id"] and active["visible"] is True, active


# S144-U-325: a spell picked in RC holds through every champ select repaint.
# MEASURED before (both fixtures, 1920x920): _csvRenderCentralPane reset the
# D / F pair from the default variant's summoners on every render, so a pick
# (sent to the client as set_summoner_spell) showed on D / F only until the
# next MY PICK repaint, which put the variant's spell back - while the
# next-slot pointer was never reset, so after that repaint the picker still
# said "a pick sets F" with the reverted pair on screen. Contract: the pair
# RC picked is held for that champion and mode (a repaint sends nothing and
# shows the pick); a new champion or mode drops the hold and puts the
# pointer back on D.
_PAIR = f"""() => [...document.querySelectorAll('{_SEC} .csv-summspell-current')]
  .map((c) => c.getAttribute('title'))"""


def _pick(page, spell_id):
    _focus(page, f"{_SEC} .csv-summspell-edit")
    page.keyboard.press("Enter")
    page.wait_for_timeout(150)
    _focus(page, f"{_SEC} .csv-summspell-cell[data-spell-id='{spell_id}']")
    page.keyboard.press("Enter")
    page.wait_for_timeout(150)


def _free_spells(page):
    seen = _open_picker(page)
    page.keyboard.press("Escape")
    page.wait_for_timeout(150)
    return [c for c in seen["cells"] if not c["badge"]]


_RENDER = """async (lcu) => {
  const mod = await import('/js/panels/champ_select.js');
  document.getElementById('view-champ-select').dataset.csvSig = '';
  mod.renderChampSelectView(lcu);
  return !!document.querySelector('#view-champ-select #csv-summspell-section .csv-summspell-edit');
}"""


@pytest.mark.parametrize("mode", _MODES)
def test_a_pick_holds_through_a_repaint(mode, mock_server, pw_browser):
    ctx, page, errors, sent = _open(mock_server, pw_browser, mode)
    try:
        before = page.evaluate(_PAIR)
        free = _free_spells(page)
        _pick(page, free[0]["id"])
        picked = page.evaluate(_PAIR)
        rebuilt = page.evaluate(_REPAINT)
        after = page.evaluate(_PAIR)
        reopened = _open_picker(page)
    finally:
        _close(ctx, page, errors)
    assert rebuilt, "the spell section never rebuilt"
    assert picked == [f"D: {free[0]['name']}", before[1]], (before, picked)
    assert after == picked, (picked, after)
    assert reopened["group"] == "Summoner spells - a pick sets F", reopened
    assert sent == [{"cmd": "set_summoner_spell", "slot": 1, "spellId": int(free[0]["id"])}], sent


@pytest.mark.parametrize("mode", _MODES)
def test_both_picks_hold_through_a_repaint(mode, mock_server, pw_browser):
    ctx, page, errors, sent = _open(mock_server, pw_browser, mode)
    try:
        free = _free_spells(page)
        _pick(page, free[0]["id"])
        _pick(page, free[1]["id"])
        rebuilt = page.evaluate(_REPAINT)
        after = page.evaluate(_PAIR)
        reopened = _open_picker(page)
    finally:
        _close(ctx, page, errors)
    assert rebuilt, "the spell section never rebuilt"
    assert after == [f"D: {free[0]['name']}", f"F: {free[1]['name']}"], after
    assert reopened["group"] == "Summoner spells - a pick sets D", reopened
    assert [s["slot"] for s in sent] == [1, 2], sent


def test_a_new_champion_drops_the_hold_and_resets_the_pointer(mock_server, pw_browser):
    """The hold is per champion: hovering another champion and coming back
    shows the default variant's pair again and a pick sets D."""
    doc = _fixture("sr")
    base = {"phase": "ChampSelect", "champ_select": doc["champ_select"], "config": doc.get("config", {})}
    other = json.loads(json.dumps(base))
    cs = other["champ_select"]
    cs["my_champion"] = 51
    for cell in cs["my_team"]:
        if cell.get("cellId") == cs["local_cell"]:
            cell["championId"] = 51
    ctx, page, errors, sent = _open(mock_server, pw_browser, "sr")
    try:
        before = page.evaluate(_PAIR)
        free = _free_spells(page)
        _pick(page, free[0]["id"])
        swapped = page.evaluate(_RENDER, other)
        back = page.evaluate(_RENDER, base)
        after = page.evaluate(_PAIR)
        reopened = _open_picker(page)
    finally:
        _close(ctx, page, errors)
    assert swapped and back, (swapped, back)
    assert after == before, (before, after)
    assert reopened["group"] == "Summoner spells - a pick sets D", reopened
    assert len(sent) == 1, sent
