"""
tests/snapshot_panels/test_pgr_view_nav_manual_s144u622.py
S144-U-622 (s144 uiux): the three Post Game Review navigation controls
(the archive view's Back, the live view's champion link and its Go to
Review tab) record their target as the operator's manual view pick, so
the next launch of the dashboard opens where the operator went.

THE DEFECT. Each control set `location.hash`, then probed
`window._viewSaveManual` and `window._viewResolveAndApply`. Both are
closures inside web/js/main.js and nothing in web/ assigns them to
window, so both probes always missed (found by the S144-U-621 sweep).
The hash routed the view, but the stored manual pick
(localStorage `rc-view-manual`) was never written. The rc-shell window
loads the dashboard origin with no hash, so the next launch resolved the
view from that stale pick:
  - Back from an archive review left `historical-pgr` stored, and the
    next launch opened the archive frame on "no match selected" instead
    of History;
  - the champion link and Go to Review stored nothing (or whatever pick
    came before), so the next launch dropped the History / Replay view
    the operator had moved to.

THE FIX. web/js/lib/state.js exports `requestView(id)`: it sets the hash
and dispatches `rc:view-nav`; main.js's view router listens and makes
the id the manual pick, the same path its own view menu takes. The three
controls call it in place of the dead probes.

WHAT IS MEASURED, headless Chromium under /?ui_mock=1&mode=sr, 1920x920:
after the click the shown view (body[data-view]) is the target and
`rc-view-manual` holds it; after a fresh load of the dashboard with NO
hash (what rc-shell loads) the shown view is still the target. A source
pin keeps every panel off the unset window probes.
"""
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_historical_pgr_text_contrast import (
    _open_archive, _open_live,
)

_REPO = Path(__file__).resolve().parents[2]
_PANELS = _REPO / "web" / "js" / "panels"


def _open_live_hero(page, url, theme):
    _open_live(page, url, theme)
    page.wait_for_function(
        "(() => { const e = document.getElementById('lm-champion-name');"
        " return !!e && !!e.dataset.champion; })()", timeout=10_000)
    return "view-last-match"


# (case id, opener, control clicked, target view)
_CASES = [
    ("archive-back", _open_archive, "#hpgr-back", "history"),
    ("live-champion-link", _open_live_hero, "#lm-champion-name", "history"),
    ("live-go-to-review", _open_live, "#lm-go-to-review", "replay"),
]

_READ = """() => {
  let manual = null;
  try { manual = localStorage.getItem('rc-view-manual'); } catch (_) {}
  return {view: document.body.dataset.view || '', manual: manual,
          hash: location.hash};
}"""


def _wait_view(page, target):
    try:
        page.wait_for_function(
            "(v) => document.body.dataset.view === v", arg=target,
            timeout=6_000)
    except Exception:  # noqa: BLE001 - the assert below names the miss
        pass
    return page.evaluate(_READ)


@pytest.mark.parametrize("case", _CASES, ids=[c[0] for c in _CASES])
def test_pgr_nav_control_records_the_manual_pick(
        case, mock_server, pw_browser):
    _cid, opener, control, target = case
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        opener(page, mock_server.url, "hextech")
        page.click(control)
        after_click = _wait_view(page, target)
        # A fresh launch: the rc-shell window loads the origin, no hash.
        page.goto("about:blank")
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "!!document.body.dataset.view", timeout=10_000)
        page.wait_for_timeout(600)
        after_launch = _wait_view(page, target)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]

    assert after_click["view"] == target, (
        f"the click did not route to {target}: {after_click}")
    assert after_click["manual"] == target, (
        f"the click left rc-view-manual={after_click['manual']!r}, "
        f"not {target!r}: {after_click}")
    assert after_launch["hash"] == "", after_launch
    assert after_launch["view"] == target, (
        f"a no-hash launch opened {after_launch['view']!r}, not the "
        f"{target!r} view the operator moved to: {after_launch}")


def test_no_panel_probes_the_unset_view_router_globals():
    """main.js never assigns these closures to window, so a probe of them
    always misses (S144-U-621 sweep). Panels go through requestView."""
    pat = re.compile(r"window\.(_viewSaveManual|_viewResolveAndApply)\b")
    hits = []
    for p in sorted(_PANELS.glob("*.js")):
        for n, line in enumerate(
                p.read_text(encoding="utf-8").splitlines(), 1):
            if pat.search(line):
                hits.append(f"{p.name}:{n}")
    assert not hits, hits
    for name in ("last_match.js", "historical_pgr.js"):
        src = (_PANELS / name).read_text(encoding="utf-8")
        assert "requestView(" in src, f"{name} does not call requestView"
