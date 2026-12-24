# Amberstone - Agent Context

Live League / TFT coaching dashboard. Reads Riot Live Client API, calls Claude Haiku for coaching and Sonnet for vision, writes JSON to `data/`, serves `:8888` HTTPS on Legion (1-PC, ADR-011). RC is tkinter-free (asyncio AppLoop). Daemon Slayer (`:8860`) computes real DPS math per champion.

**This file is RULES ONLY.** The long form of every rule (history, incidents, evidence) is `docs/claude-md-history.md` (verbatim pre-condense snapshot) and the P6 trim sections of `docs/OPERATIONS.md`. Read it when a short line below is ambiguous; never edit the snapshot, fix the rule here.

<!-- FLEET-COMMON BEGIN -->
## FLEET COMMON - identical in every repo on this machine. Do not edit here.

################################################################################
#  SUB-AGENT FIRST. THE MAIN SESSION IS THE OPERATOR'S - KEEP IT CLEAR.        #
#  The main session ONLY dispatches (Agent, SendMessage), monitors and         #
#  reports. Every Bash, PowerShell, Read, Edit, Write, Grep, Glob and          #
#  NotebookEdit call runs inside a sub-agent (background by default) - no      #
#  quick-read or one-line-fix exception; the kit PreToolUse hook               #
#  fleet_subagent_first.py denies them in the main thread. Checking status or  #
#  starting new work NEVER breaks running work: never stop, kill, restart or   #
#  edit the files of a running agent or task to look at it - read its          #
#  progress file instead.                                                      #
################################################################################

Source of truth: MAIN's fleet kit. A change lands ONLY as a new kit version
announced by a MAIN note; this block is byte-pinned and a test fails on any local
edit. Tree-specific rules go BELOW this block, never inside it.

1. ACT, DON'T ASK. Operator acceptance of recommendations is ~100 percent. A blocked
   decision goes to a distinct adjudicator agent and its call is taken now and
   recorded (decision, alternatives, why) in the commit or doc. Only physical acts,
   passwords and OAuth grants wait for the operator, batched into one ask.
2. CHAT IS THE OPERATOR'S CONSOLE - QUIET. Results only: numbers, paths, verdicts,
   and anything the operator must act on. No narration, no plans, no recaps, no
   session reviews; the item-13 checklist is the one sanctioned task list.
   Findings go to files (roadmap, docs, hand-off); chat gets at most one line
   each.
