"""
tests/snapshot_panels/test_champ_select_counter_keyboard.py
The champ select PICK INTO THIS COMP counter list is a set of keyboard
controls that names each champion by its DDragon display name and escapes
every served string (s144 lane uiux, S144-U-322).

MEASURED headless before the fix (/?ui_mock=1&mode=sr#champ-select,
1920x920, the champ_select_sr fixture plus the counter-picks payload the
real /api/champ-select/counter-picks route computes for that fixture's
enemy comp and exclusions): the BEST PICK hero and every secondary row were
bare <div>s - tabIndex -1, no role, no key handler, no :focus-visible rule
- so hovering a counter onto the pick action (the set_pick_intent LCU
command the click fires) was mouse-only. _csvRenderCounterPicks rebuilds the
list through innerHTML on every champ select render, so a focused entry
would be thrown to <body> by the next repaint (lane doc section 6, trap 2).
The served name, note, title and portrait alt were spliced in unescaped,
and the name was the served string, not the display name of the champId.

Contract pinned here:
  - a clickable entry (a real champId) is role=button, tabindex=0 and names
    its action and reason ("Pick <name> - <note>", the hero adding
    "best pick");
  - an entry with no champId is not a control: no role, no tabindex;
  - Tab walks the hero, then the secondary rows, in list order;
  - Enter and Space on a focused entry send the same set_pick_intent as the
    click, without scrolling; a held key does not re-send;
  - a keyboard-focused entry draws the one system ring INSET (the RM-971 /
    S144-U-320 precedent), the hero keeping its own inset hairline and card
    shadow under it;
  - focus survives a champ select repaint (same champion, new node), falls
    back to the same list position when its champion left the list, and a
    repaint never steals focus that was elsewhere;
  - the name is the DDragon display name of the champId, the served name
    only for an id the index does not know, and every served string renders
    as text;
  - every line in the list reaches WCAG AA on its resolved surface on all
    six themes, and each note stays dimmer than the name it explains.
    MEASURED before (colours resolved by the browser and composited over
    the stacked backgrounds, lane doc traps 3 and 4): the secondary rows'
    .csv-counter-note "counters Kai'Sa" (16px, --text-faint) on the row's
    --surface-2 read 4.46 / 4.39 / 4.48 / 4.31:1 on hextech / ember /
    moonlit / arcane - the RM-1144 class (--text-faint is AA on --surface only).
    It now takes --text-dim, the next tier up, as RM-1144 did.
"""

import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_champ_select_pickban_display_names import (
    _NO_MOTION,
    _fixture,
)
from tests.snapshot_panels.test_ds_cards_muted_text_contrast import _HELPERS
from tests.snapshot_panels.test_ds_matchup_text_contrast import _lum, _ratio

_THEMES = ["hextech", "terminal", "ember", "bloodmoon", "moonlit", "arcane"]

_BOX = "#csv-sugg-counter-picks"
_ENTRY = f"{_BOX} .csv-counter-hero, {_BOX} .csv-counter-pick"

# The payload dashboard/routes_pickban._counters_vs_comp returns for the
# champ_select_sr fixture (enemies 122 / 121 / 157 / 145 / 412; its ally
# picks and both ban rows excluded), measured at the slice. Real names and
# notes, not hand-invented.
_REAL = [
    {"champId": 1, "name": "Annie", "counters_count": 1, "vs_names": ["Yasuo"], "note": "counters Yasuo"},
    {"champId": 51, "name": "Caitlyn", "counters_count": 1, "vs_names": ["Kai'Sa"], "note": "counters Kai'Sa"},
    {"champId": 119, "name": "Draven", "counters_count": 1, "vs_names": ["Kai'Sa"], "note": "counters Kai'Sa"},
    {"champId": 81, "name": "Ezreal", "counters_count": 1, "vs_names": ["Kai'Sa"], "note": "counters Kai'Sa"},
    {"champId": 90, "name": "Malzahar", "counters_count": 1, "vs_names": ["Yasuo"], "note": "counters Yasuo"},
]

# Display-name and escape cases: a known id served by its Riot id
# (MonkeyKing -> Wukong), an unknown id whose served name is all the panel
# has, served markup in every string, and an entry with no champId.
_ODD_NOTE = 'counters <b>Zed</b> & "Ahri"'
_ODD = [
    {"champId": 62, "name": "MonkeyKing", "counters_count": 2, "note": _ODD_NOTE},
    {"champId": 99997, "name": "<i>Nu</i>", "counters_count": 1, "note": "counters <u>Lux</u>"},
    {"champId": 0, "name": "Ghost", "counters_count": 1, "note": "counters Vi"},
]

