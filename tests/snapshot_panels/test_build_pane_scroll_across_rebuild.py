"""
S144-U-375 (s144 uiux; S144-U-374 FUTURE 1) - a focused BUILD pane keeps
its scroll position when it repaints.

THE DEFECT. web/js/panels/active_match.js _renderAmBuildBody rebuilds the
whole BUILD body (build.innerHTML = "") whenever its input signature changes
(an item buy, an enemy itemization shift, a rerank). S144-U-359 / S144-U-361
hand keyboard focus back to the same SHAPER stepper or Daemon Slayer item
icon, but they did it right after the build module was appended, BEFORE the
DEFENSE / COUNTER / THREATS sections under it were rebuilt. focus() makes
the browser lay the page out, and at that moment the body was short, so the
dashboard pane's scroller (.am-pane-build, overflow-y auto) clamped its
scrollTop to the short content; the trailing sections then came back, but
the scroll did not. A keyboard user who had scrolled the pane down lost
their place on every repaint of a game (measured headless under
?ui_mock=1&mode=sr#active-match, pane scrolled to its end: 1226 -> 1153 at
1920x920 and 1441 -> 1326 at 923x1280, with focus on "Increase damage" or
on a LIVE item icon; no change with nothing focused in the pane).

THE RULING (docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md, S144-U-375). The pane
hands focus back only once the whole body is rebuilt, so the layout focus()
forces sees the full content and the scroll stays where the player left it.

WHAT IS MEASURED (headless Chromium, the pane's own scrollTop / scrollHeight
and the active element, never a grep): pane scrolled to its end, focus on a
stepper or an item icon, the production rebuild path; scrollTop read right
after the synchronous rebuild and on every animation frame for 500 ms, no
scroll event fired, the content height unchanged (so a clamp is not a
legitimate shrink) and focus back on a NEW node with the same name. A
nothing-focused rebuild is the regression guard.
"""

import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

PANE = "#view-active-match .am-pane-build"
STEPPER = "#view-active-match .bm-shaper-strip .bm-shaper-btn[aria-label='Increase damage']"
ICON = "#view-active-match .bm-live .bm-strip [data-radial-item]"

_SHAPE_OK = {
    "ok": True,
    "baseline_pct": {"damage": 40, "survivability": 30, "utility": 30},
    "shaped_pct": {"damage": 50, "survivability": 25, "utility": 25},
}

# Focus a control (tagged so a restore onto a NEW node can be told apart),
# scroll the pane to its end, force the production rebuild (a stale stamp is
# what a changed input signature looks like to _renderAmBuildBody, then the
# mock envelope main.js feeds on every tick is rendered again) and read the
# pane synchronously and every animation frame for 500 ms.
_RUN = """async (sel) => {
    const m = await import('/js/panels/active_match.js');
    const fx = await (await fetch('/data/ui_mock/active_match_sr.json')).json();
    const pane = document.querySelector('@PANE@');
    let name = null;
    if (sel) {
        const el = document.querySelector(sel);
        el.focus({ preventScroll: true });
        el.__u375 = 1;
        name = el.getAttribute('aria-label');
    } else if (document.activeElement) {
        document.activeElement.blur();
    }
    pane.scrollTop = pane.scrollHeight;
    await new Promise((r) => requestAnimationFrame(r));
    await new Promise((r) => requestAnimationFrame(r));
    const before = { st: pane.scrollTop, sh: pane.scrollHeight, ch: pane.clientHeight };
    let scrolls = 0;
    pane.addEventListener('scroll', () => { scrolls += 1; });
    const body = document.querySelector('#view-active-match .bm-shaper').closest('[data-am-build-sig]');
    body.dataset.amBuildSig = 'stale-s144u375';
    m.renderActiveMatch(fx.coach || {}, {
        mode: fx.mode || 'sr',
        lcuPhase: fx.phase || 'InProgress',
        liveclient: fx.liveclient || null,
    });
    const rebuilt = body.dataset.amBuildSig !== 'stale-s144u375';
    const sts = [pane.scrollTop];
    const t0 = performance.now();
    while (performance.now() - t0 < 500) {
        await new Promise((r) => requestAnimationFrame(r));
        sts.push(pane.scrollTop);
    }
    const a = document.activeElement;
    return {
        rebuilt, before, sts, scrolls, sh: pane.scrollHeight, name,
        active: a ? a.getAttribute('aria-label') : null,
        inPane: !!(a && pane.contains(a)),
        old: !!(a && a.__u375),
    };
}""".replace("@PANE@", PANE)


def _open(pw_browser, mock_server, size):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": size[0], "height": size[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route(
        "**/api/ds-shape*", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(_SHAPE_OK))
    )
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#active-match", wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector(STEPPER, timeout=10_000)
        page.wait_for_selector(ICON, timeout=10_000)
        page.wait_for_selector(PANE + " .threat-strip", timeout=10_000)
        page.wait_for_function(
            "() => document.querySelector('#view-active-match .bm-shaper-out').children.length > 0", timeout=10_000
        )
        page.mouse.move(0, 0)
        page.wait_for_timeout(300)
    except Exception:
        page.close()
        ctx.close()
        raise
    return ctx, page, errors


_SIZES = [((1920, 920), "1920x920"), ((923, 1280), "923x1280")]
_FOCUS = [(STEPPER, "stepper"), (ICON, "item-icon"), (None, "nothing")]


@pytest.mark.parametrize("size", [s for s, _ in _SIZES], ids=[i for _, i in _SIZES])
@pytest.mark.parametrize("sel", [s for s, _ in _FOCUS], ids=[i for _, i in _FOCUS])
def test_rebuild_keeps_the_pane_scroll(mock_server, pw_browser, size, sel):
    ctx, page, errors = _open(pw_browser, mock_server, size)
    try:
        res = page.evaluate(_RUN, sel)
        before = res["before"]
        assert res["rebuilt"] is True, "the forced rebuild did not run"
        # Not vacuous: the pane really scrolls, it sits at its end (the
        # position a clamp would take away) and the rebuilt content is the
        # same height, so any lost scroll is not a legitimate shrink.
        assert before["sh"] - before["ch"] > 200, before
        assert before["st"] >= before["sh"] - before["ch"] - 1, before
        assert res["sh"] == before["sh"], (before, res["sh"])
        assert len(res["sts"]) > 5, res["sts"]
        lost = [st for st in res["sts"] if abs(st - before["st"]) > 0.5]
        assert not lost, f"pane scroll moved across the rebuild: {before['st']} -> {res['sts'][:6]}"
        assert res["scrolls"] == 0, f"{res['scrolls']} scroll event(s) during the rebuild"
        if sel:
            # Focus came back to a NEW node with the same name, in the pane.
            assert (res["active"], res["inPane"], res["old"]) == (res["name"], True, False), res
        else:
            assert res["active"] is None and res["inPane"] is False, res
        assert errors == []
    finally:
        page.close()
        ctx.close()
