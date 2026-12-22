"""
tests/snapshot_panels/_repaint_clock.py
S144-R-223: wait for the build row without sitting out the page's own poll.

On a ?ui_mock=1 page the build row is painted from the answers of
/api/ds-preview and /api/build-plan. An answer is stored and painted by the
next state event, and the mock server sends one event per page, so the next
one is main.js pollIfStale: 4 s of silence, looked at every 2 s, about 6 s of
real time per page load. A live game does not wait: its state events keep
coming.

    clock = RepaintClock(page)          # before page.goto
    page.goto(...)
    clock.wait(js, arg=..., timeout=20_000)

wait() moves the page's timers in short steps while js is false. What it keeps
from the wait_for_function it replaces:
  - it returns within a step of the poll that painted the row, so the next poll
    is about 2 s away, as it was. One step of 2 s would stop anywhere between
    two polls, and a test that samples the page for 1.5 s would meet the next
    one (test_overlay_capgap_yields_bottom_anchored_build.py did);
  - timeout is PAGE time, as it was: the moved time counts against it, so a
    row that comes later than timeout, or never, still fails;
  - time moves only while no request is open, so a slow answer on a busy box
    is never aborted by the page's own request limits. A route the test holds
    back on purpose is named in held (url parts);
  - every timer due in the moved time runs, and a script error in a timer
    reaches the test's pageerror list. The page clock alone hides it: it writes
    such an error to the console, so for the rest of the page's life the check
    "no script error" would pass on a broken page;
  - CSS animations and transitions move with the timers, 16 ms at a time, so a
    layout shift or a late transition in the moved time is on the page. Playwright's
    clock leaves them at real time. Only the moved part is added: real time moves
    them by itself. An end event goes out with the next real frame;
  - page code that counts frames gets one per 16 ms of moved time. All other
    frames are the browser's own (the page clock would replace them by a timer),
    so a later check of one painted frame is a real one. A moved frame runs its
    callbacks but is not painted, and no ResizeObserver runs in it.
What still runs at real speed only: media, and animations inside a shadow root
(the page has none).
Use it for the first wait of a page, the one for the finished row. Later waits
stay in real time: once wait() returns, the page clock runs at normal speed.
moved_ms is the page time moved, for a test that times the page.

S144-R-224: clock.settle(ms) replaces a sleep of ms after a page load that
gives late answers and timers time to land. It waits until every request is
answered, moves the page ms on in the same short steps, and waits again; it raises when a request stays
open for 10 s.
"""
import time

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

_STEP_MS = 250
_QUIET_MS = 150
_LIMIT_S = 10
_LOOK_MS = 50   # real time between two looks: a fetch the step started shows
# The mock server keeps this one open for 15 s (conftest.py _send_sse).
_STREAM = "/api/state-stream"

# Taken before the page clock replaces them.
_KEEP = """window.__rcNative = {
  requestAnimationFrame: window.requestAnimationFrame.bind(window),
  cancelAnimationFrame: window.cancelAnimationFrame.bind(window),
  setTimeout: window.setTimeout.bind(window),
  now: performance.now.bind(performance)};"""
# Timers stay on the page clock, but an error in one is thrown again from a
# native timer, where the browser reports it.
# Frames go back to the browser. __rcMove is a page timer that runs while the
# clock is stepped. gap is how far page time is ahead of real time; what it grew
# by since the last tick is added to every running animation, then the waiting
# frame callbacks run, in the order of a real frame.
_AFTER = """(() => {
  const native = window.__rcNative;
  const report = (err) => { native.setTimeout(() => { throw err; }, 0); };
  const guarded = (fn) => (...args) => {
    try { fn(...args); } catch (err) { report(err); }
  };
  const pagedTimeout = window.setTimeout;
  for (const name of ['setTimeout', 'setInterval']) {
    const paged = window[name];
    window[name] = (fn, ...rest) =>
      paged(typeof fn === 'function' ? guarded(fn) : fn, ...rest);
  }

  const frames = new Map();
  window.requestAnimationFrame = (fn) => {
    const id = native.requestAnimationFrame(() => {
      if (frames.delete(id)) fn(performance.now());
    });
    frames.set(id, fn);
    return id;
  };
  window.cancelAnimationFrame = (id) => {
    frames.delete(id);
    native.cancelAnimationFrame(id);
  };

  const TICK = 16;
  const gap = () => performance.now() - native.now();
  let last = null;            // null: not stepping
  let known = new WeakSet();  // one first seen now began within this tick
  const tick = () => {
    const now = gap();
    const by = now - last;
    last = now;
    for (const a of document.getAnimations()) {
      const at = a.currentTime;
      if (by > 0 && known.has(a) && a.playState === 'running'
          && typeof at === 'number') {
        a.currentTime = at + by * a.playbackRate;
      }
      known.add(a);
    }
    if (by < TICK / 2) return;  // real time: the browser draws its own frame
    for (const [id, fn] of [...frames]) {
      if (!frames.delete(id)) continue;
      native.cancelAnimationFrame(id);
      guarded(fn)(performance.now());
    }
  };
  const chain = () => {
    if (last === null) return;
    tick();
    pagedTimeout(chain, TICK);
  };
  window.__rcMove = {
    start() { known = new WeakSet(); last = gap(); chain(); },
    stop() { tick(); last = null; },
  };
})();"""
class RepaintClock:
    def __init__(self, page):
        self.page = page
        self.moved_ms = 0
        self._open = {}
        page.on("request", self._sent)
        page.on("requestfinished", self._closed)
        page.on("requestfailed", self._closed)
        ctx = page.context
        ctx.add_init_script(_KEEP)
        ctx.clock.install()
        ctx.add_init_script(_AFTER)

    def _sent(self, request):
        self._open[request] = request.url

    def _closed(self, request):
        self._open.pop(request, None)

    def open_requests(self, held=()):
        """Urls still unanswered, the state stream and the held ones left out."""
        skip = (_STREAM, *held)
        return [u for u in self._open.values() if not any(s in u for s in skip)]

    def wait(self, js, arg=None, timeout=20_000, held=()):
        t0, before = time.monotonic(), self.moved_ms
        while not self.page.evaluate(js, arg):
            moved = self.moved_ms - before
            if (time.monotonic() - t0) * 1000 + moved >= timeout:
                raise PlaywrightTimeoutError(
                    f"not true after {timeout} ms of page time ({moved} ms of"
                    f" it moved); still open: {self.open_requests(held)}")
            self.page.wait_for_timeout(_LOOK_MS)
            if not self.open_requests(held):
                self._step(_STEP_MS)

    def _step(self, ms):
        self.page.evaluate("__rcMove.start()")
        self.page.clock.run_for(ms)
        self.page.evaluate("__rcMove.stop()")
        self.moved_ms += ms

    def _wait_quiet(self):
        """Until no request has been open for _QUIET_MS."""
        t0 = time.monotonic()
        quiet_since = None
        while quiet_since is None or (time.monotonic() - quiet_since) * 1000 < _QUIET_MS:
            left = self.open_requests()
            if left:
                quiet_since = None
                if time.monotonic() - t0 > _LIMIT_S:
                    raise AssertionError(f"still open: {left}")
            elif quiet_since is None:
                quiet_since = time.monotonic()
            self.page.wait_for_timeout(20)

    def settle(self, ms):
        self._wait_quiet()
        for done in range(0, ms, _STEP_MS):
            self._step(min(_STEP_MS, ms - done))
            self.page.wait_for_timeout(20)   # a real frame: end events go out
        self._wait_quiet()
