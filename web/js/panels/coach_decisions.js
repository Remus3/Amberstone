// Coach decisions panel - coach decisions banner + recent coach calls log.
// setIntervals start at module load.
//
// Recovered from the former panels/bridge_pending.js (2026-06-24): that
// file was MIXED - it held this non-bridge coach UI alongside the now-
// decommissioned cross-Claude bridge pending-tasks panel. The bridge
// parts (renderBridgePending + its /api/bridge/pending poll) were dropped;
// the coach rendering below is preserved byte-for-byte in behavior.
//
// s144 true-audit (S144-T-1860..1865; tests/test_coach_decisions_true_audit_s144.py):
//   1860  the POST path keeps ":" raw. Every live decision id carries ":"
//         (core/decision_detector.py: "objective_contest:Dragon:300",
//         "jungler_gank:12", ...) and dashboard/routes_diag.py
//         _serve_decision_choice_post compares the RAW path segment to the
//         pending id without percent-decoding it, so encodeURIComponent's
//         "%3A" answered 404 "id not pending" to every banner click and the
//         row silently re-enabled. ":" is a legal path character (RFC 3986
//         pchar); every other reserved character is still encoded.
//   1861  the buttons are the decision's own options plus SKIP. A decision
//         with no options got CONTEST / GIVE, which the route always rejects
//         (it allows only the decision's options plus "skip"), so those two
//         buttons could never record anything. A non-string option threw out
//         of the render; a blank, over-long (the route caps a choice at 32)
//         or repeated option drew a dead or doubled button.
//   1862  a pending entry that is not an object with a non-empty string id
//         is skipped instead of throwing out of the render (the poll's catch
//         swallowed that, so one junk entry froze the banner on stale rows
//         for as long as it was served), and a repeated id draws one row.
//   1863  a decision POST that never answers is given up after
//         postTimeoutMs and rolled back. It used to keep the row disabled and
//         its id in `resolving` forever, and because the banner hid only when
//         nothing was resolving, an empty banner then stayed on screen in
//         every view for the rest of the page's life. The banner now hides
//         exactly when it holds no row, and an empty pending list no longer
//         wipes the row that is fading out. A throwing localStorage no longer
//         fails every click.
//   1864  a poll answer asked for before a choice was recorded is dropped,
//         so a slow poll can no longer resurrect the decision the player just
//         answered (clicking the ghost then 404s). One poll is in flight at a
//         time, a poll that never answers is given up after pollTimeoutMs,
//         and from then on every poll bypasses the coalescing cache, whose
//         never-settling entry every later poll otherwise rejoined forever,
//         freezing the banner for the page's life.
//   1865  renderRecentCoachCalls skips non-object entries, never throws on a
//         non-string choice, and builds its class from a sanitised token.
import { el, _formatRelativeAge, releaseBody } from '../lib/helpers.js';
import { dedupFetch } from '../lib/dedup_fetch.js';


// -- Coach decisions banner -----------------------------------------
// Polls /api/decisions, renders pending coachable moments as a
// banner between header and main. Clicking Contest/Give/Skip POSTs
// to /api/decisions/<id> and animates removal. Records survive in
// data/decisions_log.jsonl on the backend for postmortem (V2).
const COACH_DECISIONS = {
  section: el("coach-decisions"),
  list: el("coach-decisions-list"),
  intervalMs: 1500,
  postTimeoutMs: 8000,    // S144-T-1863
  pollTimeoutMs: 6000,    // S144-T-1864
  fadeMs: 240,
  resolving: new Set(),   // ids currently animating-out (suppress redraw)
  pollBusy: false,        // S144-T-1864: one poll in flight at a time
  pollBypass: false,      // S144-T-1864: a poll timed out - skip the cache
  choiceEpoch: 0,         // bumped on every recorded choice
};

// The route caps a choice at 32 characters (dashboard/routes_diag.py).
const _CHOICE_MAX = 32;

// S144-T-1860: encode the id for one path segment but keep ":" raw - the
// route compares the raw segment with the pending id.
function _decisionPath(id) {
  return "/api/decisions/" + encodeURIComponent(id).replace(/%3A/gi, ":");
}

// S144-T-1863: a storage read that throws (storage disabled) must not fail
// the click it rides on.
function _dashToken() {
  try {
    const t = localStorage.getItem("rc_dash_token");
    return typeof t === "string" && t ? t : "";
  } catch (_) {
    return "";
  }
}

// Settle `promise`, or reject with _TIMED_OUT once `ms` passes, whichever
// comes first.
const _TIMED_OUT = Object.freeze({timedOut: true});
function _withTimeout(promise, ms) {
  let timer = null;
  const timeout = new Promise((_, reject) => {
    timer = setTimeout(() => reject(_TIMED_OUT), ms);
  });
  return Promise.race([promise, timeout]).finally(() => clearTimeout(timer));
}

