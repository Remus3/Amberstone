"""
tests/snapshot_panels/test_clicked_controls_named_s144u815.py
S144-U-815 (s144 lane uiux, cycle 761): in every state the ui_mock dashboard
and overlay reach by a CLICK (an opened tab, an expanded expander or
<details>, an opened popup or menu, a pressed toggle), as well as on first
render:
  (a) every control computes a non-empty accessible name not sourced from
      its placeholder (the S144-U-791 rule), and
  (b) every visible control that paints itself SELECTED with a class
      (.active / .is-active / .is-selected / .is-current ...) exposes that
      state to assistive tech: aria-pressed, aria-selected, aria-checked,
      aria-current or aria-expanded. A class alone is a colour, not a
      state.

Why: S144-U-791 (test_every_control_named_s144u791.py) pins the FIRST-RENDER
states only. Its cycle walked the clicked states once by hand, reloading per
state (4 minutes), and filed this guard as a FUTURE "if a cheaper walk is
found". The cheaper walk is ONE load per URL, then every trigger clicked in
turn without reloading, the AX tree read after each click (a CDP read costs
tens of ms, so a state costs its 250 ms settle, not a reload).

MEASURED this cycle (headless Chromium, 1920x920, snapshot harness mock
server) the walk found no unnamed control, but four selected-by-class
controls with no state (rule b), three of them defects:
  - History scope tabs (#history-scope-tabs .view-tab.active): the scope in
    force reached AT as four identical buttons. Fixed: aria-pressed moves
    with .active (web/index.html, web/js/main.js), the S144-U-346 pattern
    of the History filter toggles beside them.
  - Lobby lane popup (.lobby-lane-popup-cell.is-current, role=menuitem) and
    the Lobby queue menu (.lq-mode-item.is-current): the lane / queue in
    force was a colour only. Fixed: aria-current="true" moves with
    .is-current (web/js/main.js).
  - Champ Select spell picker (.csv-summspell-cell.is-selected): NOT a
    defect. Its accessible name already states it ("Set F to Flash,
    already on it" / "Flash, already on D - pick another spell for F",
    champ_select.js _csvSummSpellPickerCellsHtml), so it is exempt below.

Trigger set (re-queried before every click, because a click can rebuild the
host): visible [role=tab] not already selected, [aria-expanded=false],
<summary> of a closed <details>, [aria-haspopup] not already expanded and
[aria-pressed=false]. A trigger is keyed by a stable string (id, else tag +
name) so each is clicked once. Links and plain buttons are never clicked:
they navigate or act. Escape is pressed after each read so an opened popup
does not hide the next trigger.

Contract per URL: no offender in any state, at least a floor of triggers
clicked (half the count measured this cycle, so a page whose controls never
painted cannot pass vacuously), and no page error.
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_every_control_named_s144u791 import _audit

_LOAD_SETTLE_MS = 1500
_SETTLE_MS = 250
_MAX_CLICKS = 40

_TRIGGER_SEL = (
    '[role="tab"]:not([aria-selected="true"]),'
    '[aria-expanded="false"],'
    'details:not([open]) > summary,'
    '[aria-haspopup]:not([aria-expanded="true"]),'
    '[aria-pressed="false"]'
)

# Returns [[key, index]] for every visible trigger, in document order.
# Visibility is COMPUTED, never the [hidden] attribute: the active view
# section keeps its hidden attribute and header.css shows it with a
# body[data-view] display rule, so an attribute test drops the whole page.
_TRIGGERS_JS = r"""
(sel) => {
  const out = [];
  Array.from(document.querySelectorAll(sel)).forEach((e, i) => {
    if (e.closest('[aria-hidden="true"],[inert]')) return;
    if (!e.checkVisibility({checkVisibilityCSS: true})) return;
    const r = e.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) return;
    if (e.disabled || e.getAttribute('aria-disabled') === 'true') return;
    const key = e.id ? '#' + e.id
      : e.tagName.toLowerCase() + ':' + (e.getAttribute('aria-label')
        || (e.textContent || '').trim().slice(0, 40));
    out.push([key, i]);
  });
  return out;
}
"""

_CLICK_JS = r"""
([sel, i]) => {
  const e = document.querySelectorAll(sel)[i];
  if (!e) return false;
  e.click();
  return true;
}
"""

# Rule (b). The class words a panel uses to paint "this one is on".
_STATE_ATTRS = ("aria-pressed", "aria-selected", "aria-checked",
                "aria-current", "aria-expanded")
# Exempt: the state is already in the control's accessible name (see the
# module docstring), so a state attribute would say it twice.
_STATE_EXEMPT = (".csv-summspell-cell",)

_UNSTATED_JS = r"""
([attrs, exempt]) => {
  const out = [];
  const on = /(^|\s)(active|is-active|selected|is-selected|current|is-current|is-on)(\s|$)/;
  document.querySelectorAll('button,[role="button"],[role="tab"],'
      + '[role="menuitem"],[role="option"],a[href]').forEach((e) => {
    if (typeof e.className !== 'string' || !on.test(e.className)) return;
    if (exempt.some((s) => e.matches(s))) return;
    if (e.closest('[aria-hidden="true"],[inert]')) return;
    if (!e.checkVisibility({checkVisibilityCSS: true})) return;
    if (attrs.some((a) => e.hasAttribute(a))) return;
    out.push(e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') + '.'
      + e.className.trim().split(/\s+/).join('.') + ' "'
      + (e.textContent || '').trim().slice(0, 30) + '"');
  });
  return out;
}
"""

# (url suffix, floor of triggers clicked). Each floor is half (rounded down)
# of the count measured on this tree this cycle. A URL that measured fewer
# than 2 triggers is not listed: its first render is its whole surface and
# S144-U-791 pins it.
_URLS = [
    ("/?ui_mock=1#home", 2),
    ("/?ui_mock=1#lobby", 3),
    ("/?ui_mock=1#history", 11),
    ("/?ui_mock=1#build-insights", 6),
    ("/?ui_mock=1#settings", 3),
    ("/?ui_mock=1&mode=sr#active-match", 3),
    ("/?ui_mock=1&mode=aram#active-match", 3),
    ("/?ui_mock=1&mode=arena#active-match", 2),
    ("/?ui_mock=1&mode=sr#last-match", 2),
    ("/?ui_mock=1&mode=arena#last-match", 2),
    ("/?ui_mock=1&mode=aram#champ-select", 1),
    ("/?ui_mock=1&overlay=1&mode=sr#active-match", 4),
    ("/?ui_mock=1&overlay=1&mode=aram#active-match", 4),
]


def _unstated(page) -> list[str]:
    return page.evaluate(_UNSTATED_JS, [list(_STATE_ATTRS),
                                        list(_STATE_EXEMPT)])


@pytest.mark.parametrize(('url', 'floor'), _URLS, ids=[u for u, _ in _URLS])
def test_every_clicked_state_names_its_controls_and_their_state(
        url, floor, mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + url, wait_until="load", timeout=15_000)
        page.wait_for_timeout(_LOAD_SETTLE_MS)
        bad: list[str] = [f"first render: {o}" for o in _unstated(page)]
        seen: set[str] = set()
        clicked: list[str] = []
        while len(clicked) < _MAX_CLICKS:
            todo = [(k, i) for k, i in page.evaluate(_TRIGGERS_JS, _TRIGGER_SEL)
                    if k not in seen]
            # RM-2239: the TFT tab puts its own list in place of the League
            # cards, so their triggers are clicked before it.
            todo.sort(key=lambda t: t[0] == "button:TFT")
            if not todo:
                break
            key, idx = todo[0]
            seen.add(key)
            if not page.evaluate(_CLICK_JS, [_TRIGGER_SEL, idx]):
                continue
            clicked.append(key)
            page.wait_for_timeout(_SETTLE_MS)
            _named, offenders = _audit(ctx, page)
            bad.extend(f"after {key}: (a) {o}" for o in offenders)
            bad.extend(f"after {key}: (b) {o}" for o in _unstated(page))
            page.keyboard.press("Escape")
        print(f"\n{url}: clicked {len(clicked)}: {clicked}")
        assert bad == [], f"{url}: {sorted(set(bad))}"
        assert len(clicked) >= floor, (
            f"{url}: only {len(clicked)} triggers clicked: {clicked}")
        assert errors == [], errors
    finally:
        ctx.close()


# Rule (b) above only proves a state attribute EXISTS; these pin that it
# MOVES with the class, so a stale aria-pressed / aria-current cannot pass.
_PRESSED_JS = r"""
() => Array.from(document.querySelectorAll('#history-scope-tabs .view-tab'))
  .map((b) => [b.dataset.scope, b.classList.contains('active'),
               b.getAttribute('aria-pressed')])
