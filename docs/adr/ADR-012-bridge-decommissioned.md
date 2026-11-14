# ADR-012: RC<->Peer cross-Claude bridge + lessons-sync decommissioned

**Date:** 2026-06-24
**Status:** Accepted (executed 2026-06-24; supersedes ADR-004)

## Context

The RC<->Peer cross-Claude bridge (ADR-004) and the Phase-4 lessons-sync
subsystem were built so a Claude session on one machine could dispatch tasks,
post activity, and ship "lessons" (cross_project memory envelopes) to a Claude
session on another machine over Tailscale. With Game-PC retired (ADR-011) the
only remaining peer was Peer, and the operator confirmed the cross-machine
coordination is no longer needed: in practice the bridge carried near-zero real
traffic and the always-on poll daemons + scheduled tasks were pure idle cost.

## Decision

Full removal of the bridge and the lessons cross-project sync subsystem.

1. **Code + tests.** ~67 modules/routes/tests deleted: `core/bridge*.py`,
   `core/lessons_*.py`, all `tools/bridge_*.py` + `tools/lessons_*.py`,
   `dashboard/routes_bridge*.py` + `routes_health_peer.py` + `routes_lessons.py`
   + `_bridge_log.py`, and their tests.
2. **Daemons + scheduled tasks.** RC-BridgeWatcher / RC-BridgeDaemon /
   RC-Bridge-MCP / RC-VerifyBridgeRoundtrip-Once removed, plus
   `ops/RC-BridgeWatcher.xml`.
3. **`core.bridge.send` is gone**, so the two escalation callers that reused it
   are now LOCAL-ONLY: the CI-watchdog writes `ops/runtime/ci_watchdog/
   ESCALATION.md`, and `tools/upstream_drift_check.py` logs drift locally
   instead of posting a note to Peer.
4. **`/api/champions`** (formerly served by the bridge route module) was
   extracted to `dashboard/routes_champions.py`. The `/api/team-context` POST is
   now local-only with no bearer auth.
5. **Docs + memory** swept: `docs/BRIDGE.md` deleted; ARCHITECTURE / OPERATIONS /
   AGENTS / CI_WATCHDOG_PLAN bridge content removed; the bridge/lessons memory
   topic files + their MEMORY.md index lines deleted.

## Consequences

- No cross-Claude messaging or lessons sync remains. Peer persists only as the
  separate private-project machine; it is no longer an RC peer.
- Escalation is local-only (an operator-read file), not a cross-machine ping.
- Do NOT re-pitch a bridge or a lessons-sync subsystem. ADR-004 is superseded;
  this is a deliberate, operator-directed removal.

## Update 2026-11-14 (S144-P-976)

Read against the tree on 2026-11-14. The decision stands and every deletion the Decision lists is still true; this Update adds what the record left implicit. `tests/test_adr012_adr013_claims_s144p976.py` pins each fact below.

- **The deletion holds by family, not just by list.** No tracked file matches `core/bridge*`, `core/lessons_*`, `tools/bridge_*`, `tools/lessons_*`, `dashboard/routes_bridge*`, `dashboard/routes_health_peer.py`, `dashboard/routes_lessons.py` or `dashboard/_bridge_log.py`, and `docs/BRIDGE.md` and `ops/RC-BridgeWatcher.xml` are absent. `tests/test_bridge_decommissioned_oq2.py` guards a named path list; the family check also covers the lessons half, which that list does not name.
- **The first sweep missed residue.** The OQ2 completeness sweep (2026-07-01) removed the `BridgeMetrics` Prometheus namespace, a panel-codegen import and an inert peer-health tooltip render. The sweep is recorded in that test, not in this ADR.
- **Escalation is local-only, as Decision 3 says.** `tools/ci_watchdog.py` writes `ops/runtime/ci_watchdog/ESCALATION.md` (its `ESCALATION` constant). `tools/upstream_drift_check.py` still carries the NAMES `send_bridge_note` and `--bridge-note`, kept as a deprecated no-op that logs locally; it imports nothing from a bridge module.
- **`/api/champions` lives in `dashboard/routes_champions.py`** and is registered through `dashboard/_dispatch.py`. The team-context POST is documented as having no auth in `dashboard/routes_team_context.py`.
- **Not pinned:** the "~67 modules" count, the removal of the four scheduled tasks, and the memory-topic sweep. None can be read from the tree.
