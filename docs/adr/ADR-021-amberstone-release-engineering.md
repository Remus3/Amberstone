# ADR-021: Amberstone release engineering - one installer exe, one version, two-layer live update, local-only secure access, tray lifecycle

**Date:** 2026-12-08 (session 185)  
**Status:** Accepted

## Context

The operator asked, in chat on 2026-12-08 (verbatim; the bracketed words replace the
name of another project on this machine, which no tracked RC file may name):

> "can we have amberstone packaged up as an exe etc ... and it needs its own
> personalized icon"

> "rather not explicitly how [reference project] does it; but any other app * - with
> the versioning done properly and live updating and the secure access etc for
> logging in and information"

> "essentially i would like it to be like any other companion app where it is a self
> contained package and location etc - and able to self update; minimize, close to
> tray, close entirely; and when it is closed from tray entirely the background server
> stuff is off; only on when the app is running. with an optional launch at startup
> and or optional launch when riot client opens."

What exists today (measured s185 at the worktree base `0f87be47ca`):

- `rc-shell/` is already an electron-builder NSIS app: `rc-shell/electron-builder.yml`
  sets `appId: com.amberstone.shell`, `productName: Amberstone Shell`, `win.icon`
  `assets/icon.ico`, `nsis.oneClick: true`, `nsis.perMachine: false`, GitHub publish
  and `extraResources` `../dist/portable_staging` -> `backend` (the staged Python
  backend with the embedded interpreter, built by `tools/build_portable.py`, which has
  a `--distribution` mode). `rc-shell/package.json` is 0.4.0, electron 45.0.0,
  electron-builder ^26.18.0, electron-updater ^6.8.11.
- Versions are fragmented: `core/version.py:22` `RC_VERSION = "3.5.0"` (feeds
  `/api/health` and the rollup through `dashboard/routes_state.py:563` and `:617`);
  rc-shell 0.4.0; rc-gep 0.1.0 (`rc-gep/package.json:3`); the staged backend manifest
  0.0.0; the only git tag / GitHub Release is `v0.1.0` (2026-10-16, zero assets);
  `ENGINE_VERSION` is Daemon Slayer's own engine counter.
- Live update: the shell wires electron-updater (`rc-shell/src/main.js:122`, events
  `:334`-`:344`, install `:2327`); channels `stable` / `dev`
  (`rc-shell/src/update_channel.js`, mirrored by `ops/launcher/updater.py:161`).
  `ops/launcher/updater.py` (PKG-2) is the verified backend updater: manifest with
  per-file sha256, path allow-list, apply / rollback / recover, refuses while a game is
  live, never runs at boot, optional `min_shell_version` (`:747`, checked `:1317`).
  Its trust today is HTTPS from the repo's own Release only, because nothing is signed.
- Security: the Anthropic key comes from env or `API-Key-Claude.txt`
  (`core/anthropic_key.py`), the Riot keys from `API-Key-Riot.txt` /
  `API-Key-Riot-TFT.txt` (`core/riot_api.py:78`, `:97`). `dash_token_gate` is false in
  both profiles (`ops/launcher/services.json:14`). Every window runs
  `contextIsolation: true`, `nodeIntegration: false`, `sandbox: true`
  (`rc-shell/src/main.js:692`-`:694`). No Electron fuses, no ASAR integrity, no
  safeStorage.
- Signing: none. PACKAGING_PLAN S4 ruled unsigned for now (s146, ruling 41); RM-2167
  (buy a certificate) is open.
- Lifecycle: a single-instance lock exists (`rc-shell/src/main.js:2683`, the
  second-instance handler un-hides and focuses at `:2687`). There is NO tray: closing
  the window persists its state (`:736`) and `window-all-closed` quits the app
  (`:2805`, "no tray to keep alive"). Quit holds on `before-quit` until the service
  host has stopped (`:2756`; `stopServiceHost` at `:2129`). The service host
  (`ops/launcher/service_host.py:14`-`:21`, `WinJob` at `:808`) creates every child
  SUSPENDED inside one job object with KILL_ON_JOB_CLOSE and no breakaway. No login
  item exists, and two guards ban one: `rc-shell/test/launcher_wiring.test.js:662`
  and the bundle boot scan `tools/build_portable.py` `BOOT_SIGNATURES` (cited by symbol)
  (PACKAGING_PLAN operator intent 3, 2026-10-25: "NEVER starts at boot").