"""

_CURRENT_JS = r"""
(sel) => Array.from(document.querySelectorAll(sel)).map((e) => [
  e.dataset.pref || e.dataset.qid || '', e.classList.contains('is-current'),
  e.getAttribute('aria-current')])
"""


def _open(mock_server, pw_browser, url):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.goto(mock_server.url + url, wait_until="load", timeout=15_000)
    page.wait_for_timeout(_LOAD_SETTLE_MS)
    return ctx, page


def test_history_scope_aria_pressed_moves_with_the_scope(mock_server,
                                                         pw_browser):
    ctx, page = _open(mock_server, pw_browser, "/?ui_mock=1#history")
    try:
        rows = page.evaluate(_PRESSED_JS)
        assert [r[0] for r in rows] == ["14d", "season", "prior_season",
                                        "all", "tft"], rows
        assert rows == [[sc, sc == "14d", "true" if sc == "14d" else "false"]
                        for sc, _a, _p in rows], rows
        for scope in ("season", "all", "14d"):
            page.click(f'#history-scope-tabs .view-tab[data-scope="{scope}"]')
            page.wait_for_timeout(_SETTLE_MS)
            rows = page.evaluate(_PRESSED_JS)
            assert rows == [[sc, sc == scope,
                             "true" if sc == scope else "false"]
                            for sc, _a, _p in rows], (scope, rows)
    finally:
        ctx.close()


@pytest.mark.parametrize(('trigger', 'sel'), [
    ("#lv-lane-primary", "#lv-lane-popup .lobby-lane-popup-cell"),
    ("#lv-lane-secondary", "#lv-lane-popup .lobby-lane-popup-cell"),
    ("#lv-mode-trigger", "#lv-mode-menu .lq-mode-item"),
])
def test_lobby_current_lane_and_queue_carry_aria_current(trigger, sel,
                                                         mock_server,
                                                         pw_browser):
    ctx, page = _open(mock_server, pw_browser, "/?ui_mock=1#lobby")
    try:
        page.click(trigger)
        page.wait_for_timeout(_SETTLE_MS)
        rows = page.evaluate(_CURRENT_JS, sel)
        assert len(rows) >= 2, rows
        cur = [r for r in rows if r[1]]
        # The fixture lobby has a queue and both lane prefs, so exactly one
        # item is current, and aria-current follows the class item by item.
        assert len(cur) == 1, rows
        assert all(r[2] == ("true" if r[1] else None) for r in rows), rows
    finally:
        ctx.close()
