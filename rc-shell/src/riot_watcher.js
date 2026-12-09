// rc-shell/src/riot_watcher.js
//
// REL-7 (ADR-021 D7): the DORMANT-mode Riot Client watcher. When "Launch when
// Riot Client opens" is on, the login item starts Amberstone DORMANT (tray
// only, services off) and this watcher decides when to go ACTIVE (services on,
// window shown) and back.
//
// PASSIVE by construction. This module requires nothing: no child_process, no
// fs, no electron. Its only view of the machine is the injected
// listProcesses(cb) - in main.js one read-only `tasklist /FO CSV /NH`
// snapshot of image names, the same call the B3 game check already makes. It
// never opens a handle on, injects into, signals or sends anything to a Riot
// or Vanguard process; it only compares image NAMES against the lists below.
// test/launcher_wiring.test.js pins that (no require, and a run that touches
// nothing but the injected lister and timer).
//
// State machine (riotStep, pure):
//   dormant + Riot present                  -> active   (onActive)
//   active  + Riot absent for N polls       -> dormant  (onDormant)
//   a failed listing                         -> no change, ever
// "Present" = any Riot Client image or a live League / TFT game, so an open
// game keeps the services up after the client itself closes.

"use strict";

// Riot Client process image names, lower-case. RiotClientServices.exe is the
// client's core process; "Riot Client.exe" is its UI (measured s185 on the
// operator box); RiotClientUx.exe is the pre-2023 UI; LeagueClient.exe is the
// League client the Riot Client starts.
const RIOT_CLIENT_IMAGES = Object.freeze([
  "riotclientservices.exe",
  "riot client.exe",
  "riotclientux.exe",
  "leagueclient.exe",
]);

// A live game also counts as present (= src/backend_update.js
// GAME_PROCESS_NAMES; a test pins the two lists equal).
const GAME_IMAGES = Object.freeze(["league of legends.exe", "tftclient-win64-shipping.exe"]);

const POLL_MS = 5000; // ADR-021 D7: at most once every 5 s.
const ABSENT_POLLS_TO_DORMANT = 2; // a client restart / patch blink does not stop the services.

function isObj(v) {
  return !!v && typeof v === "object" && !Array.isArray(v);
}

// The image names (lower-case) in `tasklist /FO CSV /NH` text. One row per
// process: "Image Name","PID",... Rows that do not parse are skipped.
function imagesFromTasklist(text) {
  const out = new Set();
  if (typeof text !== "string") {
    return out;
  }
  for (const line of text.split(/\r?\n/)) {
    const m = /^"([^"]+)"/.exec(line.trim());
    if (m) {
      out.add(m[1].toLowerCase());
    }
  }
  return out;
}

// Is the Riot Client (or a game) among these image names?
function riotPresent(images) {
  const set = images instanceof Set ? images : new Set(Array.isArray(images) ? images : []);
  for (const name of RIOT_CLIENT_IMAGES.concat(GAME_IMAGES)) {
    if (set.has(name)) {
      return true;
    }
  }
  return false;
}

// One poll's transition. present: true / false, or null for a failed listing
// (never a transition). Returns { state, absentStreak, action }.
function riotStep(prev, present, opts) {
  const p = isObj(prev) ? prev : {};
  const state = p.state === "active" ? "active" : "dormant";
  const streak = Number.isInteger(p.absentStreak) && p.absentStreak > 0 ? p.absentStreak : 0;
  const need = isObj(opts) && Number.isInteger(opts.absentPolls) && opts.absentPolls > 0
    ? opts.absentPolls
    : ABSENT_POLLS_TO_DORMANT;
  if (present !== true && present !== false) {
    return { state, absentStreak: streak, action: null };
  }
  if (state === "dormant") {
    return present
      ? { state: "active", absentStreak: 0, action: "activate" }
      : { state, absentStreak: 0, action: null };
  }
  if (present) {
    return { state, absentStreak: 0, action: null };
  }
  if (streak + 1 >= need) {
    return { state: "dormant", absentStreak: 0, action: "deactivate" };
  }
  return { state, absentStreak: streak + 1, action: null };
}

// The watcher. deps:
//   listProcesses(cb)  cb(err, images): images = a Set / array of image names
//   schedule(fn, ms)   -> handle   (setTimeout in main.js)
//   cancel(handle)                 (clearTimeout)
//   onActive()         -> true when the switch to ACTIVE was taken
//   onDormant()        -> true when the switch to DORMANT was taken; false
//                         (busy, e.g. a backend update mid-respawn) keeps the
//                         watcher ACTIVE and retries on the next poll
//   intervalMs, absentPolls (optional)
function createRiotWatcher(deps) {
  const d = isObj(deps) ? deps : {};
  const intervalMs = Number.isInteger(d.intervalMs) && d.intervalMs > 0 ? d.intervalMs : POLL_MS;
  let cur = { state: "dormant", absentStreak: 0 };
  let running = false;
  let inFlight = false;
  let handle = null;

  function arm() {
    if (running) {
      handle = d.schedule(tick, intervalMs);
    }
  }

  function apply(present) {
    const next = riotStep(cur, present, { absentPolls: d.absentPolls });
    if (next.action === "activate") {
      if (d.onActive() === false) {
        return; // stays dormant; the next poll asks again.
      }
    } else if (next.action === "deactivate") {
      if (d.onDormant() === false) {
        cur = { state: "active", absentStreak: cur.absentStreak };
        return;
      }
    }
    cur = { state: next.state, absentStreak: next.absentStreak };
  }

  // The next tick is armed first, so a listing that never answers cannot stop
  // the clock; a tick that finds the last listing still out skips (never two
  // listings at once).
  function tick() {
    handle = null;
    if (!running) {
      return;
    }
    arm();
    if (inFlight) {
      return;
    }
    inFlight = true;
    let answered = false;
    try {
      d.listProcesses((err, images) => {
        if (answered) {
          return;
        }
        answered = true;
        inFlight = false;
        if (!running) {
          return;
        }
        apply(err ? null : riotPresent(images));
      });
    } catch (_e) {
      inFlight = false;
      answered = true;
    }
  }

  return {
    // Start polling: the first listing runs at once (a login with the client
    // already open goes ACTIVE without waiting out an interval).
    start(initialState) {
      if (running) {
        return;
      }
      cur = { state: initialState === "active" ? "active" : "dormant", absentStreak: 0 };
      running = true;
      tick();
    },
    // Stop for good (Quit, or a manual Open that takes the app ACTIVE).
    stop() {
      running = false;
      if (handle !== null) {
        d.cancel(handle);
        handle = null;
      }
    },
    state() {
      return cur.state;
    },
    running() {
      return running;
    },
  };
}

module.exports = {
  RIOT_CLIENT_IMAGES,
  GAME_IMAGES,
  POLL_MS,
  ABSENT_POLLS_TO_DORMANT,
  imagesFromTasklist,
  riotPresent,
  riotStep,
  createRiotWatcher,
};
