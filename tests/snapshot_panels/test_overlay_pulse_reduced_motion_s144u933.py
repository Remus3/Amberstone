"""S144-U-933: under prefers-reduced-motion the overlay change-pulse holds a
static cyan ring instead of vanishing.

THE SIGNAL. web/js/overlay_pulse.js adds .ov-pulse to an overlay pane for
about 1.2 s when the S0 decision arms it (#right-now[data-s0-pulse="1"]: the
EMERGENCY tier, the lethal cue, a one-shot URGENT cross) and the pane's
content changes. web/css/overlay.css section 5 draws it as the one-shot
`ov-pulse-edge` box-shadow keyframe. It is the overlay's only motion cue and
it only fires on the moments that matter most.

THE DEFECT. overlay.css had no prefers-reduced-motion branch for it, so the
catch-all in web/css/panels/input_activity.css (`*` animation-duration
0.01ms !important) ran the keyframe in 0.01 ms: an operator whose OS asks for
less motion (Windows "Show animations" off, which the rc-shell's Chromium
honours) got NO glow at all on an emergency call. That is exactly the
anti-pattern the house rule (web/css/tokens.css, RC2 D2: "REPLACE the
signal, do not kill it") forbids.

THE FIX. A same-file @media (prefers-reduced-motion: reduce) block in
overlay.css: .ov-pulse takes animation: none and holds the keyframe's own
peak ring (0 0 14px 2px, cyan at 0.55) for as long as overlay_pulse.js keeps
the class on (PULSE_MS), so the meaning survives with no motion.

WHAT IS MEASURED (computed style and the Web Animations API, never a grep),
on the real producer path: /?ui_mock=1&mode=sr&overlay=1, the pulse armed
and a line appended to #am-call-body, so overlay_pulse.js itself puts
.ov-pulse on .am-pane-call.
  - no-preference: the pane runs the ov-pulse-edge animation (default
    rendering unchanged - the premise);
  - reduce: no animation runs, and the computed box-shadow is the peak ring
    (14px blur, 2px spread, rgba(10, 200, 185, 0.55));
  - reduce: once overlay_pulse.js drops the class the pane's box-shadow is
    back to its pre-pulse value (the hold ends, nothing sticks).
"""

_QUERY = "/?ui_mock=1&mode=sr&overlay=1"

_FIRE = r"""() => {
  const rn = document.getElementById('right-now');
  if (rn) rn.dataset.s0Pulse = '1';
  const d = document.createElement('div');
  d.textContent = 'ROTATE MID - spike online';
  document.getElementById('am-call-body').appendChild(d);
  return true;
}"""

_READ = r"""() => {
  const el = document.querySelector('.am-pane-call');
  const cs = getComputedStyle(el);
  return {
    pulsing: el.classList.contains('ov-pulse'),
    name: cs.animationName,
    running: el.getAnimations().filter((a) => a.playState === 'running').length,
    shadow: cs.boxShadow,
    rect: (() => {
      const r = el.getBoundingClientRect();
      return [r.left, r.top, r.width, r.height];
    })(),
    overflowX: document.documentElement.scrollWidth
      - document.documentElement.clientWidth,
  };
}"""

_HAS = "document.querySelector('.am-pane-call').classList.contains('ov-pulse')"


def _open(pw_browser, mock_server, *, reduced):
    from tests.snapshot_panels.conftest import _WS_STUB

    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True,
        viewport={"width": 1920, "height": 1080},
        reduced_motion="reduce" if reduced else "no-preference",
    )
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + _QUERY, wait_until="domcontentloaded",
              timeout=15_000)
    page.wait_for_function(
        "document.querySelector('#am-sub') && "
        "document.querySelector('#am-sub').dataset.amState === 'live'",
        timeout=10_000,
    )
    # Let any boot-time pulse window and its throttle expire.
    page.wait_for_timeout(1700)
    page.wait_for_function("!(" + _HAS + ")", timeout=4_000)
    return ctx, page, errors


def _fire(page):
    page.evaluate(_FIRE)
    page.wait_for_function(_HAS, timeout=3_000)
    return page.evaluate(_READ)


def test_default_motion_runs_the_edge_glow(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, reduced=False)
    try:
        got = _fire(page)
        assert got["pulsing"], got
        assert got["name"] == "ov-pulse-edge", (
            f"default rendering must keep the keyframe glow, got {got!r}"
        )
        assert got["running"] >= 1, f"no running pulse animation: {got!r}"
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def test_reduced_motion_holds_a_static_ring(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, reduced=True)
    try:
        got = _fire(page)
        assert got["pulsing"], got
        assert got["name"] == "none", (
            f"reduced motion must not run the keyframe, got {got!r}"
        )
        assert got["running"] == 0, f"an animation still runs: {got!r}"
        shadow = got["shadow"]
        assert "rgba(10, 200, 185, 0.55)" in shadow, (
            f"reduced motion must hold the cyan peak ring, got {shadow!r}"
        )
        assert "14px 2px" in shadow, (
            f"the held ring must be the keyframe's peak (14px blur, 2px "
            f"spread), got {shadow!r}"
        )
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def test_reduced_motion_ring_ends_with_the_class(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, reduced=True)
    try:
        before = page.evaluate(_READ)["shadow"]
        held = _fire(page)
        assert held["overflowX"] <= 0, held["overflowX"]
        page.wait_for_function("!(" + _HAS + ")", timeout=4_000)
        released = page.evaluate(_READ)
        # The ring is paint only: with the same content (the appended line is
        # in both reads) the pane box is identical with and without it.
        assert held["rect"] == released["rect"], (held["rect"], released["rect"])
        after = released["shadow"]
        assert after == before, (
            f"the hold must end with the class: before {before!r}, after {after!r}"
        )
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
