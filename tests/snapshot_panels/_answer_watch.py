"""
tests/snapshot_panels/_answer_watch.py
S144-Q-514: let a page drive wait for the answer it asked for.

The DS card failure tests rendered seven times over a fixed 900 ms and then
read the card. An answer slower than that had not landed yet, so the control
failed ("the good answer is not on screen"), and the failure cases passed
without testing anything: a request still open is not asked again either, so
"one request" held with the back-off taken out.

WATCH_ANSWERS is an init script. It wraps window.fetch, and a drive calls

    const answered = window.__rcWatchAnswers('champion=Caitlyn');
    ... render ...
    await answered(1);

answered(n) returns once n requests whose url holds that text have been
answered in full (or have failed), and throws after 10 s, which is under the
cards' own 15 s request timeout. The card takes its answer in the
same turn or a few later, so a drive renders a few more times after it.

S144-Q-523: a drive that does not know how many requests its renders make
(a retry, a dictionary the page asks for too) calls instead

    await window.__rcAllAnswered('/api/dictionary/items', 'lol_descriptions.js');

It returns once at least one such request was made since the page opened and
none has been open for 100 ms (the page's own turn to take the answer), and
throws after 10 s. The second text is optional: it picks the requests whose
direct caller is that module, for a route several modules ask.
window.__rcAsked(part, by) counts the same requests.

S144-Q-524: __rcAllAnswered cannot serve a drive that leaves a request hanging
on purpose, or that moves Playwright's clock (the page's own 10 s limit moves
with it). Such a drive waits from Python, in real time:

    settle_answers(page, '/api/player-profile', parked)

parked holds the ordinals (0 = the page's first request to that route) of the
requests the test keeps open; every other one must be answered. A drive whose
routes set each other off (one answer renders, and the render asks another
route) waits for all of them at once:

    settle_routes(page, {'/api/ds-preview': parked, '/api/cs-archetype-pick': ()})

A page under Playwright's clock keeps running in real time between run_for
calls, so waiting for a late answer also ages everything the page times (a
feed's age, a hold, a request limit). freeze_clock(page) stops it: after that
only run_for moves page time, however long an answer takes.
"""
import time

WATCH_ANSWERS = """(() => {
  const real = window.fetch;
  const watches = [];
  const log = [];
  window.fetch = function (...args) {
    const sent = real.apply(this, args);
    const url = String((args[0] && args[0].url) || args[0]);
    // Frame 0 is the message, 1 this wrapper, 2 whoever called fetch.
    const frames = String(new Error().stack).split(String.fromCharCode(10));
    const entry = { url, by: frames[2] || '', open: true };
    log.push(entry);
    const closed = () => { entry.open = false; };
    sent.then((r) => r.clone().arrayBuffer()).then(closed, closed);
    for (const w of watches) {
      if (!url.includes(w.part)) continue;
      const done = () => { w.done += 1; };
      sent.then((r) => r.clone().arrayBuffer()).then(done, done);
    }
    return sent;
  };
  window.__rcWatchAnswers = (part) => {
    const w = { part, done: 0 };
    watches.push(w);
    return async (n) => {
      const t0 = performance.now();
      while (w.done < n) {
        if (performance.now() - t0 > 10000) {
          throw new Error(`${w.done} of ${n} answers for ${part}`);
        }
        await new Promise((r) => setTimeout(r, 10));
      }
    };
  };
  const asked = (part, by) => log.filter(
    (e) => e.url.includes(part) && e.by.includes(by || ''));
  window.__rcAsked = (part, by) => asked(part, by).length;
  // Ordinals of the requests still open, oldest first.
  window.__rcOpen = (part, by) => asked(part, by).flatMap(
    (e, i) => (e.open ? [i] : []));
  window.__rcAllAnswered = async (part, by) => {
    const t0 = performance.now();
    let quietSince = null;
    for (;;) {
      const mine = asked(part, by);
      const open = mine.filter((e) => e.open).length;
      const now = performance.now();
      if (!mine.length || open) quietSince = null;
      else if (quietSince === null) quietSince = now;
      else if (now - quietSince >= 100) return;
      if (now - t0 > 10000) {
        throw new Error(`${open} of ${mine.length} open for ${part} ${by || ''}`);
      }
      await new Promise((r) => setTimeout(r, 10));
    }
  };
})();"""

_POLL_MS = 10
_LIMIT_S = 10.0


def settle_answers(page, part, parked=(), quiet_ms=100):
    """Wait until only the parked requests to part are open, and have been for
    quiet_ms (the page's own turn to take the answer).

    parked is read again on every poll: the route handler that parks a request
    runs after the page has sent it. Raises after 10 s.
    """
    settle_routes(page, {part: parked}, quiet_ms)


def settle_routes(page, routes, quiet_ms=100):
    """settle_answers for several routes, quiet together; routes maps each url
    part to its parked ordinals."""
    t0 = time.monotonic()
    quiet_since = None
    while True:
        still_open = page.evaluate(
            "(parts) => parts.map((p) => window.__rcOpen(p))", list(routes))
        late = {part: left for (part, parked), ordinals
                in zip(routes.items(), still_open, strict=True)
                if (left := [i for i in ordinals if i not in parked])}
        now = time.monotonic()
        if late:
            quiet_since = None
            if now - t0 > _LIMIT_S:
                raise AssertionError(f"requests still open: {late}")
        elif quiet_since is None:
            quiet_since = now
        elif (now - quiet_since) * 1000 >= quiet_ms:
            return
        page.wait_for_timeout(_POLL_MS)


def freeze_clock(page, lead_ms=1000):
    """Stop an installed page clock, lead_ms ahead of now: the clock can only
    be stopped at a time it has not reached yet."""
    page.clock.pause_at((page.evaluate("Date.now()") + lead_ms) / 1000)


def close_watched(ctx, page, parked):
    """Close a page that may still have requests open; parked holds the routes
    the test never answered. Left unanswered, each would log an error from its
    dropped handler in some later test."""
    try:
        for route in parked:
            route.abort()
        page.unroute_all(behavior="ignoreErrors")
        ctx.unroute_all(behavior="ignoreErrors")
        page.close()
    finally:
        ctx.close()


def render_champ_select(page):
    """Make champ select render once more with nothing in the draft changed,
    the way a landed item dictionary does, and wait until it has."""
    page.evaluate("""() => {
      document.getElementById('view-champ-select').dataset.csvSig = 'asked';
      document.dispatchEvent(new CustomEvent('rc:lol-descriptions-ready'));
    }""")
    page.wait_for_function("""() => !['', 'asked'].includes(
      document.getElementById('view-champ-select').dataset.csvSig)""",
                           timeout=15_000)
