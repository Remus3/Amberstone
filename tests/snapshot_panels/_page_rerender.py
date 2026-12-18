"""
tests/snapshot_panels/_page_rerender.py
RM-2193: make the Active Match page re-render as often as it can.

Under ?ui_mock=1 the mock server's stream sends one event and goes quiet, so
main.js pollIfStale asks /api/state again every 2 s once 4 s have passed, and
each answer renders the fixture's own game (Jinx, level 11) into the mounts a
test may have painted by hand. A fast run ends before the first poll; a slow
one does not, and then a test that paints in one step and reads in a later one
reads the page's card instead of its own.

rerender_every_frame() runs that same render on every animation frame, so such
a test fails every time instead of once in a while. What passes under it:
paint and read in ONE synchronous step, for a champion the fixture does not
play when requests are counted.
"""

_START = """async () => {
  const m = await import('/js/panels/active_match.js');
  const url = m.amMockFixtureUrl(location.search || '');
  if (!url) throw new Error('no ui_mock fixture on ' + location.href);
  const d = await (await fetch(url)).json();
  const tick = () => {
    m.renderActiveMatch(d.coach, { mode: d.mode, lcuPhase: d.phase,
                                   liveclient: d.liveclient });
    window.__rcRerenders = (window.__rcRerenders || 0) + 1;
    requestAnimationFrame(tick);
  };
  tick();
}"""


def rerender_every_frame(page):
    """Start it; returns once the first render has run."""
    page.evaluate(_START)
    assert page.evaluate("window.__rcRerenders") >= 1
