"""
S144-U-374 (s144 uiux; S144-U-373 FUTURE 1) - the SHAPER preview keeps its
height across a BUILD repaint and when it first lands, so the overlay BUILD
widget no longer jumps.

THE DEFECT. web/js/panels/active_match.js _renderAmBuildBody rebuilds the
whole BUILD pane whenever its input signature changes (an item buy, an enemy
itemization shift, a rerank), and web/js/panels/ds_shaper.js
renderShaperStrip made a fresh, EMPTY preview area (.bm-shaper-out) each time,
filled only after the 180 ms debounce plus the /api/ds-shape fetch. In the
overlay shell the BUILD widget is anchored at its bottom edge, so for those
~200 ms the pane lost its three preview lines and everything above them - the
Daemon Slayer LIVE row the player reads - dropped 61.6 px and then jumped back
up, on every repaint of a game; the same jump ran once at load, which is what
S144-U-373 saw as "the overlay shell moves the strip shortly after load"
(measured headless at 1920x920 under ?ui_mock=1&mode=sr&overlay=1
#active-match: the first LIVE icon at y 492.1 for the first ~190 ms, then
430.5; after a forced rebuild 430.5 -> 492.1 -> 430.5; pane height 528.7 ->
467.1 -> 528.7). On the dashboard the pane does not move, but its preview
lines blinked out for the same ~200 ms on every repaint.

THE RULING (docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md, S144-U-374). A rebuild for
the query the last preview answered (same champion, same knobs) starts from
the lines it already showed and the fetch repaints them in place; a preview
area still waiting for its first answer holds the three lines it will show
(ds_shaper.css .bm-shaper-out:empty). Only an unavailable answer (one note
line) gives that reserve back, once.

WHAT IS MEASURED (headless Chromium, layout boxes read every animation frame,
never a grep): pane top and height, the first LIVE icon's top and the preview
line count from the synchronous rebuild through 800 ms after it, on the
overlay shell and the dashboard, with an ok and an unavailable preview; a
rebuild after a knob step keeps the stepped lines; and from load, the first
LIVE icon never moves once drawn while the first ok preview lands.
"""

import json
from urllib.parse import parse_qs, urlparse

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

PANE = "#view-active-match .am-pane-build"
ICON = "#view-active-match .bm-live .bm-strip [data-radial-item]"
OUT = "#view-active-match .bm-shaper .bm-shaper-out"

_BASE = {"damage": 40, "survivability": 30, "utility": 30}


def _shape_ok(route):
    """An ok preview whose shaped damage moves with the damage knob."""
    q = parse_qs(urlparse(route.request.url).query)
    d = int((q.get("damage") or ["0"])[0])
    body = {
        "ok": True,
        "baseline_pct": dict(_BASE),
        "shaped_pct": {"damage": 50 + 5 * d, "survivability": 25, "utility": 25},
    }
    route.fulfill(status=200, content_type="application/json", body=json.dumps(body))


def _shape_unavailable(route):
    route.fulfill(status=200, content_type="application/json", body=json.dumps({"ok": False, "error": "x"}))


# The production rebuild path (the S144-U-359 recipe): a stale stamp is what
# a changed input signature looks like to _renderAmBuildBody, then the same
# mock envelope main.js feeds on every tick is rendered again.
_REBUILD = """async () => {
    const m = await import('/js/panels/active_match.js');
    const fx = await (await fetch('/data/ui_mock/active_match_sr.json')).json();
    const body = document.querySelector('#view-active-match .bm-shaper').closest('[data-am-build-sig]');
    body.dataset.amBuildSig = 'stale-s144u374';
    return () => {
        m.renderActiveMatch(fx.coach || {}, {
            mode: fx.mode || 'sr',
            lcuPhase: fx.phase || 'InProgress',
            liveclient: fx.liveclient || null,
        });
        return body.dataset.amBuildSig !== 'stale-s144u374';
    };
}"""

# One sample: pane top / height, first LIVE icon top, preview children and text.
_SAMPLE_JS = """() => {
    const p = document.querySelector('@PANE@').getBoundingClientRect();
    const i = document.querySelector('@ICON@');
    const o = document.querySelector('@OUT@');
    return {
        top: p.top, height: p.height,
        icon: i ? i.getBoundingClientRect().top : null,
        lines: o ? o.children.length : null,
        text: o ? o.textContent : null,
    };
}"""
_SAMPLE_JS = _SAMPLE_JS.replace("@PANE@", PANE).replace("@ICON@", ICON).replace("@OUT@", OUT)

# Rebuild, sample synchronously, then every animation frame for 800 ms.
_REBUILD_AND_SAMPLE = """async () => {
    const sample = @SAMPLE@;
    const rebuild = await (@REBUILD@)();
    const t0 = performance.now();
    const ok = rebuild();
    const out = [sample()];
    while (performance.now() - t0 < 800) {
        await new Promise((r) => requestAnimationFrame(r));
        out.push(sample());
    }
    return { ok, out };
}""".replace("@SAMPLE@", _SAMPLE_JS).replace("@REBUILD@", _REBUILD)


def _open(pw_browser, mock_server, handler, query="", size=(1920, 920), init=None):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": size[0], "height": size[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    if init:
        page.add_init_script(init)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/ds-shape*", handler)
    try:
        page.goto(
            mock_server.url + f"/?ui_mock=1&mode=sr{query}#active-match", wait_until="domcontentloaded", timeout=15_000
        )
        page.wait_for_selector(ICON, timeout=10_000)
        page.wait_for_function(f"() => document.querySelector('{OUT}').children.length > 0", timeout=10_000)
    except Exception:
        page.close()
        ctx.close()
        raise
    return ctx, page, errors


