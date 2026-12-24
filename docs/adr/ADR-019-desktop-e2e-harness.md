# ADR-019: Operator-ordered desktop E2E harness (installs under the sidecar Tools folder, scripted desktop input on RC-owned windows)

**Date:** 2026-12-06  
**Status:** Accepted; the limits on installs and on visual tools were widened on 2026-12-24
(`docs/rulings/2026-12-24-session-does-the-work-grant.md`). The harness and its rails (a) to (f) are unchanged.

## Context

The operator ordered, in chat during session 182 (2026-12-06), that RC gain the same
autonomous computer-use capability the sibling project already has, so that no desktop
check waits on the operator. Verbatim:

> "download and install and configure as needed; i want the autonomous route and
> computer usage to be similar as the [sibling project]. there is no reason for me to do
> it and test things manually when you have a capability."

and earlier in the same session:

> "it is local to my machine for development purposes; proceed with it"

(The bracketed words replace the sibling's path, which no tracked RC file may name -
CLAUDE.md "Cross-repo channel and byte pins"; every other word is verbatim.)

The s182 study of the sibling found no MCP computer-use server: its desktop control is a
scripted Python harness (pywinauto UIA for input and text, mss for screenshots, pywin32
for WM_CLOSE) installed in a tools venv OUTSIDE the repo, run by a sub-agent through the
kit suite gate with `--exclusive`, scoped to processes it started, with evidence per run.

Two RC-local rules stood in the way, both stricter than FLEET-COMMON:

1. CLAUDE.md R3: visual tools only for rendered-pixel / layout checks and live-game
   capture.
2. The halt boundary: halt and ping the operator before any write outside the repo root.
   A tools venv and walk evidence are out-of-tree writes.

Alternatives considered:

1. **An MCP desktop server (Windows-MCP, Claude Desktop computer use).** Rejected as the
   default: not reproducible, does not evidence itself, and is not what the sibling
   runs. It stays possible later on a separate order; `tools/text_first_guard.py`
   already denies those servers' screen-text readers.
2. **Extend the AutoHotkey bridge (`ops/loop/claude_gui_bridge.ahk`).** Rejected: it
   drives a Claude window for the directed loop, a different capability.
3. **Install into the global Python.** Rejected: the repo runtime must not gain GUI
   automation packages, and the suite must never import them.

## Decision