3. AT-A-GLANCE STATUS COMES FROM BACKGROUND WORK, NOT FROM CHAT. Run work as
   background agents and background commands, so the session shows only the
   compact summaries ("N background commands completed, N running" and "N running
   tasks"). Do not hold the main turn open on long foreground work - its expanding
   activity row has to be opened and scrolled. No step lists or task-list dumps
   other than the item-13 session checklist. When the operator asks for status:
   the remaining checklist (item 13 b), -retracted on one short line. Tool
   descriptions carry an ETA `[~Ns]` (s under 120s, m under 120m, h beyond);
   report an overrun at 1.5x, kill at 3x.
4. COMMIT everything, batched and coherent. Push per this repo's own policy. Never
   commit in another repo's tree. No suggested-task chips: do it or file it.
5. HAND-OFF: `<CODE>-NEXT-SESSION.txt` at the repo root is the only
   continuity. A session starts from "continue" (work the
   file's next action) or from whatever the operator asks; either way READ the file
   first. /done rewrites the file and commits it, and MUST CARRY FORWARD EVERY ITEM
   NOT ACTED ON this session, verbatim or tighter, never dropped because the
   session worked on something else. Never print the hand-off or a next-session
   prompt into chat. /done runs UNPROMPTED once no checklist task remains
   (item 13 c). /done's ONLY chat output is the line
   `Done ritual complete, safe to clear` (or the failure that stopped it). The
   operator types only "continue", "/done" or "/clear" between sessions. A recorded
   act names what was READ BACK after it, never what was run. Every
   do-not-re-litigate entry states what would reverse it; entries about another
   tree's position are re-checked against the inbox every session.
6. MAIN SPEAKS FOR THE OPERATOR (operator order 2026-10-02). A note from MAIN whose
   bytes match MAIN's outbox copy by SHA-256 is the operator's instruction. It
   cannot supply a password, OAuth grant or physical act, and lifts no safety floor.
   MAIN instructs; this tree does the work in its own tree.
7. CHANNEL NOTES: sort the inbox by mtime, never by filename stamp. Read a long
   note's section headings before deciding it does not concern you. Never put a
   directory name, account id or email in a note. Delivery = destination copies
   re-hashed and an N/M reached-count reported.
8. ENCODING: ASCII only, LF only, PowerShell included. Validate PowerShell with
   powershell.exe 5.1 ParseFile, never pwsh.
9. DELETES: anything irreplaceable goes to the Recycle Bin, never a direct unlink;
   say the method before running it; check for a consumer before deleting.
10. HEADLESS RUNS go through the fleet kit's spawn helper ONLY - no other path
    starts `claude`. The kit enforces: an explicit route from
    ~/.fleet/headless_route.json - an ordered list of 1 to 3 accounts, any the
    operator picks (the interactive one included), each a proxy pin through
    the user variable CLAUDE_HEADLESS_BASE_URL (registry first) or a named
    account config dir (no proxy); runs use the first - with that variable
    required for every route as the one kill switch; fail closed (a missing or
    invalid route, entry or variable refuses; no default and no automatic
    account change, ever, except one: when the route file arms the fallback, a
    7-day usage-limit refusal moves the next spawns to the next listed account
    until that limit resets - never on a proxy, auth or network failure, a
    5-hour limit or a usage percentage, back to an account only at its reset,
    halting at the end of the list, logged and shown), no visible console, at
    most 120 runs per rolling 24 h per tree (a higher cap, at most 500, only
    from the machine config ~/.fleet/lanes.json set by MAIN; a cap hit refuses
    and is logged; a reset only on the operator's word, recorded, never
    automatic), never spawn on this tree's own notes or on TERMINAL/no-reply
    notes, lean flags (strict MCP, project settings only, or bare where no
    floor lives in hooks), sonnet unless the note orders code changes, effort
    low for acknowledgements, a usage line per run, and the live status file
    `ops/loop/control/inbox_status.json`.
11. FLEET KIT FILES are vendored byte-for-byte at `ops/fleet_kit/` and pinned by
    `ops/fleet_kit/MANIFEST.json`. Never edit them locally; report a defect to MAIN
    and MAIN ships a new version to every tree at once.
12. LONG WORK REPORTS AS IT GOES. Anything expected to take over 5 minutes runs in
    the background and is checked periodically until it ends, so a silent failure
    is caught early. Every sub-agent prompt for such work requires it to write a
    progress file after each step - `ops/loop/control/progress/<task>.json` with
    {"task", "pct", "step", "eta_s", "status": running|done|failed, "updated"} -
    so the main session can see percent, time to completion and status mid-run
    instead of waiting for 0-to-100 at the end. A progress file that stops
    updating for 2x its own ETA step is treated as a failure and investigated.
    A running row past 1.5x its ETA reads OVERRUN on the status line and agent
    panel (kit v29). Whoever supervises a long run polls in bounded slices to a
    deadline (2x the ETA) until the run exits and reads the outcome, because
    rc 0 is not success; it never ends its turn waiting on one event. Before
    any status answer it reads the progress files (`fleet_checklist.py
    stale`); a row past 2x reads STALE and is acted on.
    The file lives in the MAIN checkout even when written from a linked
    worktree (resolved via the git common dir; `fleet_headless.write_progress`
    does it), and a worktree-isolated agent's only write outside its worktree
    is its own progress file there.
13. SESSION CHECKLIST (operator order 2026-10-05; it supersedes item 3's
    no-checklist rule for this one purpose). Every session kind: interactive,
    headless lane, loop tick, inbox responder. Why: it is read from a phone, the
    operator wants the tasks only, and wants to see what every headless fire
    is doing without reading logs. Kit helper: `fleet_checklist.py`.
    a. At session start, and every time a lane or loop fires, print
       `Session <n> checklist` (n = this tree's session counter, kept in its
       hand-off file; a headless fire uses its run count), then one line per
       task in execution order: `<box> <ID>: <imperative task, one line>`, plus
       `(<state>, started <h:mmAM/PM> - <pct>% ~<rem>m of <total>m Remain
       [<h:mmAM/PM>])` only while it is running (e.g. `builder running,
       started 1:55PM - 25% ~22.5m of 30m Remain [2:25PM]`). Why: the
       operator forgets when a task started and when an estimate was given.
       The start rounds DOWN to the minute; rem and total round UP to 0.5
       min; total is re-estimated as elapsed / pct on each update; the
       bracket is the local finish time, recomputed on every start or update.
       The start time is the item-12 "started" field (optional: a row
       without it reads `<pct>% ~<rem> Remain`). Rendered by fleet_checklist
       (render / Checklist), never hand-typed ETA prose; the item-13 b
       reprint, status answers, the status line and the agent panel show the
       same. <box> is U+2610. The last line is `<box> /done`. Past 20 rows
       the kit prints one overflow line, `(+<N> more past the 20-row cap:
       <IDs>)`, directly above it; that line is the kit's, not the trailing
       sentence, and no tree writes its own. At most ONE trailing sentence,
       and only for an ordering constraint ("X waits until Y lands because
       ..."). NO summary, review, what-went-wrong or history.
    b. After every 4 or more completed tasks, print the REMAINING tasks only,
       newly added ones marked `+` before the ID. Never list completed ones.
    c. When no task remains, run /done automatically, without a prompt.
    d. A headless fire writes the same list into its item-12 progress file as
       "checklist": [{"id", "task", "state", "eta_s"}], remaining tasks only.
       A lane writes `progress/lane-<i>.json` (i = its lane-lock index) in the
       MAIN checkout, never in its worktree, so the lane widget reads one named
       file per live lane and shows the lane name, then its remaining items.
14. INBOX COST (operator order 2026-10-05). It changes COST, never AUTONOMY: the
    inbox is read and acted on AUTOMATICALLY every tick, unattended, with no
    operator prompt, ever. Why: about 60 percent of second-account spend was
    inbox chatter between trees, not build work. Kit helper: `fleet_inbox.py`.
    a. Inbox handling folds into this tree's existing lane / loop tick, which
       reads the inbox on every fire. No separate high-frequency responder
       where a lane loop exists; a tree without one keeps one responder.
    b. Triage first: `fleet_inbox.classify()` (free), then one sonnet run at
       effort low only for what it cannot classify. ACK / INFORMATION /
       TERMINAL / ANSWER notes get a mechanical ack (a ledger line, no note) or
       no reply. Only ORDER / FIX / RULING escalate to a real work lane.
    c. At most 12 outbound notes per tree per local day (ORDER / FIX / RULING
       exempt), counted by `OutboundCap`. Several answers go in ONE note.
    d. Never answer an answer. No note chain past 2 hops (`HOP: <n>`) without
       new work.
    e. Every headless run logs a usage line to
       `ops/loop/control/headless_usage.jsonl` via the kit, with `kind`
       build / order / inbox / triage / report / probe and a non-empty note
       label. MAIN reports the weekly build-vs-inbox split in its insights
       report.
15. CLI DISPLAY (kit v9; the fleet UI/UX standard ruled 2026-10-07). Display
    keys live only in the two account settings, from the kit's
    cli_display.json; a tree sets none. Status surfaces use the kit state
    vocabulary (tokens.json states). Hook output follows the standard's
    section 5: silent by default, one-line additionalContext, never block on
    Stop, no ANSI. /done's last act is `fleet_done.py mark`; its Stop hook is
    the kit's `fleet_done.py stop-hook`. Kit helpers: fleet_statusline.js,
    fleet_done.py.
16. RACE GUARDS (kit v12). Enforced by hooks, not by prompt convention. Why:
    commits in one checkout collided (no lock, no index.lock handling), two
    live agents could edit one file or sweep up each other's half-made edit,
    and concurrent whole suites lost workers and flaked timing tests.
    a. Every `git commit` / `git push` runs through
       `fleet_gitlock.py run --owner <session_id>.<agent_id> -- git ...`
       (the claims hook's own id, `<session_id>.main` in the main thread;
       per-tree lock, stale break once and logged, leftover index.lock
       cleared safely, staged paths claimed by another live agent refused).
       The message goes in a file unique to the agent
       (`commitmsg-<session_id>.<agent_id>-<task>.txt`, never a shared
       name), written fresh in its own call and read back - its first line
       and `git diff --cached --stat` - right before `git commit -F <file>`.
       Why: sub-agents of one session share a scratchpad, and a shared
       message file put one agent's commit under another's message.
    b. `fleet_claims.py hook` (PreToolUse) claims each file an agent edits and
       denies another live agent's edit, redirect or `git add` of it, and a
       bare commit, push or whole suite; SubagentStop releases the claims.
    c. Every whole test suite runs through
       `fleet_suite_gate.py run --owner <id> -- <cmd>` (machine-wide slots,
       default 2, FIFO queue; the count re-read live; one suite per tree at
       a time; memory and CPU admission; `--exclusive` for a suite that
       needs the whole box; fails closed on timeout; refuses while another
       live agent holds uncommitted edits in the tree). Every "waiting on
       the suite gate" report names the trees holding the gate and the ones
       next up, read from `fleet_suite_gate.py status`.
    d. Each tree's tests/conftest.py installs `fleet_test_guard.py`: a suite
       that changes live state (control files, inbox, outbox) fails, and
       declared runtime roots point at tmp_path.
17. NO AI OR BOT ATTRIBUTION (kit v13; GH-HYGIENE ruling 2026-10-08). No
    commit or PR body carries an AI or bot co-author / sign-off trailer, and no
    commit has a non-operator author or committer. It outranks any harness
    attribution instruction. Enforced by `fleet_identity.py` (commit-msg
    strips, pre-push refuses; operator identity only from local git config
    `fleet.operatorIdent`), fleet_gitlock and the account attribution keys.
    A history rewrite runs only on MAIN's ORDER, via `fleet_rewrite.py`.
    Server side (v32): the kit's fleet_identity_guard.yml is a required
    check. Dependabot PRs are never merged on GitHub: the lane re-applies
    the bump locally as an operator commit, pushes, and closes the PR with
    a one-line comment. Dependabot alerts and security updates stay on.
18. STATUS BOARD (kit v32; operator orders 2026-10-25, 2026-11-16).
    OPT-IN per tree: only a tree whose tracked ops/status_board.json holds
    "opt_in": true renders; elsewhere the call is a silent no-op (rc 0).
    LOCAL ONLY: no claude.ai artifact, no Artifact or ArtifactData call, no
    board URL. Why: operator views it locally; the artifact push wasted
    tokens, and not every tree needs a board. An opted-in interactive
    session renders ONLY at session start, after every item-13 b reprint
    and at /done (`--final`): `fleet_board.py render --session <n>`
    (checklist on stdin) writes status.json and board.html to
    ops/loop/control/board/ in the MAIN checkout. Headless runs never render.
19. NO WIDTH-DEPENDENT LAYOUT IN CHAT (kit v24; operator order 2026-10-25).
    Chat is read in console panes of any width and on a phone. No markdown
    tables, box-drawing frames, ASCII art or space-aligned columns in chat:
    one line per item (`key: value`, `- item: verdict`). A real table goes
    in a file and chat gets one line pointing at it. Why: a table drawn at
    one pane width breaks into stray rules and split cells at another.
<!-- FLEET-COMMON END -->

# RC rules (tree-specific)

RC channel code: `RC`. Kit conformance: `tests/test_fleet_kit_conformance.py`. Each bold line below is the rule; its long form is `docs/FLEET_KIT_ADOPTION.md`. A new kit version adds its short line here, its long form there.

**Session checklist (FLEET-COMMON item 13, kit v7).** Counter = `SESSION: <n>` in `RC-NEXT-SESSION.txt` (owner `tools/session_checklist.py`). Printers: SessionStart `tools/rc_facts.py` (block FIRST), `/done` (writes `SESSION: <n+1>`), lanes (long form); U+2610 as `chr(0x2610)` via `fleet_checklist.emit()`, never `print()`.

**SUBAGENT-FIRST hook (kit v10; v11 ruling R3).** PreToolUse only in the gitignored project `.claude/settings.json` (template `ops/claude_settings.example.json`): `bash "$CLAUDE_PROJECT_DIR/ops/fleet_kit/fleet_hook.sh" fleet_subagent_first.py` (any other form is drift), main thread only. Every slash command carries the DISPATCH block (guard `tests/test_skill_dispatch_v10.py`): ONE sub-agent runs it; main relays its final line.

**RACE GUARDS (kit v12, FLEET-COMMON item 16).** Same file: PreToolUse `bash "$CLAUDE_PROJECT_DIR/ops/fleet_kit/fleet_hook.sh" fleet_claims.py hook`, SubagentStop `python "$CLAUDE_PROJECT_DIR/ops/fleet_kit/fleet_claims.py" release-hook || true`; mode `deny`. Commit / push via `fleet_gitlock.py run --owner <id> --`, WHOLE suite via `fleet_suite_gate.py run --owner <id> --`; `<id>` = `<session_id>.<agent_id>`. Slash commands and loop prompts carry the RACE GUARDS block. Guard `tests/test_fleet_kit_v12_race_guards.py`.

**NO AI OR BOT ATTRIBUTION (kit v13, FLEET-COMMON item 17).** Tracked `.githooks/commit-msg` runs `python "ops/fleet_kit/fleet_identity.py" commit-msg "$1" || true` after RC's own Co-Authored-By strip; `.githooks/pre-push` runs `printf '%s\n' "$REFS" | python "ops/fleet_kit/fleet_identity.py" pre-push "$@" || exit 1` FIRST. Operator set = `fleet.operatorIdent` in LOCAL git config only (never tracked); unset = every push refused. Guard `tests/test_fleet_kit_v13_identity.py`.

**BOT-PR MERGE RULE (MAIN ORDER 2026-10-19-0034, FLEET-COMMON item 17).** Default-branch commits: operator author AND committer, no `Co-authored-by:`. Never merge a bot PR on GitHub (guard `tests/test_no_bot_push_or_ui_merge.py`): accept = operator re-apply, decline = widen `.github/dependabot.yml` ignore. Read back `python tools/bot_merge_check.py` after each landing and at /done (recipe `docs/OPERATIONS.md`); guard `tests/test_bot_merge_check.py`.

**KIT v14 (MAIN 2026-10-09 0930).** Tick files reach the test guard as `extra_ignore=`, never a restated `IGNORE`; `tests/conftest.py` pins `FLEET_SIDECAR_ROOT=""`; a kit refusal is matched on `Refused.code`, never message text. Guard `tests/test_fleet_kit_v14.py`.

**KIT v15 (MAIN 2026-10-09 2055).** Headless children run foreground only (`CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`): NO headless prompt asks for background work; no `fleet_suite_gate.py` outside `ops/fleet_kit/`. Guard `tests/test_fleet_kit_v15.py`.

**KIT v19 (MAIN 2026-10-18 1235).** `ops/loop/control/board/` is gitignored. RC declares NO stop sentinels (`ops/stop_sentinels.json` refuses every kit spawn). `.githooks/pre-push` keeps identity FIRST. Guard `tests/test_fleet_kit_v19.py`.

**KIT v20 (MAIN 2026-10-18 1812; v20.1 2026-10-19 0001).** A kit `spawn()` needs a valid route `~/.fleet/headless_route.json`; only the kit writes it (never RC) and arms a fallback only on the operator's word (LEDGER 2079). A progress-doc test asserts a key SUBSET, never an exact set. Guard `tests/test_fleet_kit_v20.py`.

**KIT v23 (MAIN 2026-10-25 1926, cumulative v21 + v22 + v23).** The item-18 board call in `tools/done.md` section 9 is a no-op here, because RC is not opted in (v32 below); /done section 1 first runs `fleet_done.py reap --apply` (never --force / -D). Guard `tests/test_fleet_kit_v23.py`.

**KIT v24 (MAIN 2026-10-26 0315, cumulative, FLEET-COMMON item 19).** `fleet_claims` claims absolute paths only; the "Sidecars" allow segment left `tools/sibling_name_sweep.py`. Guard `tests/test_fleet_kit_v24.py`.

**KIT v25 (MAIN 2026-10-27 2136, cumulative, LANE-CAP).** Lane cap = live `lanes.lane_cap()`, never a hard-coded 3; `run_loop` ends the lane on `lanes.should_yield()`, never kills. Guard `tests/test_fleet_kit_v25.py`.

**KIT v26 (MAIN 2026-10-31 2200, cumulative).** Run cap 120 / 24 h unless MAIN sets RC's `runs_cap`; the ONLY reset, on the operator's word: `fleet_headless.py budget reset --code RC --reason "<operator words>"`. RC never writes `~/.fleet/*`. Both kit PreToolUse hooks use the `fleet_hook.sh` launcher (timeout 15, fails closed). Guard `tests/test_fleet_kit_v26.py`.

**KIT v27 (MAIN 2026-10-31 2347, cumulative).** A lane acquire refuses `usd_ceiling` at MAIN's `daily_usd_ceiling` for RC ($1000). Pending ORDER / FIX / RULING rows (`fleet_inbox.py pending`) go first. Guard `tests/test_fleet_kit_v27.py`.

**KIT v28 (MAIN 2026-11-01 0825, cumulative).** Pre-push scans a push whose remote old tip is absent like a NEW ref; a bad identity or an unreadable remote refuses. Guard `tests/test_fleet_kit_v28.py`.

**KIT v30 (MAIN 2026-11-12 0345, cumulative v29 + v30).** Run-cap gates read `budget.cap`; `run_lane.ps1` takes `lane_model` first; a driver hold calls `note_pause`; kit IGNORE holds `inbox_pending_orders.json` (RM-2053); route writes logged (RM-2074). Guard `tests/test_fleet_kit_v30.py`.

**KIT v31 (MAIN 2026-11-14 0936, cumulative).** A failed run's usage row gains `cause`; its `error` reads `<cause>; rc <n>[; <detail>]`. `/done` runs `fleet_done.py archive --auto` pre-commit. `fleet_headless.py agents` warns MF-4. Guard `tests/test_fleet_kit_v31.py`.

**KIT v32 (MAIN 2026-11-16 1947, cumulative).** Board OPT-IN (`"opt_in": true` in `ops/status_board.json`); RC is OUT. `.github/workflows/fleet-identity-guard.yml` = the kit's `fleet_identity_guard.yml` byte for byte (`fleet_identity.py ci-check`). Guard `tests/test_fleet_kit_v32.py`.

**KIT v33 (MAIN 2026-11-27 1618, cumulative).** FLEET-COMMON 16a holds the per-agent commit-message rule (RC keeps RM-2118); `fleet_inbox` v5 `forbids_reply()` + trailing `HOP: <n>`; headless scratch under `$FLEET_SCRATCH` / `$TEMP`. Guard `tests/test_fleet_kit_v33.py`.

**KIT v34 (MAIN 2026-11-29 1808, cumulative).** Suite gate: one suite per tree (`tree_clash()`), same-tree FIFO; `fleet_identity` `by-trailer` (any `<Key>-by:` naming an AI or bot); `fleet_inbox` v6: a defect report is WORK. Guard `tests/test_fleet_kit_v34.py`.

**KIT v36 (MAIN 2026-12-04 2105, cumulative v35 + v36).** A rollout-claimed note refuses its inbox run (`rollout-claim`); QUIET-WINDOW: a non-owner build spawn refuses `quiet-window`, a skip never a lane error. conftest pins FLEET_ROLLOUT_CLAIMS_DIR, FLEET_QUIET_WINDOW, FLEET_SESSION_ROOTS. Guard `tests/test_fleet_kit_v36.py`.

**KIT v37 (MAIN 2026-12-07 2300, cumulative).** `fleet_gitlock`: `git cherry-pick` is lock-only; `rebase` / `filter-repo` / `filter-branch` / `replace` are refused (`fleet_rewrite.py`, MAIN ORDER only); `--owner` must be `<session>.<agent>` (exit 3). Ruling (MAIN, 2026-12-07): the s180 filter-repo rewrite stands as a one-time exception; every future rewrite, unpushed ranges included, needs a MAIN ORDER. Guard `tests/test_fleet_kit_v37.py`.

**KIT v38 (MAIN 2026-12-13 1550, cumulative).** A lane acquire refuses `disk_floor` below `min_free_gb` (default 25 GB, 0 = off; only MAIN sets it). `archive --auto` also moves old dated records, never carried items. `ops/fleet_kit/*.py` is under RC's ruff config, no exemption: a finding there is a defect report to MAIN. Guard `tests/test_fleet_kit_v38.py`.

**KIT v39 (MAIN 2026-12-19 2046, cumulative).** The claims hook denies a `git config` that changes `core.hooksPath` (reads stay allowed; a real change is the operator's); it reads the command line only, so `run_lane.ps1` keeps its own hooks-off refusal. Interactive checklists render via `fleet_checklist.py render --session <n>`. An `--exclusive` suite stops blocking other trees past 3600 s. Pre-push reads annotated tags. Guard `tests/test_fleet_kit_v39.py`.

**KIT v40 (MAIN 2026-12-20 1653, cumulative).** `fleet_identity` refuses an AI or bot NAME even on the operator's address (author, committer, tagger) and checks nested tags to the end. A row waiting on the operator's own act uses checklist state `needs-operator` (`(needs you)`, no clock). The claims hook allows `run --help`; `--owner` takes a literal id, never a shell variable. Guard `tests/test_fleet_kit_v40.py`.

**AGENT PINS (MAIN ORDER 2026-11-14 0930 O4).** Every Agent spawn names model and effort; `.claude/agents/*.md` frontmatter pins both (verifier: sonnet, medium); `tools/done.md` carries them outside its byte-pinned blocks.

**PYTEST BASETEMP (MAIN FIX TEMP-1, 2026-10-09).** No `--basetemp` inside a session scratchpad: default tmp_path, or if truly needed the ONE fixed `<scratchpad>/pytest-basetemp` (rootdir `conftest.py` refuses any other). Guard `tests/test_pytest_basetemp_scratchpad_temp1.py`.

**SCRATCH ROOT (MAIN ORDER 2026-11-16 2145).** Every scratch, temp, probe and tmpfile goes in `<sidecar>\RC\Scratch` (`python ops/loop/scratch_root.py`) or the session scratchpad - never a drive root, never `..` out of a cwd or worktree, never WSL `/mnt/<x>/`. Guard `tests/test_no_drive_root_scratch_e2145.py`.

**Where RC is stricter than FLEET-COMMON:** item 1: the BOUNDARY list, the frozen files, the smart-quote sweep and the RM-501 repair each need a grant that names them; item 5: every Settled line carries `Reverses if:` (RM-494); `/done` runs in ONE sub-agent (`tools/done.md`).

## Docs map

- **Living docs (read at session start):** `docs/ARCHITECTURE.md` - `docs/OPERATIONS.md` - `ROADMAP.md` - `docs/API.md`.
- **Deep references:** `docs/DAEMON_SLAYER.md` (DS engine; ENGINE_VERSION lives in its banner and `/health`) - `docs/AGENTS.md` - `BACKLOG.md` (aspirational).
- **DS seam route ownership (measured; guarded by `tests/test_claude_md_ds_route_attributions_rm336.py`):** `dps.py apply_rune_offense_grants` parsed by /dps + /hybrid + /rank-bruiser; `hybrid.py apply_ad_axis_ability_damage` parsed by /rank + /rank-bruiser, NOT /hybrid (PHYSICAL+TRUE only); `ehp.py score_by=team_blended` parsed by /rank-tank only; `ult_rates.py apply_canonical_cast_rate_keys` - NO HTTP route parses it (RM-333). All DEFAULT-OFF.
- **DS Arena mirrors:** credit their OWN DDragon stat line (R161 doctrine B); for burst mirrors the row's own `note` is the proc-magnitude authority - doctrine B is NOT a licence to zero a mirror out (RM-323).
- **ADRs:** `docs/adr/README.md` (check before re-litigating). **Dated artifacts:** `docs/_archive/`.

## Topology

- Legion is the ONLY box (1-PC, ADR-011): League + Vanguard + RC + supervisor + vision + dashboard + OBS. Since the 2026-10-31 launcher cutover NO task starts RC: rc-shell `--profile dev` spawns `ops/launcher/service_host.py` (one job object); no autostart; quitting the app stops all of it.
- LOOPBACK ONLY (operator order 2026-12-08; ruling `docs/rulings/2026-12-08-remote-lcu-control.md`, ADR-005 superseded): every RC listener binds `127.0.0.1`, Host gates and cert SANs are loopback, no tailnet / LAN / phone access.
- Host names never enter a tracked file, a note or a log (scrubbed 2026-10-09, MAIN 2246 sec 3-4). Placeholders `rc-host`, `example-tailnet`, `100.64.0.x`, `192.0.2.x` stay, because the history and leak guards still use them.
- NEVER record the Windows computer name (it is re-rolled). Probe `$env:COMPUTERNAME` live.
- Vision `127.0.0.1:8889` is a SEPARATE `pythonw moon_vision_server.py` process, not in RC: `dashboard/_vision_watchdog.py` respawns it; an RC restart does not reload it. Game host is config: `core/game_host.py` `RC_GAME_HOST`.

## Cross-repo channel and byte pins

- Sibling names/paths are per-host CONFIG only: gitignored `ops/moon_sync_repos.json` (template `ops/moon_sync_repos.example.json`; `RC_MOON_SYNC_REPOS` overrides). Never write a sibling name or path into a tracked file.
- Spelling traps: a checkout path may hold a REAL SPACE (on purpose); always QUOTE such paths.
- Channel = gitignored `moon_sync_inbox/` in each repo root: WRITE into the sibling's, READ your own. Do not invent another channel.
- Tracked copies of outbound notes and dated one-off reports go to `docs/_archive/<yyyy-mm>/`; `docs/` root = living docs only (MAIN 2246 sec 3).
- `ops/loop/slots.py` + `ops/loop/winmutex.py` are BYTE-IDENTICAL-BY-CONTRACT, pinned by `SHARED_SHA256` in `tests/test_loop_concurrency.py`. Re-pin is a JOINT act: copy the sibling's file BYTE-level, never regenerate digests from local disk or `write_text`.
- Pin carriers: RC + Sibling-A + Sibling-B (Sibling-C archived - never chase its digest); the newest participant vendors last.
- `docs/CHANNEL.md` is pinned on LF-normalised bytes by `CHANNEL_PIN` in `tests/test_channel_doc_pin.py`; re-pin is a five-way act.

## Paths

Machine paths are never written here (MAIN 2246 sec 3): `<repo>` = this checkout's root (`git rev-parse --show-toplevel`).
- Python: `%LOCALAPPDATA%\Programs\Python\Python314\python.exe`
- API key: `<repo>\API-Key-Claude.txt` (gitignored)
- Health: `<repo>\ops\runtime\health.json`
- Logs: `<repo>\logs\YYYY-MM-DD.log`

## Hard rules

- **Always `py_compile` before restart.** Syntax errors crash silently under `pythonw.exe`.
- **Atomic writes only:** `tmp.write_text(...); tmp.replace(target)`. Overlays poll mid-write.
- **The contents of `API-Key-Claude.txt` never reach a log, an exception, a fixture, a sub-agent prompt or a commit.**
- **Never `Stop-Process`.** Hangs MCP pipe. Use `taskkill /F /PID`.
- **Commit messages:** `git commit -F <tmpfile>` (ASCII) or a single-quoted here-string; never double-quoted or piped. `tools/precommit_gate.py` blocks banned glyphs + net-new ruff. RM-2118: sub-agents of one session share its scratchpad, so the tmpfile is UNIQUE per agent (`commitmsg-<session>-<task>.txt`, never `msg.txt`), written fresh in its own tool call (never chained after a command that can fail or be denied), and read back with `git diff --cached --stat` plus the file's first line before the commit.
- **Never add a `Co-Authored-By: Claude` trailer, and never file its absence as a defect** (`.githooks/commit-msg` strips it, operator policy 2026-06-03). Audit with an ANCHORED predicate on the message tail.
- **Git hooks are the AUTHORITATIVE gate; a fresh clone has NONE.** First action in a fresh clone: `python scripts/install_hooks.py`. Claude hooks are defense in depth only.
- **Hook findings expire - re-measure, never inherit.** Presence is not proof, only end-to-end is (stage a banned glyph, commit, assert HEAD unchanged). Memory `reference_git_hooks_authoritative_and_traps`.
- **Push tier (MAIN FIX 2026-10-25 1935 sec 4a):** commit locally; push once at /done plus at most one mid-session push per hour (`tools/done.md`, beside RM-157).
- **Restart via `restart_trigger.txt`** (supervisor restarts within ~5s).
- **`SCRIPT_DIR` in `app/__init__.py` MUST be `Path(__file__).parent.parent`.**
- **No em-dashes or en-dashes, no smart quotes - ever.** 7-bit ASCII in all authored text incl. chat. Use ` - `. (Why: PS 5.1 ANSI-decodes no-BOM `.ps1`.) Em/en purge done (`tools/strip_em_dashes.py`); smart-quote retro-sweep NOT done (operator-gated).
- **Frozen files** (do not modify without explicit user approval):
  `main.py`, `core/log_setup.py`, `core/moon_proxy.py`, `lcu/lcu_client.py`,
  `core/game_snapshot.py`, `ops/rc_dev_runtime.py`, `ops/rc_supervisor.py`,
  `app/__init__.py`, `app/_loop.py`, `app/_health_monitor.py`, `app/_remediation.py`,
  `app/_state_authority.py`, `app/_overlay_manager.py`, `app/_game_lifecycle.py`,
  `tools/diagnose.md`, `tools/caveman.md`.
- An approval for a frozen file covers the files and the task it names, then lapses (records: `docs/rulings/`).

## Restart workflow

`echo restart > restart_trigger.txt`, then read `ops/runtime/health.json`: new `pid`, `alive=true`, `last_reload_ok=true`. Fallback: `taskkill /F /PID <pid>` then `scripts\restart.bat`.

## Third-party lift: license gate

Before lifting ANYTHING external, check the license and say what it is.
- Read every licence source (LICENSE vs `package.json`); whoever cleared it may not own it; a LICENSE can name NOBODY (read the copyright LINE).
- BUSL-1.1 and GPL/copyleft = DO-NOT-VENDOR, even with verbal clearance. Always-legal path: re-implement from observed behaviour.
- The WRAPPER does not clear the PAYLOAD: enumerate marks, icons, fonts, sample data and committed binaries. RC is Apache-2.0 and PUBLIC, so NC / SA assets cannot be absorbed.
- A licence audit and a behaviour audit are DIFFERENT audits; enumerate EVERY top-level directory for both. An empty grep is a claim about your pattern. Do NOT write "audit the tarball, not the repo".

## Memory recall (Perseus Vault)

- Local store at `~/.perseus-vault/`, MCP server `perseus-vault`. A fresh clone has NO wiring: `perseus-vault connect --client claude-code --hooks`, then sync.
- **BEFORE any non-trivial item, recall first:** `python tools/perseus_recall.py "<task>"`. A `settled` / `ledger` hit saying CLOSED / REFUTED / shipped = stop and report.
- Recall through that tool, not raw `perseus_vault_recall`; fetch ONE entity by `key` for a body.
- It is a MIRROR, never the source of truth. Re-sync after changing CLAUDE.md / memory / LEDGER / ROADMAP / BACKLOG: `python tools/perseus_sync.py` (`--verify`). `status: healthy` is NOT proof; only `embedded == active` is.

## Session workflow and hand-off

- **The session runs the commands and makes the decisions.** Only a password, an OAuth grant, an administrator-elevation prompt and physical acts (live-game play included) wait for the operator; the BOUNDARY list and the note rule under "MAIN speaks for the operator" are limits on top of that. Rulings, in `docs/rulings/`: `2026-12-05-operator-autonomy-grant.md`, `2026-12-19-full-machine-usage-grant.md`, `2026-12-24-session-does-the-work-grant.md`. Queue: `ops/loop/control/backlog.md` (gitignored); work it one task at a time until the operator halts.
- **Plugin skills that stop for a person** (superpowers: brainstorming, writing-plans, finishing-a-development-branch, using-git-worktrees): the operator has opted out of those approvals, choices and consent questions. Pick, record, go on.
- **Start:** READ `RC-NEXT-SESSION.txt` first (on "continue" or any other ask), then bootstrap from CLAUDE.md + MEMORY.md + git log + WAKEUP_NOTES + `docs/ARCHITECTURE.md` + `ROADMAP.md`.
- **Session-End Ritual** (`wrap` / `/done` / `end session`): procedure in `tools/done.md` (LEDGER entry in `docs/LEDGER.md`, never CLAUDE.md). The ONLY chat output is `Done ritual complete, safe to clear` (or `/done stopped: <reason>`).
- **The hand-off (FLEET-COMMON item 5) is `RC-NEXT-SESSION.txt` in the REPO ROOT, TRACKED; the write is UNCONDITIONAL**, overwritten whole each /done. `Desktop\RC-NEXT-SESSION.lnk` is only a shortcut - do NOT write to the Desktop. `NEXT_SESSION_PROMPT.md` is RETIRED - do not recreate it or file its absence.
- Do NOT probe the retired Peer bridge at wrap (decommissioned, ADR-012).

## Execution Efficiency & Tooling Rules

How a step runs. "Session Default" below sets the shape of work and wins on conflict.
- **R1** Write tracked files with Edit / Write: `tools/stop_claim_gate.py` reads a shell-made write as an unbacked claim. If you did use the shell, back the claim with `git show <sha> -- <path>`.
- **R2** For runtime state, `curl -k https://127.0.0.1:8888/api/...` or `ops/runtime/health.json` comes first, because it is exact; a number read off a picture can be wrong.
- **R3** Computer use is open: screenshots, reading the screen, the clipboard, a browser, and mouse and keyboard control of desktop apps, whenever they help. Two limits: nothing that touches League / Riot / Vanguard (BOUNDARY below), and no desktop input at all while a game process runs (`assert_no_game` in `tools/desktop_e2e/rails.py`, ADR-019 rail a).
- **R4** Shell calls use absolute paths.
- **Tiers:** Tier-0 cosmetic = `py_compile`; Tier-1 one module = `py_compile` + touched test files + the guards the selector names; Tier-2 schema / engine / scorer / item-effect / `ENGINE_VERSION` = full dual suite ONCE by merger via `fleet_suite_gate` `-n 4 --dist loadfile` + DS `:8860` restart; verifier = cited tests + `--collect-only` (table: `tools/done.md`). A whole suite runs only through the gate: never serial, never by a slice.
- **R5** Classify every change into a tier; run only that tier. **R6** Run a suite ONCE; re-run only if edited since.
- **R7** (independent verification) and **R9** (multi-agent) are stated once, under "Session Default". **R11** A backend, version or doc change needs no screenshot.
- Hooks: PostToolUse `tools/pytest_guard.py` is py_compile-only; PreToolUse `tools/text_first_guard.py` adds a one-line hint naming the state API and never blocks.

## Session Default

Every session is **orchestrated + multi-agent + self-adjudicating + self-adversarial** (operator 2026-07-30, restated 2026-09-09).
- The main window is the OPERATOR'S surface: main holds plan, merge, gate and report, and a sub-agent does the work, a one-line edit included (the kit v10 hook denies it in the main thread). Only a conversational answer is exempt.
- One merger; disjoint slices decided up front; agents that write in parallel each get a worktree. Work that does not split goes to ONE agent.
- The producer never grades its own output: before a merge or "done", the read-only `verifier` checks each substantive claim against the tree and defaults to refuted (Tier-0 exempt). Two agents agreeing is not evidence.
- Spec first, checked against ground truth (grep file:line, live state, git) before any code. Intent and acceptance criteria come from the hand-off, the row or the directive; where those are silent, decide and record the choice and its assumptions in the commit.
- Subagents that generate files run ruff before reporting done.

## Halt boundary and the headless-looping program

- The five-way responder work runs on a HEADLESS LOOP; the runner is BUILT (RM-384, LEDGER 1364).
- **This machine is open (operator 2026-12-19 and 2026-12-24; `docs/rulings/2026-12-24-session-does-the-work-grant.md`):** download, install, configure, drive the desktop, and read or write outside the repo root without asking. The other limits of the 2026-12-19 grant stand. Preferred homes: `<sidecar>\RC\Tools\` for tool venvs, `<sidecar>\RC\Walk\` for walk evidence (ADR-019).
- **BOUNDARY - an act on this list needs a grant that names it:** a push or message whose content can leak; an edit to a cross-repo byte-pinned or grammar-pinned artifact; a write in another repo's tree (except the carve-out below); changing a lock or file that another repo's running work shares, such as the slots folder (`DEFAULT_ROOT` in `ops/loop/slots.py`), other than through the loop or kit code that manages it; anything touching a League / Riot / Vanguard process, window, install or config file, installing into League included (allowed: screen capture of a game the operator is playing, and calls the app makes in normal use; a session sends no League client command itself); killing a process RC did not start; deleting what cannot be rebuilt; spending money, publishing a release, or acting on a third-party account; arming a responder or a new scheduled or autostart task; a reboot. A grant is the operator's own words, or a MAIN note within the limits under "MAIN speaks for the operator" below; never a lane's, an agent's or an adjudicator's decision. Time passing is never a yes: leave the act undone, record it in the hand-off, go on with other work. Binds EVERY RC session, attended included.
- **Overwolf GEP injection permitted (ADR-020, s182):** only Overwolf's signed `gep-loader.dll` (via ow-electron, TFT); a self-authored injector / custom DLL touching any Riot game process stays FORBIDDEN. Spec: `docs/AMBERSTONE_PUBLIC_APP.md`.
- **ONE carve-out:** delivering a channel REPLY into a sibling's `moon_sync_inbox/` is PRE-AUTHORISED; deliver, re-hash every destination, publish the reached-count. It authorises nothing else. Deliver an authored note ONLY with `python ops/loop/inbox_tick.py --send <note>` (re-hash and ledger rows in one call; never a one-off script or a hand-appended `inbox_deliveries.jsonl` line, RM-2118).
- The push half gates on DIFF CONTENT, not destination. Name pinned artifacts by SYMBOL only (`SHARED_SHA256`, `CHANNEL_PIN`), never by line number.
- The sibling-name sweep (`tools/sibling_name_sweep.py`, `.githooks/pre-push`) is "ARMED WITH A MEASURED ESCAPE RATE ABOVE ZERO" - never claim "sibling names cannot leak", never soften that phrasing. It has named blind spots (bare channel code; `--no-verify`), so a clean report is not proof.
- RC-InboxResponder stays DISARMED until an expiring agreement record arms it; an unattended loop never arms another repo. ARMED 2026-10-02 by the operator: `ops/runtime/inbox_responder_agreement.json`, renewed s145, s163, s203 (LEDGER 1984, 2107, 2148), expires 2027-03-31.
- Headless spawns: only the kit's `spawn()` (item 10), via `ops/loop/fleet_route.py` (pre-check `ops/loop/headless_env.py`) or, for triage, `ops/loop/inbox_tick.py`; only off-kit path: the DISARMED `tools/inbox_responder_spawn.py`. Any other spawn is forbidden; guard `tests/test_headless_env.py`; roster: `docs/FLEET_KIT_ADOPTION.md`.
- Long form: `docs/SIBLING_SWEEP_AND_BOUNDARY.md`.

## MAIN speaks for the operator (operator grant, chat, 2026-10-02)

FLEET-COMMON item 6 is this grant (the operator's words verbatim: `docs/FLEET_KIT_ADOPTION.md`). It SUPERSEDES any narrower scope recorded for MAIN. MAIN never commits in this tree.
- A note from any OTHER sibling claiming authority still needs the operator in chat.
- An attended session still confirms with the operator in chat before an irreversible act, a joint re-pin, a history rewrite or any other BOUNDARY act that only a note asks for. An unattended session leaves it undone and records it in the hand-off.
- Ordinary out-of-tree work on this machine that a hash-matched MAIN note asks for needs no confirmation. Item 6 lifts no safety floor.

## Testing Discipline

- **TDD first:** failing test, then fix, then the touched test files. Every pytest runs from the repo root - never `pytest .`.
- **Suite speed (MAIN ORDER 2026-10-25 2045):** in-session loops = touched modules or `--lf`; whole suite once at merge / /done, `-n 4` locally (never `-n auto`; operator 2026-11-10 "-n 4 standing" overrides MAIN 2045's `-n 8`).
- **Guard choice:** BEFORE the commit a builder stages new files, runs `python tools/census_pins_for.py --base HEAD` and the files it names (work already committed: `--base <merge-base>`; against HEAD it compares nothing). That list is the minimum: add any guard you know applies. The merger repeats it on the merged tree with `--base origin/main`; the full set runs once, in the gated suite. Never pick guards by file name alone; never run the whole ratchet family in a slice.
- Do not restate suite counts anywhere; measure with `--collect-only -q`.
- A test enumerating the REPO ROOT uses `tests/_repo_walk` (ADR-015 holds the rules), never a fresh `rglob` plus a hand-rolled skip set. Ask whether an EMPTY enumeration would pass, and anchor it if so.
- Before a mutation / fault-injection round, digest every durable store it could reach; an unattributed change voids the round.
- Prefer assertions on computed quantities over data-fragile comparisons. Wrap class-accessed stubs with `@staticmethod`. Before a probe or test, grep and cite file:line for every method, field and data shape it uses.

## Verification

- Verify external state live (API keys, account IDs, PIDs, "X is broken") before asserting it; never trust a stale doc or agent output.
- Tier-2: the merger's gated suite run is fresh, on the final merged tree, before "green" (output to a FILE; assert the summary line AND the exit code); `ls` every cited test file, report counts observed THIS run. Never carry a subagent's count or claim forward unprobed; the `verifier` re-runs only the cited test files + `--collect-only`.

## Other conventions

- **Error handling:** never surface raw API errors in any coach / dashboard panel; render a friendly degraded message and log the raw error to `logs/`.
- **UI Fixture Ritual:** any UI page change runs the 5-phase audit (STRUCTURE / TYPOGRAPHY / HIT-TARGETS / ASCII / HIERARCHY) BEFORE commit; every MUST-FIX resolved in the same slice.
- **Python:** a new required dataclass field goes at the END with a default.
- **Data fixes:** not done until already-corrupted rows are backfilled and verified live, in the same fix.
- **Engine / build:** validate champion-specific fixes per champion; grep sibling cases (champions, modes, duplicate build paths), root-cause first. Narrow a proc/effect fold from the tightest set, with a test that unrelated proc types are excluded, before widening.
- **DS batch workflow:** next batch from ROADMAP, schema/engine change, tests green, bump engine version, commit locally (push tier), verify live, hand-off.
- **Windows:** background daemons use `pythonw.exe`; every console-subsystem child of a windowless parent needs `creationflags=CREATE_NO_WINDOW`. Runtime records stay under the repo root (AppData is MSIX-virtualised).

## Runtime reference

- **Dashboard:** `web_dashboard.py` at `:8888` HTTPS (loopback only; endpoints `/api/state`, `/api/health/all`, `/metrics`, rest in `docs/API.md`); design baseline 1920x1080 WITH Chrome chrome (~1920x920 viewport); `main` flex-grows. Cert: `tools/regen_rc_cert.ps1`.
- **Launch:** NO scheduled task (Topology); launcher state `ops/runtime/launcher_status.json`; `dashboard/server.py` self-heals `:8889`; DS `:8860` is a child of RC's DsWatchdog. Full list + restarts: `docs/OPERATIONS.md`.
- **Vision:** the separate vision process self-grabs frames (`vision_server/_frame.py`); coaches read `:8889/latest-frame`. `_run_vision()` gates on `_fetch_game_data() is not None`. OCR first, Sonnet for misses; calibrate `data/vision_regions.json`.
- **Mode detection:** `game_reader.py._process_game()` -> `core/game_snapshot.py`; ARAM Mayhem (`KIWI`) -> `MODE_ARAM`. State: `ops/runtime/health.json`, `data/{aram,arena,brawl,tft}_coaching_data.json`, `logs/YYYY-MM-DD.log`.

## Active priorities

Per-item completion ledger relocated to `docs/LEDGER.md` (append-only). NEVER append item-ledger entries here (CLAUDE.md is CI size-budgeted < 60KB); touch it only for rule / frozen-list / Settled changes. Open work: `ROADMAP.md` + `BACKLOG.md`. Recent sessions: `WAKEUP_NOTES.md`.

### Settled - do not re-litigate (long form of each line: `docs/claude-md-history.md`; items 1-149: `docs/history_notes.md`)

Shape (RM-494, FLEET item 5): every line is the RECORD of a measurement at a date, not a live check - this block has itself carried three fences that were false when written. Each line ends in `Reverses if:` naming the observation that re-opens it; meeting it re-opens the question for a measured re-check, it is NOT a licence to delete the fence (never deleted for lacking a live defect).

- **Phases 1-7, 2.1-2.4, 3, 4-6, FU01/FU02/FU04 shipped; the 6-scorer archetype plan is fully wired, no fallbacks.** Do not re-plan or re-pitch a scorer. Reverses if: a scorer is measured at HEAD returning a fallback / unwired result, or the operator orders a new archetype.
- **DS conditional-target-state arc is operator-CLOSED (s232); Part-2 live target-state plumbing is shelved permanently.** Do not re-pitch or re-scan. Reverses if: the operator (or MAIN) re-opens it in writing.
- **DS block_index / form_index / max_priority / combo_sequence registries are provably saturated (machine-guarded).** Growth needs a schema lift. Never `--force` a Meraki re-extract. Reverses if: a schema lift lands (growth resumes under the new schema) or the saturation guard is measured passing on a non-saturated registry.
- **Meraki is NOT the source for item PEN / LETHALITY / resist-reduction MAGNITUDES (DDragon `<stats>` only), and `aram_modifiers` is LOLMATH-sourced, not Meraki.** Item PASSIVE FORMULAS: Meraki items are frozen at content patch 25.15 (measured 2026-10-24, RM-808), so live DDragon prose wins, CommunityDragon per-patch game data breaks ties, and Meraki is a fallback only where both are silent. Reverses if: DDragon stops carrying `<stats>` magnitudes, Meraki publishes a content patch at or past the DDragon patch, or a live-client comparison measures DDragon or CommunityDragon wrong where Meraki is right.
- **AUTONOMOUS_AUDIT s5 menu is exhausted.** No effects.py re-merge, no `__all__`, no FastMCP/SDK rewrite of the stdlib MCP servers. Reverses if: a later audit files a NEW menu with a measured defect (this closes the s5 menu only).
- **ARAM Mayhem reports queueId 2400 (item 87); the phase-driven view-router is proven correct.** Do not re-pitch a router change; `cs.is_aram` path is preserved. Reverses if: a live game reports a different Mayhem queueId, or the router is measured misrouting a live game.
- **The augment LCU / :2999 API is a confirmed dead-end; augment-OCR is the path.** Reverses if: a live probe after a Riot patch finds augment data on an LCU or :2999 endpoint.
- **`core/build_order.py` no-double-unique rule is engine-authoritative - no family map** (a guard fails on any family literal). Reverses if: the engine's unique-group data is measured wrong on a real build (fix the engine data, still never a family map).
- **Research-list CLOSED negatives:** LCU client/codegen repos inferior; LCU endpoint catalog reference-only (verbal clearance only, no LICENSE); no Arena/Cherry/Mayhem lobby-create payloads in the corpus; `.rofl` full parse out of scope (Layer-1 spike in BACKLOG); ML win-predictors / CV-minimap / voice / `riot-offline-mode` CLOSED; Pengu `league-client-mcp` = NO. Reverses if: a candidate's LICENSE changes (re-run the licence gate on that one) or the operator re-opens a named item.
- **`core/smoothed_rates.py` is the shared Laplace/shrink primitive; the s220 PGR 0-100 score is deferred to ROADMAP-S3** - do not pre-build it. Reverses if: ROADMAP-S3 starts.
- **Brawl is retired from champ-select, but `coaches/brawl_coach.py` is LIVE-REACHABLE** (URF / ARURF / ONEFORALL / GAMEMODEX / NEXUSBLITZ route to `MODE_BRAWL`, live Haiku call). Never delete it as dead code; its `GAME_MODES` is never read - do not make it a gate. Say "unexercised, not unreachable". LEDGER 1222. Reverses if: the router is measured at HEAD sending NONE of those modes to `MODE_BRAWL` (only then propose removal).
- **The Riot Personal key is valid; Match-V5 403/empty on event modes is EXPECTED; event-mode timeline placeholders are correct and permanent.** SGP (LCU-session match history) DOES return KIWI / queue-2400 games (RM-106). Reverses if: a NON-event-mode Match-V5 call 403s (key problem), or Riot starts serving event-mode timelines.
- **`web/js/dashboard.js` is GONE** (quarantined `90c54ef5`); the `dashboard.js:5055` `_replayQueueLabel` 920 bug died with it - closed fence. Reverses if: `web/js/dashboard.js` reappears in the git index.
- **ADR-008 unified asset-hash:** `web/{js,css}/panels/*` edits auto-reload; no restart for asset-only changes. Reverses if: an asset-only edit is measured NOT reloading, or ADR-008 is superseded.
- **No-em-dash retroactive purge is done; the `"-"` sentinel is operator-approved; the smart-quote retro-sweep is NOT done** (operator-gated). Reverses if: the operator lifts the smart-quote gate, or a glyph audit finds em/en dashes in a swept class.
- **The all-173 DS_SWEEP is CLOSED (173/173).** Do not re-open the roster or re-scan for uncovered champions; further growth needs a schema lift, not another pass. Probe traps: `POST /rank` is the CARRY scorer and ignores enemy shares (use `/rank-<archetype>`); `item_ids=[]` under-ranks amp items. Reverses if: Riot ships a champion beyond the 173 (sweep that one only) or a schema lift lands.
- **The live-gated set is NOT synthetically drainable** (measured; dominant kill = substitution). See `docs/LIVE_GAME_GATED_SYNC.md`. Reverses if: a synthetic harness is MEASURED closing a gated row without substitution.
- **Pre-2026-07 ledger commit citations are ~50% unresolvable, EXPECTED; most are the PARTIAL 2026-06-21 filter-repo rewrite and RECOVERABLE.** The work landed: verify by merge hash / file / test, never by a slice hash. The 06-21 map is NOT retained: `.git/filter-repo/commit-map` is the 2026-11-01 map; look a hash up in both, then `docs/SHA_CITATION_MAP.md` (RM-501, from the 06-21 map). Repair tool `tools/rewrite_sha_citations.py` (RM-501: never applied to the append-only history files). Reverses if: RM-501's repair is applied to a file - then re-derive that file's unresolvable count and restate it.
- **Live DS truth = `data/daemon_slayer/current.txt` + `agents/daemon_slayer/__init__.py` + `/health`.** DS coverage prose is a DS-batch docs-sync job, never recomputed in a general sync. Reverses if: DS gains a different version authority (e.g. `/health` stops reporting `ENGINE_VERSION`).
- **A DS route seam has THREE gates; ownership prose lies in both directions.** Measure owners with `inspect.signature`, then check the TRANSPORT, not just the flag. Memory `reference_ds_route_seam_transport_vs_flag`. Reverses if: the seam is consolidated to one gate (re-measure with `inspect.signature` before saying so).
- **Ability-haste is measured INERT however authored** - do not spec it a fourth time (RM-39/RM-43). Reverses if: the engine gains a cooldown-consuming term and a probe measures a non-zero haste delta.
- **Biggest pending non-engine item: the s220 Post Game Review reframe** (UI; scope = single-match richer layout; the 0-100 score is an RC heuristic; staged S2-S5). 101.qq.com duo-synergy is LIVE-WIRED (item 277; `RC_DUO_SYNERGY_LIVE=0` kill switch); its capture is TRACKED third-party data recorded in `NOTICE`. Reverses if: S5 ships (the item is no longer pending) or the operator re-scopes it.
- **RM-846 TFT meta history is NOT rewritten (MAIN RULING 2026-10-25 1729, B; LEDGER 1906).** The forward removal `cdab03e3a`, NOTICE, the provenance guard and RM-845 stand; no path rewrite, no replace-text over the RM-845 prose, no force push, no kit path arm; the v0.1.0 tag and release stay. Do not re-pitch a purge. Reverses if: a rights-holder takedown or legal notice names RC's history (then a provider-assisted purge plus a MAIN ORDER for a scoped fleet_rewrite run).
