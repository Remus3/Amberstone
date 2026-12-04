"""
tests/snapshot_panels/test_minimap_zoi_discrete_sig_s144u617.py
S144-U-617 (s144 uiux): the overlay minimap ZOI redraws when a discrete
layer moves, and after its box is resized, once the smoothing has settled.

THE DEFECT. web/js/panels/minimap_zoi.js renderMinimapZoi skips the canvas
redraw when _sig(z) matches the last one AND the EMA has settled. _sig keyed
the discrete layers (champion dots, MIA rings, the DMZ path, district tints)
by COUNT only, and the ally-side flood by demarcation presence only. Those
layers are not EMA-smoothed, so once the bubbles settled a champion dot that
moved (same dot count) left the old dot on the minimap until some count
changed. A box resize assigns canvas.width / canvas.height, which clears the
backing store; the same skip then left the ZOI blank.

THE FIX. _sig(z, w, h) keys the discrete layers by the normalised values the
paint reads, plus the bubble teams, the ally side and the box size. An
unchanged settled tick still skips the redraw (pinned below).

Headless: the overlay route (?overlay=1) over an empty envelope, so main.js
paints nothing of its own; each case runs its whole render sequence inside
ONE page.evaluate (no await between renders), so main.js's 2 s poll cannot
interleave a null tick. The box size is pinned inline on #am-mmrect, which
_boxSize reads first. Repaints are counted on the canvas context's
clearRect (the first call of _paint) and confirmed by the pixels.
"""
from tests.snapshot_panels.conftest import _WS_STUB

_SEQ = """async (steps) => {
  const mz = await import('/js/panels/minimap_zoi.js');
  mz._resetMinimapZoi();
  const box = document.getElementById('am-mmrect');
  const cv = document.getElementById('am-zoi-canvas');
  const ctx = cv.getContext('2d');
  let paints = 0;
  const orig = ctx.clearRect.bind(ctx);
  ctx.clearRect = (...a) => { paints += 1; return orig(...a); };
  const alphaAt = (fx, fy) => {
    const x = Math.round(fx * cv.width), y = Math.round(fy * cv.height);
    return ctx.getImageData(x, y, 1, 1).data[3];
  };
  const out = [];
  for (const s of steps) {
    box.style.width = s.size + 'px';
    box.style.height = s.size + 'px';
    const before = paints;
    mz.renderMinimapZoi(s.zoi);
    out.push({
      painted: paints > before,
      w: cv.width,
      probes: (s.probe || []).map((p) => alphaAt(p[0], p[1])),
    });
  }
  ctx.clearRect = orig;
  return out;
}"""


def _dot(x, y):
    return {"champion_dots": [{"team": "red", "champion": "Annie",
                               "x_frac": x, "y_frac": y,
                               "confidence": 0.9}]}


_A = (0.25, 0.25)
_B = (0.75, 0.75)


def _open(pw_browser, mock_server):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/?overlay=1&mode=sr",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "() => document.body && document.body.dataset.shell === 'overlay'"
        " && !!document.getElementById('am-zoi-canvas')",
        timeout=15_000)
    page.wait_for_timeout(800)
    return ctx, page, errors


def test_a_moved_champion_dot_repaints_after_the_scene_settles(
        mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        steps = [
            {"size": 200, "zoi": _dot(*_A), "probe": [_A, _B]},
            {"size": 200, "zoi": _dot(*_A), "probe": [_A, _B]},
            {"size": 200, "zoi": _dot(*_B), "probe": [_A, _B]},
        ]
        got = page.evaluate(_SEQ, steps)
        # Premise: the first tick paints the dot at A, nothing at B.
        assert got[0]["painted"] is True, got
        assert got[0]["probes"][0] > 0 and got[0]["probes"][1] == 0, got
        # Dedup kept: the unchanged, settled second tick skips the redraw.
        assert got[1]["painted"] is False, got
        # The defect: the dot moved to B with the same count.
        assert got[2]["painted"] is True, got
        assert got[2]["probes"] == [0, got[2]["probes"][1]], got
        assert got[2]["probes"][1] > 0, got
        assert not errors, errors
    finally:
        ctx.close()


def test_a_resized_box_repaints_after_the_scene_settles(
        mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        steps = [
            {"size": 200, "zoi": _dot(*_A), "probe": [_A]},
            {"size": 200, "zoi": _dot(*_A), "probe": [_A]},
            {"size": 240, "zoi": _dot(*_A), "probe": [_A]},
        ]
        got = page.evaluate(_SEQ, steps)
        assert got[0]["painted"] is True and got[0]["probes"][0] > 0, got
        assert got[1]["painted"] is False, got
        # Premise: the resize really reached the backing store (which a
        # width assignment clears).
        assert got[2]["w"] == 240, got
        # The defect: the cleared canvas stayed blank.
        assert got[2]["painted"] is True, got
        assert got[2]["probes"][0] > 0, got
        assert not errors, errors
    finally:
        ctx.close()


def test_control_a_count_change_repaints_on_every_version(
        mock_server, pw_browser):
    """CONTROL: a second dot (count 1 -> 2) moved the old count key too, so
    this repaints with or without the fix and proves the case drives the
    page's own module instance."""
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        two = {"champion_dots": _dot(*_A)["champion_dots"]
               + _dot(*_B)["champion_dots"]}
        steps = [
            {"size": 200, "zoi": _dot(*_A), "probe": [_B]},
            {"size": 200, "zoi": _dot(*_A), "probe": [_B]},
            {"size": 200, "zoi": two, "probe": [_B]},
        ]
        got = page.evaluate(_SEQ, steps)
        assert got[1]["painted"] is False, got
        assert got[2]["painted"] is True and got[2]["probes"][0] > 0, got
        assert not errors, errors
    finally:
        ctx.close()