// S144-T-1861: the decision's own string options, then "skip" (always
// allowed by the route). No options means SKIP alone.
function _cleanOptions(raw) {
  const out = [];
  if (Array.isArray(raw)) {
    for (const o of raw) {
      if (typeof o !== "string" || o.trim() === "" || o.length > _CHOICE_MAX) continue;
      if (!out.includes(o)) out.push(o);
    }
  }
  if (!out.includes("skip")) out.push("skip");
  return out;
}

// S144-T-1862: only objects with a non-empty string id, first of each id.
function _normalizePending(pending) {
  const out = [];
  if (!Array.isArray(pending)) return out;
  const seen = new Set();
  for (const p of pending) {
    if (!p || typeof p !== "object" || Array.isArray(p)) continue;
    const id = p.id;
    if (typeof id !== "string" || id === "" || seen.has(id)) continue;
    seen.add(id);
    out.push({
      id,
      type: typeof p.type === "string" ? p.type : "",
      title: typeof p.title === "string" && p.title ? p.title : id,
      subtitle: typeof p.subtitle === "string" ? p.subtitle : "",
      options: _cleanOptions(p.options),
    });
  }
  return out;
}

function renderCoachDecisions(pending) {
  const C = COACH_DECISIONS;
  if (!C.section || !C.list) return;
  const rows = _normalizePending(pending);
  // Diff by id so we don't re-create rows that already exist (animations
  // re-run on every render = visual chaos when poll fires every 1.5s).
  // A row fading out after a recorded choice stays until its own timer
  // removes it (S144-T-1863).
  const wantIds = new Set(rows.map(p => p.id));
  for (const li of Array.from(C.list.children)) {
    const id = li.dataset.id;
    if (!wantIds.has(id) && !C.resolving.has(id)) li.remove();
  }
  const haveIds = new Set(Array.from(C.list.children).map(li => li.dataset.id));
  for (const p of rows) {
    if (haveIds.has(p.id) || C.resolving.has(p.id)) continue;
    const li = document.createElement("li");
    li.className = "coach-decision";
    li.dataset.id = p.id;
    li.dataset.type = p.type;

    const text = document.createElement("div");
    text.className = "coach-decision-text";
    const title = document.createElement("p");
    title.className = "coach-decision-title";
    title.textContent = p.title;
    text.appendChild(title);
    if (p.subtitle) {
      const sub = document.createElement("p");
      sub.className = "coach-decision-sub";
      sub.textContent = p.subtitle;
      text.appendChild(sub);
    }

    const actions = document.createElement("div");
    actions.className = "coach-decision-actions";
    for (const opt of p.options) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "coach-decision-btn";
      btn.dataset.choice = opt;
      btn.textContent = opt.toUpperCase();
      btn.addEventListener("click", () => recordChoice(p.id, opt, li, actions));
      actions.appendChild(btn);
    }

    li.appendChild(text);
    li.appendChild(actions);
    C.list.appendChild(li);
  }
  // S144-T-1863: shown exactly while it holds a row.
  C.section.hidden = C.list.children.length === 0;
}

function _rollback(id, li, actions) {
  for (const b of actions.querySelectorAll("button")) b.disabled = false;
  li.classList.remove("resolving");
  COACH_DECISIONS.resolving.delete(id);
}

async function recordChoice(id, choice, li, actions) {
  const C = COACH_DECISIONS;
  // Disable the row's buttons immediately so a fast double-click can't
  // double-post. Mark id as resolving so the next poll doesn't repaint.
  C.resolving.add(id);
  for (const b of actions.querySelectorAll("button")) b.disabled = true;
  li.classList.add("resolving");
  const ctl = typeof AbortController === "function" ? new AbortController() : null;
  let ok = false;
  try {
    // RM-240: decision POSTs are control endpoints; send the optional
    // RC_DASH_TOKEN the same way the other control POSTs do
    // (localStorage.getItem("rc_dash_token"), read in _dashToken).
    const headers = {"Content-Type": "application/json"};
    const tok = _dashToken();
    if (tok) headers["X-RC-Token"] = tok;
    const init = {method: "POST", headers, body: JSON.stringify({choice})};
    if (ctl) init.signal = ctl.signal;
    // S144-T-1863: a POST that never answers is given up and rolled back.
    const r = await _withTimeout(Promise.resolve().then(() => fetch(_decisionPath(id), init)),
                                 C.postTimeoutMs);
    ok = !!(r && r.ok); releaseBody(r);  // RM-2174: the reply is never read
  } catch (_) {
    ok = false;
    if (ctl) { try { ctl.abort(); } catch (_e) { /* already settled */ } }
  }
  if (!ok) {
    // Roll back: re-enable, drop resolving so next poll resurrects it.
    _rollback(id, li, actions);
    return;
  }
  // S144-T-1864: any poll asked for before this point is now stale.
  C.choiceEpoch += 1;
  // Success - let CSS finish the fade, then remove + clear resolving.
  setTimeout(() => {
    try { li.remove(); } catch (_) {}
    C.resolving.delete(id);
    // If list is now empty, hide the banner.
    if (C.list && C.list.children.length === 0) {
      if (C.section) C.section.hidden = true;
    }
  }, C.fadeMs);
}