- Session 185 rulings in force: RC is loopback-only and Tailscale is removed (operator
  order); distribution builds refuse every League-client write verb
  (`docs/rulings/2026-12-08-remote-lcu-control.md`, landing in s185 from another
  slice). Overwolf release rules: `docs/AMBERSTONE_PUBLIC_APP.md` section 2 (and
  section 2c, landing s185): the installer asks users to accept the Terms of Use and
  Privacy Policy at public URLs; a CMP; the Overwolf privacy disclosure.

Two checks were run before recording D2 (s185):

1. Nothing compares `RC_VERSION` numerically. Its consumers are display or transport
   only: `core/version.py:30` `version_string()`, `dashboard/routes_state.py:563` and
   `:617`, the `rc_version: str` fields `dashboard/api_schema.py:83` and `:106`, the
   footer `web/js/main.js:8474` and `:8674`, and `tools/rc_facts.py:1609`. The only
   version comparator in the tree that a release touches is
   `ops/launcher/updater.py:477` `version_key`, which is semver-aware (a release sorts
   after its prereleases) and compares backend manifest versions and
   `min_shell_version`, never `RC_VERSION`.
2. `gh release list` returns ONE Release, `v0.1.0`, not a prerelease, with zero assets:
   no `latest.yml` and no shell installer has ever been published, so no installed
   shell can hold a version above the current 0.4.0. `1.0.0-beta.1` is above every
   version any carrier has ever shipped (shell 0.4.0, backend 0.0.0, tag 0.1.0).

Both checks passed, so D2 stands as adjudicated.

## Decision

### D1 Artifacts

