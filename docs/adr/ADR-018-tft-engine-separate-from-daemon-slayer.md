# ADR-018: The TFT comp/item engine is separate from Daemon Slayer

**Date:** 2026-10-25  
**Status:** Accepted

## Context

The operator asked (session 134, 2026-10-25) for a TFT-centric program: per-round
capture of everything on screen, a TFT dashboard for lobby / match / post-match, an
in-game prior-top-4 team-planner picker, and fewer LLM calls - and asked directly:
"Will TFT's comp/item engine be separate from Daemon Slayer?"

Daemon Slayer (DS) is per-champion League of Legends DPS / EHP math served on
`:8860` (`docs/DAEMON_SLAYER.md`, `agents/daemon_slayer/`): ability formulas, item
passives, resist and penetration seams, archetype scorers, `ENGINE_VERSION` bumps and
a Tier-2 dual-suite gate. TFT shares none of that domain: its units, traits, star
levels, hex board, shared champion pool, shop odds, econ (interest, streaks) and item
recipes have no counterpart in DS, and no DS formula, scorer or data file applies.

Alternatives considered:

1. **Extend DS with a TFT module.** Rejected: DS changes are Tier-2 (full dual suite,
   `ENGINE_VERSION` bump, `:8860` restart), so every TFT tweak would pay the League
   engine's gate and risk its CLOSED / saturated registries (CLAUDE.md Settled) for no
   shared math.
2. **A second sidecar service like DS on its own port.** Rejected for now: the engine is
   small pure functions over a local SQLite store and set data; a service adds a port
   (seven port blocks already, memory `reference_cross_project_port_blocks`), a
   supervisor entry and a respawn path for no measured benefit. Revisit if engine cost
   ever blocks the RC loop.
3. **A separate in-process engine package** (chosen).

## Decision

The TFT comp/item engine is its own package, `tft/engine/`, in-process in RC, with no
import of `agents/daemon_slayer` and no call to `:8860`. Its provisional display name is
**Augur** (the operator may rename it): the name lives in ONE constant,
`tft.engine.ENGINE_NAME`, and every UI label and API payload reads it from there, so a
rename is a one-line change. Package, module, route and file names stay neutral
(`engine`, `/api/tft/...`) for the same reason.

## Consequences

**Good:** TFT work ships at Tier-1 without touching the DS gate; DS stays League-only
and its Settled fences stay intact. The engine reads only game data
(`data/meta/tft_set<N>_cdragon.json` via `tft/tft_set.py`) and the operator's own
matches (the per-round store in `docs/TFT_PROGRAM.md`), which keeps it inside the
RM-846 licence line (no third-party tier list, comp or ladder statistic in the tree).  
**Trade-off:** No shared infrastructure with DS (versioning, sweep tooling, health
endpoint); the engine needs its own versioning (`tft.engine.ENGINE_SCHEMA`) and its own
accuracy evidence. A future need for heavy compute (for example board-fight
simulation) would reopen alternative 2.  
**Watch for:** A guard must fail if `tft/engine/` imports `agents.daemon_slayer` or if
the literal engine name appears outside its one constant (slice TFT-13 in
`docs/TFT_PROGRAM.md`). If the operator renames Augur, change the constant; the only
other edits are prose (this ADR, its README row, `docs/TFT_PROGRAM.md`), in the same
commit.

## Update 2026-11-14 (S144-P-980)

The Decision above is unchanged and the sections above are left as written (an ADR is dated). Read against the tree:

- **The guard the "Watch for" asked for exists.** `tests/test_tft_engine_guards.py` (slice TFT-13) fails if the engine name
  appears in any source file but `tft/engine/__init__.py`, if a module of `tft/engine/` imports `agents.daemon_slayer` or
  names the DS port, and also bans network, LLM, clock and random imports and any direct file I/O.
- **The engine is pure functions, not "over a local SQLite store".** The package is five files (`__init__`, `comps`,
  `compare`, `milestones`, `recommend`). `milestones.py` imports `sqlite3` only to name `sqlite3.Error` in its tolerated
  store errors; no engine module opens a file or a connection. The store is `tft/rounds/store.py`
  (`data/tft/tft_rounds.db`), read by `dashboard/routes_tft.py`, which hands the engine plain records.
- **The engine is served.** `dashboard/routes_tft.py` registers `/api/tft/engine/recommend`, `/api/tft/engine/milestones`
  and `/api/tft/engine/planner`; every payload carries `engine_meta()` (`engine` and `schema`).
- **"Every UI label ... reads it from there" binds a panel that is not built.** No web file names an `api/tft/engine`
  route today, so nothing in `web/` displays the name; the rule applies the day a panel does.

`tests/test_adr017_adr018_claims_s144p980.py` pins each of these, and every sentence of this Update, against the tree.

## Update 2026-12-06 (s182 Comp Book)

The Decision and the 2026-11-14 Update above are unchanged and left as written. The s182 Comp Book (rulings R1-R13,
session 182) changes three facts that Update recorded:

- **The package is seven files.** `solver.py` (trait-breakpoint comp solver) and `compbook.py` (the Comp Book
  builder) join the five. Both are pure: no file I/O, no clock, random, network or LLM import, and no spelling of the
  engine name (they are in `ENGINE_FILES` of `tests/test_tft_engine_guards.py`). The comp file and the selection file
  are read and written by `tft/compbook_files.py`, outside the package.
- **Two more routes are served.** `dashboard/routes_tft.py` registers `GET /api/tft/engine/compbook` and
  `POST /api/tft/engine/compbook/select`; both payloads carry `engine_meta()`.
- **Web files now read an engine route, and only these two.** The overlay card `web/js/lib/overlay_tft_comps.js` and
  the dashboard card `web/js/panels/tft_comps.js` fetch the Comp Book GET and post the select route (plus their
  `.test.mjs` files and the ui_mock fixture). No web file names any other engine route (`recommend`, `milestones`,
  `planner`, `pairs`): the in-game surfaces stay a static book per the B4 operator decision and RM-892 (ruling R1),
  so a web reader of a live-state engine route is still refused. No web file spells the engine name; the panels never
  render the payload's `engine` field.

`tests/test_adr017_adr018_claims_s144p980.py` pins each of these against the tree.

## Update 2026-12-20 (RM-2240 post-match pairs)

The Decision and both Updates above are unchanged and left as written. One fact of the 2026-12-06 Update changes:

- **One more web file reads an engine route, after the game only.** The TFT review card's `web/js/panels/tft_postmatch.js`
  (TFT-11, `docs/TFT_PROGRAM.md` section 4.4) fetches `GET /api/tft/engine/pairs` and no other engine route. The route
  serves no pairs while a game is live (`suppressed: "live_game"`, RM-892), so no in-game surface gains a reader, and a
  web reader of `recommend`, `milestones` or `planner` is still refused. The two Comp Book cards still read only their
  own two routes.

`tests/test_adr017_adr018_claims_s144p980.py` pins this against the tree.
