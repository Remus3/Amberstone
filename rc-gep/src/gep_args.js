// rc-gep/src/gep_args.js
//
// ONE normaliser for the arguments an ow-electron GEP emitter passes to a
// handler (s185 C36). Both the TFT wiring (main.js wireGep) and the League
// wiring (main.js wireLolGep) read their handler arguments through it, so the
// two paths cannot drift apart again.
//
// The documented signature (ow-electron API reference, OverwolfGameEventPackage,
// https://dev.overwolf.com/ow-electron/reference/Overwolf-electron-APIs/gep/
// interfaces/OverwolfGameEventPackage/):
//   on("new-info-update", (event: Event, gameId: number, data: InfoUpdate) => void)
//   on("new-game-event",  (event: Event, gameId: number, data: GameEvent) => void)
//   on("game-detected",   (event: GepGameLaunchEvent, gameId: number, name: string, ...args) => void)
//   on("game-exit",       (event: Event, gameId: number, gameName: string, pid: number, ...) => void)
// GepGameLaunchEvent carries only enable() (no gameId), and the first argument
// of an update is an Electron Event, not the payload. The single-payload form
// (payload) is kept as a fallback for the older fakes and any wrapper that
// re-emits one object.
//
// Pure: no electron import. ASCII only.

"use strict";

function isObj(v) {
  return v !== null && typeof v === "object" && !Array.isArray(v);
}

// A game id argument: a finite number or a numeric string.
function idArg(v) {
  if (typeof v === "number") return Number.isFinite(v) ? v : null;
  if (typeof v === "string" && /^\s*\d+\s*$/.test(v)) return Number(v);
  return null;
}

// The game id a payload object names itself (gameId, then gameInfo.id, then id).
export function payloadGameId(p) {
  if (!isObj(p)) return null;
  if (p.gameId != null) return idArg(p.gameId) != null ? idArg(p.gameId) : p.gameId;
  if (isObj(p.gameInfo) && p.gameInfo.id != null) return idArg(p.gameInfo.id) != null ? idArg(p.gameInfo.id) : p.gameInfo.id;
  if (p.id != null) return idArg(p.id) != null ? idArg(p.id) : p.id;
  return null;
}

// args -> { event, gameId, payloads }.
//   documented form (event, gameId, ...rest): event = args[0], gameId =
//     args[1], payloads = the object arguments after the id, each given the
//     gameId when it carries none. No object after the id = no payload (the
//     Electron Event itself is never treated as data).
//   single form (payload): event = payload = args[0], gameId read from it.
export function normalizeGepArgs(args) {
  const list = Array.isArray(args) ? args : [];
  if (list.length === 0) return { event: null, gameId: null, payloads: [] };
  const first = list[0];
  const explicit = list.length > 1 ? idArg(list[1]) : null;
  if (explicit != null) {
    const payloads = list
      .slice(2)
      .filter(isObj)
      .map((p) => (p.gameId == null ? { ...p, gameId: explicit } : p));
    return { event: isObj(first) ? first : null, gameId: explicit, payloads };
  }
  if (!isObj(first)) return { event: null, gameId: null, payloads: [] };
  return { event: first, gameId: payloadGameId(first), payloads: [first] };
}