The rc-shell NSIS installer exe is the primary Amberstone desktop artifact and bundles
the Python backend (embedded interpreter plus staged backend, `extraResources` ->
`resources/backend`). rc-gep ships separately, as a second artifact, through
Overwolf's own installer and store (ow-electron-builder). Hand-off Q6 is RESOLVED by
the operator's packaging ask: rc-gep may be packaged. Hand-off Q7 is RESOLVED by
ADR-019: npm installs go under `<sidecar>\RC\Tools\` in a staging copy;
`@overwolf/ow-electron` ^44.11.3 (`rc-gep/package.json:22`) is the latest and the
CMP-API minimum. rc-shell stays stock Electron (PACKAGING_PLAN intent 5 is unchanged
for the shell); the ow-electron dependency lives only in the rc-gep artifact
(ADR-020).

Reverses if: Overwolf refuses a two-artifact product (one app must carry both the
desktop window and GEP), or the operator folds the shell into the ow-electron app.

### D2 Versioning

`core/version.py` is the single source. At the first packaged release it is set to
public semver `1.0.0-beta.1`. A stamp script writes that value into
`rc-shell/package.json`, `rc-gep/package.json`, the backend manifest
(`tools/build_portable.py` `backend_version`), the exe file-version resource, `/api/health`
(already, through `version_string()`) and the About box. A release is a `vX.Y.Z` tag
(prereleases `vX.Y.Z-beta.N`), with `CHANGELOG.md` (new, repo root) plus GitHub
Release notes. Channels are `stable` and `beta`: the existing `dev` channel is renamed
`beta` in `rc-shell/src/update_channel.js` and `ops/launcher/updater.py` `CHANNELS`,
with a saved `dev` migrated to `beta`. A test asserts every carrier agrees.
`ENGINE_VERSION` stays independent (a DS engine counter, not a product version).

Notes for the builder: electron-updater derives the channel from the prerelease
identifier, so `1.0.0-beta.1` publishes and reads `beta.yml`, and a stable install
reads `latest.yml` and never sees it. The Windows FileVersion resource holds four
numeric parts; the full semver string belongs in ProductVersion (what
electron-builder 26 writes for a prerelease is UNVERIFIED; the slice measures it).

Reverses if: a carrier is found that compares `RC_VERSION` numerically, a shell
Release above `1.0.0-beta.1` is published first, or the operator picks another public
version.

### D3 Live updating

Two layers. (1) electron-updater updates the shell from GitHub Releases: blockmap
differential download in the background, then a "Restart to update" prompt; it never
installs mid-game. (2) The shell drives `ops/launcher/updater.py` for the backend from
the same Release; the shell carries the expected manifest sha256 pinned inside itself,
so once a certificate exists (D5) the signed shell anchors trust for the backend. The
manifest carries `min_shell_version` (already parsed and enforced). Rollback is
`updater.rollback`. No update applies while a game is live.

Pin semantics (s185 C47): the build pins the bundle's INSTALLED
`backend-manifest.json` (no `archive` block, `tools/build_portable.py` `backend_pin`);
the cycle compares the pin with the RELEASE manifest `backend-<ver>.json` (archive
block required; `update_cycle._check_pin`, then `updater.stage`). A raw sha256 of those
two byte strings never agrees, so both sides hash `updater.manifest_pin_digest`: the
manifest minus its archive block, serialized as the build writes the installed one
(sorted keys, indent 1, ASCII, one LF). Alternative rejected: pinning the release
manifest itself, which needs the backend zip built at shell build time. The archive
stays bound by `stage` (size + sha256 against the manifest) and every zip member by
`_extract` against the pinned file list. Guard:
`tests/test_backend_pin_semantics_s185c47.py`. Reverses if: the build starts producing
the release `backend-<ver>.json` itself (then pin those raw bytes).

Reverses if: the backend stops shipping beside the asar (one layer suffices), or
electron-updater drops differential NSIS updates.

### D4 Secure access

The public build is local-only, with no Amberstone account. Riot Sign On is the only
future optional login, gated on the Riot production approvals 918925 / 918930. A
distribution build never ships or reads the Anthropic or Riot key files; any future
Claude or Riot data goes through a server-side proxy. `dash_token_gate` is ON in the
`packaged` profile; the shell-to-service token is stored with Electron `safeStorage`
(DPAPI). Electron fuses: `RunAsNode` off, `EnableNodeCliInspectArguments` off,
`EnableEmbeddedAsarIntegrityValidation` on, `OnlyLoadAppFromAsar` on. A Content
Security Policy on every shell page; no remote-debugging port and no devtools in a
production build; keys and tokens redacted in every log. The bind is `127.0.0.1`
only.

Reverses if: Riot grants the production approvals and the operator orders an account
(then RSO design is a new ADR), or a server-side proxy exists (then the key-file ban
is re-scoped, never lifted for a shipped file).

### D5 Signing and the installer license page

Unsigned until the RM-2167 certificate exists; a `signtool` hook is wired but inert
(no certificate, no-op), and WA12 (the signing exclusion for the PSF-signed embedded
interpreter) lands with the certificate. Until then every published asset's SHA-256
goes in the release notes and the SmartScreen warning is documented (ruling 41
unchanged).

The NSIS installer gets a license page (Terms of Use + Privacy Policy, with their public
URLs) to meet Overwolf's rule. Measured in electron-builder 26.18.0 (app-builder-lib
templates in the main checkout's `rc-shell/node_modules`): the `licensePage` macro is
inserted only by `assistedInstaller.nsh`, which `installer.nsi` includes only when
`ONE_CLICK` is undefined. A license page therefore REQUIRES `oneClick: false`. Choice:

- `nsis.oneClick: false`, `nsis.perMachine: false` (per-user install, no admin);
  `allowToChangeInstallationDirectory` stays false (default), so the install lands in
  `%LOCALAPPDATA%\Programs\<productName>`.
- `nsis.license` set EXPLICITLY to an ASCII text (or `.html`) file generated into the
  build-resources folder at build time from the Terms of Use and Privacy Policy text
  the operator approved in chat on 2026-12-08 (`site/terms.html`, `site/privacy.html`),
  naming their public URLs `https://amberstone.lol/terms.html` and
  `https://amberstone.lol/privacy.html`. Those URLs are not live yet: the site deploy
  (`wrangler pages deploy site`) is its own operator-gated act, and Overwolf needs the
  URLs live before a release. The explicit path matters: electron-builder rewrites AUTO-DISCOVERED license files in
  place with a UTF-8 BOM (`nsisLicense.js` `convertFileToUtf8WithBOMSync`), which
  would break the ASCII / no-BOM rule on a tracked file.
