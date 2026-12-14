"""Pin the Replay view's lists and scoreboard table as named.

tests/snapshot_panels/test_replay_list_table_names_s144u776.py
S144-U-776 (s144 uiux), the Replay sibling of S144-U-773 / S144-U-774 (name
a list by its own head). Measured on the parent (headless Chromium, CDP
Accessibility, 1920x920, /?ui_mock=1#replay, first match picked):
  - ul#replay-match-list was an UNNAMED list under its own "RECENT
    MATCHES" head, so moving by list said "list, 4 items" and nothing more;
  - ol#replay-events-list was an UNNAMED list under its own "Timeline"
    title;
  - table.replay-grid was an UNNAMED table (no caption, no label), so
    moving by table said "table, 11 rows" with no word for what it holds;
  - its first column header read "T", one letter where the column is the
    player's team (the cells read B / R);
  - a match with no timeline events (the ui_mock ARAM row, which also
    stores no player rows, so its grid holds a note) still exposed
    the emptied ol as "list, 0 items" beside its own "No timeline events
    for this match." line (the S144-U-774 Decision branches case).
(WCAG 1.3.1, 2.4.6.)

Ruling pinned here:
  - each list is aria-labelledby its own visible head by a static id in
    web/index.html (replay-list-h, replay-events-h), so the name is the
    word a sighted user reads;
  - the scoreboard is aria-label "Scoreboard at the selected time", the
    wording of the minimap canvas beside it ("Champion positions at the
    selected time"); it has no visible head to point at;
  - the "T" header keeps its painted letter and is aria-label "Team";
  - an emptied timeline list is aria-hidden (web/js/panels/replay_events.js
    _renderEvents), not [hidden]: the section is a flex column with a gap,
    so removing the list from layout would move the empty line by one gap.
    Paint is unchanged: ids, labels and aria-hidden only.
"""
from __future__ import annotations

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

VIEWPORT = {"width": 1920, "height": 920}

# web/data/ui_mock/replay.json match rows, in list order.
_DRAFT, _ARAM = 0, 2
_DRAFT_EVENTS = 15
_MATCHES = 4

_STATIC = """() => {
  const one = (id) => document.querySelectorAll('[id="' + id + '"]').length;
  const lst = document.getElementById('replay-match-list');
  const lh = document.getElementById('replay-list-h');
  const ev = document.getElementById('replay-events-list');
  const eh = document.getElementById('replay-events-h');
  const th = document.querySelector('table.replay-grid thead th');
  return {
    listBy: lst ? lst.getAttribute('aria-labelledby') : null,
    listHead: lh ? lh.textContent.trim() : null,
    listSamePane: !!(lh && lst && lh.parentElement === lst.parentElement),
    evBy: ev ? ev.getAttribute('aria-labelledby') : null,
    evHead: eh ? eh.textContent.trim() : null,
    evSameSection: !!(eh && ev && eh.closest('section') === ev.closest('section')),
    uniq: [one('replay-list-h'), one('replay-events-h')],
    thText: th ? th.textContent.trim() : null,
  };
}"""


def _ax(ctx, page, expr):
    """Chromium's node for the element expr evaluates to: (role, name,
    listitem children), or None when the accessibility tree ignores it."""
    cdp = ctx.new_cdp_session(page)
    obj = cdp.send("Runtime.evaluate", {"expression": expr})["result"]
    assert obj.get("objectId"), f"no element for {expr}"
    node = cdp.send("Accessibility.getPartialAXTree", {
        "objectId": obj["objectId"], "fetchRelatives": False,
    })["nodes"][0]
    full = {n["nodeId"]: n for n in cdp.send("Accessibility.getFullAXTree")["nodes"]}
    cdp.detach()
    if node.get("ignored"):
        return None
    kids = [full.get(c, {}) for c in node.get("childIds") or []]
    items = sum(1 for k in kids
                if (k.get("role") or {}).get("value") == "listitem")
    return ((node.get("role") or {}).get("value"),
            ((node.get("name") or {}).get("value") or "").strip(), items)


def _open(pw_browser, mock_server):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport=VIEWPORT)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/?ui_mock=1#replay",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_selector("#replay-match-list .replay-match-row",
                           timeout=10_000)
    return ctx, page, errors


