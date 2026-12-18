"""S144-U-959: the Champ Select ui_mock preview never writes to the client.

tests/snapshot_panels/test_csv_mock_preview_no_lcu_write_s144u959.py (s144
uiux): a ?ui_mock=1 page sends nothing to the League client on its own.

MEASURED before the fix (headless Chromium, /?ui_mock=1&mode=<sr|aram|arena>
#champ-select, fetch recorder installed before any page script):
- every load sent two LCU writes with no user action, from
  renderChampSelectView -> _csvRenderCentralPane -> _csvMaybePushBuildsToLCU:
  POST /api/lcu-cmd {"cmd": "delete_stale_rc_item_sets", "active_champion":
  "Jinx", ...} and POST /api/lcu-cmd {"cmd": "apply_item_sets_batch", "sets":
  [the fixture's Jinx builds, "RC 1: Builds for Jinx - Crit", ...]};
- once the rune-page model held a pushable page, the render-driven
  _csvPushFollowedRune(..., {reassert: true}) also sent POST
  /api/loadout/apply {push_runes: true}, and again ~2 s later.

Why it matters: the recipes (docs/UI_CAPTURE_RECIPES.md) open this preview on
the LIVE dashboard. tools/lcu_agent.py apply_item_sets_batch needs only
/lol-summoner/v1/current-summoner, so with the client logged in the preview
wrote the fixture's item sets into the operator's account and wiped their
other RC- sets; and main.js _csResolveLcu returns the fixture under ui_mock
even while a real champ select is up, so a preview pushed the fixture's
builds into a real session. The old comment "NOOP in mock mode (LCU agent
returns 'no summoner')" held only with the client closed.

Contract pinned here:
- under ?ui_mock=1 a render sends no /api/lcu-cmd and no /api/loadout/apply
  (sr / aram / arena), including the followed-rune push and its re-assert;
- a USER action under ?ui_mock=1 still writes (a rune side option click
  sends one runes-only /api/loadout/apply) - positive control 1: the
  recorder sees writes, and the guard is render-only;
- a LIVE champ select (no ui_mock, lcu served by /api/state) still
  auto-pushes on render - positive control 2: the guard is mock-only.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_champ_select_view import _MODE_CONTENT

ROOT = Path(__file__).resolve().parents[2]

# Records every POST to the two client-write routes, then passes it through.
_RECORDER = """
(() => {
  window.__lcuWrites = [];
  const orig = window.fetch;
  window.fetch = function (u, o) {
    const s = String(u);
    if (o && String(o.method || '').toUpperCase() === 'POST'
        && (s.indexOf('/api/lcu-cmd') !== -1
            || s.indexOf('/api/loadout/apply') !== -1)) {
      let cmd = '';
      try { cmd = JSON.parse(o.body).cmd || ''; } catch (_e) { cmd = ''; }
      window.__lcuWrites.push({url: s.replace(/^.*\\/api\\//, '/api/'),
                               cmd: cmd, body: String(o.body || '')});
    }
    return orig.apply(this, arguments);
  };
})();
"""

# The followed-rune push only fires for a page some build can push, so the
# seed gives the active build a pushPageId (p2) - the shape
# /api/loadout/rune-pages serves (dashboard/routes_loadout.py).
_SEED = """() => {
  const side = document.querySelector('.csv-rune-side');
  const builds = document.querySelector('.csv-builds');
  const champ = side.dataset.champion;
  const buildId = side.dataset.buildId;
  const mode = builds ? (builds.dataset.mode || 'sr') : 'sr';
  window.__csvSeedRunePages(champ, mode, {
    pages: [
      {pageId: 'p1', keystone: 'Lethal Tempo',
       primary: 'Precision', secondary: 'Domination', perk_ids: []},
      {pageId: 'p2', keystone: 'Fleet Footwork',
       primary: 'Precision', secondary: 'Resolve', perk_ids: []},
    ],
    builds: [{buildId: buildId, recommendedPageId: 'p2', pushPageId: 'p2'},
             {buildId: buildId + ':alt', pushPageId: 'p1'}],
  });
  return {champ: champ, buildId: buildId};
}"""

_SETTLED = (
    "(() => { const b = document.querySelector('.csv-builds');"
    " const s = document.querySelector('.csv-rune-side');"
    " return !!(b && b.dataset.champion && s && s.dataset.buildId); })()"
)

# Longer than the followed-rune re-assert (setTimeout 2000 ms).
_QUIET_MS = 2600


def _open(pw_browser, mock_server, url, data=None):
    mock_server._store["data"] = data if data is not None else {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 1080})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_RECORDER)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + url, wait_until="domcontentloaded",
              timeout=15_000)
    return ctx, page, errors


def _writes(page):
    return page.evaluate("window.__lcuWrites")


@pytest.mark.parametrize("mode", ["sr", "aram", "arena"])
def test_mock_preview_render_sends_no_lcu_write(mode, mock_server, pw_browser):
    ctx, page, errors = _open(
        pw_browser, mock_server, f"/?ui_mock=1&mode={mode}#champ-select")
    try:
        page.wait_for_function(
            f"document.querySelectorAll('{_MODE_CONTENT[mode]}').length > 0",
            timeout=10_000)
        page.wait_for_function(_SETTLED, timeout=10_000)
        # The render really ran its push path: the chooser drew build rows.
        rows = page.evaluate(
            "document.querySelectorAll('.csv-build-row').length")
        assert rows > 0, f"[{mode}] the fixture drew no build rows"
        page.wait_for_timeout(_QUIET_MS)
        writes = _writes(page)
    finally:
        page.close()
        ctx.close()
    assert writes == [], (
        f"[{mode}] the ui_mock preview wrote to the client on render: "
        f"{[(w['url'], w['cmd']) for w in writes]}")
    assert not errors, f"JS errors [{mode}]: {errors[:3]}"


def test_mock_preview_followed_rune_push_is_render_silent(
        mock_server, pw_browser):
    ctx, page, errors = _open(
        pw_browser, mock_server, "/?ui_mock=1&mode=sr#champ-select")
    try:
        page.wait_for_function(_SETTLED, timeout=10_000)
        seeded = page.evaluate(_SEED)
        assert seeded["buildId"], seeded
        # The seed re-rendered with a pushable followed page (p2).
        sel = page.evaluate(
            "(() => { const o = document.querySelector("
            "'.csv-rune-side-opt.is-selected');"
            " return o ? o.dataset.pageId : null; })()")
        assert sel == "p2", f"the seeded page is not followed: {sel}"
        page.wait_for_timeout(_QUIET_MS)
        writes = _writes(page)
    finally:
        page.close()
        ctx.close()
    assert writes == [], (
        "the followed-rune render push (or its re-assert) wrote under "
        f"ui_mock: {[(w['url'], w['cmd']) for w in writes]}")
    assert not errors, f"JS errors: {errors[:3]}"


def test_mock_preview_user_rune_pick_still_writes(mock_server, pw_browser):
    """Positive control 1: the guard is render-only, a click still pushes."""
    ctx, page, errors = _open(
        pw_browser, mock_server, "/?ui_mock=1&mode=sr#champ-select")
    try:
        page.wait_for_function(_SETTLED, timeout=10_000)
        page.evaluate(_SEED)
        page.wait_for_timeout(300)
        before = len(_writes(page))
        page.locator('.csv-rune-side-opt[data-page-id="p1"]').click()
        page.wait_for_function(
            f"window.__lcuWrites.length > {before}", timeout=5_000)
        writes = _writes(page)[before:]
    finally:
        page.close()
        ctx.close()
    applies = [w for w in writes if w["url"].startswith("/api/loadout/apply")]
    assert len(applies) == 1, f"one rune push per pick, got {writes}"
    body = json.loads(applies[0]["body"])
    assert body["push_runes"] is True and body["push_items"] is False, body
    assert not errors, f"JS errors: {errors[:3]}"


def test_live_champ_select_render_still_auto_pushes(mock_server, pw_browser):
    """Positive control 2: the guard is mock-only, a live render pushes."""
    fx = json.loads((ROOT / "web" / "data" / "ui_mock"
                     / "champ_select_sr.json").read_text(encoding="utf-8"))
    lcu = {"phase": "ChampSelect", "champ_select": fx["champ_select"],
           "config": fx.get("config") or {}}
    ctx, page, errors = _open(
        pw_browser, mock_server, "/#champ-select", data={"lcu": lcu})
    try:
        page.wait_for_function(
            "window.__lcuWrites.some((w) => w.cmd === "
            "'delete_stale_rc_item_sets')", timeout=10_000)
        writes = _writes(page)
    finally:
        page.close()
        ctx.close()
    wipes = [w for w in writes if w["cmd"] == "delete_stale_rc_item_sets"]
    assert len(wipes) == 1, f"one stale-set wipe per champ, got {writes}"
    assert json.loads(wipes[0]["body"])["active_champion"], wipes[0]
    assert not errors, f"JS errors: {errors[:3]}"
