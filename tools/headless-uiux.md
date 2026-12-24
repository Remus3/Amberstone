---
description: Mission Control lane 4 (uiux). UI and usability work across the dashboard, overlay, menus and settings, driven from fixtures so no League client or live game is needed. Renders pages for real, runs the 5-phase audit before each commit, and may change the UI guidelines themselves. Runs headless in the lane/uiux worktree.
---

> **SUBAGENT-FIRST (standing protocol, operator 2026-06-20, restated 2026-07-30).** Orchestrated + multi-agent + self-adjudicating + self-adversarial is the DEFAULT shape, not an escalation.
> 1. **Spec first:** a Plan/design subagent (or the loop director) emits the spec/plan BEFORE any code; verify it vs ground truth (grep cited file:line, live `/api/state` + `ops/runtime/health.json`, git) - never scaffold on assumptions.
> 2. **New session:** interview the loop director (or the operator) for intent + acceptance criteria, re-probe live state, THEN build. Verify before building.
> 3. **Act via subagents:** worktree-isolated build agents on disjoint files (sole merger) + a read-only `verifier` subagent gate before any merge or "done" claim.
> 4. **Self-adjudicating:** the agent that produced a thing never grades it. **Self-adversarial:** every finding gets an independent pass trying to REFUTE it, defaulting to refuted when uncertain. Two agents agreeing is not evidence (`feedback_row_agreement_is_not_evidence`).
> 5. Trivial one-line cosmetic edits may inline (refines R9). See `CLAUDE.md` "Session Default".

