# Packaging plan - the installable, live-updatable Amberstone app

Status: LIVING SPEC (ROADMAP row PKG). Phase 1 = Q/A + spec, written
2026-10-26 (session 141). Wave A (PKG-1, -2, -3, -4, -5, -8) landed the same
session (section 4 status); PKG-1b landed after it (4859c9405..1ca036c77);
PKG-6 landed in session 142 (65cc65565, 34990bcd6, docs cceec4798). The
PKG-7 cutover tooling was built in session 142 and waits for the operator
(section 5; not run, hand-off ASKS 45). PKG-6b (backend update cycle,
host command channel, per-service restart) was built in session 143
(section 4 PKG-6b row).
Each later wave updates this file in place.

Operator intent (2026-10-25, memory `project_packaged_app_requirements`),
all binding:

1. A packaged output another person can install and run with no Claude
   session wiring it up.
2. Live-updatable from local edits or GitHub with minimal or no restart.
3. NEVER starts at boot: no ONLOGON / boot task, Run key or Startup shortcut.
   AMENDED s185 (operator ask 2026-12-08, ADR-021 D7): never BY DEFAULT; a
   user may opt in to a login item ("Launch at Windows startup", "Launch
   when Riot Client opens", both default OFF). Still no task and no service.
4. RC's local services start when the app launches: supervisor + app loop,
   dashboard :8888, vision :8889, DS :8860, the LCU agent, the Live Client
   relay and the hotkey listener.
5. No Overlay Platform M (ow-electron) dependency - operator ruling
   2026-10-25, "do what they are doing; not utilize their software as a
   dependency". `rc-shell/` is already stock Electron, so this holds today.
   s185 (ADR-021 D1): it still holds for the shell; ow-electron lives only
   in the separate rc-gep artifact (ADR-020).
6. The launcher eventually replaces the RC-* ONLOGON tasks; that cutover is
   an OPERATOR step (section 5), never done by a lane.

Related: `docs/OVERLAY_COMPLIANCE_PLAN.md` (the Overlay Platform M
submission plan; its ow-electron verdict applies only if RM-189 is ever
pursued), `docs/ELECTRON_OVERLAY.md` (shell phases), ROADMAP RM-189 (public
distribution gates), `docs/adr/ADR-006-riot-api-key-policy.md`,
`docs/adr/ADR-008-unified-asset-hash.md`.

## 1. Q/A STATUS as of 2026-10-26

Scope read: `rc-shell/` (package.json, electron-builder.yml, src/, test/),
the frozen `ops/rc_supervisor.py` + `scripts/restart.bat` +
`core/hot_reload.py` restart path (read only), `docs/OPERATIONS.md`
scheduled tasks, the existing portable/installer tools, the dashboard bind
and TLS path, and the dependency payload.

Test run: rc-shell's own suite (`node --test` over the exact file list in
`rc-shell/package.json` `scripts.test`, Node v24, no npm install) passed in
full before and after this slice, plus the pytest guards
`tests/test_rc_shell_node_suite_rm342.py` and
`tests/test_rc_shell_test_script_covers_the_dir_rm212.py`. Counts are in the
commit message, not restated here (CLAUDE.md: doc counts go stale).

Already right (keep): every window runs `contextIsolation: true`,
`nodeIntegration: false`, `sandbox: true`; the toggle icon has its own
least-privilege preload, a sender check and a strict CSP
(`rc-shell/src/overlay_toggle.html:5`); overlay actions and toggle actions go
through allow-list validators; cert trust is scoped to the origin host, not
global; a single-instance lock exists (`rc-shell/src/main.js:1711`); updates
install on natural quit, never mid-game (`rc-shell/src/main.js:267`).

### 1a. MUST-FIX (blocks a working or safe packaged install)

- M1 FIXED (b9c0e0f63). `shell.openExternal` received ANY url from
  `window.open` / target=_blank on both bridge-carrying windows, so a page
  could launch any registered protocol handler (file:, ms-settings:,
  search-ms:, custom schemes). Now only http(s) passes:
  `rc-shell/src/nav_guard.js` + `openExternalSafe` at
  `rc-shell/src/main.js:477`. Test `rc-shell/test/nav_guard.test.js`.
- M2 FIXED (b9c0e0f63). No `will-navigate` guard on the companion or overlay
  window, so an in-window navigation to another origin kept the `rcShell`
  preload bridge (IPC to main) on a foreign page. `guardNavigation` at
  `rc-shell/src/main.js:494`, wired at `rc-shell/src/main.js:584` and
  `rc-shell/src/main.js:705`: same-origin stays, cross-origin http(s) opens
  in the default browser, anything else is dropped.
- M3 FIXED (helpers PKG-3 61c3ceed3; wired PKG-6 65cc65565: the signal
  files come from `rc_root.js` `signalPaths`). Was: the three Win32
  hotkey signal files are still resolved as `__dirname/../../ops/runtime/*`
  (`rc-shell/src/main.js:1557`, `rc-shell/src/main.js:1588`,
  `rc-shell/src/main.js:1619`); in a packaged build `__dirname` is inside
  `resources/app.asar/src`, so Ctrl+Shift+A / B / O silently stop working
  in-game. `rc-shell/src/rc_root.js` `resolveRcRoot` (argv, env, bundled
  root; packaged with no root = null) + `signalPaths` replace them.
- M4 FIXED (PKG-6 65cc65565: `resolveConfig` gets `localHosts` and the
  host-served origin). Was: fresh-machine origin mismatch. The shell
  defaults to
  `https://127.0.0.1:8888` (`rc-shell/src/config.js:25`) but the dashboard
  serves plain HTTP when `ops/tls/rc.pem` + `rc-key.pem` are absent
  (`dashboard/server.py:585`, `dashboard/server.py:593`). Producing the pair
  needs mkcert plus `tools/regen_rc_cert.ps1`, so a fresh install shows a
  blank shell and the poll never surfaces the overlay. Fix in section 3.6;
  PKG-3 `resolveConfig` already takes the host-served origin (PKG-6 wires it).
- M5 FIXED (PKG-5 f3690023f, d2fb1c125). The dashboard binds `::`
  (`dashboard/server.py:42`) and the `RC_DASH_TOKEN` gate is inert (set
  nowhere, `dashboard/_handler.py:699`). With no token, a control POST now
  passed only for a loopback, same-machine or tailnet peer or an
  `RC_DASH_CONTROL_NETS` range, else 403 (`control_peer_allowed`,
  `dashboard/server.py`); `RC_DASH_BIND` picked the bind (packaged
  127.0.0.1). Superseded 2026-12-08 (operator order, ruling
  `docs/rulings/2026-12-08-remote-lcu-control.md` R0): the bind is
  `127.0.0.1` in every profile, `RC_DASH_BIND`, `RC_DASH_CONTROL_NETS` and
  `TAILNET_NETS` are removed, and only a loopback or same-machine peer
  passes. Three endpoints joined
  the control set (`dashboard/_handler.py:136`: auto-accept,
  vision-reference, coach-choice) and vision-reference ingest is confined
  to `data/vision_calib_reference`. The per-install token stays 3.6 (V3).
- M6 FIXED (PKG-4 c066cb0ca, dea18d069). The old hand list omitted
  `web_dashboard.py`, `app/`, `dashboard/`, `web/`, `agents/`.
  `tools/build_portable.py` now ships the git index minus reasoned
  exclusions, requires every backend process's import closure, refuses LFS
  pointers, a dirty source and unlisted boot signatures, ships every
  tracked `.gitignore` (the updater reads the install's own) and builds
  `python-embed/` from the pinned zip + hashed lock. Artifacts:
  `Amberstone-*`.
- M7 FIXED (PKG-8 79fec0b5f, d9c5f2a47). `rc-shell/package-lock.json` is
  tracked (`!rc-shell/package-lock.json` at `.gitignore:282`, over the
  repo-wide ignore at `.gitignore:277`), copied byte-level from the main
  checkout; `tests/test_third_party_notices_pkg.py` fails when it drifts
  from `rc-shell/package.json`. Build with `npm ci`.
- M8 SHELL SIDE FIXED (PKG-6 65cc65565: extraResources carry the backend
  to `resources/backend`; relaunch-when-idle for a downloaded shell update).
  PKG-6b (s143): the shell runs `ops/launcher/update_cycle.py` (the PKG-2
  steps in one child) and restarts the services it names (WA11).
  `rc-shell/electron-builder.yml:30` packages only `src/**/*` +
  package.json and electron-updater updates only that shell, so the
  backend needs its own path (section 3.4).
- M9 FIXED (PKG-6 65cc65565: the shell spawns the PKG-1 service host at
  launch and stops it on quit; a checkout launch starts it only with a
  NAMED profile, so Legion is unchanged until the section-5 cutover). Was:
  the shell started nothing at launch
  (`rc-shell/src/main.js:1746`); RC's services start only from scheduled
  tasks, two of them at boot (`RC-DaemonSlayer` at boot as SYSTEM,
  `RC-DSKeepalive` at startup; `docs/OPERATIONS.md` "Scheduled tasks").
  That violates intents 3 and 4 (section 3.1, PKG-1 + PKG-6).
- M10 Licence payload needs a recorded ruling before ANY distribution (the
  CLAUDE.md gate: RC is Apache-2.0 and public; the wrapper does not clear
  the payload). Copyleft items found in what would ship:
  - Electron's runtime carries `ffmpeg.dll` (LGPL-2.1, dynamically linked,
    unmodified) and `LICENSES.chromium.html`.
  - The opencv-python wheel carries `opencv_videoio_ffmpeg500_64.dll`
    (LGPL-2.1). RC never calls `VideoCapture` / `VideoWriter` (grep is empty
    outside tests), so the bundle builder strips that DLL.
  - certifi is MPL-2.0 (file-level copyleft, shipped unmodified). truststore
    is already a dependency, so dropping certifi is an option.
  Everything else is permissive: npm closure of electron-updater = MIT / ISC
  plus argparse (Python-2.0) and sax (BlueOak-1.0.0); Python closure = MIT /
  BSD-3 / Apache-2.0 / PSF-2.0 / MIT-CMU (Pillow) / mixed-permissive (numpy).
  lazy-val ships no LICENSE file (MIT declared in its package.json), so its
  attribution must be generated. Ruling needed: "unmodified, dynamically
  linked LGPL runtime DLLs shipped inside an installer, with their licence
  texts" is distribution, not vendoring into the tree; the gate's
  DO-NOT-VENDOR line is about source in the repo. The ruling is
  operator-gated (section 4); the PKG-8 notices generator fails on each
  copyleft item until a recorded ruling id covers it.
  Ruled s146, M10-S146-R40 (`docs/_archive/2026-10/s146_rulings_40-51.md`
  ruling 40): Electron `ffmpeg.dll` + `LICENSES.chromium.html` SHIP,
  unmodified and dynamically loaded, with the licence texts beside the
  executable and the ffmpeg source attached to the same GitHub Release
  (first-Release checklist, section 4); the opencv DLL is STRIPPED; certifi
  is REPLACED by truststore (ROADMAP RM-1226), and until then a bundle that
  carries it fails the generator. Recorded in
  `tools/build_third_party_notices.py` `RULINGS` (the two Electron ids only).

### 1b. SHOULD

- S1 FIXED (PKG-6 65cc65565: leaf pin in `certificate-error` and every
  https origin request; re-read on a miss; expiry ignored; no pin = normal
  validation, never a blanket accept). Was: `certificate-error` accepted
  ANY certificate for the
  origin host (`rc-shell/src/main.js:1694`) and the poll runs
  `rejectUnauthorized: false` for any origin (`rc-shell/src/main.js:1483`).
  Pin the install's own leaf fingerprint instead: `rc-shell/src/tls_pin.js`
  `pinDecision` landed (PKG-3 61c3ceed3); wiring is PKG-6.
