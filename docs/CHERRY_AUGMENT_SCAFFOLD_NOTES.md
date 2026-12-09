# Cherry / Arena 1750 set_augment_intent scaffold notes

> **STALE TOPOLOGY BANNER, added 2026-08-16. The mechanics below are still accurate;
> the machine layout around them is not.** Every reference to Game-PC, to an operator
> sitting at Game-PC, to `C:\RC-Agent\gamepc_lcu_agent.py`, and to redeploying over an
> `http.server 8765` describes the retired 2-PC topology. Legion has been 1-PC since
> 2026-05-29 (ADR-011), the `gamepc_` prefix was dropped 2026-06-20, and the live module
> is `tools/lcu_agent.py` - verified this pass: `tools/gamepc_lcu_agent.py` does not
> exist. Read cited line numbers against `tools/lcu_agent.py`, and treat the deployment
> steps as history. `docs/LIVE_GAME_GATED_SYNC.md` already flags the same path in its
> twin doc (the row that says "PATH IS STALE"); this is that flag's missing
> counterpart.

**Status (2026-11-14, S144-P-981).** The handler, the endpoint chain, the request body,
both reply envelopes and the dashboard allowlist described below are pinned against the
tree by `tests/test_cherry_augment_scaffold_doc_claims_s144p981.py`, and the page carries
no `file:line` cite (the handler is cited by symbol). NOT pinned, and still history: the
live endpoint verdict (owed, gated on a real Arena 1750 augment window) and the 2-PC
redeploy steps (nothing is left to redeploy: the agent is `tools/lcu_agent.py` on the
one box).

Item 188 Slice C closes the scaffold half of item 187 Slice E's research-only
findings. The `set_augment_intent` branch of `execute_command` in `tools/lcu_agent.py`
replaces the `augment_intent_unsupported` no-op with a 4-endpoint chain (three PATCH, one
POST); first 2xx wins; all-fail returns the per-attempt error list so a live operator can
see which LCU surface the current League patch exposes.

## Endpoint priority chain

The handler tries in order; the first 2xx response wins. Body shape on every
attempt is `{"augmentId": <int>, "slotIndex": 0..3}`. Before any request the handler
refuses `augment_id <= 0` (`"no augment_id"`) and a slot outside 0-3 (`"bad slot ... (want
0-3)"`), so a bad command never reaches the LCU.

1. `PATCH /lol-cherry-game-intra-event/v1/augment-select` - item 187 Slice E
   primary guess. Intra-event is the live-game phase surface Cherry uses for
   round-by-round augment picks (rounds 1-4: silver / gold / prismatic).
2. `PATCH /lol-cherry/v1/augment-select` - shorter namespace fallback for
   older patches that use the bare `/lol-cherry/v1/*` tree.
3. `PATCH /lol-cherry-summoner/v1/augments` - per-summoner namespace fallback.
4. `POST /lol-cherry-game-intra-event/v1/augment-select` - method fallback in
   case the surface expects POST not PATCH (mirrors item 180's queueId
   fallback discovery pattern for queue 1750 / Practice Tool queueId 3140).

## Live verification recipe (Arena 1750)

Requires operator at Game-PC + a real Arena lobby reaching the augment-select
phase. Cannot be scaffolded headless - the LCU endpoint is only live during
the in-game augment-pick window.

1. Operator commits to Arena queue 1750 (CHERRY mapId 30); accepts; reaches
   champ-select; locks in a champion; advances into the active match.
2. At the first augment round, operator triggers via the dashboard:
   `POST https://127.0.0.1:8888/api/lcu-cmd` with body
   `{"cmd": "set_augment_intent", "augment_id": <id>, "slot": 0}`. Dispatch
   chain: RC dashboard `_LCU_ALLOWED_CMDS` and the per-verb payload check
   (`dashboard/routes_loadout.py`) -> :8889 vision relay (a pipe, no allowlist of its own)
   -> the Legion agent's `execute_command` (the second gate, name-dispatched) ->
   `lcu_request`.
3. Inspect the response envelope. On success: `{"ok": True, "augment_id": ..., "slot":
   ..., "endpoint": "PATCH /lol-cherry-game-intra-event/v1/augment-select", "resp":
   ...}` - this is the truth that updates this doc + the handler's primary comment. On
   total failure: `{"ok": False, "err": "augment_intent_all_endpoints_failed",
   "augment_id": ..., "slot": ..., "tried": [...]}` lists each attempt as `"<METHOD>
   <path> -> <error>"` so the operator can pivot.
4. Once the live endpoint is known, the `attempts` tuple in the handler can
   shrink to just the verified surface; the all-fail case costs four sequential LCU
   round trips against one on first-hit success (an earlier draft of this page quoted
   ~50-200 ms against ~10-30 ms; that figure was an estimate and was never measured).
5. Test the live PATCH chain via the gated suite:
   `RC_LIVE_ARENA=1 RC_LIVE_AUG_ID=<id> RC_LIVE_AUG_SLOT=0 "%LOCALAPPDATA%\Programs\Python\Python314\python.exe" -m pytest
   tests/test_set_augment_intent_handler.py::LiveAugmentSelectIntegrationTests`.
   The test prints the live endpoint verdict to stdout.

## If all 4 paths 404

Likely surfaces to probe + add to the chain (operator-at-Game-PC + Chrome
DevTools, or LCU lockfile + curl):

- `/lol-cherry-game-intra-event/v1/augments` (list endpoint - GET first to
  confirm namespace alive, then find the write verb).
- `/lol-cherry-game-intra-event/v1/state` (envelope endpoint - may carry the
  augment-pick payload as a sub-object that PATCHes wholesale).
- `/lol-gameflow/v1/session/augment-select` (gameflow surface fallback - if
  Cherry routes augment picks through the generic session surface).
- Inspect `/help` on the live LCU port: filter for `cherry` + `augment`.

## Game-PC agent redeploy reminder

HISTORY (2-PC topology, retired; see the banner). The handler change lived on Legion in
git (then in `tools/gamepc_lcu_agent.py`); the live agent ran on Game-PC at
`C:\RC-Agent\gamepc_lcu_agent.py`.
Redeploy OWED at the operator's next Arena window via the HTTP-pull dance
per the `reference_gamepc_http_server_redeploy` memory: Legion `"%LOCALAPPDATA%\Programs\Python\Python314\python.exe" -m
http.server 8765 --bind 0.0.0.0 --directory tools`; Game-PC `Invoke-
WebRequest` to `.new` + sha256-verify + taskkill old pid + atomic
`Move-Item` + pythonw relaunch. This session did NOT redeploy - the
operator coordinates the swap when next in Arena.

## Dashboard allowlist (verified, no edit needed)

`dashboard/routes_loadout.py::_LCU_ALLOWED_CMDS` already contains
`set_augment_intent` per item 164's batch addition, and the per-verb payload table in the
same file (`set_augment_intent`: `augment_id` int, `slot` int) matches the keys the handler
reads. The handler needs no allowlist edit.
