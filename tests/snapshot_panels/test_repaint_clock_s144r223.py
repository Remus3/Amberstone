"""
tests/snapshot_panels/test_repaint_clock_s144r223.py
S144-R-223: RepaintClock (_repaint_clock.py) shortens the wait for the build
row and still fails when the row does not come in time. Its settle step: S144-R-224.

Real page (?ui_mock=1), real poll. The row is the DEFENSE strip, painted from
/api/ds-preview.
"""
import json
import time

import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from tests.snapshot_panels._repaint_clock import RepaintClock
from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_overlay_build_grown_fit import _DS_PREVIEW

_ROW = """() => [...document.querySelectorAll('#am-build-body > *')]
  .some((k) => (k.textContent || '').trim().startsWith('DEFENSE'))"""


@pytest.fixture
def opened(mock_server, pw_browser):
    """A loader: call it with a handler to load the page with /api/ds-preview answered by it."""
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()

    def load(handler):
        mock_server._store["data"] = {}
        page.add_init_script(_WS_STUB)
        page.route("**/api/ds-preview", handler)
        clock = RepaintClock(page)
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        return page, clock

    yield load
    page.close()
    ctx.close()


def _answer(route):
    route.fulfill(status=200, content_type="application/json",
                  body=json.dumps(_DS_PREVIEW))


def test_the_row_comes_by_moving_page_time(opened):
    page, clock = opened(_answer)
    clock.wait(_ROW)
    assert page.evaluate(_ROW)
    assert clock.moved_ms >= 2000, "the row came by itself: the helper is not needed"


def test_it_returns_right_after_the_poll_that_painted_the_row(opened):
    page, clock = opened(_answer)
    polls = []
    page.on("request", lambda r: polls.append(clock.moved_ms)
            if r.url.endswith("/api/state") else None)
    clock.wait(_ROW)
    assert polls, "the row was not painted by the page's own poll"
    assert clock.moved_ms - polls[-1] <= 1000, (polls, clock.moved_ms)


def test_a_row_that_never_comes_fails_at_the_timeout(opened):
    page, clock = opened(lambda route: route.fulfill(status=500, body=""))
    before = page.evaluate("Date.now()")
    with pytest.raises(PlaywrightTimeoutError, match="not true after 9000 ms"):
        clock.wait(_ROW, timeout=9_000)
    assert clock.moved_ms > 0
    # The limit is page time: the moved seconds count against it.
    assert clock.moved_ms <= 9_000 + 250
    assert page.evaluate("Date.now()") - before >= clock.moved_ms


def test_time_does_not_move_while_a_request_is_open(opened):
    held = []
    page, clock = opened(held.append)
    while not held:   # a slow box asks late; until then a step is right
        page.wait_for_timeout(20)
    with pytest.raises(PlaywrightTimeoutError, match="ds-preview"):
        clock.wait(_ROW, timeout=3_000)
    assert clock.moved_ms == 0
    # Named as held, it no longer stops the clock.
    with pytest.raises(PlaywrightTimeoutError):
        clock.wait(_ROW, timeout=3_000, held=("/api/ds-preview",))
    assert clock.moved_ms > 0
    for route in held:
        _answer(route)
    clock.wait(_ROW)


@pytest.mark.parametrize("how", ["moved", "real time"])
def test_a_script_error_in_a_timer_reaches_pageerror(opened, how):
    """The page clock alone writes a timer's error to the console only."""
    page, clock = opened(_answer)
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.evaluate("""() => {
      setTimeout(() => { throw new Error('once'); }, 300);
      const t = setInterval(() => { clearInterval(t); throw new Error('again'); }, 300);
    }""")
    if how == "moved":
        clock.settle(400)
    else:
        page.wait_for_timeout(900)
    assert sorted(errors) == ["again", "once"], errors


def test_outside_a_step_a_frame_is_the_browsers_own(opened):
    """The page's callback runs in the same painted frame as a native one."""
    page, clock = opened(_answer)
    clock.settle(500)
    got = page.evaluate("""() => new Promise((done) => {
      const log = [];
      const native = window.__rcNative.requestAnimationFrame;
      const round = (n) => {
        if (!n) { done(log); return; }
        let mine = 0, own = 0;
        native(() => { own = document.timeline.currentTime; });
        requestAnimationFrame(() => { mine = document.timeline.currentTime; });
        native(() => { log.push(mine === own); round(n - 1); });
      };
      round(20);
    })""")
    assert got == [True] * 20, got


def test_settle_waits_for_a_late_answer_and_runs_the_due_timers(opened):
    held, released = [], []
    page, clock = opened(lambda r: _answer(r) if released else held.append(r))
    while not held:
        page.wait_for_timeout(20)
    page.evaluate("() => { setTimeout(() => { window.__ran = true; }, 15000); }")
    t0 = time.monotonic()
    with pytest.raises(AssertionError, match="ds-preview"):
        clock.settle(16_000)
    assert time.monotonic() - t0 >= 9
    assert not page.evaluate("window.__ran"), "time moved past an open request"
    released.append(True)
    for route in held:
        _answer(route)
    clock.settle(16_000)
    assert page.evaluate("window.__ran")