- S2 FIXED (PKG-3 61c3ceed3). `RC_ORIGIN` or a saved `origin` accepted any
  scheme and host, and the preload bridge plus the cert trust follow it.
  `validateOrigin` (`rc-shell/src/config.js:183`) now allows http(s) on
  loopback or https on a host named in `ops/local_hosts.json`; until PKG-6
  passes `localHosts`, only loopback passes.
- S3 FIXED (PKG-6 65cc65565: `trustedSender` on every `rcShell` IPC
  channel). Was: IPC trusted every sender except the toggle channel
  (`rc-shell/src/main.js:1213`). Check `event.senderFrame` origin against the
  resolved origin on every `rcShell` channel (defense in depth behind M2).
- S4 Unsigned installer and updates. `rc-shell/electron-builder.yml` has no
  signing config; electron-updater then checks only the sha512 in
  `latest.yml` over HTTPS, and SmartScreen warns on every install. Signing
  certificate = operator decision (cost); until then document unsigned.
  Ruled s146: unsigned for now (S4-S146-R41, ruling 41). RE-DECIDED s185 as
  `docs/adr/ADR-021-amberstone-release-engineering.md` D5: unsigned until
  the RM-2167 certificate exists, with a `signtool` hook wired but inert;
  until then every published asset's SHA-256 goes in the release notes and
  the SmartScreen warning is documented. WA12 (the signing exclusion) binds
  the certificate change and lands in the same commit as it. Section 7 REL-5
  carries the work.
- S5 FIXED (PKG-6 65cc65565; s185 RC-original Amberstone icon, 9 frames 16-256, built by `tools/build_icons.py`
  from `assets/brand/*.svg`, provenance `assets/brand/README.md`). Was: no app icon: `rc-shell/electron-builder.yml`
  declared none, so the default Electron icon ships. N8 asset provenance wants an RC-own icon.
- S6 FIXED (PKG-6 65cc65565: `productName` "Amberstone Shell" plus a
  one-time state migration). Was: userData split.
  `rc-shell/package.json:2` named the app `rc-shell`
  while `rc-shell/electron-builder.yml:25` says `Amberstone Shell`, so a dev
  launch and a packaged launch keep window / overlay state in different
  folders. Add `productName` to package.json (one-time state migration).
- S7 Kill-by-image scripts. `scripts/restart.bat:7`, `scripts/kill.bat:5`
  and `ops/launch_new_system.bat:18` run `taskkill /F /IM pythonw.exe`, which
  on a user's machine kills unrelated Python apps. The launcher stops only
  what it owns (job object, owned PIDs); these scripts stay operator-only and
  out of the bundle.
- S8 A boot-start installer still ships. `ops/install_startup.bat:15` and
  `ops/install_startup.bat:31` create a Startup-folder shortcut to
  `ops/rc_league_watcher.ps1`, the exact thing intent 3 forbids. Exclude it
  from every bundle; retire it with the cutover.
- S9 Task coupling in the restarters. (Phase 3 half DONE s202 C9: the watcher
  starts nothing, the service host restarts Phase 3.) The frozen supervisor relaunched Phase
  3 only through `schtasks /Run RC-Phase3-Supervisor`
  (`ops/rc_supervisor.py:482`); on a machine without that task it fails each
  cooldown (bounded by its breaker) and logs noise. `DsWatchdog` prefers
  `schtasks /Run RC-DaemonSlayer` and RAISES, with no direct-child fallback,
  when the task exists but is disabled (`core/daemon_slayer_client.py:258`).
  So the cutover must UNREGISTER tasks, never disable them (section 5).
- S10 PATH-resolved interpreter. `ops/rc_config.json` sets `python_exe` and
  `app_cmd` to bare `pythonw.exe`. The launcher hands the supervisor a
  generated per-install config (the supervisor takes `--config`; absolute
  values are per-host overrides) naming the bundled interpreter.
- S11 Keyless start. `start.bat:53` refuses to start without an Anthropic
  key while `main.py:45` only logs and continues. "Usable without Claude"
  means the packaged app starts keyless (DS math, deterministic coach) and
  coach panels show the friendly degraded message (CLAUDE.md error rule).
- S12 The shipped runtime is built from the hashed `requirements.txt`, never
  copied from a dev interpreter: the canonical dev interpreter currently
  trails several pins (measured 2026-10-26).
- S13 Tesseract is external (`core/vision_tesseract.py:31`, default under
  `%ProgramFiles%\Tesseract-OCR`). A fresh machine lacks it and vision OCR
  escalates to Sonnet (cost). Bundle it (Apache-2.0; audit its payload) or
  offer it as an optional first-run download.
- S14 The release bundle must carry the real LFS laning tables, not the
  133-byte pointer (`docs/OPERATIONS.md` "Git LFS"), or the laning coach
  fails soft to live Haiku.
- S15 The :8888 responses carry no `Content-Security-Policy` header (grep
  of `dashboard/` is empty). The shell loads that origin with a preload
  bridge, so add a `script-src 'self'` policy in the packaged profile.
  Blocked until the inline `<script>` blocks at `web/index.html:13` and
  `web/index.html:2511` move out or are hashed (PKG-5 deferred it).

### 1c. NICE

- N1 `sanitizeWidgetLayout` caps neither id count nor id length
  (`rc-shell/src/overlay_state.js:766`), so a page can bloat the state file.
- N2 FIXED (PKG-6 65cc65565). Was: `will-quit`
  (`rc-shell/src/main.js:1768`) cleared no handle of the three
  200 ms signal-file intervals (`rc-shell/src/main.js:1571` and siblings).
- N3 FIXED (PKG-6 65cc65565). Was: no `app.setAppUserModelId` call, so
  toasts and taskbar grouping are
  unnamed in a packaged build.
- N4 Three 200 ms file polls for hotkey signals; once the launcher owns the
  hotkey listener, one watcher or a local pipe replaces them.
- N5 FIXED (PKG-6 34990bcd6). Was: `rc-shell/README.md:29` said "the
  preload is empty" (false since
  OVL1) and the Run section assumes `npm install`.
- N6 `rc-shell/node_modules` still holds electron 44.5.1 against the 45.0.0
  pin (DEP-25; regen blocked by EBUSY while the overlay runs), so a dev
  launch runs an older runtime than a packaged one.

### 1d. What a fresh machine lacks today

- Python 3.14 with the hashed lock installed (`docs/OPERATIONS.md` "Python
  interpreter"). Packaged answer: embedded runtime (section 3.5).
- `ops/tls/rc.pem` + `rc-key.pem` (mkcert + `tools/regen_rc_cert.ps1`).
  Packaged answer: loopback HTTP by default, TLS only for opt-in LAN.
- `API-Key-Claude.txt` (optional after S11) and `API-Key-Riot.txt`
  (personal key, single-user by ADR-006 - never shipped, see section 6).
- `ops/local_hosts.json` - not needed; code defaults to loopback.
- Git hooks (`scripts/install_hooks.py`) - dev only; a packaged install has
  no git. Needed only in linked-checkout mode (section 3.4).
- Tesseract (S13), the real LFS tables (S14), long-path config for a clone
  (`docs/OPERATIONS.md` "Fresh clone").
- The RC-* scheduled tasks - deliberately NOT recreated; the launcher
  replaces them.

## 2. Process model today (measured)

Measured BEFORE the section-5 cutover; since 2026-10-31 the section 3.1
launcher model is live on Legion and the tasks named here are gone.

- `RC-Supervisor` (logon, HIGHEST) runs the frozen `ops/rc_supervisor.py
  --config ops/rc_config.json`, which owns `main.py` (dashboard :8888 + app
  loop), restarts it on `restart_trigger.txt`, accepts JSON requests in
  `ops/runtime/supervisor_requests/` (`restart`, `rollback`, `shutdown`,
  `reset_circuit_breaker`; `ops/rc_supervisor.py:1309`), and applies signed
  transactional deploys with backup + verify + rollback
  (`ops/rc_transactional_deploy.py`).
- Inside `main.py`: `core/hot_reload.py` restarts RC (via the trigger) when
  a LOADED module changes and defers while a game is live
  (`core/hot_reload.py:551`); `VisionWatchdog` respawns `:8889` with
  `sys.executable` (`dashboard/_vision_watchdog.py:141`); `DsWatchdog`
  relaunches `:8860` through its task, or as a direct `sys.executable` child
  where no task is registered (`core/daemon_slayer_client.py:365`).
- ADR-008: any `web/` asset edit changes the asset hash and every open page
  reloads itself within ~4 s - no restart.
- LCU agent, Live Client relay and hotkey listener exist ONLY as ONLOGON
  tasks; nothing restarts them.
- `rc-shell` is a thin client: it loads the origin, polls `/api/state`, and
  reads hotkey signal files the listener writes into `ops/runtime/`.

## 3. Target architecture

### 3.1 Launcher process model

One user-facing executable, the Electron shell, is the launcher. It spawns
ONE child, a Python service host, and the host owns every RC process:

    Amberstone.exe (Electron main: launcher + companion/overlay/toggle UI)
      single-instance lock (exists)
      -> service host: <python> -I ops/launcher/service_host.py
             --root <backend> --parent-pid <electron pid>
         Windows Job Object, KILL_ON_JOB_CLOSE; every child inside it:
           rc_supervisor.py --config <generated per-install config>
             -> main.py (:8888, app loop, hot_reload)
                -> moon_vision_server.py (:8889, via VisionWatchdog)
                -> DS server (:8860, via DsWatchdog, direct child)
           tools/lcu_agent.py, tools/liveclient_relay.py,
           tools/hotkey_listener.py (restart-on-exit with backoff)
           (dev profile only) python -m agents.supervisor (:8890 / :8891)

Why a Python host and not Node `child_process`: a Job Object is a few
ctypes calls in Python and needs a native module in Node; the host reuses
RC's process hygiene (CREATE_NO_WINDOW on every console child, stop by owned
PID, never `taskkill /IM`) and is testable under pytest. Electron spawns one
windowless child and reads its status file.

Status surface: the host writes `ops/runtime/launcher_status.json`
atomically, one entry per service with a kit-vocabulary state, pid, port,
restart count and last error. The shell shows a starting view until
`/api/health` answers, then the normal surfaces.

### 3.2 Start and stop

- Launch: Electron `whenReady` spawns the host; the host generates the
  supervisor config (absolute interpreter, S10), provisions per-install
  secrets on first run (dashboard token, deploy key via
  `ops/rc_transactional_deploy.py:153` `ensure_key`), then starts services
  in order supervisor -> agents. Vision and DS come up through RC's own
  watchdogs, as today.
- Quit: Electron `before-quit` tells the host to stop (stdin line). The
  host writes a `shutdown` supervisor request (graceful: main.py stopped by
  owned PID), stops the agents, waits a bounded grace, then terminates the
  job. Anything left - including grandchildren the watchdogs spawned - dies
  with the job.
- Crash: if Electron dies, the host sees the parent pid gone and runs the
  same stop. If the host dies, the job handle closes and Windows kills every
  child. No orphan can outlive the app.
- Never at boot: no Run key, no Startup shortcut, no task, no
  `app.setLoginItemSettings({openAtLogin: true})`. The NSIS installer makes
  Start-menu and optional desktop shortcuts only. A guard test pins this
  (PKG-6).

### 3.3 Single instance and attach mode

- Electron's `requestSingleInstanceLock` (exists) plus a host pid lock in
  `ops/runtime/service_host.pid`.