def _pick(page, n, events):
    page.locator("#replay-match-list .replay-match-row").nth(n).click()
    page.wait_for_function(
        "(n) => { const s = document.getElementById('replay-events-section');"
        " const e = document.getElementById('replay-events-empty');"
        " const rows = document.querySelectorAll("
        "   '#replay-events-list .replay-events-row').length;"
        " const champs = document.querySelectorAll("
        "   '#replay-grid-body td.replay-col-champ').length;"
        " return s && !s.hidden && (n ? (rows === n && champs > 0)"
        "   : (!e.hidden && rows === 0 && /^No timeline/.test(e.textContent.trim()))); }",
        arg=events, timeout=10_000)
    page.wait_for_timeout(150)


@pytest.fixture
def replay(pw_browser, mock_server):
    ctx, page, errors = _open(pw_browser, mock_server)
    yield ctx, page
    ctx.close()
    assert not errors, f"page errors: {errors}"


def test_heads_are_static_unique_and_beside_their_lists(replay):
    _ctx, page = replay
    s = page.evaluate(_STATIC)
    assert s["listBy"] == "replay-list-h", s
    assert s["listHead"] == "RECENT MATCHES", s
    assert s["listSamePane"], s
    assert s["evBy"] == "replay-events-h", s
    assert s["evHead"] == "Timeline", s
    assert s["evSameSection"], s
    assert s["uniq"] == [1, 1], s
    # The painted header letter is kept; only its spoken name changes.
    assert s["thText"] == "T", s


def test_match_list_is_named_by_its_head(replay):
    ctx, page = replay
    got = _ax(ctx, page, "document.getElementById('replay-match-list')")
    assert got is not None, "match list ignored by the accessibility tree"
    role, name, items = got
    assert role == "list", got
    assert name.casefold() == "recent matches", got
    assert items == _MATCHES, got


def test_timeline_list_is_named_by_its_title(replay):
    ctx, page = replay
    _pick(page, _DRAFT, _DRAFT_EVENTS)
    got = _ax(ctx, page, "document.getElementById('replay-events-list')")
    assert got is not None, "timeline list ignored with rows listed"
    role, name, items = got
    assert role == "list", got
    assert name.casefold() == "timeline", got
    assert items == _DRAFT_EVENTS, got


def test_scoreboard_table_is_named_and_team_header_says_team(replay):
    ctx, page = replay
    _pick(page, _DRAFT, _DRAFT_EVENTS)
    table = _ax(ctx, page, "document.querySelector('table.replay-grid')")
    assert table is not None, "scoreboard ignored by the accessibility tree"
    assert table[0] == "table", table
    assert table[1] == "Scoreboard at the selected time", table
    th = _ax(ctx, page,
             "document.querySelector('table.replay-grid thead th')")
    assert th is not None and th[0] == "columnheader", th
    assert th[1].casefold() == "team", th


def test_empty_timeline_list_is_not_exposed_and_comes_back(replay):
    ctx, page = replay
    # Rows first, so the empty case below is a list that HELD rows being
    # emptied by _renderEvents, not the markup's never-rendered state.
    _pick(page, _DRAFT, _DRAFT_EVENTS)
    assert _ax(ctx, page, "document.getElementById('replay-events-list')") \
        is not None, "timeline list ignored with rows listed"
    _pick(page, _ARAM, 0)
    empty = page.evaluate(
        "(() => { const e = document.getElementById('replay-events-empty');"
        " return [!e.hidden && getComputedStyle(e).display !== 'none',"
        " e.textContent.trim()]; })()")
    assert empty[0], empty
    assert empty[1] == "No timeline events for this match.", empty
    assert _ax(ctx, page, "document.getElementById('replay-events-list')") \
        is None, "an empty timeline list is exposed beside its empty line"
    # Control: rows listed again expose the list again, named.
    _pick(page, _DRAFT, _DRAFT_EVENTS)
    got = _ax(ctx, page, "document.getElementById('replay-events-list')")
    assert got is not None, "timeline list stayed hidden after rows came back"
    assert got[1].casefold() == "timeline" and got[2] == _DRAFT_EVENTS, got
