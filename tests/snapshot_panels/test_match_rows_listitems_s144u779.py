"""
tests/snapshot_panels/test_match_rows_listitems_s144u779.py
The History MATCHES and Session MATCHES lists own their rows as list items
(s144 lane uiux, S144-U-779, slice 2 of S144-U-778: the match rows).

HIST1 made a match row with a timestamp a keyboard control: web/js/main.js
`_wireMatchRowToHistoricalPgr` put role=button and tabindex=0 on the row's
own <li>. An explicit role replaces the implicit listitem role, so
ul#history-match-list ("MATCHES") and ul#session-matches ("MATCHES") owned
no list item for any wired row. MEASURED headless before the fix
(/?ui_mock=1, the served fixtures, 1920 x 920, Chromium CDP
Accessibility.getFullAXTree): the Session MATCHES list had 6 children, all
role button, 0 listitem; the History MATCHES list for the first session had
4 children, all role button. A screen reader announced "MATCHES, list" with
no item count and no "1 of 6" position, and axe's `list` rule fails.

RULING (the S144-U-778 session-row shape): a WIRED row's <li> stays a bare
list item and holds one inner <div class="history-match-row ..."> carrying
the row class, data-match-ts / data-result / data-champion / data-mode /
data-grade, .result-win / .result-loss, .history-match-row-clickable,
role=button, tabindex=0 and the listeners. Every row rule is class-based
(`.history-match-row > .hmr-name`, `:has(> .hmr-name)`, `::before` result
glyph), so it paints the same box. An INERT row (no timestamp: nothing to
open) is not a control, so it stays the plain <li class="history-match-row">
it was, with no wrapper. The deep link from Home RECENT still focuses the
control (S144-U-311).

The routed payloads are the served ui_mock fixtures with one match
timestamp blanked (the test_match_row_inert_affordance.py method); no game
data.
"""

import json
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
_SESSION = json.loads((ROOT / "web" / "data" / "ui_mock" / "session.json").read_text(encoding="utf-8"))
_HISTORY = json.loads((ROOT / "web" / "data" / "ui_mock" / "history.json").read_text(encoding="utf-8"))
S_LIST = "#session-matches"
H_LIST = "#history-match-list"
H_SESSIONS = "#history-session-list .history-session-row"
INERT = 1  # the match whose timestamp is blanked
DEEP_TS = "2026-05-20 21:30:00"
_SHEET = "*, *::before, *::after { transition: none !important; animation: none !important; }"

_DOM_JS = r"""(sel) => [...document.querySelector(sel).children].map((li) => {
  const ctl = li.querySelectorAll('[role="button"]');
  const rows = li.querySelectorAll('.history-match-row');
  const c = ctl[0] || null;
  const lr = li.getBoundingClientRect();
  const cr = c ? c.getBoundingClientRect() : null;
  return {
    tag: li.tagName,
    liRole: li.getAttribute('role'),
    liTab: li.getAttribute('tabindex'),
    liClass: li.className,
    liTs: li.dataset.matchTs || null,
    controls: ctl.length,
    rows: rows.length,
    same: !!c && rows[0] === c,
    ctlTag: c ? c.tagName : null,
    ctlClass: c ? c.className : '',
    tabIndex: c ? c.tabIndex : null,
    ts: c ? (c.dataset.matchTs || null) : null,
    result: c ? (c.dataset.result || null) : null,
    hasName: !!(c && c.querySelector(':scope > .hmr-name')),
    fills: !!cr && Math.abs(cr.left - lr.left) < 0.5 && Math.abs(cr.right - lr.right) < 0.5
      && Math.abs(cr.top - lr.top) < 0.5 && Math.abs(cr.bottom - lr.bottom) < 0.5,
  };
})"""


def _session_body():
    body = json.loads(json.dumps(_SESSION))
    body["matches"][INERT]["timestamp"] = ""
    return body


def _history_body():
    body = json.loads(json.dumps(_HISTORY))
    for scope in body["scopes"].values():
        for sess in scope.get("sessions", []):
            if len(sess.get("matches") or []) > INERT:
                sess["matches"][INERT]["timestamp"] = ""
    return body


def _open(pw_browser, mock_server, view, *, blank=True, init=None):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    if init:
        page.add_init_script(init)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    if blank:
        page.route(
            "**/data/ui_mock/session.json",
            lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(_session_body())),
        )
        page.route(
            "**/data/ui_mock/history.json",
            lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(_history_body())),
        )
    page.goto(mock_server.url + f"/?ui_mock=1#{view}", wait_until="domcontentloaded", timeout=15_000)
    return ctx, page, errors


def _open_session(pw_browser, mock_server):
    ctx, page, errors = _open(pw_browser, mock_server, "session")
    page.wait_for_function(
        "(s) => document.body.dataset.view === 'session'"
        " && document.querySelectorAll(s + ' .history-match-row').length === 6",
        arg=S_LIST,
        timeout=12_000,
    )
    page.add_style_tag(content=_SHEET)
    return ctx, page, errors


def _open_history(pw_browser, mock_server):
    ctx, page, errors = _open(pw_browser, mock_server, "history")
    page.wait_for_function(
        "(s) => document.body.dataset.view === 'history' && document.querySelectorAll(s).length >= 2",
        arg=H_SESSIONS,
        timeout=12_000,
    )
    page.locator(H_SESSIONS).first.click()
    page.wait_for_function(
        "(s) => document.querySelectorAll(s + ' .history-match-row').length === 4",
        arg=H_LIST,
        timeout=12_000,
    )
    page.add_style_tag(content=_SHEET)
    return ctx, page, errors


