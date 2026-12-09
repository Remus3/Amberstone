# Ruling 2026-12-09: frozen-file edits for WA9 / REL-5 (s185 C48)

Operator words (chat, 2026-12-09, verbatim): "(frozen files): approved;
continue".

Scope of the approval (exactly this set, nothing else; line numbers are
the pre-edit sites at base a15f856613):
1. main.py:40, :93, :124, :159 - write runtime state under
   core/runtime_paths.py state_root() (RC_STATE_ROOT) instead of APP_DIR.
2. main.py:163 - the dashboard comment that named a Tailscale-era host.
3. ops/rc_dev_runtime.py:565 - self.runtime_dir, not the checkout path.
4. app/__init__.py:42 - DATA_FILE through state_root().
5. app/_game_lifecycle.py:236, :237, :241 - TFT live / coaching / rating
   paths through state_root().
6. ops/rc_supervisor.py _Phase3Watcher (:452, :482) - the Phase 3 launch
   path must work in the packaged profile; dev unchanged.

## Decision (adjudicated by C48, recorded per FLEET-COMMON item 1)

Applied:
- main.py:40 and :159 (now :44 and :163): the logger and the retention
  sweep take `_state_root()` (imported at main.py:40). Dev resolves to
  APP_DIR, so dev logs where it always did. Companion, not frozen:
  dashboard/builders.py `_diag_log_path` tails the same folder.
- main.py:163 (now :167): "loopback only, https://127.0.0.1:8888/".
- ops/rc_dev_runtime.py:565: `self.runtime_dir / "monitor_state.json"`,
  the folder the self-monitor and core/metrics_cache.py use.
- ops/rc_supervisor.py: `PHASE3_TASK_ROUTE_ENV` / `phase3_task_route_allowed`
  (:380, :384); the watcher reads it once (:454) and, with the route off,
  reports `task_route_off` and never calls schtasks (:642). The packaged
  profile sets `RC_PHASE3_TASK_ROUTE=off` (ops/launcher/services.json); it
  runs no Phase 3, so before this the watcher fired
  `schtasks /Run RC-Phase3-Supervisor` on every missing-lockfile tick, and
  on a box with that task registered Phase 3 started outside the job
  object. Dev keeps the task route.

Not applied (each would split one store between two roots in the
packaged profile, where the host always exports RC_STATE_ROOT):
- main.py:93 and :124 (DevRuntime and MetricsCache runtime dir). DevRuntime
  writes health.json and supervisor_requests there; the frozen supervisor
  reads both from its own runtime_dir, which also carries the PKG-2 deploy
  channel (ops/launcher/updater.py runtime_dir, rc-shell main.js
  deployInFlight). Moving one side breaks heartbeat and Quit; moving the
  supervisor breaks deploy.
- app/__init__.py:42 (root coaching_data.json). The dashboard reads and
  writes the same file relative to its own root (dashboard/_writers.py
  set_pregame, dashboard/routes_state.py refresh, dashboard/_state_builder.py),
  handed APP_DIR at main.py:166.
- app/_game_lifecycle.py:236, :237, :241. The TFT files are written by the
  coach and worker built at :171, :176, :182 (frozen, outside the approval),
  and :241's rating store and match DB are shared with save_rating at
  :266 and :297 (also outside it).

Alternatives considered:
- Apply all six literally. Rejected: the packaged app would lose its
  heartbeat (restart loop), its dashboard coaching data and its TFT
  ratings.
- Also move the supervisor runtime_dir through the host's generated config.
  Rejected: it moves deploy_requests, which the updater and rc-shell (not
  this slice's) read under the install root.
- Phase 3 watcher: delete the task route outright, or Popen Phase 3 from the
  watcher. Rejected: dev relies on the task's run-as-Admin context
  (class comment), and packaged runs no Phase 3 at all.

Why: the approval's purpose is runtime state off the install dir without
breaking the app. The applied edits are coherent on their own; the skipped
ones need their readers and writers moved in the same slice (WA9 part B).

Reverses if: the operator withdraws the approval; or the WA9 part B slice
moves the supervisor/deploy channel, the dashboard root and the coach
data_dir to state_root() together, at which point main.py:93/:124,
app/__init__.py:42 and app/_game_lifecycle.py:236/:237/:241 are applied
under this same approval.
