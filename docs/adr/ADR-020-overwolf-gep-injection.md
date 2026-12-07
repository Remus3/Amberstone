# ADR-020: Overwolf GEP injection permitted; a self-authored injector stays forbidden

**Date:** 2026-12-06  
**Status:** Accepted

## Context

Amberstone is pivoting to a public, front-facing ow-electron desktop app (see
`docs/AMBERSTONE_PUBLIC_APP.md`). To read live Teamfight Tactics state in-process
it relies on the Overwolf Game Events Provider (GEP), which Overwolf delivers by
injecting its own signed `gep-loader.dll` into the game process via the
ow-electron runtime. The question put to the operator (chat, s182): is injecting
into the TFT process acceptable given Riot's Vanguard anti-cheat?

Alternatives considered: (a) a self-authored injector or custom DLL hooking the
game process - rejected; (b) screen capture / OCR only, no injection - kept as a
fallback (vision) but it cannot supply trait/augment events reliably; (c) the
Overwolf GEP path - accepted.

The distinction that matters: Overwolf is a Riot-approved integration platform
whose injection Vanguard tolerates by design and whitelists. A custom injector,
by contrast, is indistinguishable to anti-cheat from tampering and is a ban / ToS
risk regardless of intent.

## Decision

The operator approved using Overwolf's signed `gep-loader.dll` injection into the
TFT process through the ow-electron runtime. A self-authored injector or custom
DLL that touches any Riot game process remains FORBIDDEN. Scope: dev-mode now and
the eventual public app only; no other process and no other injection mechanism
is covered.

## Consequences

**Good:** Live in-process TFT events (traits, and augments where exposed) without
tripping Vanguard, on a platform Riot sanctions; it unblocks the GEP cutover that
replaces vision where GEP can supply the data.  
**Trade-off:** Amberstone takes a hard dependency on the Overwolf runtime and its
app-approval process, and on Riot continuing to whitelist Overwolf; we give up the
option of a leaner self-built capture path.  
**Watch for:** Overwolf or Riot withdrawing the integration (fall back to vision);
any temptation to "just hook it ourselves" for data GEP does not expose - that is
the forbidden path and must be escalated, never implemented. Compliance envelope
for the public app is in `docs/AMBERSTONE_PUBLIC_APP.md`.