async function pollCoachDecisions() {
  if (document.hidden) return;
  const C = COACH_DECISIONS;
  if (C.pollBusy) return;            // S144-T-1864
  C.pollBusy = true;
  const epoch = C.choiceEpoch;
  try {
    // item 186: dedupFetch coalesces concurrent identical /api/decisions
    // polls within its grace TTL. (The parallel trigger_pill poller was
    // retired with header row 2, 2026-07-04.) dedupFetch never evicts a
    // request that never settles, so once a poll has timed out every later
    // poll carries an abort signal, which dedupFetch never coalesces.
    let req;
    let ctl = null;
    if (C.pollBypass && typeof AbortController === "function") {
      ctl = new AbortController();
      req = Promise.resolve().then(() => dedupFetch("/api/decisions", {signal: ctl.signal}));
    } else {
      req = Promise.resolve().then(() => dedupFetch("/api/decisions"));
    }
    let r;
    try {
      r = await _withTimeout(req, C.pollTimeoutMs);
    } catch (exc) {
      if (exc === _TIMED_OUT) {
        C.pollBypass = true;
        if (ctl) { try { ctl.abort(); } catch (_e) { /* already settled */ } }
      }
      return;
    }
    if (!r || !r.ok) { releaseBody(r); return; }  // RM-2174
    const d = await _withTimeout(Promise.resolve().then(() => r.json()), C.pollTimeoutMs);
    if (!d || typeof d !== "object") return;
    // S144-T-1864: never paint an answer asked for before a choice was
    // recorded - it may still list the decision just answered.
    if (epoch !== C.choiceEpoch) return;
    renderCoachDecisions(d.pending);
  } catch (_) {
    // A bad body leaves the banner as it was; the next poll retries.
  } finally {
    C.pollBusy = false;
  }
}
setInterval(pollCoachDecisions, COACH_DECISIONS.intervalMs);
pollCoachDecisions();

// -- Recent coach calls (Tier 4 #18, 2026-05-01) --------------------
// Reads /api/decisions/log every 30s and renders the last N resolved
// decisions so the user can review "did I contest the right Barons?"
// alongside the live pending banner above. The audit's "kill-time
// graph overlay" was speculative; the resolved-log readout is the
// useful contained version of that idea.
const RECENT_CALLS = {
  section: el("recent-coach-calls"),
  list:    el("recent-coach-calls-list"),
  empty:   el("recent-coach-calls-empty"),
  intervalMs: 30000,
  limit:   8,
};

// S144-T-1865: a choice as one lower-case class token; anything else "skip"
// (the pre-audit default for a missing choice).
function _choiceToken(raw) {
  if (typeof raw !== "string") return "skip";
  const t = raw.trim().toLowerCase().replace(/[^a-z0-9-]+/g, "-")
    .replace(/^-+|-+$/g, "").slice(0, _CHOICE_MAX);
  return t || "skip";
}

function renderRecentCoachCalls(entries) {
  const R = RECENT_CALLS;
  if (!R.section || !R.list) return;
  const rows = Array.isArray(entries)
    ? entries.filter(e => e && typeof e === "object" && !Array.isArray(e))
    : [];
  if (rows.length === 0) {
    R.section.hidden = true;
    R.list.innerHTML = "";
    if (R.empty) R.empty.hidden = false;
    return;
  }
  R.section.hidden = false;
  if (R.empty) R.empty.hidden = true;
  R.list.innerHTML = "";
  for (const e of rows) {
    const tok = _choiceToken(e.choice);
    const li = document.createElement("li");
    li.className = "recent-coach-call rcc-choice-" + tok;

    const when = document.createElement("span");
    when.className = "rcc-when";
    when.textContent = _formatRelativeAge(e.decided_at_unix || e.created_at_unix);

    const title = document.createElement("span");
    title.className = "rcc-title";
    const label = [e.title, e.id].find(v => typeof v === "string" && v);
    title.textContent = label || "decision";

    const choice = document.createElement("span");
    choice.className = "rcc-choice";
    choice.textContent = typeof e.choice === "string" && e.choice.trim()
      ? e.choice.trim().toUpperCase() : "SKIP";

    li.appendChild(when);
    li.appendChild(title);
    li.appendChild(choice);
    R.list.appendChild(li);
  }
}

async function pollRecentCoachCalls() {
  if (document.hidden) return;
  try {
    const r = await fetch(`/api/decisions/log?limit=${RECENT_CALLS.limit}`);
    if (!r.ok) { releaseBody(r); return; }  // RM-2174
    const d = await r.json();
    renderRecentCoachCalls(d.entries || []);
  } catch (_) {}
}
// R56: the #recent-coach-calls markup left index.html with the s162
// lobby v2 (832704a7) - render is a no-op without it, so don't burn a
// 30s /api/decisions/log poll into a null section. Wiring stays for
// any page that reintroduces the markup.
if (RECENT_CALLS.section) {
  setInterval(pollRecentCoachCalls, RECENT_CALLS.intervalMs);
  pollRecentCoachCalls();
}

export { renderCoachDecisions, renderRecentCoachCalls };
