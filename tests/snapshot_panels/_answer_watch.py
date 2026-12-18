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
"""

WATCH_ANSWERS = """(() => {
  const real = window.fetch;
  const watches = [];
  window.fetch = function (...args) {
    const sent = real.apply(this, args);
    const url = String((args[0] && args[0].url) || args[0]);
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
})();"""
