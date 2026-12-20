/* RM-641 (directive X-41, ADR-016): S5 Replay video lane.
 *
 * Thin DOM layer over review_player_model.js (all logic lives there and is
 * node-tested). Shows the local OBS recording of the selected match when an
 * RM-637 sidecar names one, with:
 *   - a marker lane from the sidecar bookmarks (origin-anchored clusters,
 *     priority-table icon), rendered ONCE per match and then only
 *     class-toggled as the playhead moves (no innerHTML repaint, so a
 *     focused marker keeps focus);
 *   - a second lane of PGR cost moments from /api/post-game-wpa (the
 *     tracked team's biggest win-probability drops), mapped onto video time
 *     through the sidecar's game_time_offset_s;
 *   - typing-aware hotkeys: [ ] marker, d / D death, Space play/pause,
 *     ctrl/alt/meta+Space from inside a field, Escape hands focus back.
 * Opens at the aligned game start minus 2 s; the file is never trimmed.
 *
 * Hidden entirely when there is no sidecar or no servable video
 * (GET /api/recordings/<id> -> has_video false or 404), or when the browser
 * cannot open the one served. None of those is final: picking the match
 * again asks again (S144-T-3097, S144-T-3100).
 * Pauses when its view is no longer shown (S144-T-3099).
 *
 * Sources: GET /api/recordings/<id> and /api/recordings/<id>/video
 * (dashboard/routes_recordings.py), GET /api/post-game-wpa?match_id=<id>
 * (dashboard/routes_post_game_wpa.py).
 * Behaviour observed in external reference E; re-implemented clean-room.
 */

import {
  clusterMarkers, markersFromSidecar, openTimeS, videoTimeFor,
  hotkeyAction, seekTarget, costMoments,
} from './review_player_model.js';
import { modalLayerRendered } from '../lib/escape_layers.js';
import { releaseBody } from '../lib/helpers.js';

// Our own: the same 15 s the shared guarded GET (lib/guarded_fetch.js) allows.
const _REQUEST_TIMEOUT_MS = 15 * 1000;

const _RP = {
  matchId: null,      // id the current load was issued for
  sidecar: null,
  markers: [],
  deaths: [],
  renderedKey: null,  // signature of the marker lane currently in the DOM
  costKey: null,
  cost: null,         // [{game_time, cost, type}] or null until fetched
  trackedTeam: null,  // 100 / 200, or null until known
  recPending: false,  // a /api/recordings request for matchId is in flight
  costPending: false, // a /api/post-game-wpa request for matchId is in flight
  wired: false,
  seq: 0,
};

function _el(id) { return document.getElementById(id); }

function _clock(s) {
  const n = Math.max(0, Math.floor(Number(s) || 0));
  return String(Math.floor(n / 60)).padStart(2, "0") + ":" + String(n % 60).padStart(2, "0");
}

// GET a JSON body: null for a non-2xx, a network error, an unparseable body or
// no answer in time. Never rejects, so a caller's in-flight mark always clears.
async function _getJson(url) {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), _REQUEST_TIMEOUT_MS);
  try {
    const r = await fetch(url, { signal: ctl.signal });
    return r && r.ok ? await r.json() : releaseBody(r);
  } catch (_) {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

function _hide() {
  const sec = _el("replay-video-section");
  if (sec) sec.hidden = true;
  const v = _el("replay-video");
  if (v && v.getAttribute("src")) {
    try { v.pause(); } catch (_) {}
    v.removeAttribute("src");
    try { v.load(); } catch (_) {}
  }
}

// Rendered, not attribute, visibility: #view-replay keeps its `hidden`
// attribute while body[data-view="replay"] CSS displays it, so a
// `view.hidden` test was always true and every player hotkey was dead
// (RM-1062). A box with no client rects is not displayed (self or an
// ancestor is display: none, e.g. another view or the overlay shell).
function _visible() {
  const sec = _el("replay-video-section");
  return !!(sec && !sec.hidden && sec.getClientRects().length > 0);
}

function _describe(el) {
  if (!el) return null;
  return {
    tag: el.tagName,
    type: el.getAttribute ? el.getAttribute("type") : null,
    editable: !!el.isContentEditable,
    marker: !!(el.classList && el.classList.contains("replay-video-marker")),
    role: el.getAttribute ? el.getAttribute("role") : null,
    href: !!(el.hasAttribute && el.hasAttribute("href")),
  };
}

function _markerButton(cluster, kind) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = "replay-video-marker";
  b.dataset.icon = cluster.icon || kind;
  b.dataset.t = String(cluster.t);
  b.style.left = "0%";
  const names = cluster.members.map((m) => m.label || m.name || "event");
  const label = `${_clock(cluster.t)} ${names.join(", ")}`;
  b.title = label;
  b.setAttribute("aria-label", label);
  b.textContent = cluster.members.length > 1 ? String(cluster.members.length) : "";
  b.addEventListener("click", () => {
    const v = _el("replay-video");
    if (v) v.currentTime = cluster.t;
  });
  return b;
}

