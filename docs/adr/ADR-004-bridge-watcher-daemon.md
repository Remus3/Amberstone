# ADR-004: Bridge tasks processed by always-on daemon, not /loop polling

**Date:** 2026-05-02
**Status:** Superseded by ADR-012 (bridge decommissioned 2026-06-24; originally Accepted, superseding the /loop polling approach)

## Context

Bridge tasks (cross-Claude messages from Peer or Legion targeting Game-PC) originally required `/loop /process-bridge-tasks` to be running in an active Claude session on the receiving machine. If the Claude session restarted, the loop died and tasks accumulated silently.

Alternative: scheduled task + headless `claude --print` call on each poll cycle.

## Decision

`tools/bridge_watcher.py` + `RC-BridgeWatcher` scheduled task (on each machine) provides always-on daemon polling. On each cycle it: pulls tasks -> classifies -> acts (headless `claude --print`) -> posts result. No active Claude session required. The `/loop /process-bridge-tasks` skill still exists for manual override but is no longer the normal path.

## Consequences

**Good:** Bridge auto-flow survives Claude restarts. `rc_facts.py` surfaces daemon health (`watcher_alive`, `queue`, `age`). No operator babysitting.  
**Trade-off:** Daemon complexity - `bridge_watcher_classify.py` + `bridge_watcher_actions.py` + `bridge_watcher_history.py` are all frozen because a bad deploy breaks cross-Claude communication.  
**Watch for:** `auto_ok_since_boot` vs `auto_err_since_boot` in bridge health. 50+ auto-action samples needed to validate acceptance criteria. Until then, monitor these counters.

## Update 2026-11-14 (S144-P-970: every file named above is deleted)

ADR-012 removed the bridge, and the modules this record names are gone from the tree: `tools/bridge_watcher.py`, `bridge_watcher_classify.py`, `bridge_watcher_actions.py` and `bridge_watcher_history.py` (so nothing is "frozen" any more), the `RC-BridgeWatcher` scheduled task, and the `watcher_alive` / `auto_ok_since_boot` health surfacing in `tools/rc_facts.py`. The 50-sample acceptance watch is moot. The record is kept as history only; do not re-pitch a bridge. `tests/test_bridge_decommissioned_oq2.py` pins the deletion and `tests/test_adr003_adr004_claims_s144p970.py` pins this page against the tree.