- The license page is skipped on updates (`skipPageIfUpdated` in the template), so
  silent auto-updates are unaffected.
- The assisted installer also shows electron-builder's install-mode page (only me / all
  users), preselected per-user. It is kept: removing it needs a custom NSIS `include`,
  which `rc-shell/test/launcher_wiring.test.js:671` bans for the builder file.

Reverses if: the certificate lands (then signing goes live and WA12 lands), or Overwolf
accepts in-app acceptance without an installer page (then `oneClick` may return).

### D6 Icon

A new RC-original Amberstone icon drawn from a master SVG under `assets/brand/`,
rasterised to a 9-size `.ico` (another s185 slice produces it). It replaces
`rc-shell/assets/icon.ico` everywhere it is used (window, tray, taskbar, installer,
uninstaller, rc-gep window). N8 provenance: RC-original, no third-party asset.

Reverses if: the operator rejects the drawing, or a provenance audit finds a
third-party element in it.

### D7 App lifecycle (companion-app behaviour)

- **Self-contained.** A per-user NSIS install to `%LOCALAPPDATA%\Programs\Amberstone`
  (`perMachine: false`): no system Python, no repo checkout, no admin. The bundled
  Python embed plus backend. User data, settings, logs and runtime state live under
  `app.getPath('userData')` (`%APPDATA%\Amberstone`), never in the install dir, so
  updates and reinstalls keep them (this closes the direction of PACKAGING_PLAN WA9).
  The uninstaller removes the app and ASKS before removing user data. Note: the folder
  names follow `productName`, which is `Amberstone Shell` today; reaching `Amberstone`
  means a productName change with a second userData migration (the S6 one is
  `migrateUserData`); `appId` stays `com.amberstone.shell`, because a new appId does
  not upgrade in place.
- **Window.** Minimize as normal. The close (X) button hides the window to the tray; a
  setting "Close to tray" defaults ON, and a one-time notice explains it. The tray menu:
  Open Amberstone, Check for updates, Launch at Windows startup (checkbox), Launch when
  Riot Client opens (checkbox), Quit Amberstone. The single-instance lock stays: a
  second launch focuses the existing window.
- **Quit stops everything.** Quit from the tray or the app menu stops the service host,
  the supervisor, dashboard :8888, vision :8889, DS :8860, the LCU agent, the relay,
  hotkeys and every child, all inside the KILL_ON_JOB_CLOSE job. Acceptance: after
  Quit, nothing listens on 8888 / 8889 / 8860 and no process from the install dir or
  the bundled Python remains.
- **Services run only while the app is ACTIVE.** No Windows service and no scheduled
  task.
- **Launch at Windows startup:** optional, default OFF. `app.setLoginItemSettings`
  with a `--hidden` argument, which starts to the tray.
- **Launch when Riot Client opens:** optional, default OFF. When on, the app registers
  as a login item and starts in a DORMANT tray state: services off, only a lightweight
  watcher in the Electron main process. The watcher is event-driven if feasible,
  otherwise it polls at most once every 5 s. It is passive process detection by image
  name only: no injection, no handle opened on, and nothing sent to, any Riot or
  Vanguard process. When the Riot Client (`RiotClientServices.exe` or
  `LeagueClient.exe`) starts, the app goes ACTIVE (starts services, shows the
  window); when the Riot Client closes and no game is live, it returns to DORMANT.
  Quit from the tray ends the watcher too, until the next login.