// Builds a lane's buttons once for a given signature. Positions are percent
// of the lane, so a resize needs no rebuild.
function _renderLane(laneEl, clusters, duration, kind) {
  const frag = document.createDocumentFragment();
  for (const c of clusters) {
    const b = _markerButton(c, kind);
    b.style.left = `${Math.min(100, Math.max(0, (c.t / duration) * 100))}%`;
    frag.appendChild(b);
  }
  laneEl.replaceChildren(frag);
}

function _renderMarkersOnce() {
  const v = _el("replay-video");
  const lane = _el("replay-video-lane");
  if (!v || !lane || !_RP.sidecar) return;
  const duration = Number(v.duration);
  if (!Number.isFinite(duration) || duration <= 0) return;
  const key = `${_RP.matchId}|${Math.round(duration)}`;
  if (_RP.renderedKey === key) return;
  const width = lane.clientWidth || 600;
  _renderLane(lane, clusterMarkers(_RP.markers, duration, width), duration, "event");
  _RP.renderedKey = key;
  _renderCostOnce();
}

function _renderCostOnce() {
  const v = _el("replay-video");
  const lane = _el("replay-video-cost");
  if (!v || !lane || !_RP.sidecar || !_RP.cost) return;
  const duration = Number(v.duration);
  if (!Number.isFinite(duration) || duration <= 0) return;
  const key = `${_RP.matchId}|${Math.round(duration)}|${_RP.cost.length}`;
  if (_RP.costKey === key) return;
  const off = _RP.sidecar.game_time_offset_s;
  const pts = _RP.cost.map((c) => ({
    t: videoTimeFor(c.game_time, off),
    name: "cost",
    label: `-${Math.round(c.cost * 100)}% win chance`
      + (c.type ? ` (${c.type.replace(/_/g, " ").toLowerCase()})` : ""),
  })).filter((p) => p.t !== null);
  const clusters = clusterMarkers(pts, duration, lane.clientWidth || 600);
  for (const c of clusters) c.icon = "cost";
  _renderLane(lane, clusters, duration, "cost");
  lane.hidden = clusters.length === 0;
  _RP.costKey = key;
}

// Playhead tick: toggle classes only. S144-T-3099: the view router hides the
// Replay view with CSS, which does not stop a video, so a recording left behind
// played on with sound and no control on the page. A picture-in-picture window
// is its own control and plays on.
function _syncPlayhead() {
  const v = _el("replay-video");
  if (!v) return;
  if (!v.paused && document.pictureInPictureElement !== v && !_visible()) v.pause();
  const now = v.currentTime;
  for (const id of ["replay-video-lane", "replay-video-cost"]) {
    const lane = _el(id);
    if (!lane) continue;
    for (const b of lane.children) {
      const t = Number(b.dataset.t);
      b.classList.toggle("is-past", t <= now);
    }
  }
}

// RM-1324: the same test main.js _letterShortcutsYield uses. Rendered is what
// counts, not the class: a Lobby menu left open by a view change is not displayed
// and is over nothing here.
function _menuOpen() {
  return Array.from(document.querySelectorAll('[role="menu"]'))
    .some((m) => m.getClientRects().length > 0);
}

function _onKeydown(ev) {
  if (!_visible()) return;
  const target = _describe(document.activeElement);
  if (target && target.tag === "VIDEO") return;  // native controls own it
  const action = hotkeyAction({
    key: ev.key, ctrlKey: ev.ctrlKey, altKey: ev.altKey, metaKey: ev.metaKey,
    shiftKey: ev.shiftKey, target, defaultPrevented: ev.defaultPrevented,
    menuOpen: _menuOpen(),
    // RM-1364: the same answer main.js's letter shortcuts read.
    modalOpen: modalLayerRendered(),
  });
  if (!action) return;
  const v = _el("replay-video");
  if (!v) return;
  if (action.type === "release-focus") {
    const sec = _el("replay-video-section");
    if (document.activeElement && document.activeElement !== sec) {
      try { document.activeElement.blur(); } catch (_) {}
    }
    if (sec) sec.focus({ preventScroll: true });
    return;
  }
  ev.preventDefault();
  if (action.type === "hold-space") return;
  if (action.type === "toggle-play") {
    // RM-1322: a held Space is one press (prevented above so it still does
    // not scroll). The seek keys below keep walking on autorepeat.
    if (ev.repeat) return;
    if (v.paused) { const p = v.play(); if (p && p.catch) p.catch(() => {}); } else { v.pause(); }
    return;
  }
  const t = seekTarget(action, { markers: _RP.markers.map((m) => m.t),
                                 deaths: _RP.deaths, current: v.currentTime });
  if (t !== null) v.currentTime = t;
}