_READY = (
    "() => document.querySelectorAll("
    "'#csv-sugg-counter-picks .csv-counter-hero, #csv-sugg-counter-picks .csv-counter-pick'"
    ").length >= 3"
)

_ENTRIES = r"""(sel) => [...document.querySelectorAll(sel)].map((c) => ({
  id: c.dataset.champId,
  hero: c.classList.contains('csv-counter-hero'),
  role: c.getAttribute('role'),
  tab: c.tabIndex,
  label: c.getAttribute('aria-label'),
  clickable: c.classList.contains('is-clickable'),
  title: c.title,
  name: (c.querySelector('.csv-counter-hero-name, .csv-counter-name') || {}).textContent,
  note: (c.querySelector('.csv-counter-hero-note, .csv-counter-note') || {}).textContent,
  alt: (c.querySelector('img') || {}).alt || null,
  tags: c.querySelectorAll('.csv-counter-hero-name *, .csv-counter-name *,'
    + ' .csv-counter-hero-note *, .csv-counter-note *').length,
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
  return {tag: a.tagName, id: a.dataset.champId || null,
          hero: a.classList.contains('csv-counter-hero'),
          visible: a.matches(':focus-visible'), shadow: cs.boxShadow,
          outline: cs.outlineStyle,
          marked: a.dataset.preRepaint === '1'};
}"""

