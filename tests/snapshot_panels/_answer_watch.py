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
"""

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