- Attach mode: if `:8888` is already served by a healthy supervisor (Legion
  before the cutover, or a dev run), the host starts NOTHING and only
  reports. This is what makes the cutover safe to stage: the packaged app
  can run beside the old tasks with no double start (the frozen supervisor
  already refuses a second copy of itself through its PidLock and adopts a
  healthy running app instance).

### 3.4 Update channels and the no-restart reload path

- Linked-checkout channel (operator, dev): the launcher's backend root is a
  git checkout. Python edits reach RC through `core/hot_reload.py` (restart
  ~5 s, held while a game is live); `web/` edits reload pages via ADR-008
  with no restart. Processes hot_reload does not cover (vision, DS, agents,
  Phase 3) get a stale-code check in the host, modelled on the frozen
  supervisor's Phase 3 watcher: a service whose import-chain mtime is newer
  than its start is restarted alone, only when no game is live. Shell
  `rc-shell/src` edits are the only true app restart: the launcher offers
  "relaunch when idle" and never relaunches during a game.
- Release channel (other users): each GitHub Release carries
  (a) the NSIS shell installer + `latest.yml` (electron-updater, existing,
  installs on quit) and (b) `backend-<ver>.zip` + `backend-<ver>.json`
  (per-file sha256, minimum shell version, payload allow-list). The
  launcher checks (b) on the same stable / beta channel as the shell
  (REL-4: `dev` renamed `beta`, one shared table
  `tests/fixtures/update_channels.json` pins both layers),
  verifies every sha256, stages under `ops/runtime/staging/<ver>/`, and
  writes a SIGNED deploy request (`ops/rc_transactional_deploy.py:197`
  `sign_request`). The frozen supervisor applies it with its existing
  backup + verify + rollback whenever the app is healthy
  (`ops/rc_supervisor.py:1421`); it never checks for a live game, so the
  updater owns that deferral: apply and rollback refuse while a game is
  live (`ops/launcher/updater.py:1123` `_check_game`, CLI exit 3). A
  web-only release needs no restart at all (ADR-008).
- State never travels in a payload: `data/` runtime artifacts, `logs/`,
  `ops/runtime/`, both key files and `ops/local_hosts.json` are outside the
  allow-list (the deploy worker already refuses the key file on both sides
  of the copy), and so is every `.gitignore`: the install's own ignore
  files decide what is per-install (`ops/launcher/updater.py:608`
  `IgnoreRules`).
- Publishing a GitHub Release stays operator-gated (none exists yet;
  `rc-shell/electron-builder.yml` header).

### 3.5 How Python ships

Decision: EMBEDDED. The bundle carries a CPython embeddable distribution
(PSF licence) in `python-embed/` (the layout `start.bat`,
`scripts/restart.bat` and `tools/build_portable.py` already probe for),
with site-packages installed from the hashed `requirements.txt` by
`pip --require-hashes --target` at build time, and the unused
`opencv_videoio_ffmpeg*.dll` stripped (M10). Version = 3.14, the one the
dev tree runs (the lock resolves for 3.11 to 3.14); PKG-4 pins the
python.org 3.14.4 embeddable zip by sha256.

Rejected: "Python required". Asking a user to install 3.14, run pip against
a hashed lock and fix PATH is exactly the wiring intent 1 removes.
Linked-checkout mode may still point at the canonical dev interpreter.

A45b (s146): a checkout launch (`--profile dev`) now takes the canonical dev
interpreter BEFORE any `python-embed`, and every launch (shell, `start.bat`,
`scripts/restart_clean.bat`) uses a `python-embed` only when
`tools/build_python_embed.py` stamped it (`EMBED_STAMP.json`; the shell also
checks the stamp's `requirements_sha256` against the root's lock). Found when
the cutover's dev launch resolved the checkout's hand-made April 3.11.9 embed
(no stamp, half the lock missing). `rc-shell/src/launcher.js`
`embedFitness` / `resolvePython`.

### 3.6 First run on a fresh machine

- Packaged profile binds the dashboard to loopback and serves plain HTTP
  when no cert exists (Chromium treats 127.0.0.1 as a secure context). The
  host reports the served origin, and the shell uses exactly that (fixes
  M4). There is no LAN or tailnet opt-in: RC is loopback-only in every
  profile (operator order 2026-12-08, ruling
  `docs/rulings/2026-12-08-remote-lcu-control.md` R0).
- A per-install `RC_DASH_TOKEN` is generated on first run and set in the
  services' environment; the shell attaches it as `X-RC-Token` to requests
  for its own origin only (`session.webRequest.onBeforeSendHeaders`), so the
  control endpoints are not open to another local process (fixes M5).
- A local settings page (a file page with a strict CSP, like
  `rc-shell/src/overlay_toggle.html`) takes the optional Anthropic key; the
  host writes it through the `core/anthropic_key.py` conventions. No Riot
  key is ever shipped (section 6).

## 4. Build slices

Every slice: own worktree, TDD, ruff on generated Python, touched tests only,
read-only verifier before merge. No slice touches a frozen file; a slice
that finds it needs one stops and asks (operator approval required).

Status 2026-10-26 (`git log 2d3e1c85b..86627008a`):

- LANDED: PKG-1 (bf2b9bdef, 2890fb026; RM-258 sanction eb90635d5), PKG-2
  (79ce0e9cd, 50f935416, 86627008a), PKG-3 (61c3ceed3), PKG-4 (c066cb0ca,
  dea18d069), PKG-5 (f3690023f, d2fb1c125: a peer-address gate instead of
  a loopback bind + token; CSP deferred, S15), PKG-8 (79fec0b5f, d9c5f2a47).
- LANDED after wave A: PKG-1b (below; 4859c9405..1ca036c77).
- LANDED in session 142: PKG-6 (65cc65565, 34990bcd6, docs cceec4798;
  checklist result below the PKG-6 row).
- BUILT s142, not run: PKG-7 (below). Running it is the operator step
  (section 5; hand-off ASKS 45).
