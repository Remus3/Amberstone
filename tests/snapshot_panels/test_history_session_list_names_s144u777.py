"""Pin the History and Session view lists as named by their own heads.

tests/snapshot_panels/test_history_session_list_names_s144u777.py
S144-U-777 (s144 uiux), the History / Session sibling of S144-U-773,
S144-U-774 and S144-U-776 (name a list by its own head). Measured on the
parent (headless Chromium, CDP Accessibility, 1920x920, /?ui_mock=1):
  - #history: ul#history-session-list was an UNNAMED list under its own
    "SESSIONS" head, and ul#history-match-list an UNNAMED list under its
    own "MATCHES - <date> ..." head (the head JS retitles on every pick),
    so moving by list said "list, 5 items" and nothing more;
  - #session: ul#session-champs and ul#session-matches were UNNAMED lists
    under their own "REPLAYED CHAMPIONS" and "MATCHES" heads.
(WCAG 1.3.1, 2.4.6.)

Ruling pinned here:
  - each list is aria-labelledby its own visible head by a static id in
    web/index.html, so the name is the word a sighted user reads;
  - the SESSIONS head also holds the session count chip, so the word is
    wrapped in its own span (history-sessions-h) and the list names
    itself "SESSIONS", not "SESSIONS 5 sessions" (the list already says
    how many items it holds);
  - the History MATCHES list points at the existing #history-detail-head,
    so its name follows the head's retitle on every session pick;
  - paint is unchanged: ids, one span and aria-labelledby only.
"""
from __future__ import annotations

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

VIEWPORT = {"width": 1920, "height": 920}

# web/data/ui_mock/history.json scopes["14d"]: 5 sessions, newest first;
# the first one holds 4 games.
_SESSIONS = 5
_FIRST_DATE, _FIRST_GAMES = "2026-05-22", 4
# web/data/ui_mock/session.json: 6 matches; of its 5 champions only Jinx
# (2 games) is replayed, so REPLAYED CHAMPIONS holds one row.
_S_MATCHES, _S_CHAMPS = 6, 1

_STATIC = """() => {
  const one = (id) => document.querySelectorAll('[id="' + id + '"]').length;
  const by = (id) => {
    const el = document.getElementById(id);
    return el ? el.getAttribute('aria-labelledby') : null;
  };
  const txt = (id) => {
    const el = document.getElementById(id);
    return el ? el.textContent.trim() : null;
  };
  const near = (a, b) => {
    const x = document.getElementById(a), y = document.getElementById(b);
    return !!(x && y && x.closest('.history-card, .session-card')
      === y.closest('.history-card, .session-card'));
  };
  return {
    hsBy: by('history-session-list'), hsHead: txt('history-sessions-h'),
    hsNear: near('history-sessions-h', 'history-session-list'),
    hmBy: by('history-match-list'),
    hmNear: near('history-detail-head', 'history-match-list'),
    scBy: by('session-champs'), scHead: txt('session-champs-h'),
    scNear: near('session-champs-h', 'session-champs'),
    smBy: by('session-matches'), smHead: txt('session-matches-h'),
    smNear: near('session-matches-h', 'session-matches'),
    uniq: [one('history-sessions-h'), one('history-detail-head'),
           one('session-champs-h'), one('session-matches-h')],
  };
}"""


def _ax(ctx, page, expr):
    """Chromium's node for the element expr evaluates to: (role, name,
    listitem children, row children), or None when the accessibility tree
    ignores it. A row is a listitem or a role=button row. Every row of
    these lists is a list item now: the session rows since S144-U-778
    (test_history_session_rows_listitems_s144u778.py), the History and
    Session match rows since S144-U-779
    (test_match_rows_listitems_s144u779.py)."""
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
    roles = [(k.get("role") or {}).get("value") for k in kids]
    return ((node.get("role") or {}).get("value"),
            " ".join(((node.get("name") or {}).get("value") or "").split()),
            roles.count("listitem"),
            sum(1 for r in roles if r in ("listitem", "button")))


def _open(pw_browser, mock_server, view, ready):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport=VIEWPORT)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/?ui_mock=1#" + view,
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(ready, timeout=10_000)
    page.wait_for_timeout(150)
    return ctx, page, errors