# ---- what moves without a timer: animations, transitions, frames ---------

_PLANT = """() => {
  const css = document.createElement('style');
  css.textContent = `
    @keyframes rcShift { to { transform: translateX(40px); } }
    #rc-once { animation: rcShift 200ms linear 4500ms forwards; }
    #rc-pseudo::before { content: 'x'; display: block;
                         animation: rcShift 200ms linear 4500ms forwards; }
    #rc-loop { animation: rcShift 700ms linear infinite; }
    #rc-paused { animation: rcShift 60s linear paused; }
    #rc-trans { transition: opacity 300ms linear 4500ms; }
    #rc-late { transition: opacity 60s linear; }`;
  document.head.append(css);
  const at = (id) => document.getElementById(id);
  for (const id of ['once', 'pseudo', 'loop', 'paused', 'trans', 'late']) {
    const d = document.createElement('div');
    d.id = 'rc-' + id;
    document.body.append(d);
  }
  window.__ends = [];
  for (const kind of ['animationend', 'transitionend']) {
    document.addEventListener(kind, (e) => {
      if (e.target.id.startsWith('rc-')) window.__ends.push(e.target.id + e.pseudoElement);
    });
  }
  getComputedStyle(at('rc-trans')).opacity;
  at('rc-trans').style.opacity = '0';
  getComputedStyle(at('rc-late')).opacity;
  window.__first = performance.now();
  window.__loop0 = at('rc-loop').getAnimations()[0].currentTime || 0;
  setTimeout(() => {
    window.__late = performance.now();
    at('rc-late').style.opacity = '0';
  }, 3000);
  window.__frames = 0;
  const count = () => { window.__frames += 1; requestAnimationFrame(count); };
  requestAnimationFrame(count);
}"""

# Each clock of the page, in ms since the plant (or the late start).
_TIMES = """() => {
  const now = performance.now();
  const time = (id) => document.getElementById(id).getAnimations()[0].currentTime;
  return {page: now - window.__first, loop: time('rc-loop') - window.__loop0,
          paused: time('rc-paused'),
          late: window.__late ? time('rc-late') : null,
          lateWant: window.__late ? now - window.__late : null,
          frames: window.__frames, ends: [...window.__ends].sort(),
          once: getComputedStyle(document.getElementById('rc-once')).transform,
          pseudo: getComputedStyle(document.getElementById('rc-pseudo'), '::before').transform,
          trans: getComputedStyle(document.getElementById('rc-trans')).opacity};
}"""
_SHIFTED = "matrix(1, 0, 0, 1, 40, 0)"
_ENDS = ["rc-once", "rc-pseudo::before", "rc-trans"]
_SLACK_MS = 250   # frames the browser draws late on a busy box


def _assert_moved(got):
    assert got["once"] == got["pseudo"] == _SHIFTED, got
    assert float(got["trans"]) == 0.0, got
    assert got["ends"] == _ENDS, got
    assert abs(got["loop"] - got["page"]) <= _SLACK_MS, got
    assert got["paused"] == 0, got
    assert abs(got["late"] - got["lateWant"]) <= _SLACK_MS, got


def test_wait_moves_animations_and_transitions_with_the_timers(opened):
    page, clock = opened(_answer)
    page.evaluate(_PLANT)
    t0 = time.monotonic()
    clock.wait("() => performance.now() - window.__first >= 5500")
    real = (time.monotonic() - t0) * 1000
    page.wait_for_timeout(100)   # an end event is sent with the next frame
    _assert_moved(page.evaluate(_TIMES))
    assert real < 4500, "the shift came in real time: the case is moot"


def test_settle_moves_animations_transitions_and_frames(opened):
    page, clock = opened(_answer)
    clock.settle(250)
    page.evaluate(_PLANT)
    clock.settle(5_500)
    got = page.evaluate(_TIMES)
    _assert_moved(got)
    # Page code that counts frames gets those of the moved time too.
    assert got["frames"] >= 5_500 / 16.7 * 0.8, got


def test_real_time_is_not_added_twice(opened):
    page, clock = opened(_answer)
    page.evaluate(_PLANT)
    clock.settle(1_000)
    before = page.evaluate(_TIMES)
    page.wait_for_timeout(1_000)
    after = page.evaluate(_TIMES)
    page_ms = after["page"] - before["page"]
    assert page_ms >= 900, (before, after)
    assert abs(after["loop"] - before["loop"] - page_ms) <= _SLACK_MS, (before, after)


def test_a_frame_cancelled_in_page_code_never_runs(opened):
    page, clock = opened(_answer)
    page.evaluate("""() => {
      window.__ran = [];
      const id = requestAnimationFrame(() => window.__ran.push('cancelled'));
      cancelAnimationFrame(id);
      requestAnimationFrame(() => window.__ran.push('kept'));
    }""")
    clock.settle(100)
    assert page.evaluate("window.__ran") == ["kept"]