Measured job membership (s185, static read; not yet proven live): vision is spawned by
`dashboard/_vision_watchdog.py:243` and DS by `core/daemon_slayer_client.py:452`, both
with `CREATE_NO_WINDOW` only and no `CREATE_BREAKAWAY_FROM_JOB`, under a job that
grants no breakaway, so both inherit the job. FLAG: `spawn_ds` first tries
`schtasks /Run /TN RC-DaemonSlayer` (`core/daemon_slayer_client.py:338` `spawn_ds`, the
call at `:352`); where
that task is registered, DS is started by Task Scheduler OUTSIDE the job and survives
Quit. A fresh install has no such task, but the packaged profile must not take that
route at all (REL-7). FLAG: the module docstring of `core/vision_token.py:29` still
calls the vision server "DETACHED"; it is not detached from the job.

This amends PACKAGING_PLAN operator intent 3 (2026-10-25, "NEVER starts at boot"):
by the newer operator order the app still never starts at boot BY DEFAULT, but a user
may opt in to a login item. The two never-at-boot guards are narrowed to one
allow-listed module, never deleted.

Reverses if: the operator withdraws the startup / Riot-Client options, or Riot or
Vanguard objects to passive process-name detection (then the Riot-Client option is
dropped and only manual launch and the login item remain).

### D8 Release QA and performance

Operator ask, chat 2026-12-08 (verbatim): "and testing should be done on the install
and uninstall and processes and memory leaks etc ; to ensure good and professional
performance expectations".

- **Clean-machine install / uninstall** runs on a GitHub Actions Windows runner (a
  fresh VM each run) as a release-QA workflow, triggered on release tags and manual
  dispatch, never on every push. Steps: build the installer; silent install (`/S`, plus
  a per-user `/D` test path); assert the installed files, the Start-menu shortcut, the
  HKCU uninstall entry, the app version in the exe resource, and that no admin was
  needed; launch hidden and assert the process tree and that every listener is on
  `127.0.0.1` only; drive ACTIVE, DORMANT and QUIT, and after Quit assert zero app
  processes and zero listeners on 8888 / 8889 / 8860; simulate an update (install N,
  then N+1) and assert the userData settings survive; silent uninstall and assert the
  install dir, the uninstall key and the shortcuts are gone, the login item is removed,
  no scheduled task exists, and userData is kept or removed per the prompt choice.
  This keeps installs OFF the operator's machine: local installs on the operator's PC
  are not part of automated QA (CLAUDE.md halt boundary). [2026-12-24: that boundary no
  longer covers local installs, see
  `docs/rulings/2026-12-24-session-does-the-work-grant.md`; a fresh VM stays the
  test bed for the second reason under "Install-testing on the operator's own PC"
  below.] Windows Sandbox may be an
  optional, documented-only local path: `C:\Windows\System32\WindowsSandbox.exe` is
  present (read-only file check, s185), which suggests the optional feature is
  enabled; it was not launched, and nothing ever enables the feature (an admin and
  reboot act).
- **Process hygiene:** an inventory per state (process count and names, parent chain,
  job-object membership); no orphans after Quit or after a shell crash (kill the shell
  pid: the service host's parent-pid watch ends the host, and its job, which the host
  holds, ends every child); no console window ever flashes (`CREATE_NO_WINDOW`). In the
  packaged profile `spawn_ds` never uses the scheduled-task route
  (`core/daemon_slayer_client.py:338`, `:352`), so DS stays in the job.