def _settled(page):
    """Wait until pane and icon hold their boxes for 300 ms."""
    last = None
    for _ in range(30):
        s = page.evaluate(_SAMPLE_JS)
        key = (s["top"], s["height"], s["icon"])
        if key == last:
            return s
        last = key
        page.wait_for_timeout(300)
    raise AssertionError(f"the BUILD pane never settled: {last}")


def _moves(samples, before):
    """Every sample whose pane or icon box differs from `before` by over 0.5 px."""
    bad = []
    for n, s in enumerate(samples):
        for k in ("top", "height", "icon"):
            if s[k] is None or abs(s[k] - before[k]) > 0.5:
                bad.append((n, k, before[k], s[k]))
    return bad


_SURFACES = [("&overlay=1", "overlay"), ("", "dashboard")]
_ANSWERS = [(_shape_ok, 3, "ok"), (_shape_unavailable, 1, "unavailable")]


@pytest.mark.parametrize("query", [q for q, _ in _SURFACES], ids=[i for _, i in _SURFACES])
@pytest.mark.parametrize("handler,lines", [(h, n) for h, n, _ in _ANSWERS], ids=[i for _, _, i in _ANSWERS])
def test_rebuild_keeps_the_preview_and_the_pane_still(mock_server, pw_browser, query, handler, lines):
    ctx, page, errors = _open(pw_browser, mock_server, handler, query)
    try:
        before = _settled(page)
        assert before["lines"] == lines
        res = page.evaluate(_REBUILD_AND_SAMPLE)
        assert res["ok"] is True, "the forced rebuild did not run"
        samples = res["out"]
        assert len(samples) > 5, samples
        empties = [n for n, s in enumerate(samples) if s["lines"] != lines]
        assert not empties, f"preview lost its lines on frames {empties[:5]}: {samples[empties[0]]}"
        assert all(s["text"] == before["text"] for s in samples), "preview text changed across the rebuild"
        # Geometry from the first animation frame on: the synchronous read
        # right after the rebuild also sees a threat strip that a frame
        # callback the rebuild queues hides before the first paint (the
        # overlay pane reads 43 px taller there on the fixed tree and the
        # prior one alike), so it is not a painted frame.
        moves = _moves(samples[1:], before)
        assert not moves, f"pane / icon moved across the rebuild: {moves[:5]}"
        assert errors == []
    finally:
        page.close()
        ctx.close()


@pytest.mark.parametrize("query", [q for q, _ in _SURFACES], ids=[i for _, i in _SURFACES])
def test_rebuild_after_a_step_keeps_the_stepped_preview(mock_server, pw_browser, query):
    ctx, page, errors = _open(pw_browser, mock_server, _shape_ok, query)
    try:
        # dispatch_event: a real click scrolls the dashboard BUILD pane to
        # the stepper and focuses it; this case pins the preview, not the
        # scroll a focused repaint keeps (that is S144-U-375,
        # test_build_pane_scroll_across_rebuild.py).
        page.get_by_role("button", name="Increase damage", exact=True).dispatch_event("click")
        page.wait_for_function(f"() => document.querySelector('{OUT}').textContent.includes('DMG 40 -> 55')")
        before = _settled(page)
        res = page.evaluate(_REBUILD_AND_SAMPLE)
        assert res["ok"] is True
        texts = {s["text"] for s in res["out"]}
        assert texts == {before["text"]}, texts
        assert not _moves(res["out"][1:], before)
        assert errors == []
    finally:
        page.close()
        ctx.close()


# From the first script on the page: the first LIVE icon's top every 16 ms.
_LOAD_SAMPLER = """
window.__u374 = [];
(function () {
    const t0 = performance.now();
    const iv = setInterval(function () {
        const el = document.querySelector('@ICON@');
        const o = document.querySelector('@OUT@');
        if (el) window.__u374.push([el.getBoundingClientRect().top, o ? o.children.length : null]);
        if (performance.now() - t0 > 3000) clearInterval(iv);
    }, 16);
})();
""".replace("@ICON@", ICON).replace("@OUT@", OUT)


@pytest.mark.parametrize("size", [(1920, 920), (923, 1280)], ids=["1920x920", "923x1280"])
def test_first_preview_lands_without_moving_the_live_row(mock_server, pw_browser, size):
    ctx, page, errors = _open(pw_browser, mock_server, _shape_ok, "&overlay=1", size=size, init=_LOAD_SAMPLER)
    try:
        page.wait_for_timeout(1500)
        rows = page.evaluate("window.__u374")
        pending = [r for r in rows if r[1] == 0]
        landed = [r for r in rows if r[1] == 3]
        # Not vacuous: the icon was drawn while the preview was still pending,
        # and again after it landed.
        assert pending, "no sample caught the pending preview"
        assert landed, "no sample after the preview landed"
        # Across the landing only: this file pins the preview. The move the
        # 923x1280 top-anchored pane made while the preview was still pending
        # was the GAP chip landing above the LIVE row (S144-U-374 FUTURE 2,
        # fixed by S144-U-376 and pinned in
        # test_overlay_capgap_below_top_anchored_build.py).
        settled = pending[-1][0]
        tops = sorted({round(r[0], 1) for r in landed})
        assert tops == [round(settled, 1)], (
            f"the LIVE icon moved when the preview landed: {round(settled, 1)} -> {tops}"
        )
        assert errors == []
    finally:
        page.close()
        ctx.close()
