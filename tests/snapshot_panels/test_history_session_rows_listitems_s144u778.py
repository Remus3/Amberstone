"""
tests/snapshot_panels/test_history_session_rows_listitems_s144u778.py
The History SESSIONS list owns its rows as list items (s144 lane uiux,
S144-U-778, slice 1 of 2: the session rows).

S144-U-342 made each History session row a keyboard control by putting
role=button and tabindex=0 on the row's own <li>. An explicit role replaces
the implicit listitem role, so ul#history-session-list (named "SESSIONS"
since S144-U-777) owned no list item at all. MEASURED headless before the
fix (/?ui_mock=1#history, the served fixture, 1920 x 920, Chromium CDP
Accessibility.getFullAXTree): the list node had 5 children, all role
button, 0 listitem - so a screen reader announced "SESSIONS, list" with no
item count and no "1 of 5" position, and axe's `list` rule (a ul may only
own li / script / template children with their list semantics) fails.

RULING: the <li> stays a plain list item and holds the control. The row's
class, data-session-idx / data-session-date, .active, role=button,
tabindex=0, aria-pressed and aria-label move together onto one inner
<div class="history-session-row"> that fills the item, so every
.history-session-row rule (surface, hover border, --info pick fill, --accent
focus ring, W-L chip colours) paints the same box it painted before; the
<li> carries no class, role, tabindex or listener. Measured paint diff
after the move: 0 pixels in six states (idle, hover, picked, Tab focus,
keyboard focus, Enter pick), crop of the list plus its ring margin.

The History MATCHES / Session MATCHES / Home recent match rows keep the
same defect (a role=button <li> wired in _wireMatchRowToHistoricalPgr);
they are slice 2, filed separately.
"""

from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

LIST = "#history-session-list"
SESSIONS = ["2026-05-22", "2026-05-20", "2026-05-18", "2026-05-15", "2026-05-12"]
_SHEET = "*, *::before, *::after { transition: none !important; animation: none !important; }"

_DOM_JS = r"""(sel) => [...document.querySelector(sel).children].map((li) => {
  const ctl = li.querySelectorAll('[role="button"]');
  const row = li.querySelectorAll('.history-session-row');
  const c = ctl[0] || null;
  const lr = li.getBoundingClientRect();
  const cr = c ? c.getBoundingClientRect() : null;
  return {
    tag: li.tagName,
    liRole: li.getAttribute('role'),
    liTab: li.getAttribute('tabindex'),
    liClass: li.className,
    controls: ctl.length,
    rows: row.length,
    same: !!c && row[0] === c,
    ctlTag: c ? c.tagName : null,
    tabIndex: c ? c.tabIndex : null,
    pressed: c ? c.getAttribute('aria-pressed') : null,
    label: c ? (c.getAttribute('aria-label') || '') : '',
    date: c ? (c.dataset.sessionDate || null) : null,
    // The control fills its item: no wrapper box shows around the row.
    fills: !!cr && Math.abs(cr.left - lr.left) < 0.5 && Math.abs(cr.right - lr.right) < 0.5
      && Math.abs(cr.top - lr.top) < 0.5 && Math.abs(cr.bottom - lr.bottom) < 0.5,
  };
})"""


def _open(pw_browser, mock_server):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/?ui_mock=1#history", wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "(sel) => document.body.dataset.view === 'history'"
        " && document.querySelectorAll(sel + ' .history-session-row').length === 5",
        arg=LIST,
        timeout=12_000,
    )
    page.add_style_tag(content=_SHEET)
    page.wait_for_timeout(200)
    return ctx, page, errors


def _ax_list(ctx, page):
    """(role, name, child roles, [(child role, its child roles, names)])
    of ul#history-session-list in Chromium's accessibility tree."""
    cdp = ctx.new_cdp_session(page)
    obj = cdp.send("Runtime.evaluate", {
        "expression": f"document.querySelector('{LIST}')"})["result"]
    assert obj.get("objectId"), "no session list"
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
    return role(node), name(node), [role(k) for k in kids], items


def test_the_session_list_owns_five_list_items(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        role, name, kid_roles, items = _ax_list(ctx, page)
        labels = page.evaluate(
            "(sel) => [...document.querySelectorAll(sel + ' .history-session-row')]"
            ".map((r) => r.getAttribute('aria-label'))", LIST)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert role == "list", role
    assert name == "SESSIONS", name
    assert kid_roles == ["listitem"] * 5, kid_roles
    for (r, sub_roles, sub_names), label, date in zip(items, labels, SESSIONS):
        assert r == "listitem", items
        # Each item holds exactly one control: the pick button, named as
        # S144-U-342 named the row.
        assert sub_roles == ["button"], items
        assert sub_names == [label], (sub_names, label)
        assert label.startswith(date + ", "), label
        assert label.endswith(" - show its matches"), label


def test_the_control_moved_into_the_item_whole(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        rows = page.evaluate(_DOM_JS, LIST)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert len(rows) == 5, rows
    for r, date in zip(rows, SESSIONS):
        assert r["tag"] == "LI", r
        # The item is a bare list item: no role, no tabindex, no row class.
        assert r["liRole"] is None and r["liTab"] is None, r
        assert r["liClass"] == "", r
        # One control, and it IS the .history-session-row the stylesheet
        # paints, so the row rules reach the focused element.
        assert r["controls"] == 1 and r["rows"] == 1 and r["same"], r
        assert r["ctlTag"] == "DIV", r
        assert r["tabIndex"] == 0, r
        assert r["pressed"] == "false", r
        assert r["date"] == date, r
        assert r["fills"], r


def test_this_test_file_is_ascii():
    raw = Path(__file__).read_bytes()
    assert [b for b in raw if b > 0x7F] == []
    assert b"\r\n" not in raw
