"""
tests/snapshot_panels/test_home_overlay_aria_hidden.py
S144-U-312 (s144 uiux): the Home panel is exposed to assistive tech
whenever it is on screen, and hidden from it whenever it is not.

THE DEFECT. web/css/panels/home.css forces the panel visible on the Home
view (`body[data-view="home"] .home-overlay { display: flex !important }`,
the 2026-04-29 user request), whatever the `hidden` class says. But
web/index.html ships `#home-overlay` with aria-hidden="true", and
web/js/main.js `renderHomePanel` set aria-hidden from `_homeShouldShow`
(state.mode === "client" and no ChampSelect / InProgress phase), not from
what the CSS actually shows. MEASURED headless under /?ui_mock=1#home at
1920x920 before the fix: the panel is display:flex on screen, yet
aria-hidden="true", and a CDP accessibility read reports every RECENT card
(a role=button control since S144-U-311) as ignored for
"ariaHiddenSubtree" - the launcher tiles, mode tabs and RECENT cards were
a hidden subtree holding focusable controls (WCAG 4.1.2; axe
aria-hidden-focus).

THE FIX. aria-hidden on #home-overlay follows the computed display: it is
"false" whenever the panel is rendered and "true" whenever it is
display:none. It is re-synced where either input changes - applyView
(body[data-view]) and renderHomePanel (the `hidden` class).

WHAT IS MEASURED (headless Chromium, computed values and the CDP
accessibility tree, never a grep):
  - on the Home view the panel is displayed and aria-hidden is not "true",
    both before and after a state poll runs renderHomePanel's not-shown
    branch (state.mode is not "client" under ui_mock);
  - each RECENT card is a non-ignored AX node with role button and a
    non-empty accessible name;
  - on another view the panel is display:none and aria-hidden="true", and
    returning to Home exposes it again.
"""
import json
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
CARDS = "#home-recent-list .home-recent-card"

_HIST = json.loads(
    (ROOT / "web" / "data" / "ui_mock" / "history.json").read_text(
        encoding="utf-8")
)
_HIST_ROWS = _HIST["scopes"]["14d"]["sessions"][0]["matches"]
_HOME = json.loads(
    (ROOT / "web" / "data" / "ui_mock" / "home.json").read_text(
        encoding="utf-8")
)

_STATE_JS = """() => {
  const o = document.getElementById('home-overlay');
  return {
    display: getComputedStyle(o).display,
    ariaHidden: o.getAttribute('aria-hidden'),
    hiddenClass: o.classList.contains('hidden'),
    view: document.body.dataset.view,
  };
}"""


def _recent():
    # The History fixture's own rows (timestamped, so each card is a
    # role=button control); no real game data.
    out = []
    for m in _HIST_ROWS[:3]:
        out.append({
            "champion": m["champion"], "mode": m["mode"],
            "kda": m["kda"], "grade": m["grade"],
            "timestamp": m["timestamp"], "duration_s": m["duration_s"],
            "win": m.get("win"), "items": [],
        })
    return out


def _open(pw_browser, mock_server):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920}
    )
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    body = dict(_HOME)
    body["recent"] = _recent()
    page.route("**/data/ui_mock/home.json", lambda r: r.fulfill(
        status=200, content_type="application/json", body=json.dumps(body)))
    page.goto(
        mock_server.url + "/?ui_mock=1&mode=sr#home",
        wait_until="domcontentloaded",
        timeout=15_000,
    )
    page.wait_for_function(
        "document.body.dataset.view === 'home'", timeout=10_000
    )
    page.wait_for_function(
        f"document.querySelectorAll('{CARDS}').length === 3",
        timeout=10_000,
    )
    return ctx, page, errors


def _close(ctx, page, errors):
    page.close()
    ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def _ax_cards(page):
    cdp = page.context.new_cdp_session(page)
    try:
        root = cdp.send("DOM.getDocument", {"depth": 0})["root"]["nodeId"]
        ids = cdp.send(
            "DOM.querySelectorAll", {"nodeId": root, "selector": CARDS}
        )["nodeIds"]
        out = []
        for nid in ids:
            nodes = cdp.send(
                "Accessibility.getPartialAXTree",
                {"nodeId": nid, "fetchRelatives": False},
            )["nodes"]
            n = nodes[0]
            out.append({
                "ignored": bool(n.get("ignored")),
                "reasons": [r.get("name") for r in n.get("ignoredReasons", [])],
                "role": (n.get("role") or {}).get("value"),
                "name": ((n.get("name") or {}).get("value") or "").strip(),
            })
        return out
    finally:
        cdp.detach()


def _assert_exposed(page, where):
    st = page.evaluate(_STATE_JS)
    assert st["view"] == "home", (where, st)
    assert st["display"] != "none", (where, st)
    assert st["ariaHidden"] != "true", (
        f"{where}: #home-overlay is on screen (display {st['display']}) "
        f"but aria-hidden={st['ariaHidden']!r}: {st}"
    )
    cards = _ax_cards(page)
    assert len(cards) == 3, (where, cards)
    for i, c in enumerate(cards):
        assert not c["ignored"], (
            f"{where}: RECENT card {i} is ignored by the AX tree: {c}")
        assert c["role"] == "button", (where, i, c)
        assert c["name"], (where, i, c)


def test_home_panel_is_exposed_on_the_home_view(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        _assert_exposed(page, "after boot")
    finally:
        _close(ctx, page, errors)


def test_home_panel_stays_exposed_after_a_state_poll(mock_server, pw_browser):
    """A state poll runs renderHomePanel; under ui_mock state.mode is not
    "client", so it takes the not-shown branch (adds `hidden`). The CSS
    still shows the panel on the Home view, so it must stay exposed."""
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        # Precondition: the not-shown branch has run (it adds `hidden`).
        # If it never does, this test would not exercise that branch.
        page.wait_for_function(
            "document.getElementById('home-overlay')"
            ".classList.contains('hidden')",
            timeout=10_000,
        )
        _assert_exposed(page, "after renderHomePanel's not-shown branch")
    finally:
        _close(ctx, page, errors)


def test_home_panel_is_hidden_off_home_and_back(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        page.evaluate("location.hash = '#history'")
        page.wait_for_function(
            "document.body.dataset.view === 'history'", timeout=10_000
        )
        page.wait_for_function(
            "getComputedStyle(document.getElementById('home-overlay'))"
            ".display === 'none'",
            timeout=10_000,
        )
        st = page.evaluate(_STATE_JS)
        assert st["ariaHidden"] == "true", (
            f"off Home the panel is display:none but aria-hidden="
            f"{st['ariaHidden']!r}: {st}"
        )
        page.evaluate("location.hash = '#home'")
        page.wait_for_function(
            "document.body.dataset.view === 'home'", timeout=10_000
        )
        page.wait_for_function(
            f"document.querySelectorAll('{CARDS}').length === 3",
            timeout=10_000,
        )
        _assert_exposed(page, "back on Home")
    finally:
        _close(ctx, page, errors)