- BUILT s143: PKG-6b (update cycle + host command channel + per-service
  restart + the bundle's ownership baseline; row below).

- PKG-1 Service host. Files: `ops/launcher/__init__.py`,
  `ops/launcher/service_host.py`, `ops/launcher/services.json`,
  `tests/test_launcher_service_host.py`. Accept: fake services start inside
  one job; parent death kills all of them; graceful stop writes a
  `shutdown` supervisor request before terminating the job; attach mode
  starts nothing when a healthy supervisor holds :8888; restart-on-exit
  backoff is bounded; every child spawned with CREATE_NO_WINDOW; no
  `taskkill /IM`; status file written atomically. Tier-1.
- PKG-1b First-run provisioning (new, after PKG-1). Files:
  `ops/launcher/first_run.py`, `ops/launcher/service_host.py`,
  `ops/launcher/services.json`, `tests/test_launcher_first_run.py`.
  Accept: per-install secrets created on first launch, never shipped - at
  least the vision token (`import app` raises without
  `config/vision_token.txt` or `RC_VISION_TOKEN`, PKG-4 finding) and the
  deploy key (`ensure_key`) the updater needs; idempotent; plus the
  HostLog rotation residual named in eb90635d5. Tier-1.
- PKG-2 Backend updater. Files: `ops/launcher/updater.py`,
  `tests/test_launcher_updater.py` (merge after PKG-1 for the package
  `__init__`). Accept: manifest parse with schema check; a sha256 mismatch
  or a path outside the allow-list refuses the whole update; staging is
  atomic; the deploy request verifies with the per-install key; apply is
  deferred while a game is live; no network in tests (local fixture
  release). Tier-1.
- PKG-3 Shell pure modules. Files: `rc-shell/src/rc_root.js`,
  `rc-shell/src/tls_pin.js`, `rc-shell/src/service_status.js`,
  `rc-shell/src/config.js`, `rc-shell/test/rc_root.test.js`,
  `rc-shell/test/tls_pin.test.js`, `rc-shell/test/service_status.test.js`,
  `rc-shell/test/config.test.js`, `rc-shell/package.json`. Accept:
  backend-root resolution (env, argv, dev fallback; packaged with no root =
  null, never `__dirname/../..`); fingerprint pin decision; status-file
  parse to surface states; origin validation (S2). Node tests in the
  enumerated script. Tier-1.
- PKG-4 Bundle builder. Files: `tools/build_portable.py`,
  `tools/build_python_embed.py`, `tools/package_portable.py`,
  `tools/build_installer.py`, `tests/test_build_portable_bundle_pkg.py`.
  Accept: inclusion derived from the git index minus an explicit dev-only
  exclusion list (tests, docs, ops/loop, ops/fleet_kit, .github, agent test
  dirs, scratch); the import closure of `main.py`, `web_dashboard.py`,
  `moon_vision_server.py` and the three agents is inside the bundle; no key
  file, no `ops/runtime/`, no `ops/install_startup.bat`, no LFS pointer;
  artifacts named `Amberstone-*`; embedded runtime built from the hashed
  lock with the opencv ffmpeg DLL stripped. Tier-1.
- PKG-5 Packaged dashboard profile. Files: `dashboard/server.py`,
  `tests/test_dashboard_bind_profile_pkg.py`. Accept: bind host from an
  environment variable defaulting to today's `::` (Legion unchanged); the
  launcher profile binds loopback; a CSP header in the packaged profile
  (S15); live probe after merge (`/api/state` answers on loopback, a LAN
  address refuses). Tier-1 plus restart verify.
- PKG-6 Shell launcher wiring (wave B, after PKG-1 + PKG-3). Files:
  `rc-shell/src/main.js`, `rc-shell/electron-builder.yml`,
  `rc-shell/README.md`, `rc-shell/test/launcher_wiring.test.js`,
  `rc-shell/package.json`. Accept: host spawned at launch and stopped on
  quit; signal paths from `rc_root.js` (M3); TLS pin (S1); IPC sender check
  (S3); token header for the own origin only; starting view until healthy;
  relaunch-when-idle for shell updates; extraResources carry the backend +
  `python-embed`; productName aligned (S6); icon (S5); a guard that no code
  or builder option enables start at login. Tier-1, operator visual check.
  Wiring checklist from wave A:
  - `resolveRcRoot` + `signalPaths` (M3); `resolveConfig(saved, env,
    {localHosts, servedOrigin})` (S2, M4); `pinDecision` in
    `certificate-error` and the poll (S1; the pin ignores expiry - decide
    renewal); `shellView` for the starting view.
  - `will-redirect` + `will-frame-navigate` handlers (V2).
  - On Legion launch the host with `--profile dev` (keeps the `::` bind).
  - Updater CLI `check` / `stage` / `apply` / `finish`; exit 3 = game live,
    retry later; `recover()` when the app does not come back; restart the
    named services it reports (the supervisor restart never reaches them).
  - Inject `X-RC-Token` before any `dash_token_gate=true` (V3 callers).
  - Calibrator ingest help text (`web/vision_calibrator.html:84`): files
    must live in `data/vision_calib_reference`.
  - CSP (S15) is blocked by the `web/index.html` inline scripts.
  - `tools/bootstrap_env_check.py` still expects `scripts/restart_clean.bat`.
  - Acceptance: `tools/run_packaged_smoke.py` over a real build.
  Result (s142, LANDED 65cc65565 + 34990bcd6):
  - DONE: `src/launcher.js` (pure) + `main.js` spawn the PKG-1 host at
    launch (`-I service_host.py --root --profile --parent-pid`; interpreter
    `RC_PYTHON`, then `python-embed`, then the canonical one, checkout
    only) and hold the quit until `stop` + 25 s grace + kill; M3 signal
    files from `rc_root.js`; S1 pin; S3 `trustedSender`; own-origin
    `X-RC-Token` injection; `resolveConfig` with `localHosts` + the
    host-served origin (S2, M4); framed local starting view until
    `/api/health` (`shellView`); V2 handlers; relaunch-when-idle menu for a
    downloaded shell update; N3; S6 + one-time state migration; S5;
    extraResources `dist/portable_staging` -> `resources/backend`; a
    never-at-login guard. WA7 callers send `X-RC-Token`; the calibrator
    ingest hint names `data/vision_calib_reference`;
    `tools/bootstrap_env_check.py` treats `scripts/restart_clean.bat` as
    dev-only in a bundle; `tools/gen_archmap.py` skips `dist/` + `build/`
    (a local build made the pre-commit refuse every commit).
  - Legion profile: a checkout launch starts the host only with a NAMED
    profile; `launch_overlay.bat` (no profile) starts no host, so
    behaviour is unchanged until the cutover, after which Legion launches
    with `--profile dev` (PKG-7 / ASKS 45).
  - DEFERRED: updater CLI `check` / `stage` / `apply` / `finish` +
    `recover()` + per-service restart = PKG-6b (WA11). CSP (S15) still
    blocked by the `web/index.html` inline scripts.
  - Acceptance: `tools/run_packaged_smoke.py --archive
    dist/Amberstone-portable-20261026.zip --shell-dir
    rc-shell/dist/win-unpacked` over a real build from the branch tip ->
    ALL PASS, exit 0 (builder and verifier). Live packaged launch works
    with `--disable-gpu-sandbox`; default flags crashed in the agent
    environment (GPU process CreateProcess error_code=18, FATAL), likely
    environmental - operator visual check from a normal Explorer launch
    PENDING (gated).
  - Operator note: userData moves to `%APPDATA%\<productName>` (one-time
    copy of `rc-shell-state.json`; `Amberstone` since s185 C38); close the
    OLD overlay before relaunching (old and new instances hold different
    single-instance locks).
- PKG-6b Backend update cycle + per-service restart (WA11; after PKG-6).
  Files: `ops/launcher/update_cycle.py` (new), `ops/launcher/service_host.py`,
  `tools/build_portable.py`, `tools/run_packaged_smoke.py`,
  `rc-shell/src/backend_update.js` (new), `rc-shell/src/main.js`,
  `rc-shell/package.json`, tests `tests/test_launcher_update_cycle_pkg6b.py`,
  `tests/test_launcher_host_restart_pkg6b.py`,
  `tests/test_build_portable_backend_manifest_pkg6b.py`,
  `tests/test_run_packaged_smoke_updater_pkg6b.py`,
  `rc-shell/test/backend_update.test.js`. Accept: one cycle sequences the
  PKG-2 steps (resume pending, check, stage or reuse, apply deferred while a
  game is live = exit 3, finish bounded, verify a NEW main.py run after a
  supervised restart, recover when it does not come back, never recover on a
  quit); the host restarts named services on a stdin JSON command (owned
  handle; vision / DS only when the port holder is inside the host's job);
  the shell gates cycles and restarts on a fresh not-in-game state and an
  owned host; the packaged smoke exercises both on a real build.
  Fix round s143 (review of 6e09c8bc1): WA15 below.
  Runbook: `docs/OPERATIONS.md` "Backend updates and per-service restart".
- PKG-7 Cutover tooling, no execution (wave B). Files:
  `tools/launcher_cutover.ps1`, `tests/test_launcher_cutover_ps1.py`,
  `docs/OPERATIONS.md`. Accept: `-WhatIf` is the default; it exports each
  task's XML before touching it; it UNREGISTERS (never disables) exactly
  the section-5 list; `-Rollback` re-imports the XML; PS 5.1 ParseFile
  clean, ASCII + LF. Running it is the operator step. Tier-1.
  Status s142: BUILT, never run with `-Apply`. A real run needs `-Apply`
  (refused unelevated, exit 2) and `-WhatIf` beats it; every change goes
  through ONE gate, `Invoke-Change`, which only prints in a dry run. The
  backup (`<task>.xml` + `manifest.json` with sha256, under the gitignored
  `ops/runtime/launcher_cutover/`) is read back before the first unregister;
  `-Rollback` (dry by default) checks each sha256, leaves a re-registered
  task alone and reports a password-logon task for a hand import. The
  default dry run doubles as the stage-2 check (tasks, listeners on 8888 /
  8889 / 8860, `launcher_status.json`). Also touched:
  `tools/build_portable.py` excludes the script from every bundle
  (`R_TASKS`; the boot-signature scan would otherwise fail the build).
  Runbook: `docs/OPERATIONS.md` "Launcher cutover (PKG-7)". Guard
  `tests/test_launcher_cutover_ps1.py`: static gate checks run everywhere;
  the 5.1 parse and the dry runs against fake task cmdlets (real task
  module blocked from loading) run where Windows PowerShell 5.1 exists.
- PKG-8 Lockfile + third-party notices. Files: `.gitignore` (negate
  `rc-shell/package-lock.json`), `rc-shell/package-lock.json`,
  `tools/build_third_party_notices.py`,
  `tests/test_third_party_notices_pkg.py`. Accept: the lock is tracked and
  copied byte-level from the main checkout's current lock (never
  regenerated while the overlay holds node_modules); every production npm
  and Python dependency maps to an allow-listed licence or a recorded
  ruling id; copyleft entries fail without the M10 ruling; the notices file
  is generated into the build output, not tracked. Tier-1.

Wave A (parallel, disjoint): PKG-1, PKG-3, PKG-4, PKG-5, PKG-8, then PKG-2
on top of PKG-1. Wave B: PKG-6 and PKG-7. The eight slices are NOT disjoint
as a set: PKG-6 shares `rc-shell/package.json` with PKG-3 and rebases onto
it (V1 below).

### Verifier findings (s141)

Read-only verifier pass over this spec before the wave A / B builders. Each
item binds the named slice.

- V1 Slice overlap. `rc-shell/package.json` is in both PKG-3 and PKG-6
  (both add test files to its enumerated `test` script). They sit in
  different waves, so wave A is disjoint, but PKG-6 must rebase onto
  PKG-3's `package.json`, never start from today's.
- V2 FIXED (PKG-6 65cc65565). Nav guard gaps (PKG-6). Only `will-navigate`
  (`rc-shell/src/main.js:502`) and `setWindowOpenHandler`
  (`rc-shell/src/main.js:498`) are wired today. PKG-6 adds `will-redirect`
  and `will-frame-navigate` handlers applying the same `nav_guard.js`
  decision. Theoretical while the dashboard sends no 3xx, but the guard
  must not depend on that.
- V3 M5 design conflict (PKG-5, with PKG-6 and the section-5 cutover).
  - A loopback-only packaged bind cut off the old tailnet view once the
    launcher replaced the scheduled tasks on Legion. Settled 2026-12-08 by
    operator order: the tailnet view is retired and every profile is
    loopback-only (ruling `docs/rulings/2026-12-08-remote-lcu-control.md`
    R0).
  - A per-install `RC_DASH_TOKEN` 401s every plain-browser control POST
    that sends no `X-RC-Token`; the shell's own-origin header injection
    covers shell windows only. Gated callers with no token header (grep
    2026-10-26): `web/js/main.js:174`, `web/js/panels/champ_select.js:61`
    and `web/js/panels/champ_select.js:214` (all `/api/lcu-cmd`),
    `web/js/panels/champ_select.js:3402` and
    `web/js/panels/item_build.js:435` (both `/api/loadout/apply`), plus
    every gated POST in the still-served `web/legacy_index.html` (its
    `postJSON` at `web/legacy_index.html:2736` sends none). The other
    gated callers already send `localStorage.rc_dash_token`.
  - The recording `<video>` (`web/index.html:1652`, served by
    `dashboard/routes_recordings.py` behind the same gate) cannot send a
    header (BACKLOG RM-679(a): short-lived signed URL vs cookie).
  - PKG-5 must name and handle each of these callers before a token is
    ever set.

### Operator-gated (no lane runs these)

- M10 licence ruling: the two LGPL ffmpeg DLLs (Electron `ffmpeg.dll`; the
  opencv videoio DLL, stripped by default) and certifi (MPL-2.0). Ruled
  s146, M10-S146-R40 (M10 above).
- Code-signing certificate (S4) and the first GitHub Release publish. S4
  ruled s146: unsigned (S4-S146-R41); re-decide before distribution; WA12
  binds the certificate change.
- RM-189 gates and the ADR-006 reopen (section 6).
- The ONLOGON cutover with its XML backup (section 5).
- Live hotkey check from the unelevated launcher, with an unelevated and
  then an elevated window focused.
- LAN-refusal live check from a second device (a control POST from a LAN
  peer gets 403, PKG-5).

#### First-Release checklist (ruling 42, s146)

Ruling 42 (`docs/_archive/2026-10/s146_rulings_40-51.md`): NO first GitHub
Release yet. Release 1 sets the upgrade contract for every later install, and
a public binary cannot be recalled (halt boundary). Every box below is closed
AND read back first; then the publish is re-asked as ONE fresh, attended
operator go. Nothing here gives that go in advance.

- [ ] WA9 decided and fixed: the NSIS upgrade must not replace per-install
  state (`ops/runtime` secrets, logs, `data/` runtime files, a PKG-2 backend
  update); seed a user-data backend root and pass `--rc-root`. Measure the
  upgrade, do not assume it.
- [ ] PKG-6c leftovers closed: M2 (WA20 "Open (M2)"), the two LOW review
  notes (LEDGER 1945), WA14, WA17 and the [H] shell-build smoke; PKG-6b
  waits on them.
- [ ] ASKS 45 (a), attended: the Explorer launch of the packaged build (the
  PKG-6 visual check plus the electron 45 shell check), and the PKG-6 GPU
  error_code=18 decided.
- [ ] Section 6 distribution gates, every one (a Release on a PUBLIC repo
  gives the build to anyone):
  - [ ] ADR-006 reopened (ruling 44; a shared build ships no Riot key).
  - [ ] RM-189 gates (ruling 43), including the B4-f interim: until Riot
    DevRel answers B4-f IN, the build withholds live build / shop
    recommendations during a live game (the B4 live-game predicate).
  - [ ] M10 notices shipped (ruling 40): a generated THIRD_PARTY_NOTICES
    with STATUS: COMPLETE, the certifi -> truststore swap landed (RM-1226),
    and C3: the source of the exact shipped ffmpeg build attached to the
    SAME Release (an upstream link alone does not meet LGPL-2.1 section 4).
  - [ ] S4 re-decided (ruling 41); a certificate lands with WA12.
  - [ ] N8 asset provenance audit of everything in the bundle.
- [ ] Attended operator go for the publish itself, given in chat at the time.

### Residuals (s141 /done)

Found by the wave A builders and verifiers outside every landed slice's
file set; not in the PKG-6 checklist above. Each binds the slice named, or
a new slice. Ledger: `docs/LEDGER.md` 1924.

- WA1 Boot scan (PKG-4, `tools/build_portable.py` BOOT_SIGNATURES): no
  `sc create` or `New-Service` pattern, and a UTF-16 text file is skipped
  silently.
- WA2 Bundle content (PKG-4): `tools/headless_run.ps1`,
  `tools/rc_headless_launcher.ps1` and `tools/weekly_hygiene_run.ps1`
  still ship; `ops/audit/lolmath_ds_sweep/.gitignore` holds a literal
  backslash-n (it ignores nothing) and now ships; the tracked
  `data/external/101qq_hero_rank_double_tier200_capture_20260525.json` is
  also ignored - keep it out of update payloads.
- WA3 Service host (PKG-1): the HostLog rotation race before the host lock
  (the row named in `eb90635d5`) is still open.
- WA4 First run (PKG-1b): the `ops/launcher/first_run.py` docstring line
  references into `ops/rc_transactional_deploy.py` are stale (`ensure_key`
  moved).
- WA5 Updater (PKG-2): the game check runs when the request is written,
  not when a restart-level update applies; runtime-modified tracked files
  (for example `data/vision_regions.json`) are overwritten, with a backup;
  a request lost after the supervisor's 120 s worker kill may half-update;
  deleting the replay ledger re-enables replay inside the signed window; a
  partial-rollback result carries no "incomplete" flag.
- WA6 Until the cutover, the frozen `ops/rc_supervisor.py` relaunches the
  Phase 3 supervisor and DS with `schtasks /Run`, outside the launcher's
  job.
- WA7 FIXED (PKG-6 34990bcd6). Token callers beyond V3 (PKG-6): the
  auto-accept toggle in
  `web/js/main.js`, the ingest call in `web/vision_calibrator.html` and
  `web/js/panels/coach_choices.js` send no `X-RC-Token`.
- WA8 `tools/liveclient_relay.py` sets its context `minimum_version` to
  `ssl.TLSVersion.TLSv1` (a DeprecationWarning; the RM-752 TLSv1_2 live
  probe decides the floor).

### Residuals (s142 PKG-6)

Found by the PKG-6 builder and verifier; not fixed by PKG-6.

- WA9 NSIS upgrade vs per-install state: the backend runs from
  `resources/backend` inside the install dir; an NSIS (oneClick) shell
  upgrade is expected to replace the install dir (not measured), losing
  `ops/runtime` secrets, logs, `data/` runtime files and any PKG-2 backend
  update. Decide before the first Release: seed a user-data backend root
  (e.g. under LOCALAPPDATA) from `resources/backend` and pass `--rc-root`.
- WA10 The backend bundle carries `rc-shell/` sources
  (`resources/backend/rc-shell` duplicates the asar); exclude `rc-shell/`
  in `build_portable` or the extraResources filter (check the PKG-2
  ownership baseline first).
- WA11 PKG-6b BUILT s143: `ops/launcher/update_cycle.py` runs `check` /
  `stage` / `apply` / `finish` + verify + `recover` in one child; the host
  gained a stdin JSON command channel and per-service restart; the shell
  wires both (`rc-shell/src/backend_update.js`). Still open: a release
  source (none published, ASKS 42).
- WA13 (found by PKG-6b, FIXED s143): no builder wrote the
  `backend-manifest.json` the updater reads as the install's ownership
  baseline, so a real install had no installed version and plan_apply
  refused every update that changed a shipped file. `tools/build_portable.py`
  now writes it (payload-eligible, non-ignored shipped files; version
  `--backend-version` > a semver `--version` > 0.0.0).
- WA14 (PKG-6b limits; s143 fix round closed most): owed restarts ARE now
  health-checked and recovered (`resume --restarts-sent`), and an owed
  record survives a quit. Still open: `relaunch_shell` is logged only (a
  backend payload never carries rc-shell); a release that breaks
  ops/launcher/update_cycle.py or updater.py themselves cannot be recovered
  by the cycle (only by reinstalling) - a candidate for shipping a pinned
  copy of the updater outside the payload.
- WA15 (s143 fix round, review of 6e09c8bc1, FIXED): F1 verify passed on
  DevRuntime's pre-import alive heartbeat (now READY = post-import
  `last_state_provider_ok`, live pid, fresh beat, one run id for 30 s, then
  /api/health; `resume` needs no /api/state); F2 a quit mid-deploy left a
  `.deploying` forever (now salvaged after 300 s of observation and
  recovered; host 150 s / shell 165 s quit grace while one exists); F3 owed
  restarts unchecked; F4 a failed version re-applied every 4 h; F5 the
  restart gate missed champ select / loading (now LCU phase none / Lobby
  only); F6 the 15 min execFile kill could split recover() (no hard timeout;
  a phase-aware 60 min watchdog; recover() re-entrant via a marker); F7
  hot_reload verify trusted the old run; F8 the smoke [I] passed on a
  deferral (now a no-game probe is injected and a deferral fails).