- **Memory / leak soak:** a soak harness under `tools/perf/` (`soak.py`, built by
  REL-8) runs the unpacked build from `<sidecar>\RC\Build` with demo fixtures replaying a synthetic game loop (no live
  game). Every 10 s it samples every process: private bytes, working set, handles,
  threads, GDI / USER objects (renderers), and Python `tracemalloc` top deltas from the
  services. Runs: a 30-minute CI smoke and an on-demand 4-8 h local soak. Pass: after a
  10-minute warm-up, a linear-regression slope per process within budget (start at
  <= 1 MB/h private bytes and <= 10 handles/h) and no monotonic handle or thread
  growth. Output: the samples, a summary JSON and an HTML chart report under
  `<sidecar>\RC\Build\perf\`. First question for the harness: RM-2132 / hand-off P2,
  the about 17 percent of memory growth left unexplained after `8fe1e20c32`. That
  growth was measured in pytest workers running the snapshot-panel suite, not in the
  installed app, and P2 itself closed in s183 with the residual carried, so the
  harness first establishes whether the residual reproduces in the app's own
  processes; if it does not, it is recorded as suite-only.
- **Performance budgets** (initial values; tuned after the first measurement, with the
  measured baselines recorded beside them): cold start to window under 4 s; DORMANT
  CPU under 0.5 percent average and RAM under 150 MB total; ACTIVE idle CPU under
  3 percent average; Quit to zero processes under 5 s; installer under 200 MB; a
  background update apply with no UI freeze. A breach fails the release-QA workflow.
  The budgets live in ONE file, `tools/perf/budgets.json`, which the tests read.

Reverses if: GitHub Actions stops offering a Windows runner to this repo (then
Windows Sandbox becomes the primary clean-machine path, still never the operator's own
install), or a measured baseline shows a budget is unreachable on the reference
hardware (then the budget is re-set in `tools/perf/budgets.json` with the measurement,
never silently widened).

Amendment 2026-12-09 (s186, RM-2181, commit 43de84e191): DORMANT RAM budget 150 ->
215 MB under the Reverses-if above. A bare Electron 45 app (no window, no session) is
169 MB working set on the operator PC, so 150 was unreachable; the DORMANT shell
measured 190.7 MB after the RM-2181 fix (c59b4d232a), 248.1 MB before. Distinct
adjudicator ruling; measurement in `tools/perf/budgets.json` `budget_resets`.

## Alternatives

- **Copy the reference project's packaging.** Rejected by the operator's own words
  ("rather not explicitly how [reference project] does it"); the shape above is the
  standard Electron companion-app pattern instead.
- **One ow-electron app for everything (shell + GEP).** Rejected for now: it would put
  the Overwolf runtime into the operator's daily driver (PACKAGING_PLAN intent 5) and
  tie every shell release to Overwolf review. Kept open as D1's reversal.
- **A portable zip instead of an installer.** Rejected: no uninstaller, no Start-menu
  entry, no differential update; the portable bundle stays a build intermediate.
- **Keep three independent version numbers.** Rejected: users see one product; the
  carriers disagreed (3.5.0 / 0.4.0 / 0.1.0 / 0.0.0).
- **An Amberstone account / cloud login now.** Rejected: no server exists, and RSO
  needs the Riot production approvals; local-only has no credential to steal.
- **Buy a certificate before the first release.** Not rejected, deferred: RM-2167 is
  an operator money decision; the hook is wired so signing is a config flip.
- **A Windows service or scheduled task for the Riot-Client trigger.** Rejected:
  services would run without the app (the operator's ask is the opposite), and
  task writes are operator territory.
- **Install-testing on the operator's own PC.** Rejected: an install is a write
  outside the repo (halt boundary), and a dirty dev box hides missing-dependency
  bugs that a fresh VM exposes. [2026-12-24: the first reason is superseded by
  `docs/rulings/2026-12-24-session-does-the-work-grant.md`; the second stands.]
- **A WMI `Win32_ProcessStartTrace` subscription for the watcher.** Documented by
  Microsoft as needing elevation (UNVERIFIED here), which a per-user app does not
  have; `__InstanceCreationEvent ... WITHIN n` is itself a WMI poll. REL-7 measures
  a no-admin event source and otherwise ships the 5 s windowless poll.

## Consequences

**Good:** one installable exe a stranger can run with no Claude session or checkout;
one version string everywhere a user or support can read it; updates that never
interrupt a game and can roll back; no shipped secret and a token-gated loopback
backend; app behaviour that matches what users expect of a companion app; the
Overwolf release rules are met by construction.  
**Trade-off:** the assisted (not one-click) installer adds two pages; the unsigned
period keeps the SmartScreen warning; the productName change costs a second userData
migration; a DORMANT watcher process-polls while the app sits in the tray.  
**Watch for:** the first published Release sets the upgrade contract for every later
install (ruling 42 keeps the publish an attended operator go); the never-at-boot
guards must be narrowed, not removed; the `RC-DaemonSlayer` task route; a carrier
that drifts from `core/version.py` (the agreement test is the guard); a perf budget
widened without a recorded measurement.  
**Reverses if:** see each decision's own line above.