# A real repaint: mark the live entries, fire the champ select re-render
# trigger (the lol-descriptions land clears the section sig and schedules
# one rAF render, which rebuilds the counter list), then wait until the
# entry under `sel` is a NEW node.
_REPAINT = """async (sel) => {
  const old = document.querySelector(sel);
  document.querySelectorAll('.csv-counter-hero, .csv-counter-pick').forEach(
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


def _open(mock_server, pw_browser, counters=None, theme=None):
    body = json.dumps({"ok": True, "role": "MIDDLE", "counters": _REAL if counters is None else counters})
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_NO_MOTION)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    sent: list[dict] = []

    def _cmd(route):
        # Only the pick intent; the page also syncs item sets here.
        try:
            doc = json.loads(route.request.post_data or "{}")
        except ValueError:
            doc = {"raw": route.request.post_data}
        if doc.get("cmd") in ("set_pick_intent", None):
            sent.append(doc)
        route.fulfill(status=200, body='{"ok": true}', content_type="application/json")

    doc = _fixture()
    page.route(
        "**/data/ui_mock/champ_select_sr.json*",
        lambda r: r.fulfill(status=200, body=json.dumps(doc), content_type="application/json"),
    )
    page.route(
        "**/api/champ-select/counter-picks*",
        lambda r: r.fulfill(status=200, body=body, content_type="application/json"),
    )
    page.route("**/api/lcu-cmd*", _cmd)
    page.route("**/api/minimap-crop*", lambda r: r.fulfill(status=404, body=""))
    query = "/?ui_mock=1&mode=sr" + (f"&theme={theme}" if theme else "")
    page.goto(mock_server.url + query + "#champ-select", wait_until="domcontentloaded", timeout=15_000)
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


def test_clickable_entries_are_named_buttons(mock_server, pw_browser):
    ctx, page, errors, _ = _open(mock_server, pw_browser)
    try:
        entries = page.evaluate(_ENTRIES, _ENTRY)
    finally:
        _close(ctx, page, errors)
    assert [e["id"] for e in entries] == [str(c["champId"]) for c in _REAL], entries
    assert [e["hero"] for e in entries] == [True, False, False, False, False]
    for e in entries:
        assert e["clickable"] and e["role"] == "button" and e["tab"] == 0, e
    assert entries[0]["label"] == "Pick Annie, best pick - counters Yasuo"
    assert [e["label"] for e in entries[1:]] == [f"Pick {c['name']} - {c['note']}" for c in _REAL[1:]]


def test_an_entry_with_no_champion_is_not_a_control(mock_server, pw_browser):
    ctx, page, errors, _ = _open(mock_server, pw_browser, counters=_ODD)
    try:
        entries = page.evaluate(_ENTRIES, _ENTRY)
    finally:
        _close(ctx, page, errors)
    assert [e["clickable"] for e in entries] == [True, True, False], entries
    ghost = entries[2]
    assert ghost["role"] is None and ghost["tab"] == -1 and ghost["label"] is None, ghost
    for e in entries[:2]:
        assert e["role"] == "button" and e["tab"] == 0, e


def test_names_are_display_names_and_served_strings_are_text(mock_server, pw_browser):
    ctx, page, errors, _ = _open(mock_server, pw_browser, counters=_ODD)
    try:
        entries = page.evaluate(_ENTRIES, _ENTRY)
    finally:
        _close(ctx, page, errors)
    wukong, unknown, ghost = entries
    assert wukong["name"] == "Wukong", wukong
    assert wukong["note"] == _ODD_NOTE, wukong
    assert wukong["label"] == f"Pick Wukong, best pick - {_ODD_NOTE}", wukong
    assert wukong["title"] == f"Hover Wukong - {_ODD_NOTE}", wukong
    assert wukong["alt"] == "Wukong", wukong
    assert unknown["name"] == "<i>Nu</i>", unknown
    assert unknown["note"] == "counters <u>Lux</u>", unknown
    assert unknown["label"] == "Pick <i>Nu</i> - counters <u>Lux</u>", unknown
    assert ghost["name"] == "Ghost", ghost
    assert all(e["tags"] == 0 for e in entries), entries


def test_tab_walks_hero_then_rows_in_order(mock_server, pw_browser):
    ctx, page, errors, _ = _open(mock_server, pw_browser)
    try:
        _focus(page, f"{_BOX} .csv-counter-hero")
        seen = [page.evaluate(_ACTIVE)["id"]]
        for _ in range(4):
            page.keyboard.press("Tab")
            seen.append(page.evaluate(_ACTIVE)["id"])
    finally:
        _close(ctx, page, errors)
    assert seen == [str(c["champId"]) for c in _REAL], seen


@pytest.mark.parametrize(
    "sel,key,cid",
    [
        (f"{_BOX} .csv-counter-hero", "Enter", 1),
        (f"{_BOX} .csv-counter-hero", " ", 1),
        (f"{_BOX} .csv-counter-pick:nth-child(3)", "Enter", 81),
        (f"{_BOX} .csv-counter-pick:nth-child(3)", " ", 81),
    ],
    ids=["hero-enter", "hero-space", "row-enter", "row-space"],
)
def test_enter_and_space_pick_like_a_click(sel, key, cid, mock_server, pw_browser):
    ctx, page, errors, sent = _open(mock_server, pw_browser)
    try:
        _focus(page, sel)
        page.evaluate("() => window.scrollTo(0, 0)")
        page.keyboard.press(key)
        page.wait_for_timeout(200)
        active = page.evaluate(_ACTIVE)
        scroll = page.evaluate("window.scrollY")
    finally:
        _close(ctx, page, errors)
    assert sent == [{"cmd": "set_pick_intent", "championId": cid}], sent
    assert active["id"] == str(cid), active
    assert scroll == 0, "the key scrolled the page"


def test_a_held_key_does_not_resend(mock_server, pw_browser):
    ctx, page, errors, sent = _open(mock_server, pw_browser)
    sel = f"{_BOX} .csv-counter-hero"
    try:
        _focus(page, sel)
        page.evaluate(
            "(s) => { const c = document.querySelector(s);"
            " for (const repeat of [false, true, true]) c.dispatchEvent("
            "new KeyboardEvent('keydown', {key: 'Enter', repeat,"
            " bubbles: true, cancelable: true})); }",
            sel,
        )
        page.wait_for_timeout(200)
    finally:
        _close(ctx, page, errors)
    assert len(sent) == 1, sent


def test_focused_entries_draw_the_inset_ring(mock_server, pw_browser):
    ctx, page, errors, _ = _open(mock_server, pw_browser)
    try:
        ring = page.evaluate(_INSET_RING)
        hero_rest = page.evaluate(
            f"() => getComputedStyle(document.querySelector('{_BOX} .csv-counter-hero')).boxShadow"
        )
        _focus(page, f"{_BOX} .csv-counter-hero")
        hero = page.evaluate(_ACTIVE)
        _focus(page, f"{_BOX} .csv-counter-pick")
        row = page.evaluate(_ACTIVE)
    finally:
        _close(ctx, page, errors)
    assert ring.startswith("inset") or " inset" in ring, ring
    assert hero["visible"] is True and row["visible"] is True, (hero, row)
    assert hero["outline"] == "none" and row["outline"] == "none", (hero, row)
    assert row["shadow"] == ring, (row, ring)
    # The hero keeps its own inset hairline + card shadow under the ring.
    assert hero["shadow"] == f"{ring}, {hero_rest}", (hero, ring, hero_rest)


@pytest.mark.parametrize(
    "sel",
    [f"{_BOX} .csv-counter-hero", f"{_BOX} .csv-counter-pick:nth-child(4)"],
    ids=["hero", "row"],
)
def test_focus_survives_a_repaint(sel, mock_server, pw_browser):
    ctx, page, errors, _ = _open(mock_server, pw_browser)
    try:
        _focus(page, sel)
        before = page.evaluate(_ACTIVE)
        rebuilt = page.evaluate(_REPAINT, sel)
        after = page.evaluate(_ACTIVE)
    finally:
        _close(ctx, page, errors)
    assert rebuilt, "the counter list never rebuilt"
    assert before["tag"] == "DIV" and before["id"], before
    assert after["tag"] == "DIV", after
    assert after["marked"] is False, "focus is on a stale node"
    assert after["id"] == before["id"], (before, after)


def test_focus_falls_back_to_the_same_position(mock_server, pw_browser):
    """The focused champion left the list (banned, picked): focus stays on
    the list at the same position instead of dropping to <body>."""
    ctx, page, errors, _ = _open(mock_server, pw_browser)
    try:
        _focus(page, f"{_BOX} .csv-counter-pick:nth-child(2)")
        before = page.evaluate(_ACTIVE)
        after = page.evaluate(
            """(rest) => {
              window._csvFetchCounterPicks = () => ({ok: true, counters: rest});
              window._csvRenderCounterPicks({
                their_team: [{championId: 122}], my_team: [],
                bans: {my_team: [], their_team: []}});
              const a = document.activeElement;
              return a && a.dataset ? (a.dataset.champId || a.tagName) : null;
            }""",
            [c for c in _REAL if c["champId"] != 119],
        )
    finally:
        _close(ctx, page, errors)
    assert before["id"] == "119", before
    # Hero + rows were [1, 51, 119, 81, 90]; 119 (position 2) left, so the
    # entry now at position 2 (81) takes focus.
    assert after == "81", after


def test_a_repaint_never_steals_focus(mock_server, pw_browser):
    ctx, page, errors, _ = _open(mock_server, pw_browser)
    try:
        page.evaluate(
            "() => { const b = document.createElement('button');"
            " b.id = 'cpk-outside'; b.textContent = 'x';"
            " document.body.appendChild(b); b.focus(); }"
        )
        rebuilt = page.evaluate(_REPAINT, f"{_BOX} .csv-counter-hero")
        active = page.evaluate("() => document.activeElement.id")
    finally:
        _close(ctx, page, errors)
    assert rebuilt
    assert active == "cpk-outside", active


_CONTRAST = (
    """async () => {
  await document.fonts.ready;
"""
    + _HELPERS
    + """
  const host = document.getElementById('csv-sugg-counter-picks');
  return {theme: document.documentElement.dataset.theme || 'hextech',
          rows: read('list', host)};
}"""
)


@pytest.mark.parametrize("theme", _THEMES)
def test_every_line_reaches_aa_on_its_surface(theme, mock_server, pw_browser):
    ctx, page, errors, _ = _open(mock_server, pw_browser, theme=theme)
    try:
        got = page.evaluate(_CONTRAST)
    finally:
        _close(ctx, page, errors)
    assert got["theme"] == theme, f"booted on the wrong theme, not {theme}"
    rows = got["rows"]
    by = {}
    for _state, cls, text, fg, bg in rows:
        assert fg is not None and bg is not None, (cls, text)
        by.setdefault(cls.split()[0], []).append((text, fg, bg))
    want = [
        "csv-counter-head",
        "csv-counter-hero-tag",
        "csv-counter-hero-name",
        "csv-counter-hero-note",
        "csv-counter-name",
        "csv-counter-note",
    ]
    assert sorted(by) == sorted(want), sorted(by)
    low = [
        (cls, text, round(_ratio(fg, bg), 2))
        for cls, items in by.items()
        for text, fg, bg in items
        if _ratio(fg, bg) < 4.5
    ]
    assert not low, f"{theme}: under AA: {low}"
    # Hierarchy: a note stays dimmer than the name it explains.
    name_l = _lum(by["csv-counter-name"][0][1])
    note_l = _lum(by["csv-counter-note"][0][1])
    bg_l = _lum(by["csv-counter-note"][0][2])
    assert abs(note_l - bg_l) < abs(name_l - bg_l), (theme, name_l, note_l, bg_l)