- WA16 (s143 fix round 2, re-review of fc57e1c29, FIXED): B1 a dead host's
  last `halted` status made recover report interrupted (halted now counts
  only for a live host writing a fresh status; a host started for an owed
  respawn is health-checked); B2 the frozen supervisor exits on shutdown
  without waiting for its deploy thread, so the job was ended under a
  copying worker (the host's quit now waits while a .deploying has no
  result yet, bounded 150 s); B3 the shell's idle gate read the live-game
  flags at the top level, /api/state nests them under `health`
  (dashboard/_state_builder.py:1058-1072), and the host now defers restart
  commands while updater.game_live reports a game (manifest
  `restart_game_guard`, off only in the smoke's probe), the shell checks
  tasklist before a host respawn; B4 a deferred restart check is retried on
  the resume timer while idle (owed `sent_at`); B5 a resume asked for during
  a running child is queued, not dropped; B6 a service the host does not own
  (port holder outside its job, outcome refused:not-in-job / not-running /
  not-configured) is skipped, never a failure or a bad version; B7 salvage
  keeps a backup whenever the live file holds the release bytes (a file
  changed between apply and the worker kept its good backup); B8 stale
  `.deploying` counts boot uptime (QueryUnbiasedInterruptTime; a reboot =
  stale), not the wall clock; B9 a `.deploying` beside its result is moved
  away by finish() and never holds a quit; F7 hot_reload needs a watcher
  written in the CURRENT run (else a supervised restart) and, when its
  status says it fired for these files, a NEW run.
- WA18 (s143 fix round 3, FIXED): R1 a quit during a deploy (the host's
  stop is recorded first in ops/runtime/launcher/host_stops.json) never marks
  the release bad - it is retried; R2 `refused:open-failed` is not ours, and
  any owed restart skipped as not ours reports `applied-unrestarted` (Shell
  menu: "restart Amberstone to finish it"); R3 host deferrals back off 30 s
  doubling to 10 min; R4 a recover owes restarts for the rolled-back files
  and waits for the supervisor to take its rollback; R5 apply defers on the
  shell's LCU-phase gate too (/api/state); R6 the shell re-evaluates its quit
  grace while waiting; R7 a recover that cannot complete backs off and,
  after 3 tries, shows "update recovery needs attention"; a DEFERRED
  hot_reload status is not quiet (verify waits).
- WA19 (s143 fix round 4, FIXED): M1 a quit excuses a failed deploy only
  inside [request, request + DEPLOY_MAX_S] (TTL + worker kill) and at most
  twice per release; M2 the not-ours notice names the service and how it
  really restarts (its scheduled task, or a reboot), persists in
  update_cycle.json until that service is seen on a new process or the next
  update lands, and not-running / not-configured raise none; L2 a malformed
  host_stops.json is rewritten; L3 the recover-attention path survives a
  full disk; L4 a successful recover clears the attention notice; L5 an
  interrupted cycle leaves no protected phase and a cycle starts at
  `starting`. L1 skipped: a quit ends the host's job, so the next launch
  starts every service fresh on the restored files - no service keeps
  rolled-back code (service_host.py KILL_ON_JOB_CLOSE). PKG-6c (ROADMAP):
  WA14, WA17, the [H] shell-build smoke.
- WA17 (open, recorded): the `quiet` hot_reload case (watcher fresh, status
  not rewritten) still verifies on the old run: core/hot_reload.py writes
  nothing when it ignores an unloaded module, so a watcher thread wedged
  after its start is indistinguishable. Closing it needs a watcher
  heartbeat in core/hot_reload.py.
- WA20 (PKG-6c s144, the review after round 5, FIXED test-first): H-A a
  lost / interrupted apply rolled back with no game gate (a supervisor
  rollback restarts main.py): the rollback is now recorded first as
  `recover_due` in update_cycle.json and, while main.py is up and READY,
  waits for the full apply gate (game process, health flags, liveclient,
  LCU phase); a main.py that is down is rolled back at once; completing an
  interrupted recover waits the same way and keeps a quit-excused verdict;
  the shell resumes `recover_due` on its 60 s tick unless a FRESH
  /api/state says busy. H-B readiness never read /api/state, so a release
  whose state builder 500s verified, was kept and blocked every later cycle:
  the readiness end check now needs /api/health AND a 200 JSON /api/state
  (`dashboard_serving`); the H2 variant (an unreadable state held a failed
  restart's rollback forever) is bounded - a positive game / LCU signal
  holds for as long as it lasts, an unreadable state alone at most
  UNREADABLE_HOLD_S = 300 s across cycles (`state_unreadable_since`), and
  the shell retries a sent check when its state is unknown, not only when
  idle. J3 the controller test now kills the `deferHost` no-op mutant.
  Round 2 (high-only review of 940e2fcda): H1 the gate's "main.py is down"
  was one 5 s readiness sample, so a 6-10 s stall mid-game skipped the game
  gate; down is now the process dead, health.json missing, or a heartbeat
  past the supervisor's own 15 s (`MAIN_DOWN_STALE_S`,
  ops/rc_supervisor.py max_heartbeat_age); M1 the unreadable clock is per
  episode (`state_unreadable_last`; a gap past 300 s starts a new one); S1
  the /api/state probe waits 4 s like the shell's poll; S2 a hot_reload
  compile failure's rollback passes the same gate. Not changed: a verify
  that failed (the new run never became ready) still rolls back at once.
  Open (M2): finish() clears the pending op in update_state.json before the
  cycle records `recover_due` in update_cycle.json, so an OSError between
  the two writes loses the rollback (the tree stays mixed and the record
  names the new version) - not a small ordering change: finish() is what
  detects lost / interrupted, and deriving the rollback from
  update_state.json `last` needs a "handled" marker or a refused recover
  would be retried by every cycle.
- WA12 electron-builder logs "signing with signtool.exe" for every `.exe`
  under `resources/backend` (`python.exe`, `pythonw.exe`, site-packages
  `bin/*.exe`): with a cert set (S4) it would re-sign the PSF-signed
  interpreter; add a signing exclusion when S4 lands.
- V3 (still open after PKG-6) header-less callers (`web/js/main.js:174`,
  `champ_select.js` x3, `item_build.js:435`, `web/legacy_index.html`
  `postJSON`) still bind PKG-5 before `dash_token_gate` is turned on; the
  shell windows are covered by the injection.
- SF1 (verifier s142) FIXED s142: `withTokenHeader` (rc-shell
  `src/launcher.js`) now STRIPS every case spelling of X-RC-Token from any
  non-RC-origin request (new pure `stripTokenHeader`); the main.js
  `installTokenHeader` hook was already registered with no URL filter (every
  hop of a redirect reaches it) and its error path now strips instead of
  forwarding. Tests: `rc-shell/test/launcher_wiring.test.js` (pass-through
  assertion flipped to strip, case-variant, token-state, no-filter source
  contract).

## 5. ONLOGON-to-launcher cutover (OPERATOR-GATED)

Scheduled-task writes are operator territory; no lane, loop or slice runs
any step here. The packaged app must have passed attach mode (3.3) first.

STATUS (A45d, s146): stage 1 APPLIED 2026-10-31 18:07 (`-Apply` exit 0,
six tasks unregistered and read back gone, `RC-DSKeepalive` never
registered; backup `ops/runtime/launcher_cutover/cutover-20261031-180724`).
Step 5 recorded in the same commit as this line (`docs/OPERATIONS.md`
table + count 21, `tools/rc_facts.py` `LAUNCHER_OWNED_TASKS` and its shell
host line). Stage 2 (the Windows restart proof) is the operator's next step.
Section 2 below describes the pre-cutover process model.

1. Stage 0, no system change: run the packaged app in attach mode beside
   the existing tasks and confirm the shell, the status view and the update
   check.
2. Stage 1, OPERATOR STEP (elevated): `tools/launcher_cutover.ps1 -Apply`
   (with no switch it is a dry run; read that plan first) exports each
   task's XML to a gitignored backup folder under
   `ops/runtime/launcher_cutover/`, reads it back, then UNREGISTERS
   `RC-Supervisor`, `RC-LCUAgent`,
   `RC-LiveClientRelay`, `RC-HotkeyListener`, `RC-Phase3-Supervisor`,
   `RC-DaemonSlayer` and `RC-DSKeepalive` (plus `RC-LiveFlipWatcher` if the
   operator wants it launcher-owned). Unregister, never disable (S9). Dev
   and fleet tasks (Mission Control, the moon-sync poller, CI watchdog,
   inbox responder, data-pipeline and replay tasks, the proxy and quota
   utilities) are not the app and stay. Deleting the disabled bare
   `RiotCommander` task stays the operator's separate call.
3. Stage 2 proof: restart Windows (unregistering a task does not stop the
   process it started, and a sign-out leaves running both the boot-trigger
   SYSTEM task `RC-DaemonSlayer` and the S4U tasks `RC-LCUAgent`,
   `RC-LiveClientRelay` and `RC-Phase3-Supervisor`, which run outside the
   interactive session; measured 2026-10-26), then
   run the script with no switch: no listed task registered and nothing RC
   listens on :8888 / :8889 / :8860 (never-at-boot). Launch the app: all
   services up and `launcher_status.json` healthy. Quit: no RC process left.
4. Rollback: `tools/launcher_cutover.ps1 -Rollback` (dry run), then
   `-Rollback -Apply` (elevated), re-imports the XML after a sha256 check.
5. Record: `docs/OPERATIONS.md` scheduled-task table and its live count,
   plus `tools/rc_facts.py` expectations, change in the same commit as the
   cutover record.

Elevation: `RC-Supervisor` ran HIGHEST and DS ran as SYSTEM; the launcher
runs unelevated. PKG-1 measures whether any service actually needs
elevation before the cutover (expected: none).

## 6. Distribution gates (OPERATOR-GATED)

Running the packaged build on the operator's own box needs none of these.
Giving it to anyone else needs all of them:

- ADR-006 reopen: the Riot key is a personal, single-user key and the ADR
  says redistribution reopens it. A shared build ships no Riot key; Riot-API
  features degrade (or take a user-supplied key) until a production key
  exists.
- RM-189: Riot developer-portal registration, a public site, Terms of
  Service and Privacy Policy for a production key; B4-f live-advice ruling.
- M10 licence ruling recorded (PKG-8) and a generated notices file shipped.
  Ruled s146, M10-S146-R40; still owed: the certifi swap (RM-1226) and the
  ffmpeg source on the same Release.
- Code-signing decision (S4) and the first GitHub Release publish. S4 ruled
  s146: unsigned (S4-S146-R41); re-decide before distribution; WA12 binds
  the certificate change.
- Asset provenance audit of everything in the bundle (OVERLAY_COMPLIANCE_PLAN
  N8; `NOTICE` already records the tracked third-party data).

## 7. Amberstone release engineering (s185)

Decision record: [ADR-021](adr/ADR-021-amberstone-release-engineering.md)
(D1 artifacts, D2 versioning, D3 live update, D4 secure access, D5 signing
and the installer license page, D6 icon, D7 app lifecycle, D8 release QA
and performance). Operator asks, 2026-12-08: an installable exe with its
own icon; versioning, live updating and secure access done "like any other
app" (not like [reference project]); companion-app behaviour (self-contained
install, close to tray, Quit stops every background service, optional
launch at startup or when the Riot Client opens); install / uninstall,
process and memory-leak testing to professional performance expectations.

