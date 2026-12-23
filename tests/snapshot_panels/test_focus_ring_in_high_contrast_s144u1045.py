"""
tests/snapshot_panels/test_focus_ring_in_high_contrast_s144u1045.py
Keyboard focus is visible in Windows High Contrast (s144 lane uiux,
S144-U-1045).

Most focus rings here are a box-shadow with `outline: none`. In High Contrast
(forced-colors: active) the browser drops every box-shadow, so a focused
control looked like any other (WCAG 2.4.7, Focus Visible).

Contract: with forced colors on, every control Tab reaches draws a ring in the
system Highlight colour, and the ring is on the screen: the painted pixels are
read along each edge, so a ring that a scrolling pane cuts off fails. With
forced colors off nothing changes.
"""
import io

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

Image = pytest.importorskip("PIL.Image")

_PAGES = [("home", "sr", ""), ("lobby", "sr", ""), ("champ-select", "sr", ""),
          ("active-match", "sr", ""), ("active-match", "tft", ""),
          ("last-match", "sr", ""), ("session", "sr", ""),
          ("history", "sr", ""), ("historical-pgr", "sr", ""),
          ("user-builds", "sr", ""), ("build-insights", "sr", ""),
          ("settings", "sr", ""), ("replay", "sr", ""),
          ("active-match", "sr", "&overlay=1")]
# Fewest controls the walk must reach, so an empty page cannot pass.
_AT_LEAST = {"historical-pgr": 3, "active-match": 5, "replay": 6}

# RM-2287: puts every running transition (and finite animation) at its end and
# says whether there was one. Under reduced motion every changed property of
# every element is a transition (input_activity.css gives them all 0.01 ms),
# so without this a read or a shot can land in the middle of one.
_ENDED = """() => {
    const on = document.getAnimations().filter((a) => a.playState === 'running'
      && a.effect.getComputedTiming().endTime !== Infinity);
    on.forEach((a) => a.finish());
    return on.length > 0;
  }"""

_SETTLED = """async () => {
  const raf = () => new Promise((r) => requestAnimationFrame(r));
  const ended = """ + _ENDED + """;
  await document.fonts.ready;
  let last = '', same = 0;
  for (let i = 0; i < 600 && same < 20; i++) {
    await raf();
    const now = document.querySelectorAll('body *').length + '/' + document.body.innerText.length;
    same = !ended() && now === last ? same + 1 : 0;
    last = now;
  }
  return same >= 20;
}"""

_FOCUSED = """async () => {
  const e = document.activeElement;
  if (!e || e === document.body) return null;
  if (e.dataset.seenByGuard) return {again: true};
  e.dataset.seenByGuard = '1';
  const raf = () => new Promise((r) => requestAnimationFrame(r));
  await raf(); await raf();
  const ended = """ + _ENDED + """;
  for (let i = 0; i < 20 && ended(); i++) await raf();
  const c = getComputedStyle(e), b = e.getBoundingClientRect();
  const probe = document.createElement('i');
  probe.style.color = 'Highlight';
  document.body.append(probe);
  const ink = getComputedStyle(probe).color.match(/[0-9.]+/g).slice(0, 3).map(Number);
  probe.remove();
  const cls = typeof e.className === 'string' ? e.className.trim() : '';
  return {who: e.tagName.toLowerCase() + '#' + e.id + '.' + cls, ink,
          style: c.outlineStyle, width: parseFloat(c.outlineWidth),
          offset: parseFloat(c.outlineOffset),
          x: b.left, y: b.top, w: b.width, h: b.height,
          vw: innerWidth, vh: innerHeight};
}"""


def _open(pw_browser, mock_server, view, mode, extra, forced):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920},
                                 forced_colors=forced, reduced_motion="reduce")
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.goto(f"{mock_server.url}/?ui_mock=1&mode={mode}{extra}#{view}",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function("(v) => document.body.dataset.view === v",
                           arg=view, timeout=10_000)
    assert page.evaluate(_SETTLED), f"{view} never settled"
    return ctx, page


def _painted_edges(page, f):
    """Share of each edge that is Highlight on screen. Only the middle part of
    an edge is read, because a pill's ends are round."""
    pad = 8
    x0, y0 = max(0, int(f["x"]) - pad), max(0, int(f["y"]) - pad)
    x1 = min(f["vw"], int(f["x"] + f["w"]) + pad + 1)
    y1 = min(f["vh"], int(f["y"] + f["h"]) + pad + 1)
    if x1 <= x0 or y1 <= y0:
        return None
    shot = page.screenshot(animations="disabled", clip={
        "x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0})
    im = Image.open(io.BytesIO(shot)).convert("RGB")
    ink = f["ink"]

    def hit(px):
        return all(abs(a - b) <= 24 for a, b in zip(px, ink, strict=True))

    left, top = int(f["x"]) - x0, int(f["y"]) - y0
    right, bottom = left + int(f["w"]), top + int(f["h"])
    mid_x, mid_y = (right - left) * 3 // 8, (bottom - top) * 3 // 8
    cols = range(max(0, left + mid_x), min(im.width, right - mid_x))
    rows = range(max(0, top + mid_y), min(im.height, bottom - mid_y))
    if not cols or not rows:
        return None

    def best_row(ys):
        return max((sum(hit(im.getpixel((x, y))) for x in cols) / len(cols)
                    for y in ys if 0 <= y < im.height), default=0)

    def best_col(xs):
        return max((sum(hit(im.getpixel((x, y))) for y in rows) / len(rows)
                    for x in xs if 0 <= x < im.width), default=0)

    near = range(-6, 5)
    return {"top": best_row([top + d for d in near]),
            "bottom": best_row([bottom - d for d in near]),
            "left": best_col([left + d for d in near]),
            "right": best_col([right - d for d in near])}


@pytest.mark.parametrize(("view", "mode", "extra"), _PAGES)
def test_every_tab_stop_draws_a_ring_in_high_contrast(
        view, mode, extra, mock_server, pw_browser):
    ctx, page = _open(pw_browser, mock_server, view, mode, extra, "active")
    try:
        bad, n = [], 0
        for _ in range(150):
            page.keyboard.press("Tab")
            f = page.evaluate(_FOCUSED)
            if f is None:
                continue
            if f.get("again"):
                break
            n += 1
            if f["style"] == "none" or f["width"] < 2:
                bad.append((f["who"], "no outline"))
                continue
            edges = _painted_edges(page, f)
            if edges is None or min(edges.values()) < 0.5:
                bad.append((f["who"], edges, f))
        assert n >= _AT_LEAST.get(view, 7), f"only {n} controls reached"
        assert not bad, f"{len(bad)} of {n}: {bad}"
    finally:
        ctx.close()


def test_the_ring_outside_high_contrast_is_unchanged(mock_server, pw_browser):
    ctx, page = _open(pw_browser, mock_server, "settings", "sr", "", "none")
    try:
        page.evaluate("document.getElementById('set-theme').focus()")
        page.keyboard.press("Shift+Tab")
        page.keyboard.press("Tab")
        got = page.evaluate("""() => {
          const c = getComputedStyle(document.activeElement);
          return [document.activeElement.id, c.outlineStyle, c.boxShadow !== 'none'];
        }""")
        assert got == ["set-theme", "none", True]
    finally:
        ctx.close()