// A focused marker button would activate (and re-seek) on Space keyup.
function _onKeyup(ev) {
  if ((ev.key === " " || ev.key === "Spacebar") && _visible()) {
    const t = _describe(document.activeElement);
    if (t && t.marker) ev.preventDefault();
  }
}

// Drop the loaded recording and empty both lanes.
function _clearRecording() {
  _RP.sidecar = null;
  _RP.markers = [];
  _RP.deaths = [];
  _RP.renderedKey = null;
  _hide();
  const lane = _el("replay-video-lane");
  if (lane) lane.replaceChildren();
  _clearCostLane();
}

function _clearCostLane() {
  _RP.costKey = null;
  const cost = _el("replay-video-cost");
  if (cost) { cost.replaceChildren(); cost.hidden = true; }
}

// S144-T-3100: the file went away or the browser cannot decode it. With no
// metadata read there is nothing to show but a dead player, so the lane hides.
// An error after that (a dropped connection) leaves the player and its own
// controls up.
function _onVideoError() {
  const v = _el("replay-video");
  if (!v || !_RP.sidecar || v.readyState > 0) return;
  console.warn("replay video: could not open the recording, code", v.error && v.error.code);
  _clearRecording();
}

function _wireOnce() {
  if (_RP.wired) return;
  const v = _el("replay-video");
  if (!v) return;
  _RP.wired = true;
  v.addEventListener("loadedmetadata", () => {
    const start = openTimeS(_RP.sidecar);
    if (start > 0 && start < v.duration) v.currentTime = start;
    _renderMarkersOnce();
  });
  v.addEventListener("error", _onVideoError);
  v.addEventListener("timeupdate", _syncPlayhead);
  v.addEventListener("seeked", _syncPlayhead);
  document.addEventListener("keydown", _onKeydown);
  document.addEventListener("keyup", _onKeyup);
}

async function _loadCost() {
  if (_RP.trackedTeam === null || _RP.cost || _RP.costPending) return;
  const seq = _RP.seq;
  _RP.costPending = true;
  const d = await _getJson("/api/post-game-wpa?match_id=" + encodeURIComponent(_RP.matchId));
  if (seq !== _RP.seq) return;
  _RP.costPending = false;
  if (!d || !Array.isArray(d.events)) return;
  _RP.cost = costMoments(d.events, _RP.trackedTeam);
  _renderCostOnce();
}

async function _loadRecording() {
  if (!_RP.matchId || _RP.recPending) return;
  if (document.body && document.body.dataset.uiMock === "1") return;
  const seq = _RP.seq;
  _RP.recPending = true;
  const d = await _getJson("/api/recordings/" + encodeURIComponent(_RP.matchId));
  if (seq !== _RP.seq) return;
  _RP.recPending = false;
  if (!d || !d.has_video || !d.video_url) return;
  const v = _el("replay-video");
  const sec = _el("replay-video-section");
  if (!v || !sec) return;
  _RP.sidecar = d;
  _RP.markers = markersFromSidecar(d);
  _RP.deaths = _RP.markers.filter((m) => m.own_death).map((m) => m.t);
  v.src = d.video_url;
  sec.hidden = false;
  _loadCost();
}

/* Entry point, called by dev.js _replayLoadMatch twice per pick: with a null
 * trackedTeam on the click, then with 100 / 200 (the reviewed player's side,
 * or null when unknown) once the match resolves. */
export function loadReviewPlayer(matchId, trackedTeam) {
  _wireOnce();
  const team = trackedTeam === 100 || trackedTeam === 200 ? trackedTeam : null;
  if (matchId && matchId === _RP.matchId) {
    // Same match: keep whatever is loaded or in flight, and ask again only for
    // what did not arrive. A null team is the click, not news about the team
    // (S144-T-3098), and only the click re-asks for the recording: the team
    // landing must not double the request of a match that has none.
    if (team !== null && team !== _RP.trackedTeam) {
      _RP.trackedTeam = team;
      _RP.cost = null;
      _clearCostLane();
    }
    if (_RP.sidecar) _loadCost();
    else if (team === null) _loadRecording();
    return;
  }
  _RP.seq += 1;
  _RP.matchId = matchId;
  _RP.trackedTeam = team;
  _RP.cost = null;
  _RP.recPending = false;
  _RP.costPending = false;
  _clearRecording();
  _loadRecording();
}