The slices are named REL-1..REL-8 (the s185 brief called them S1-S8; renamed
because section 1b already uses S1-S15 for its SHOULD findings). Each lands
through a worktree build agent and a read-only verifier. Ruling 42 still
binds: no slice publishes a Release; the first publish is one attended
operator go after the First-Release checklist (section 4).

Measured s185: one GitHub Release exists, `v0.1.0` (2026-10-16, zero
assets, so no `latest.yml` was ever published); section 3.4's "none exists
yet" means no shell installer was ever published.

Ordering: `rc-shell/src/main.js` was edited by the Tailscale part-2 slice
(loopback-only shell origin, landed s185)
(which also edited `rc-shell/src/config.js` and `rc-shell/src/rc_root.js`)
and by REL-2, REL-3, REL-4 and REL-7, so those run one at a time in the
order Tailscale part 2, REL-7, REL-3, REL-4, REL-2. REL-1 and REL-6 touch no
shell source and may run beside them. REL-5 then builds the installer, and
REL-8 gates the release on it (its soak harness and budgets file can start
earlier, against the dev profile).

### REL-1 Versioning (ADR-021 D2)

- Files: `core/version.py` (`RC_VERSION = "1.0.0-beta.1"` at the first
  packaged release), a new stamp script under `tools/`, `rc-shell/package.json`,
  `rc-gep/package.json`, `tools/build_portable.py` (`backend_version` from
  `core/version.py`), `rc-shell/src/update_channel.js` and
  `ops/launcher/updater.py` `CHANNELS` (`dev` renamed `beta`, a saved `dev`
  migrated), a new root `CHANGELOG.md`, `docs/OPERATIONS.md` (release
  recipe: tag `vX.Y.Z` / `vX.Y.Z-beta.N`, notes), tests.
- Acceptance: one test reads every carrier (`core/version.py`, both
  `package.json`, the staged backend manifest, the electron-builder
  `buildVersion` / exe resource, `/api/health` `rc_version`) and fails on
  any disagreement; the stamp script is idempotent and ASCII / LF; the
  channel rename keeps the existing update_channel and updater tests green
  with `beta` in place of `dev`; the exe FileVersion is four numeric parts
  and ProductVersion carries the full semver (measured on a built exe, not
  assumed); `ENGINE_VERSION` untouched.
- Waits on: nothing.

### REL-2 Icon wiring (ADR-021 D6)

- Files: `assets/brand/` (master SVG and the 9-size `.ico`, from the s185
  icon slice), `rc-shell/assets/icon.ico` (replaced), `rc-shell/src/main.js`
  (BrowserWindow `icon`, the REL-7 tray image), `rc-shell/electron-builder.yml`
  (`win.icon`, `nsis.installerIcon`, `nsis.uninstallerIcon`; not
  `installerHeaderIcon`, which is one-click only), `rc-gep/src/window.js`
  (window icon), tests.
