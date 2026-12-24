# Architectural Decision Records - index

`docs/adr/` is a routing destination declared in `CLAUDE.md`: **before re-litigating a
past choice, check here first.** This index exists because the ADRs were cited 29 times
across the living docs by NAME and linked ZERO times, so a session that had not already
read `CLAUDE.md` had no path into them.

Add a new ADR by copying [TEMPLATE.md](TEMPLATE.md), numbering it sequentially, and
adding a row here in the same commit.

| ADR | Decision | Status |
|---|---|---|
| ~~001~~ | Remove tkinter overlays; keep `tk.Tk()` as scheduler | **RETIRED 2026-07-18** - its own "Watch for" note predicted the asyncio migration that has since happened. RC is tkinter-free (scheduler is the asyncio `AppLoop`), so the `tk.Tk()` half was stale guidance. The overlays-removed half is now just how RC works and needs no ADR. Record kept at `docs/_archive/ADR-001-tkinter-removal-RETIRED.md` |
| [002](ADR-002-ds-before-haiku.md) | Daemon Slayer item ranking runs BEFORE the Haiku coaching call | Accepted |
| [003](ADR-003-in-process-vision-server.md) | Vision server on Legion at `127.0.0.1:8889` (decided in-process) | Accepted, AMENDED 2026-06-11 / 2026-10-23: a SEPARATE `pythonw moon_vision_server.py` process that RC's VisionWatchdog respawns; an RC restart does not reload it |
| [004](ADR-004-bridge-watcher-daemon.md) | Bridge tasks processed by an always-on daemon, not `/loop` polling | **Superseded by ADR-012** |
| [005](ADR-005-tailscale-magicdns.md) | Cross-Claude bridge uses Tailscale MagicDNS hostnames, not LAN IPs | **Superseded 2026-12-08** by operator order ("remove tailscale as a thing", ruling `docs/rulings/2026-12-08-remote-lcu-control.md` R0): RC is loopback-only, no tailnet name is used; the bridge itself was decommissioned (ADR-012) |
| [006](ADR-006-riot-api-key-policy.md) | Riot API key permitted for full-team context enrichment | Accepted (supersedes the earlier no-key stance) |
| [007](ADR-007-event-coach-pivot.md) | Event-driven coaching pivot | Accepted |
| [008](ADR-008-unified-asset-hash.md) | Unified asset-hash for cache-busting + auto-reload | Accepted |
| [009](ADR-009-replay-events-cleanroom.md) | Replay-events sidecar over Match-V5 timeline; `league_record` GPLv3 cleanroom | Accepted |
| [010](ADR-010-arena-s2-augment-leveling.md) | Arena S2 Augment Level-Up pre-stage doctrine | Accepted |
| [011](ADR-011-one-pc-consolidation.md) | One-PC consolidation (Game-PC -> Legion) | Accepted (Update 2026-12-08: loopback-only, no tailnet access) |
| [012](ADR-012-bridge-decommissioned.md) | RC<->Peer cross-Claude bridge + lessons-sync decommissioned | Accepted (supersedes ADR-004) |
| [013](ADR-013-laning-verdict-flip-retired.md) | HZ-A laning-verdict flip RETIRED - the verdict carries zero information | Accepted (closes RM-155) |
| [014](ADR-014-aram-laning-table-known-wrong-not-regenerated.md) | Shipped ARAM laning tables are KNOWN-WRONG on economy (`gold_at_band` x `0.5/1.01`) and are deliberately NOT regenerated | Accepted (closes RM-175) |
| [015](ADR-015-shared-repo-enumeration.md) | Repo-root enumeration in tests goes through `tests/_repo_walk`, git index primary and directory skips as backstop | Accepted (records a 2026-09-07 decision that had no record; RM-394 shipped separately, RM-395 shipped: both holdouts now walk through it) |
| [016](ADR-016-local-match-recording.md) | Local match recording drives the operator's own OBS over obs-websocket, opt-in, ownership-scoped, disk-guarded, retention dry-run by default; video is ADDITIVE to the Match-V5 timeline | Accepted (amends ADR-009's video-capture deferral on operator approval 2026-10-04; RM-637..RM-641) |
| [017](ADR-017-worktree-relative-hook-tools.md) | Git hooks run the committing checkout's OWN gate tools (worktree-relative); the exposure is documented, not closed | Accepted (closes RM-432 by decision) |
| [018](ADR-018-tft-engine-separate-from-daemon-slayer.md) | The TFT comp/item engine is a separate in-process package (`tft/engine/`, provisional name Augur in ONE constant), not part of Daemon Slayer | Accepted (program spec `docs/TFT_PROGRAM.md`) |
| [019](ADR-019-desktop-e2e-harness.md) | Operator-ordered desktop E2E harness (`tools/desktop_e2e/`, pywinauto UIA + mss from a tools venv under `<sidecar>\RC\Tools`), input only to windows the run started, never to Riot / League / TFT / Vanguard, STOP file, evidence under `<sidecar>\RC\Walk` | Accepted (operator order s182, 2026-12-06; install and visual-tool limits widened 2026-12-24, `docs/rulings/2026-12-24-session-does-the-work-grant.md`) |
| [020](ADR-020-overwolf-gep-injection.md) | Overwolf's signed `gep-loader.dll` GEP injection into the TFT process via ow-electron is permitted; a self-authored injector / custom DLL stays FORBIDDEN | Accepted (operator order s182, 2026-12-06; dev-mode + eventual public app only) |
| [021](ADR-021-amberstone-release-engineering.md) | Amberstone release engineering: the rc-shell NSIS exe (with the bundled Python backend) is the primary artifact and rc-gep ships separately via Overwolf; `core/version.py` is the one version (public `1.0.0-beta.1`, channels stable / beta); two-layer live update (electron-updater + `ops/launcher/updater.py`); local-only secure access (no shipped keys, token gate, fuses); unsigned until RM-2167; assisted installer with a Terms / Privacy page; RC-original icon; close-to-tray lifecycle where Quit stops every service; release QA on a clean CI VM with process, leak-soak and performance budgets | Accepted (operator asks s185, 2026-12-08; build slices REL-1..REL-8 in `docs/PACKAGING_PLAN.md` section 7) |