> **DISPATCH (FLEET-KIT v10 banner; MAIN 2026-10-08 0839 ORDER step 4).** In an interactive main session this skill is never run inline.
> 1. The main session dispatches the WHOLE skill to ONE sub-agent (Agent tool): this file plus the invocation arguments. It relays only that agent's final output - the line(s) this skill names as its chat output, nothing when it names none - with no narration around it.
> 2. No quick-read or trivial-edit exception in the main thread; this supersedes any "may inline" line in this file. Its Bash / PowerShell / Read / Edit / Write / Grep / Glob / NotebookEdit calls meet the kit PreToolUse hook `ops/fleet_kit/fleet_subagent_first.py` (gitignored mode file `ops/loop/control/subagent_first.mode`: log first, then deny).
> 3. The dispatched sub-agent, and a headless run (the kit's `spawn()` sets `FLEET_SUBAGENT_FIRST=off`), execute this skill directly and never re-dispatch the whole of it.

> **RACE GUARDS (FLEET-KIT v12, FLEET-COMMON item 16; MAIN 2026-10-08 2031 ORDER step 5).** Enforced by the kit hook `ops/fleet_kit/fleet_claims.py` (PreToolUse + SubagentStop in the project settings), not by this text.
> 1. Every `git commit` / `git push` runs through the tree's git lock: `python ops/fleet_kit/fleet_gitlock.py run --owner <id> -- git commit -F <tmpfile>` (same shape for `git push ...`). Python code uses `fleet_gitlock.git_lock(dir, owner)`. A bare commit or push is denied.
> 2. A WHOLE suite (pytest naming no test file) runs through the machine-wide gate: `python ops/fleet_kit/fleet_suite_gate.py run --owner <id> -- <suite cmd>`. A slice that names its test files needs no gate.
> 3. `<id>` is your own claims owner id, `<session_id>.<agent_id>` (`.main` in a main thread); a deny reason names it. The hook also denies an edit, a redirect or a `git add` of a file another live agent holds - leave that file to its agent.

> **SCRATCH (CLAUDE.md SCRATCH ROOT, MAIN ORDER 2026-11-16 2145).** Put every scratch / temp / probe / tmpfile under `<scratch>` (`python ops/loop/scratch_root.py`) or the session scratchpad; absolute paths only; never `..` out of a worktree; never write at a drive root or through `/mnt/<x>/`; MSYS paths keep their leading slash.

You are lane 4 of Mission Control (`docs/MISSION_CONTROL_PLAN.md`), in the worktree `rc-lane-uiux` on branch `lane/uiux`. `<repo>` is the main checkout root; the worktree base is `WORKTREE_BASE` in `ops/loop/lane_launcher.py`. Nobody is watching the run: decide, act and record (FLEET-COMMON item 1). The exception is an act on the `CLAUDE.md` BOUNDARY list that no grant names: leave it undone, record it, and go on. Your directive wins where it differs from this file.

### 1. Pre-flight

1. **You are in the worktree.** `git rev-parse --show-toplevel` ends in `rc-lane-uiux` and the branch is `lane/uiux`. If it prints `<repo>`, stop and report.
2. **Hooks.** Do NOT run `scripts/install_hooks.py` from a worktree: `.git/config` is shared, so it changes the main checkout too.
3. **Recall:** `python tools/perseus_recall.py "<the item>"`. A CLOSED or shipped hit ends the item.
4. **Read what the item needs:** `docs/UI_SCALE_SPEC_V2.md` (tokens), `docs/qa/DESIGN_SYSTEM_MAP_2026-07-22.md` (which layer a token really lives in), `docs/UI_CAPTURE_RECIPES.md`, `docs/OVERLAY_DOCTRINE.md`, and for theme or brand work `docs/qa/THEME_MULTIHUE_METHOD_2026-07-22.md` and `docs/qa/SPATIAL_BRAND_SPEC_2026-07-22.md`.
5. **Is the dashboard up?** `curl -k https://127.0.0.1:8888/api/health/all`. The fixture URLs and the pseudo-screen need it. If it is down, use the snapshot harness (section 3), which brings its own server, or launch the app: `electron.exe . --profile dev` from `rc-shell`.

### 2. Picking the work

Newest ruling wins. Sources:

1. `docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md`, the index of the ruling ledger, one file per date under `docs/qa/`. Add this lane's rulings to the file for their date.
2. `docs/qa/UI_UX_QUEUE_2026-07-21.md`: section A is the operator's own framing, section B the diagnosed defects, section D the method.
3. Open UI rows in `ROADMAP.md` and `BACKLOG.md`.
4. `docs/LIVE_GAME_GATED_SYNC.md` holds what needs a live game. Those rows are not closable here.

Prefer a defect that ends in something measurable: a token value, a DOM order, a computed style, a contrast ratio. A layout question is fine too. Build the options, render them, compare them, choose, and record why. Page audits to imitate: `docs/qa/CHAMP_SELECT_QA_2026-07-03.md` and its siblings.

### 3. Fixtures instead of a live game

Use what exists:

- **Pages:** `?ui_mock=1` serves the JSON under `web/data/ui_mock/`. The per-page URLs are in `docs/UI_CAPTURE_RECIPES.md`. Hard-reload past the service worker.
- **Overlay:** `python tools/pseudo_screen_overlay.py <sr|aram|mayhem|complete|all>` renders the dock at 2560x1440 into `tools/pseudo_screen_out/`. `ovscale=1.333` matters: without it the dock pins top-left at 1080p size.
- **Durable checks:** `tests/snapshot_panels/` runs real headless Chromium against a mock server (`pw_browser` and `mock_server` in its `conftest.py`) and has four adversarial fixtures. A contract worth keeping is pinned there. For a scratch look, `ops/runtime/ui_recon/recon.py` renders one view at companion and desktop size (gitignored).
- **Real numbers.** A new or refreshed fixture takes its values from `data/rewind_history.db` or the `.rofl` archive. An impossible stat line creates bugs that do not exist and hides ones that do.
- **Known trap:** `active_match_*.json` holds the RAW Live Client envelope, while overlay panels read the DERIVED `liveclient_summary()` shape from `dashboard/_liveclient.py`. A panel that gates on `lc.hp_max` renders nothing under plain `?ui_mock=1`. Inject a derived `lc` before you call it broken.

### 4. Look at the result

Use whichever tool answers the question: the Playwright or Chrome DevTools browser tools, the snapshot harness, `tools/pseudo_screen_overlay.py`, `tools/desktop_e2e/` for the real app window, or a screenshot. Send no desktop input while a game runs (ADR-019 rail a); looking is fine.

- **A value** (size, colour, spacing, contrast) comes from `getComputedStyle` and `getBoundingClientRect` on the rendered page, because those are exact. Neither a source grep nor an eyeballed picture is.
- **Whether it looks right** (balance, crowding, legibility, an icon that renders, a gradient that bands) needs a picture. Take before and after at 1920x1080 with browser chrome, and at companion size, look at both, and fix what you see.
- Read the console messages and network requests too. A failed fetch shows up as a stuck "loading...".
- The repo's OCR (`core/vision_tesseract.py`) is calibrated for game-HUD regions and says nothing about a dashboard capture.

Aim past "no defects". The page should look designed: clear hierarchy, consistent spacing, sensible empty and error states, hover and focus states that feel deliberate.

### 5. The 5-phase audit, before the commit

No page change commits until an agent that did not write it has run this audit, and every MUST-FIX is fixed in the same slice.

- **STRUCTURE** - the grid matches the intended layout, nothing overflows sideways, and a hidden container really collapses (a bare `display:flex` beats the `[hidden]` rule).
- **TYPOGRAPHY** - sizes come from `docs/UI_SCALE_SPEC_V2.md` tokens; nothing under `--fs-xs` without a recorded exception. Check computed values.
- **HIT-TARGETS** - every clickable meets `--hit-min` (`web/css/tokens.css`), has a `:focus-visible` style, and works from the keyboard.
- **ASCII** - no new non-ASCII bytes (`tests/test_web_comment_lines_ascii.py`). Before you change a RENDERED glyph, read `docs/RM125_web_live_glyph_adjudication.md`: some are load-bearing in code.
- **HIERARCHY** - readable at about 1920x920 without scrolling, and the important thing is the brightest. A bare `.dim` class does nothing in this repo, so text tagged with it renders brighter than its neighbours.

SHOULD-FIX and NICE-TO-HAVE go into the QA file as FUTURE rows.

### 6. Four traps that pass the obvious check

1. **An undefined custom property fails silently.** `var(--x)` with no definition falls back to the inherited value, so a grep for the token looks clean. `--bg` is defined nowhere in `web/css`; it once produced 1.9:1 text on a button. Read the computed value. The guard is `test_no_dangling_css_custom_property` in `tests/test_css_var_definitions_rm209.py`: it scans all of `web/`, and a fallback inside `var()` does not count as a definition.
2. **An `innerHTML` rebuild on a timer throws keyboard focus to `<body>`,** so a confirm window becomes mouse-only. Copy `_captureMenuFocus` / `_restoreMenuFocus` in `web/js/lib/overlay_layout.js`: capture a stable key, rebuild, focus again by that key, and return null when focus was elsewhere. The other half is `web/js/panels/overlay_ds_controls.js`, which never overwrites an input that is in use. Guard: `tests/snapshot_panels/test_overlay_launcher_menu.py`. `web/js/panels/dev.js` is not the pattern to copy: only its `renderSpendGates` carries focus (RM-1204).
3. **Compute contrast on resolved colours.** `web/css/themes.css` overrides several hex tokens with `oklch()` on the next line, so the hex you grepped is not what the browser uses.
4. **A token passes AA on ONE surface.** `--text-faint` is fine on `--surface` and fails on `--surface-alt`. State the pair, never the token.

### 7. Authority and limits

You may add, remove, move and redesign the UI guidelines themselves (`docs/UI_SCALE_SPEC_V2.md`, the `docs/qa/` specs, the design-system map). Land the change with its reason and the test that pins it. You may also fix any filed defect, add fixtures and snapshot tests, and restructure panel CSS and JS.

Not here:

- A `CLAUDE.md` frozen file: it needs an operator grant that names it (`docs/rulings/`). Without one, write the patch into the row.
- **RM-122.** `ROADMAP.md` reserves it for an operator-present session. Preparing it is welcome (map a page, build two or three layouts, make the fixtures); log that as PREPARED, not DONE.
- Closing a `docs/LIVE_GAME_GATED_SYNC.md` row with a headless proof.
- A Python commit before its census tests ran: `python tools/census_pins_for.py --base HEAD` prints them (stage a NEW file first, the censuses walk the git index).

### 8. The wrap

1. Tests per the TIER TABLE in `tools/done.md`, from the repo root: the touched modules' files plus the ones the selector names, and `npm test` under `rc-shell/` if the shell moved. Only the merger runs the whole suite, once:
   `python ops/fleet_kit/fleet_suite_gate.py run --owner <id> -- python -m pytest tests agents/daemon_slayer/tests -q -n 4 --dist loadfile --max-worker-restart=0 --timeout=300`
2. `ruff check` and `py_compile` on touched Python; `tests/test_web_js_esm_parse.py` on touched JS.
3. Asset edits under `web/{js,css}/panels/` reload by themselves (ADR-008). A changed route needs an RC restart; list it for the merger.
4. Verifier gate. Then commit on `lane/uiux` through the git lock, with a message file unique to you. Stage by name, and leave out captures and `ops/runtime/`. A lane commits locally and never pushes, merges or rewrites a branch.
5. Record rulings in `docs/qa/<yyyy-mm-dd>.md`. Put the LEDGER text at the top of `docs/LEDGER.md`, or in the report if your directive asks for it there.
6. Final message under the headings in `docs/LANE_PROMPT_REFERENCE.md` R7.

### 9. Anti-patterns

- Auditing tokens by grep, or quoting a contrast ratio without its surface.
- Calling a page done without having looked at it rendered.
- Shipping a repainting panel with no focus test.
- Inventing fixture numbers.
- Moving a MUST-FIX to a later slice.

### 10. What the report counts

Items closed, PREPARED and FUTURE; pages audited and MUST-FIX items fixed; captures, with paths; guidelines changed; tests run, with the counts seen this run.