- Acceptance: the window, tray, taskbar, installer, uninstaller and rc-gep
  window all use the new icon (a test pins each config key to the one
  `.ico`); the `.ico` holds all nine sizes (16, 20, 24, 32, 40, 48, 64, 128,
  256, or the icon slice's recorded set); NOTICE / N8 provenance records it
  as RC-original.
- Waits on: the s185 icon slice; REL-7 (the tray exists first); the
  `main.js` order above.

### REL-3 Hardening, secrets and the token gate (ADR-021 D4)

- Files: `ops/launcher/services.json` (`packaged` profile
  `dash_token_gate: true`), `rc-shell/src/main.js` (safeStorage for the
  shell-to-service token, no devtools / no `--remote-debugging-port` when
  packaged, CSP on every shell page), `rc-shell/src/*.html` (CSP meta),
  an electron-builder `afterPack` fuses step (`@electron/fuses`:
  `RunAsNode` off, `EnableNodeCliInspectArguments` off,
  `EnableEmbeddedAsarIntegrityValidation` on, `OnlyLoadAppFromAsar` on),
  `tools/build_portable.py` `--distribution` (refuse any `API-Key-*.txt` in
  the staging tree and any code path that reads one), log redaction,
  tests.
- Acceptance: a packaged-profile launch with the gate on serves every
  dashboard caller (the PKG-5 header-less callers named in section 4 are
  handled first, `tests/test_dash_token_callers_wa7_pkg6.py`); the
  distribution staging holds no key file and a test fails if one appears;
  the fuse state is read back from the built exe (not assumed); no
  `openDevTools` reachable when `app.isPackaged`; the bind is `127.0.0.1`
  only in the packaged profile; a log scan of a smoke run finds no key or
  token value. The League-client write-verb refusal of
  `docs/rulings/2026-12-08-remote-lcu-control.md` (landing s185) is asserted
  for the distribution build.
- Waits on: the `main.js` order above; the remote-LCU ruling slice.
- Status (s185 C38): the fuses ship through electron-builder 26's own
  `electronFuses` config (no `afterPack` hook needed), plus
  `EnableNodeOptionsEnvironmentVariable` off and `EnableCookieEncryption`
  on; `rc-shell/src/hardening.js` holds the runtime policy (no devtools in a
  packaged non-dev run, quit on `--remote-debugging-*` / `--inspect*` in any
  packaged run, permission deny-by-default except clipboard write for the
  loopback dashboard, will-navigate on the loopback dashboard origin only,
  https-only external links when locked, no `<webview>`), and one shared CSP
  on every shell page. Still open here: the `dash_token_gate` flip,
  safeStorage for the token, the key-file refusal in the distribution
  staging, and log redaction.
- Status (s185 C43): `dash_token_gate` is ON in `packaged`, OFF in `dev`
  (D4 is silent on dev; the operator views `https://127.0.0.1:8888` in a
  plain browser, so dev stays open - decision recorded in
  `ops/launcher/services.json` `_profiles_doc`). The shell mints a 32-byte
  per-install secret (`rc-shell/src/shell_secret.js`), stored ONLY as
  `safeStorage` (DPAPI) ciphertext in userData (`shell-token.bin`); no
  safeStorage = an ephemeral per-run token, never plaintext. It reaches the
  host in `RC_SHELL_TOKEN` (`launcher.js hostEnvironment`, environment only,
  never argv); `service_host.py _provision_secrets` exports it as
  `RC_DASH_TOKEN` when the gate is on (the file token only when no shell
  secret came) and strips `RC_SHELL_TOKEN` from every service. The gate is
  the D9 control-endpoint gate (`dashboard/_handler.py` do_POST); read
  routes stay behind the loopback bind and the Host gate. A distribution
  build (`core/distribution.py is_distribution`) reads no Anthropic key
  (file or env, `core/anthropic_key.py`) and no Riot key file
  (`core/riot_api.py`). Redaction: `core/log_scrub.install_root_redaction`
  on every root handler (called from `dashboard/__init__.py` and
  `coach_integration/__init__.py`, since `core/log_setup.py` is frozen),
  the host's `HostLog`, and the shell console (`rc-shell/src/redact.js`).
  Residuals: frozen `main.py:46-55` and `app/_game_lifecycle.py`
  `_try_read_api_key` still read `API-Key-Claude.txt` directly (the shared
  lookup refuses what they export); `ops/runtime/dash_token.txt` is still
  written by first_run; the separate service processes (LCU agent, hotkey
  listener, vision) get no root-handler redaction.

### REL-4 Updater wiring and UX (ADR-021 D3)

- Files: `rc-shell/src/main.js`, `rc-shell/src/backend_update.js`,
  `rc-shell/src/update_channel.js`, `ops/launcher/updater.py`, an About box
  (version from `core/version.py` through `/api/health`), tests.
- Acceptance: shell updates download in the background (blockmap
  differential) and surface one "Restart to update" prompt, never during a
  live game; the shell holds the expected backend manifest sha256 and
  refuses a manifest that does not match; a manifest whose
  `min_shell_version` is above the running shell is refused with a "update
  the app first" message; `updater.rollback` reachable from the UI; a fake
  Release source drives check, stage, apply and rollback in tests with no
  network.
- Waits on: REL-1 (the channel rename and the single version); the
  `main.js` order above.
- BUILT s185 (C39), not yet proven on a packaged install (no Release is
  published, ruling 42):
  - Channels: `stable` / `beta` in both layers; a stored `dev` reads as
    `beta`, anything else unknown as `stable` (never a prerelease feed by
    accident). One table, `tests/fixtures/update_channels.json`, is read by
    `rc-shell/test/update_channel.test.js`, `rc-shell/test/backend_update.test.js`
    and `tests/test_launcher_update_rel4.py`; `backend_update.js` takes its
    channel list from `update_channel.js`.
  - Shell UX: `rc-shell/src/update_ui.js` + `update_prompt.html` (own
    preload, CSP, textContent only). electron-updater checks 15 s after
    launch, every 4 h (`update_channel.CHECK_DEFAULTS`) and from the tray /
    menu "Check for updates" (a manual check reports checking / downloading /
    up to date / could not check; background checks are silent); it
    downloads in the background; then one non-modal prompt "Update ready -
    Restart now / Later", shown inactive (no focus steal) only while a fresh
    `/api/state` is idle (no liveclient, no `health.has_game` / mode flag -
    `dashboard/_state_builder.py:1071`-`:1084` - and an LCU phase of none /
    Lobby). Restart now = the existing armed relaunch
    (`launcher.relaunchDecision`, waits while a game is live). Later =
    install on quit, unless the last state says a game is live (then the
    install waits for the next quit).
  - Backend: `update_cycle.py run --pin-version V --pin SHA` (the manifest
    sha256 the shell carries in its package.json `amberstoneBackendPin`,
    written by `tools/build_portable.py` `backend_pin` into the STAGED shell
    package.json (s185 C45b); the sha256 is `updater.manifest_pin_digest`,
    the manifest minus its archive block in the build's canonical form, so
    the installed manifest and the release `backend-<ver>.json` agree, s185
    C47, guard `tests/test_backend_pin_semantics_s185c47.py`); `update_cycle.py rollback`
    (`updater.rollback`, held while a game is live, marks the version bad),
    reachable from the Shell menu "Roll back last backend update"; a release
    needing a newer shell is refused with code `shell_too_old` and the menu
    notice says "update the app first".
  - Feed files: electron-builder 26 never infers a channel for the github
    provider and skips `generateUpdatesFilesForAllChannels` there (measured:
    a 1.0.0-beta.1 build wrote only `latest.yml`), so `electron-builder.yml`
    sets `publish.channel: ${channel}` - the version's prerelease id, else
    `latest`. A `-beta.N` build writes `beta.yml`, a plain `X.Y.Z` build
    `latest.yml`; the shell reads `update_channel.feedChannel` (stable ->
    latest, beta -> beta) and resets `allowDowngrade` after setting the
    channel. Pinned by `rc-shell/test/update_channel.test.js`, which drives
    the installed app-builder-lib over the real config when node_modules is
    present (skips otherwise). On beta, when the newest Release is a stable
    one (no `beta.yml`), electron-updater 6.8 falls back to its `latest.yml`
    (allowPrerelease), so beta users still receive stable releases.
  - Verification posture, unsigned (ADR-021 D5): a shell update is checked
    ONLY by electron-updater's sha512 of the installer against the channel
    feed file (`latest.yml` / `beta.yml`), both over HTTPS from the repo's
    own Release. That proves the download matches the feed, not who
    published it: anyone able to publish a Release on the repo can ship an
    update, and the backend pin is only as trusted as the unsigned shell
    carrying it. Differential (blockmap) download happens only when the
    previous and new blockmaps are both published; otherwise the full
    installer downloads. SmartScreen warns on every install. Publisher
    verification starts with the RM-2167 certificate.
  - Rollback: the backend rolls back in place (above). The shell has no
    in-place rollback (electron-updater has none): a bad shell release is
    superseded by publishing a newer fixed release, or the user reinstalls
    the previous installer from the Releases page.

### REL-5 Build and smoke (ADR-021 D1, D5)

- Files: `rc-shell/electron-builder.yml` (`nsis.oneClick: false`,
  `nsis.perMachine: false`, explicit `nsis.license` to a build-time ASCII
  file made from the approved Terms of Use + Privacy Policy, an inert
  `signtool` hook), `tools/build_portable.py` / `tools/package_portable.py`
  (staging), `tools/run_packaged_smoke.py` (extended to the installed
  exe), tests.
  Staging (npm install, portable staging) under `<sidecar>\RC\Tools\`;
  output under `<sidecar>\RC\Build\`; neither is ever committed.
- Acceptance: a fresh build produces one NSIS exe whose installer shows the
  license page and installs per-user with no admin; the installed app
  starts its services, shows the window, and Quit leaves nothing (REL-7's
  zero-process check); an upgrade install over the previous build keeps
  user data (WA9); the exe's SHA-256 is recorded for the release notes; the
  never-at-boot guards still pass. `rc-shell/test/launcher_wiring.test.js`
  is updated for the builder keys it pins (`oneClick`) without dropping the
  `include:` / `script:` ban.
- Waits on: REL-1, REL-2, REL-3, REL-4, REL-7; the operator for the
  certificate (signing stays inert without it) and the site deploy (the
  license page names the public URLs).
- Status (s185 C38): `oneClick: false`, `perMachine: false` and the
  explicit `nsis.license` (`rc-shell/installer/license.txt`, tracked,
  generated by `tools/build_installer_license.py`, drift-guarded by
  `tests/test_installer_license_c38.py`; electron-builder 26.18 BOM-rewrites
  only AUTO-discovered license files) are in. The `include:` ban is
  NARROWED, not dropped: exactly one include, `installer/uninstaller.nsh`
  (the D7 user-data prompt), which the boot-route scan also reads; `script:`
  stays banned. The signtool hook, the installer build and the installed-exe
  smoke are still open.
- WA9 part A (s185 C45a): runtime state leaves the install dir.
  - Resolver: `core/runtime_paths.py` (stdlib only), the ONE switch
    `RC_STATE_ROOT`. Unset = the install root (the dev checkout, exactly as
    before); absolute = that folder, with the install-relative layout kept
    (`ops/runtime`, `logs`, `data`, `config`). Target: D7's userData, so
    `<userData>\backend` = `%APPDATA%\Amberstone\backend` (decision recorded
    in the module docstring; D7 names userData but no backend sub-folder).
  - Switch: the service host's `--profile` (`ops/launcher/service_host.py`
    `main`, `resolve_state_root`). packaged = the shell's `RC_STATE_ROOT`,
    else, for an installed bundle (it ships `backend-manifest.json`),
    `%APPDATA%\Amberstone\backend`, else the install root (a packaged run
    against a checkout or test tree never touches the real per-user
    folder); exported to every service (main.py
    under the supervisor, vision and DS under their watchdogs inherit it);
    dev = the checkout, an inherited `RC_STATE_ROOT` stripped.
  - Routed: the host's status file, pid lock, log and generated supervisor
    config; the vision token (provisioned and read: `core/vision_token.py`,
    `tools/lcu_agent.py`, `tools/liveclient_relay.py`); the LCU agent,
    hotkey listener, relay, vision server and DS logs; the three hotkey
    signal files. `dash_token.txt` is never written in the packaged profile
    (ADR-021 D4: the gate token is the shell secret, or a per-run token the
    host mints when none came, so the gate fails closed); dev unchanged.
  - Still under the install root, pinned EXACTLY by
    `tests/test_wa9_runtime_state_root_s185c45a.py` `INSTALL_COUPLED` (a
    packaged host run against a read-only install, audit-hook recorded,
    with a misrouted-write positive control): `ops/runtime/supervisor_requests`
    (frozen supervisor + DevRuntime channel) only. s185 C49 routed
    `ops/runtime/launcher/host_stops.json`, `ops/runtime/deploy_request.key`
    and its `ops/runtime/first_run` scratch to the state root (the shell
    hands update_cycle.py `--state-root`; the deploy worker resolves the key
    through core/runtime_paths), and packaged services compile into
    `<state root>/pycache` (PYTHONPYCACHEPREFIX; the host itself writes no
    bytecode). The frozen supervisor's own pid / log / status writes stay an
    operator ask.
  - Inventory: every write-mode open, write_text / write_bytes, os.replace,
    mkdir, sqlite3.connect, FileHandler, json.dump and atomic_write line in
    the packaged closure (all tracked `.py` minus tests, scripts, docs,
    ops/fleet_kit, ops/loop, oss, mc, rc-shell, rc-gep and tools except the
    four service scripts). Measured at the C45a base: 226 files / 761 lines
    (with the agent3 test suite); the ratchet's own measure (`_census`,
    files that do not import the resolver, `test_*` excluded) after C45a:
    603 lines in 189 files (core 217, ops 158, agents 59, tft 46, dashboard
    37, lib 27, coaches 25, others 34), pinned and ratcheted down only. A
    file that imports the resolver counts as routed even where some writes
    stay put on purpose (the host's `INSTALL_COUPLED`; `tools/lcu_agent.py`
    `force_scan.json`, `agent_state.json` and `rewind_history.db`, which share
    readers with the main process).
    s203 C16b adds a second ratchet beside it, `PASSED_FOLDER_PINS`: calls that
    hand an install folder to a writer in another module (32 in 25 files), which
    the line scan cannot see (`tests/_wa9_passed_folders.py`).
  - Why the rest waits: most of it is written or read by the FROZEN
    main-process chain, so moving one side alone splits the state. Operator
    asks (the minimal edit each needs; `from core.runtime_paths import
    state_root`):
    - `main.py:40` hands `APP_DIR` to `core/log_setup.py:131` (logs): pass
      `state_root()` instead.
    - `main.py:93` and `main.py:124` (DevRuntime and MetricsCache runtime
      dir, read from the install's `ops/rc_config.json` at `main.py:82`):
      pass `str(state_root() / <that value>)`; then the host's generated
      supervisor config sets `runtime_dir` absolute (the frozen supervisor
      already honours it, `ops/rc_supervisor.py:692`) and
      `supervisor_requests` leaves `INSTALL_COUPLED`.
    - `main.py:159` (log retention): `state_root() / "logs"`.
    - `ops/rc_dev_runtime.py:565` builds `monitor_state.json` from
      `project_root`, not `runtime_dir` (`:204`): use `self.runtime_dir`.
    - `app/__init__.py:42` `DATA_FILE`: `state_root() / "coaching_data.json"`.
    - `app/_game_lifecycle.py:236`, `:237`, `:241` (TFT live / coaching /
      rating files under `SCRIPT_DIR / "data"`): the same root swap; then
      the dashboard and coach readers of those files move with them.
    - `main.py:74` (ResourceManager) and `main.py:166` (dashboard) are handed
      `APP_DIR` but are not frozen: their writers route inside once the
      frozen writers they share files with have moved.
    No junction fallback: a junction inside the install dir needs a writable
    install (the case WA9 exists for), and an uninstaller that recurses into
    it could delete the user data it points at.
  - Applied s185 C48 (ruling 2026-12-09-frozen-file-edits-wa9.md): main.py
    logs and log retention, rc_dev_runtime monitor state, Phase 3 task route
    off in packaged. Deferred to WA9 part B: main.py:93/:124,
    app/__init__.py:42, _game_lifecycle.py:236/:237/:241; they move together
    with the supervisor/deploy channel, the dashboard root and the coach data
    folder. (main.py:93/:124 are the pre-C48 sites; on the merged tree they
    are main.py:97 and :128. The other four sites are unchanged.)
  - Still frozen-coupled after C48 + C49 (re-grepped on the merged tree,
    s185 C8b; the pre-C48 numbering of the supervisor block was :691-716):
    `ops/rc_supervisor.py:713-737` (runtime_dir from `resolve_config_paths`,
    then `status.json`, `health.json`, `logs/supervisor.log` and
    `supervisor_requests` under it) and `:781` (the `supervisor.pid` lock);
    `ops/rc_dev_runtime.py:619-621` (`_do_controlled_restart` writes
    `supervisor_requests`). The supervisor's pid / log / status writes into
    the install dir wait on an operator approval; the WA9 census after C49
    is 586 lines in 188 files (`CENSUS_SITES_PIN` / `CENSUS_FILES_PIN`,
    unchanged by C48).
  - Shell side (owned by the rc-shell main.js slice): pass
    `RC_STATE_ROOT=<userData>\backend` in the host environment
    (`rc-shell/src/launcher.js` `hostEnvironment`, called at
    `rc-shell/src/main.js:2578`) and read `launcher_status.json`
    (`rc-shell/src/main.js:2744` and `rc-shell/src/main.js:2852`) and the
    hotkey signal files (`rc-shell/src/main.js:2342`, `rc_root.signalPaths`)
    under it. Until it does, a packaged shell reads
    the install-root status file the host no longer writes.

### REL-6 rc-gep Overwolf packaging (ADR-021 D1)

- Files: `rc-gep/package.json` (ow-electron-builder config; its
  description still says "never packaged or distributed" and is corrected
  here), `rc-gep/README.md`, rc-gep build config, tests. npm installs in a
  staging copy under `<sidecar>\RC\Tools\` (ADR-019).
- Acceptance: an ow-electron-builder build of rc-gep with
  `@overwolf/ow-electron` ^44.11.3, the CMP and the Overwolf privacy
  disclosure wired, `disableAnonymousAnalytics()` kept, the augment and
  roster bans kept (`rc-gep/src/features.js`, `rc-gep/src/scrub.js`), the
  RC version stamped by REL-1, and no Overwolf runtime or DLL committed.
- Waits on: the operator (Overwolf developer account and credentials,
  Overwolf app approval, the site deploy, and the certificate for a
  distributed build, which `docs/AMBERSTONE_PUBLIC_APP.md` section 2 lists
  as a MUST); REL-1; RM-2159 (ow-electron dev mode).

### REL-7 App lifecycle: tray, Quit, login item, Riot-Client trigger (ADR-021 D7)

What exists today (measured s185): single-instance lock
`rc-shell/src/main.js:2683` with a second-instance handler that un-hides
and focuses (`:2687`); NO tray; window close only persists state (`:736`)
and `window-all-closed` quits (`:2805`); `before-quit` holds until the
service host stops (`:2756`, `stopServiceHost` `:2129`); the service host
puts every child in one KILL_ON_JOB_CLOSE job with no breakaway
(`ops/launcher/service_host.py:14`, `WinJob` `:808`); vision
(`dashboard/_vision_watchdog.py:243`) and DS
(`core/daemon_slayer_client.py:452`) spawn with `CREATE_NO_WINDOW` only, so
they inherit the job (static read, not yet proven live). FLAG: `spawn_ds`
(`core/daemon_slayer_client.py:338`) runs `schtasks /Run /TN
RC-DaemonSlayer` first (`:352`), and a task-started DS sits OUTSIDE the job;
the packaged profile must skip that route. No login item; two guards ban
one (`rc-shell/test/launcher_wiring.test.js:662`,
`tools/build_portable.py` `BOOT_SIGNATURES`, cited by symbol). Runtime state lives in the
backend root today (WA9).

- Files: `rc-shell/src/main.js`, a new pure `rc-shell/src/tray.js` (menu
  model) and `rc-shell/src/login_item.js` (the ONE module allowed to call
  `setLoginItemSettings`), a pure Riot-Client watcher module,
  `rc-shell/src/store.js` (persisted settings), the two never-at-boot
  guards (narrowed to the one allow-listed module, default OFF asserted,
  never deleted), `core/daemon_slayer_client.py` (no task route in the
  packaged profile), `--rc-root` seeding of a userData backend state root,
  `rc-shell/electron-builder.yml` (uninstaller asks before deleting user
  data), tests.
- Behaviour: per-user install, user data under `app.getPath('userData')`;
  close (X) hides to tray ("Close to tray" default ON, one-time notice);
  tray menu Open Amberstone / Check for updates / Launch at Windows startup
  / Launch when Riot Client opens / Quit Amberstone; Quit stops every
  service; DORMANT state (services off, watcher only) when started by the
  Riot-Client option; the watcher polls at most every 5 s (windowless) unless
  a no-admin event source is measured, and only reads process image names
  (`RiotClientServices.exe`, `LeagueClient.exe`); ACTIVE on Riot Client
  start, DORMANT again when it closes and no game is live.
- Acceptance tests: close-to-tray keeps the services up; Quit leaves zero
  processes from the install dir or the bundled Python and zero listeners on
  8888 / 8889 / 8860; the single instance holds (a second launch focuses);
  the login-item arguments are set and unset by the two toggles (`--hidden`
  for startup), both default OFF; DORMANT has zero backend processes; a
  simulated Riot Client process start moves DORMANT to ACTIVE and its exit
  (no game live) moves back; every state and setting persists in userData.
- Waited on: the Tailscale part-2 slice (landed s185; it edited `rc-shell/src/config.js`,
  `rc-shell/src/rc_root.js` and `main.js`); D6's icon for the tray image is
  wired later by REL-2 (REL-7 uses the current icon).
- Status (s185, BUILT on a worktree branch, not yet merged): pure
  `rc-shell/src/tray.js` (prefs, close decision, one-time notice, tray and
  channel menu models, start mode), `rc-shell/src/login_item.js` (the one
  login-item module: startup = `--hidden`, Riot = `--hidden --dormant`, both
  default OFF), `rc-shell/src/riot_watcher.js` (DORMANT watcher: requires
  nothing, polls an injected `tasklist /FO CSV /NH` image-name snapshot every
  5 s, ACTIVE on `RiotClientServices.exe` / `Riot Client.exe` /
  `RiotClientUx.exe` / `LeagueClient.exe` or a live game, DORMANT after 2
  absent polls); main.js wires close-to-tray, tray, `openApp` (single
  instance), `activateServices` / `deactivateServices` and Quit (watcher
  stop, then the host stop). The channel menu offers stable / beta only. DS
  job escape FIXED: `ops/launcher/services.json` `profiles.packaged.env`
  sets `RC_DS_TASK_ROUTE=off`, so `spawn_ds` never runs schtasks there and
  DS is always a job child. Guards narrowed, not deleted:
  `launcher_wiring.test.js` (login item only in `login_item.js`) and
  `tools/build_portable.py` `BOOT_SCAN_ALLOW` (`login item` only for that
  file). DONE s185 C38: the productName change to `Amberstone` (exe
  `Amberstone.exe`, install dir `%LOCALAPPDATA%\Programs\Amberstone`, userData
  `%APPDATA%\Amberstone`; `migrateProductRename` copies the old
  `Amberstone Shell` folder's missing files once, before the single-instance
  lock, and never deletes it) and the uninstaller user-data prompt
  (`rc-shell/installer/uninstaller.nsh`, default No, `/S` and updater runs
  keep data). Still open: WA9 (backend runtime state still under the install
  dir) and the live Quit proof (REL-5:
  `python tools/perf/process_inventory.py --exe-dir "%LOCALAPPDATA%\Programs\Amberstone" --ports 8888,8889,8860 --expect-empty`
  after Quit).

### REL-8 Release QA and performance (ADR-021 D8)

- Files: a new release-QA workflow under `.github/workflows/` (windows
  runner; triggers: release tags and `workflow_dispatch` only, never every
  push), `tools/perf/soak.py`, `tools/perf/budgets.json` (the ONE budgets
  file the tests read), a process-inventory helper, demo fixtures that
  replay a synthetic game loop, tests. Reuse candidate for the sampler:
  `tools/landing_sampler.py` (tree RSS, RM-2132). Output under
  `<sidecar>\RC\Build\perf\`, never committed.
- Clean-machine install / uninstall (CI VM only; never on the operator's
  PC; Windows Sandbox is an optional documented local path, never enabled
  by a run): build; silent install `/S` and a per-user `/D` path; assert
  files, Start-menu shortcut, HKCU uninstall entry, exe-resource version
  equals `core/version.py`, no admin; launch hidden, assert the process tree
  and `127.0.0.1`-only listeners; drive ACTIVE / DORMANT / QUIT and assert
  zero app processes and zero listeners on 8888 / 8889 / 8860 after Quit;
  install N then N+1 and assert userData settings survive; silent uninstall
  and assert install dir, uninstall key, shortcuts and login item gone, no
  scheduled task, userData kept or removed per the prompt choice.
- Process hygiene: per-state inventory (count, names, parent chain, job
  membership); kill the shell pid and assert the host and every child end
  (parent-pid watch, then KILL_ON_JOB_CLOSE); no console window flashes; DS
  never started through the scheduled-task route in the packaged profile.
- Soak: sample every process every 10 s (private bytes, working set,
  handles, threads, GDI / USER objects, `tracemalloc` top deltas from the
  services); 30-minute CI smoke and an on-demand 4-8 h local soak of the
  unpacked build from `<sidecar>\RC\Build`; pass = after a 10-minute
  warm-up, per-process regression slope <= 1 MB/h private bytes and
  <= 10 handles/h, no monotonic handle or thread growth; samples, summary
  JSON and an HTML chart report. First question: does the RM-2132 / P2
  residual (about 17 percent unexplained growth, measured in pytest workers
  on the snapshot-panel suite) reproduce in the app's own processes, or is it
  suite-only.
- Budgets (initial; tuned after the first measurement, baselines recorded
  beside them in `tools/perf/budgets.json`): cold start to window < 4 s;
  DORMANT CPU < 0.5 percent average and RAM < 215 MB total (re-set from 150
  in s186, commit 43de84e191: a bare Electron 45 app is 169 MB working set on
  the operator PC, so 150 was unreachable; the fixed DORMANT shell measured
  190.7 MB, 248.1 before the RM-2181 fix; ADR-021 D8 amendment); ACTIVE idle CPU
  < 3 percent average; Quit to zero processes < 5 s; installer < 200 MB; a
  background update apply with no UI freeze. A breach fails the workflow.
- Acceptance: the workflow runs green on a tag-like dispatch against a REL-5
  build; every step above is an assertion, not a log line; a deliberately
  leaking fixture fails the soak slope check and a deliberately orphaned
  child fails the Quit check (positive controls); budgets are read only from
  `tools/perf/budgets.json`.
- Waits on: REL-5 (a buildable installer) and REL-7 (the lifecycle states);
  the soak harness and the budgets file can be built earlier against the
  dev profile.

### Operator blockers (money, accounts, legal)

- [ ] Buy the code-signing certificate (RM-2167; money). Until then builds
  ship unsigned (ADR-021 D5) and Overwolf's signed-build MUST is unmet.
- [ ] Deploy the site (`wrangler pages deploy site`) so
  `https://amberstone.lol/terms.html` and `https://amberstone.lol/privacy.html`
  are live. The Terms of Use and Privacy Policy text was approved in chat on
  2026-12-08; the deploy is its own operator-gated act, and Overwolf and the
  installer license page need the URLs live.
- [ ] Overwolf developer account, the one-time developer fee, the
  `OW_CLI_EMAIL` / `OW_CLI_API_KEY` credentials and the Overwolf app
  submission and approval (REL-6).
- [ ] Riot production approvals 918925 / 918930 (gate Riot Sign On and any
  Riot-data feature in a distributed build; ADR-021 D4).
- [ ] The publishing `GH_TOKEN` and the attended go for the first Release
  (ruling 42; the section 4 First-Release checklist, including the
  section 6 gates, still binds).