RC adopts the sibling's pattern as `tools/desktop_e2e/`: a pywinauto (UIA) + mss +
pywin32 harness that runs only from the tools venv
`<sidecar>\RC\Tools\desktop_e2e_venv`, through
`python ops/fleet_kit/fleet_suite_gate.py run --exclusive --owner <id> -- <venv python> tools/desktop_e2e/<script>.py`,
with evidence under `<sidecar>\RC\Walk\<run id>\`. The s182 order is the operator's
standing answer to the halt-boundary ping for exactly this scope (below), and R3 gains a
carve-out for this harness.

### Scope of the grant

- Create and update tools venvs under `<sidecar>\RC\Tools\` and pip-install into them;
  write walk evidence under `<sidecar>\RC\Walk\`.
- Screenshots of the whole desktop (evidence only: R2 still forbids reading a number
  from a screenshot; text comes from the UIA tree).
- Mouse and keyboard automation of desktop apps the run launched, including installers
  the operator ordered, and launching apps.

Superseded in part (2026-12-24): installs anywhere on this machine are now granted; one that
asks for administrator elevation waits. The rest of the next paragraph stands.

Still halts (outside the grant): installs anywhere else (Program Files, drivers,
services, the global Python), anything touching League / Riot / Vanguard, reboot /
logoff / shutdown, passwords, OAuth grants and physical acts, any push whose diff can
leak, and any edit to a cross-repo byte-pinned artifact.

### Rails (enforced in code, unit-tested in `tests/test_desktop_e2e_rails.py`)

- **(a) No input to Riot / League / TFT / Vanguard.** `rails.DENY_PROCESS_PATTERNS`
  (`LeagueClient*`, `League of Legends*`, `TFTClient*`, `RiotClient*`, `Riot Client*`,
  `vgc*`, `vgtray*`, case-insensitive on the image name): launching one, or sending input
  to a window whose process matches, raises `DeniedProcess`. No input at all while a game
  process (`League of Legends*`) runs (`GameRunning`). Keystrokes and clicks need the
  FOREGROUND window to belong to the run, so stolen focus never receives input.
  Whole-desktop screenshots stay allowed. Windows are found with user32 and process
  handles opened only for the run's own pids, so no call reaches a Riot process.
- **(b) Never queue, accept or play a match.** Structural: no client API surface in the
  harness (a guard greps its sources), and (a) makes the client unreachable. The LEDGER
  792 CLOSED automation set stays closed.
- **(c) Touch and close only what the run started.** Every action on a window checks its
  pid against the run's own launched pids (`NotOwned`); teardown sends WM_CLOSE, then
  `taskkill /F /PID` on the run's own pid only (never Stop-Process).
- **(d) Kill switch.** `ops/loop/control/desktop_e2e.STOP` in the running tree or the main
  checkout halts every action (`KillSwitchEngaged`, exit 2). A dedicated name, because
  the loop's own `ops/loop/control/STOP` is normally present.
- **(e) No secrets.** Text that `tools/credential_patterns.scan_text` flags, or that holds
  the value of a secret-named environment variable, is refused before typing
  (`SecretRefused`) and redacted from every log line.
- **(f) Evidence.** Every action and refusal is appended to `actions.jsonl` in the run
  folder; `report.json` records steps, owned / killed pids and the sha256 of every
  evidence file, and `report.json.sha256` holds the report's own digest.

Import containment: pywinauto and mss are imported only under `tools/desktop_e2e/`
(`backend.py`); `rails.py` and `harness.py` are stdlib-only so the normal suite tests
them with a fake backend.

### Tools venv (licence gate, read from installed METADATA and dist-info LICENSE files)

Installed 2026-12-06 with Python 3.14.4, pinned in
`tools/desktop_e2e/requirements-tools.txt`, read back with `pip freeze`. None is
vendored into RC; all live only in the out-of-tree venv.

| Package | Version | Licence |
|---|---|---|
| pywinauto | 0.6.9 | BSD 3-clause (LICENSE: Mark Mc Mahon and Contributors) |
| comtypes | 1.5.0 | MIT (License-Expression) |
| pywin32 | 312 | PSF; its bundled adodbapi is LGPL-2.1 (out-of-tree install only, never redistributed) |
| six | 1.17.0 | MIT |
| mss | 10.2.0 | MIT |
| pillow | 13.0.0 | MIT-CMU (License-Expression) |

obsws-python (the sibling's OBS recorder) is NOT installed: no scenario needs video yet.
Before any later install, read its licence from its own metadata first.

Install:

    <repo Python 3.14> -m venv <sidecar>\RC\Tools\desktop_e2e_venv
    <venv>\Scripts\python.exe -m pip install -r tools\desktop_e2e\requirements-tools.txt

Smoke (proves the capability end to end; s182 run `desktop-20261206T204151-18052`
passed: desktop shot, Notepad typed and read back through UIA, closed with Don't Save,
no run pid left):

    python ops\fleet_kit\fleet_suite_gate.py run --exclusive --owner <id> -- <venv>\Scripts\python.exe tools\desktop_e2e\smoke.py

## Consequences

**Good:** desktop checks of RC's own apps (rc-shell, overlay, installers) run
unattended, reproducibly, with their own evidence; the rails are code with tests, not
prose.  
**Trade-off:** a second Python environment to keep pinned; whole-desktop screenshots can
capture whatever is on screen, so walk evidence stays out of tree and is never committed.  
**Watch for:** a Windows update that changes Notepad (the Store Notepad has a different
UIA tree) breaks the smoke, not the rails; new scenarios must keep driving only windows
the run launched. Reverses if: the operator halts or revokes the s182 order in writing.