## Reading order for a new session

Topology and where things run: **011** (one-PC), **003** (vision server, now a separate process),
**005** (tailnet naming, superseded 2026-12-08: RC is loopback-only). Coaching pipeline: **002** (DS before Haiku), **007**
(event-driven pivot), **010** (Arena augments), **013** (laning-verdict flip
retired - read before touching Lane A precompute or re-running its flip gate),
**014** (the shipped ARAM laning tables are known-wrong on economy - read before
trusting or regenerating any `laning_scenarios_*.json`).
TFT: **018** (the TFT engine is separate from DS - read before putting any TFT
logic in `agents/daemon_slayer/`).
Data policy: **006** (Riot key), **009** (replay cleanroom), **016** (local match
recording through OBS - read before touching the recording opt-in, ownership scope or
retention). Git hooks: **017** (hooks run the committing checkout's own gate tools - read
before changing how a hook resolves a tool). Frontend: **008**
(asset hash). Test guards: **015** (repo-root enumeration - read before writing
or converting any guard that sweeps the whole tree). Desktop automation: **019** (the
desktop E2E harness and its rails - read before driving any desktop window or installing
a tool). Game integration: **020** (Overwolf GEP injection is permitted, a
self-authored injector is not - read before touching live TFT data capture or the
ow-electron app). Packaging and release: **021** (the installer exe, the one version,
live update, secure access, signing and the tray lifecycle - read before touching
`rc-shell/electron-builder.yml`, a version carrier, an updater or the shell's quit
path). Retired: **004** -> **012**
(bridge).

Related routing: open work is `ROADMAP.md`, aspirational is `BACKLOG.md`, the per-item
completion ledger is `docs/LEDGER.md` (items 325+) with the deep archive in
`docs/history_notes.md` (items 1-324). Live-gated validation rows live in
`docs/LIVE_GAME_GATED_SYNC.md`.