@pytest.fixture
def history(pw_browser, mock_server):
    ctx, page, errors = _open(
        pw_browser, mock_server, "history",
        "() => document.body.dataset.view === 'history' && document"
        f".querySelectorAll('#history-session-list .history-session-row').length === {_SESSIONS}")
    yield ctx, page
    ctx.close()
    assert not errors, f"page errors: {errors}"


@pytest.fixture
def session(pw_browser, mock_server):
    ctx, page, errors = _open(
        pw_browser, mock_server, "session",
        "() => document.body.dataset.view === 'session' && document"
        f".querySelectorAll('#session-matches .history-match-row').length === {_S_MATCHES}")
    yield ctx, page
    ctx.close()
    assert not errors, f"page errors: {errors}"


def test_heads_are_static_unique_and_beside_their_lists(history):
    _ctx, page = history
    s = page.evaluate(_STATIC)
    assert s["hsBy"] == "history-sessions-h", s
    assert s["hsHead"] == "SESSIONS", s
    assert s["hsNear"], s
    assert s["hmBy"] == "history-detail-head", s
    assert s["hmNear"], s
    assert s["scBy"] == "session-champs-h", s
    assert s["scHead"] == "REPLAYED CHAMPIONS", s
    assert s["scNear"], s
    assert s["smBy"] == "session-matches-h", s
    assert s["smHead"] == "MATCHES", s
    assert s["smNear"], s
    assert s["uniq"] == [1, 1, 1, 1], s


def test_history_session_list_is_named_by_its_head_not_its_count(history):
    ctx, page = history
    got = _ax(ctx, page, "document.getElementById('history-session-list')")
    assert got is not None, "session list ignored by the accessibility tree"
    role, name, _items, rows = got
    assert role == "list", got
    # The count chip (#history-session-count) stays out of the name.
    assert name.casefold() == "sessions", got
    # S144-U-778: every session row is a list item holding its control.
    assert _items == rows == _SESSIONS, got


def test_history_match_list_name_follows_the_picked_session(history):
    ctx, page = history
    got = _ax(ctx, page, "document.getElementById('history-match-list')")
    assert got is not None, "match list ignored by the accessibility tree"
    assert got[0] == "list" and got[1].casefold() == "select a session", got
    page.locator("#history-session-list .history-session-row").first.click()
    page.wait_for_function(
        "(n) => document.querySelectorAll("
        "'#history-match-list .history-match-row').length === n",
        arg=_FIRST_GAMES, timeout=10_000)
    page.wait_for_timeout(150)
    head = page.evaluate(
        "document.getElementById('history-detail-head').textContent")
    got = _ax(ctx, page, "document.getElementById('history-match-list')")
    assert got is not None, "match list ignored with a session picked"
    role, name, _items, rows = got
    assert role == "list", got
    # Chromium's computed name carries the head's text-transform
    # (uppercase), so "4g" in the DOM is "4G" in the name.
    assert name.casefold() == " ".join(head.split()).casefold(), (got, head)
    assert name.startswith("MATCHES") and _FIRST_DATE in name, got
    # S144-U-779: every match row is a list item holding its control.
    assert _items == rows == _FIRST_GAMES, got


def test_session_lists_are_named_by_their_heads(session):
    ctx, page = session
    got = _ax(ctx, page, "document.getElementById('session-matches')")
    assert got is not None, "session match list ignored"
    # S144-U-779: every match row is a list item holding its control.
    assert got[:2] == ("list", "MATCHES") and got[2] == got[3] == _S_MATCHES, got
    shown = page.evaluate(
        "(() => { const c = document.getElementById('session-champs-card');"
        " return !!c && !c.hidden && getComputedStyle(c).display !== 'none'; })()")
    assert shown, "REPLAYED CHAMPIONS card hidden with a replayed champion"
    got = _ax(ctx, page, "document.getElementById('session-champs')")
    assert got is not None, "replayed champions list ignored"
    role, name, items, rows = got
    assert role == "list", got
    assert name.casefold() == "replayed champions", got
    # Plain (non-control) rows: each one is a listitem.
    assert items == rows == _S_CHAMPS, got