def _ax_list(ctx, page, sel):
    """(role, child roles, [(child role, its child roles, names)]) of the
    list in Chromium's accessibility tree."""
    cdp = ctx.new_cdp_session(page)
    obj = cdp.send("Runtime.evaluate", {"expression": f"document.querySelector('{sel}')"})["result"]
    assert obj.get("objectId"), f"no list {sel}"
    node = cdp.send("Accessibility.getPartialAXTree", {
        "objectId": obj["objectId"], "fetchRelatives": False,
    })["nodes"][0]
    full = {n["nodeId"]: n for n in cdp.send("Accessibility.getFullAXTree")["nodes"]}
    cdp.detach()

    def role(n):
        return (n.get("role") or {}).get("value")

    def name(n):
        return " ".join(((n.get("name") or {}).get("value") or "").split())

    kids = [full.get(c, {}) for c in node.get("childIds") or []]
    items = []
    for k in kids:
        sub = [full.get(c, {}) for c in k.get("childIds") or []]
        items.append((role(k), [role(s) for s in sub], [name(s) for s in sub]))
    return role(node), [role(k) for k in kids], items


def _check(rows, items, n, *, stamps_ts):
    assert len(rows) == n, rows
    assert [r for r, _s, _n in items] == ["listitem"] * n, items
    for i, (r, (_role, sub_roles, sub_names)) in enumerate(zip(rows, items)):
        assert r["tag"] == "LI", r
        if i == INERT:
            # No timestamp: nothing to open, so no control and no wrapper -
            # the plain row <li> it always was.
            assert "button" not in sub_roles, (i, sub_roles)
            assert r["controls"] == 0 and r["rows"] == 0, r
            assert r["liRole"] is None and r["liTab"] is None, r
            assert "history-match-row" in r["liClass"].split(), r
            assert "history-match-row-clickable" not in r["liClass"].split(), r
            continue
        # A wired row: the item holds exactly one control, named by its text.
        assert sub_roles == ["button"], (i, items)
        assert sub_names and sub_names[0], (i, sub_names)
        assert r["liRole"] is None and r["liTab"] is None, r
        assert r["liClass"] == "" and r["liTs"] is None, r
        assert r["controls"] == 1 and r["rows"] == 1 and r["same"], r
        assert r["ctlTag"] == "DIV", r
        assert "history-match-row-clickable" in r["ctlClass"].split(), r
        assert r["tabIndex"] == 0, r
        # Only a History row carries the deep-link key (s218 v6).
        assert bool(r["ts"]) is stamps_ts, r
        assert r["hasName"], r
        assert r["fills"], r


def test_the_session_matches_list_owns_six_list_items(mock_server, pw_browser):
    ctx, page, errors = _open_session(pw_browser, mock_server)
    try:
        role, _kids, items = _ax_list(ctx, page, S_LIST)
        rows = page.evaluate(_DOM_JS, S_LIST)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert role == "list", role
    _check(rows, items, 6, stamps_ts=False)


def test_the_history_matches_list_owns_four_list_items(mock_server, pw_browser):
    ctx, page, errors = _open_history(pw_browser, mock_server)
    try:
        role, _kids, items = _ax_list(ctx, page, H_LIST)
        rows = page.evaluate(_DOM_JS, H_LIST)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert role == "list", role
    _check(rows, items, 4, stamps_ts=True)
    # The result tint rides the control (the class moved with the content).
    assert {r["result"] for i, r in enumerate(rows) if i != INERT} <= {"win", "loss", "remake", "unknown"}


def test_the_filtered_history_list_owns_list_items(mock_server, pw_browser):
    """The global filtered path (_historyApplyFilters) builds rows through
    the same helper, so it owns list items too."""
    ctx, page, errors = _open(pw_browser, mock_server, "history", blank=False)
    try:
        page.wait_for_function(
            "(s) => document.body.dataset.view === 'history' && document.querySelectorAll(s).length >= 2",
            arg=H_SESSIONS,
            timeout=12_000,
        )
        page.locator('#history-filter-result .history-filter-rbtn[data-result="win"]').click()
        page.wait_for_function(
            "() => /^FILTERED/.test((document.getElementById('history-detail-head') || {}).textContent || '')",
            timeout=12_000,
        )
        role, kids, _items = _ax_list(ctx, page, H_LIST)
        rows = page.evaluate(_DOM_JS, H_LIST)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert role == "list", role
    assert rows and kids == ["listitem"] * len(rows), kids
    for r in rows:
        assert r["tag"] == "LI" and r["liRole"] is None, r
        assert r["controls"] == 1 and r["same"] and r["fills"], r


def test_the_deep_link_focuses_the_control(mock_server, pw_browser):
    init = f"try {{ sessionStorage.setItem('rc-history-focus-ts', {json.dumps(DEEP_TS)}); }} catch (_) {{}}"
    ctx, page, errors = _open(pw_browser, mock_server, "history", blank=False, init=init)
    try:
        page.wait_for_function(
            "() => { const a = document.activeElement;"
            " return !!a && a.classList.contains('history-match-row'); }",
            timeout=12_000,
        )
        got = page.evaluate("""() => {
          const a = document.activeElement;
          return {tag: a.tagName, role: a.getAttribute('role'), ts: a.dataset.matchTs,
                  parent: a.parentElement.tagName,
                  parentRole: a.parentElement.getAttribute('role'),
                  focused: a.classList.contains('is-focused')};
        }""")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert got == {"tag": "DIV", "role": "button", "ts": DEEP_TS, "parent": "LI",
                   "parentRole": None, "focused": True}, got


def test_this_test_file_is_ascii():
    raw = Path(__file__).read_bytes()
    assert [b for b in raw if b > 0x7F] == []
    assert b"\r\n" not in raw
