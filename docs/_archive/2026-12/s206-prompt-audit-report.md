# Prompt audit, RC project - Claude Code configuration

Archived 2026-12-24 (session 206). The text below is as written during the session, except this paragraph. Originals and the full diff: `<sidecar>\RC\Backup\s206-prompt-audit-2026-12-24\` (outside git). The note to MAIN was sent at the end of the session, reached 1/1; its copy is `_outbound_2026-12-24-0055-from-RC-FIX-to-MAIN-shared-block-machine-use-and-wording.md` in this folder. The commits named here went out with the session's /done push.

Status: complete. Part B covers the commands and the prompt files they point to; its edits belong to the second agent and are not repeated here.
Part A covers CLAUDE.md, docs/AGENTS.md, the verifier, memory, `~/.claude`, the text-first hook and the plugins; its edits are applied.

## Assumptions

- Target model: `claude-opus-5-6`, the model this session runs on.
- Scope: configuration that loads in this project. Group 4 (request-building code) does not apply.
- Git history was not used as evidence: the guide's safety pre-check on `git config` matched
  `extensions.worktreeconfig`, so provenance ("who added this line, when") is not claimed anywhere below.
- `.claude/commands/*.md` and `tools/*.md` were byte-identical (23 of 23) when read. Line numbers below hold for both.
- .env files, credential files, private keys, and a coding agent's settings and MCP files are outside this audit, so a prompt or model ID kept in one may not have been checked.
- This audit did not run your code or prompts, so it has not measured what any change does on your project. Test each change before you rely on it.

## Counts

One row or bullet is one entry; one entry can cover several places.

- Part A: 17 high confidence, 8 medium, 7 flag-only notes (one of them, `docs/AGENTS.md`, records that nothing was found).
- Part B: B1 contradictions 20, B2 stale facts 20, B3 retired machinery 4 (all high); B4 prompt shape 11, B5 computer use 3 (medium).
- By group in the guide: Group 2 (brittle configuration: stale facts, contradictions, approval rules) holds B1, B2, B3 and A1-A6, A8-A17, A22, A25. Group 1 (dated prompt text) holds B4, B5, A7, A18-A21, A23, A24. Groups 3 and 4 (tool descriptions, request code) are outside this scope.
- Memory: 598 files, of which 44 were edited and 17 retired to `_retired/`. None was deleted.

# PART B - commands (owner: the second agent)

Confidence is about the finding, not the size of the edit. "Checked" says what was looked at on disk.

## B0. The four that matter most

1. The command files contradict later operator rulings that already grant more freedom.
   `docs/rulings/2026-12-19-full-machine-usage-grant.md` grants installs, full CPU / RAM / disk and app restarts anywhere on this machine;
   `docs/rulings/2026-12-05-operator-autonomy-grant.md` says act, never ask. The docs still say halt, flag or "your call".
2. The shared SUBAGENT-FIRST block (all 23 files) tells a dispatched agent to "interview the loop director (or the operator)" and to spawn a spec agent first.
   That contradicts FLEET-COMMON item 1 (ACT, DON'T ASK), and its item 5 "may inline" is cancelled four lines later by the DISPATCH block.
3. Line-number citations of code are wrong almost everywhere, and lanes are told to rely on them (table in B2).
4. Two commands describe systems that no longer exist: `orchestrated-run` (Gemini director, AHK bridge) and the Desktop hand-off in `headless-upgrade`.

## B1. Contradictions with current rules (high confidence)

| Where | Text now | Truth on disk | Action |
|---|---|---|---|
| all 23 files, SUBAGENT-FIRST items 1, 2, 5 | plan agent first; "interview the loop director (or the operator)"; "trivial edits may inline" | FLEET item 1; DISPATCH item 2 in the same file | rewrite the block: intent and acceptance come from the invocation arguments, the hand-off and the row; act on them. Delete item 5. Check pins in `tests/test_skill_dispatch_v10.py` first |
| headless-upgrade:336 | "use the trailer the harness footer supplies" | :75 of the same file, FLEET 17, `.githooks/commit-msg`: no trailer | remove the line |
| headless-upgrade:75, directed:117 | "heredoc message" | CLAUDE.md: `git commit -F <unique tmpfile>` through `fleet_gitlock.py` | replace |
| headless-upgrade:220, directed:257 | sync "CLAUDE.md item N+1" | CLAUDE.md "NEVER append item-ledger entries here"; ledger is `docs/LEDGER.md` | replace with `docs/LEDGER.md` |
| headless-upgrade:30,47,48,77,219,263,267,273-290,323,344,362,363; directed:82,256,288 | Desktop synopsis and `RC RC Continue - N.txt` | hand-off is the tracked `RC-NEXT-SESSION.txt`; progress is `ops/loop/control/progress/<task>.json` (FLEET 12) | replace both; drop the Desktop files |
| headless-upgrade:321, directed:263-264 | `/done` does bridge liveness, lessons drain, banner | bridge decommissioned (ADR-012); /done prints one line | remove those parts |
| headless-upgrade:348-365, directed:277-290, headless-ds:242-257, headless-queue:298-315, headless-repo:339-357, headless-true-audit:364-381, headless-uiux:274-287, headless-research:164-176, live-gated-drain:123-134, sync-all-md:175-198 | multi-line final banners printed to chat, some space-aligned | FLEET 2 (quiet) and 19 (no aligned columns); a headless run's text is read by nobody | keep the FIELDS, move them into the LEDGER entry / progress file; chat output is one result line. `test_lane_doc_sections*.py` pins section headings: read it first |
| headless-upgrade:84 | screenshot the Chrome dashboard | directed:125-130 of the sister file: Chrome surface retired 2026-06-27; the UI is rc-shell | rewrite to rc-shell / the desktop harness (ADR-019) |
| headless-upgrade:46,222; directed:80-81,259 | `remove --force`, `branch -D` in routine cleanup | done.md:162 and CLAUDE.md kit v23: never `--force`, never `-D` | replace with `fleet_done.py reap --apply` |
| headless-ds:158; headless-upgrade:130,156,189; directed:163-165,236-243 | Meraki is the source of truth | CLAUDE.md Settled (RM-808): Meraki items frozen at 25.15; DDragon prose, then CommunityDragon, then Meraki; `aram_modifiers` is LOLMATH | replace. test-first-autopilot:32-39 and ship-batch:72 have the same drift, milder |
| headless-queue:151 | `RM-[0-9]{2,3}` finds the next id | ids are four digits (highest real one RM-2328; an RM-3801 string also exists in a doc, so take the registry, not a max over prose) | `RM-[0-9]+` over `docs/DS_SWEEP_TRACKER.md` only |
| headless-queue:218 vs :222-232 | "do not wait for CI, do not trigger a run" vs steps that do both | self-contradiction | keep one: read CI after the push, fix red |
| headless-queue:196-216 | push main every cycle with a full suite | CLAUDE.md push tier; `done.md:61` push = impact slice; lanes commit locally | rewrite to: commit on the lane branch, the merger pushes |
| headless-queue:140,146,148 | same guard called missing, guarded and UNGUARDED | self-contradiction | state what the test on disk does, once |
| headless-uiux:220 | frozen list has 15 entries | 16 in CLAUDE.md; headless-repo and true-audit say 16 | drop the count |
| headless-repo:104, headless-research:149 | out-of-tree act "halts for the operator", Desktop is "a boundary HALT" | 2026-12-19 grant; the halt boundary in CLAUDE.md is being narrowed in Part A to: pushes that can leak, sibling trees, pinned artifacts, Riot processes, irreplaceable data | reword to the new list. Keep: per-path adjudicator, Recycle Bin, never delete `~/.claude/projects`, never clean a sibling's scratch |
| sync-all-md:45 | `curl -k https://127.0.0.1:8860/health` | DS is plain HTTP (headless-repo:64, headless-ds, ship-batch) | `http://` |
| sync-all-md:42-51, ship-batch:124, test-first-autopilot:88 | sync DS test counts into CLAUDE.md / README | CLAUDE.md "Do not restate suite counts anywhere"; the README contract in the same file forbids a test count; CLAUDE.md holds no DS version line any more | remove the count rows and the "CLAUDE.md DS reference line" |
| done.md:419 vs :407-415 | "this is the only writer" vs an unconditional second writer | self-contradiction | keep the unconditional write only |
| done.md:335-341 | status board render at /done | `ops/status_board.json` has no `opt_in`, so the call is a silent no-op; the operator wants it only on request | remove the step. Pin: `tests/test_fleet_kit_v23.py` |

## B2. Stale citations and numbers (high confidence, checked)

| Cited as | Is now |
|---|---|
| `lanes.py:136-137` LANES (queue:32, repo:30, true-audit:30, uiux:26) | `lanes.py:214` |
| `lanes.py:317` `_require_worktree` (queue, repo, true-audit, uiux) | `lanes.py:427` |
| `lane_launcher.py:84` WORKTREE_BASE | `:162` |
| `lane_launcher.py:91-104` LANE_COMMANDS (repo:31) | `:177` |
| `lane_launcher.py:120/124`, `:131/135`, `:145/149` worktree_path / branch_name (three different answers) | `:231` / `:239` |
| `lane_launcher.py:112-124` DETACHED_PROCESS note (repo:251, true-audit:191) | `:212` on |
| `CLAUDE.md:40-45`, `:41-46`, `:42`, `:208` (queue:124,132,188,286; repo:118; true-audit:238) | the frozen list is at "Hard rules"; the others point into FLEET COMMON now |

Action: cite the SYMBOL or the heading, never the line. `lane_launcher.py:9-17` still holds.

- Section names that are not in CLAUDE.md: "Verification Discipline", "Error Handling", "Data Fixes", "TDD First", "Python Conventions"
  (headless-ds:58; headless-queue:44,168,172,175; done.md:131; headless-repo:58; true-audit:61,140,197,277; root-cause-fix:45; live-gated-drain:74).
  Real headings: "Testing Discipline", "Verification", "Other conventions". headless-upgrade:333,340 cite CLAUDE.md rules on amend and feature flags that are not in it.
- "Frozen list is at the TOP of CLAUDE.md" (directed:189, done.md:176): it is under Hard rules.
- Copies of the frozen list (directed:189-197, repo:120-122, true-audit:240-246): replace with a pointer. Pin: `tests/test_frozen_file_list_contract.py`.
- true-audit:181 "24 `RC-*` tasks", headless-upgrade:117 "14": the live probe shows 20. Drop the number, name the probe (`tools/rc_facts.py`).
- true-audit:94 "2624 tracked .py, 759 test modules, 71 routes": now 6787, 3866 and 78. Drop the numbers.
- ship-batch:86-88 pin counts and test-first-autopilot:75 "about 14": 247 test files name ENGINE_VERSION. ship-batch already says "do not trust a count written here": delete the count in both.
- headless-ds:40-42 patch table 16.15.1 against :178 16.21.1; :177, :207-214, :235 describe a DS scheduled task that ended 2026-10-31; :205 a fixed pid; :252 "share sync" (mirror retired).
- live-gated-drain:2,56-64: Fable-first with a fallback to `claude-opus-5-5`. Current ids are `claude-fable-5-2` and `claude-opus-5-6`; do not pin one, write "the session's model". headless-upgrade:116 pins `claude-sonnet-4-6`; overlay-build-continue:24 "Opus 4.8 ultracode".
- headless-research:102 points to `docs/COMPETITOR_LIFT_...`; the files are under `docs/_archive/2026-07/`. headless-uiux:81-84 has five `main.js` line cites; anchor them on symbols.
- repo:59 and research:44, true-audit:63 "12 ADRs": 20 now (ADR-002..ADR-021). Drop the number.
- headless-queue:87-142: a queue snapshot of 2026-09-05. The live queue is ROADMAP plus `ops/loop/control/backlog.md`. Remove the snapshot, keep the pick rule.
- headless-queue:240 "ROADMAP at 89.5 percent of budget": 72335 of 81920 bytes now. Drop.
- directed:168-178 dated STATUS block of 2026-07-06: remove.

## B3. Retired machinery (high confidence)

- `orchestrated-run.md`: written for `gemini-3-pro-preview` as director and an AHK typist. The vendor was retired 2026-08-01; `ops/loop/config.json` now names Claude for
  executor and adjudicator, and `ops/loop/control/STOP` is set (operator, 2026-09-11). Rewrite around the Claude director and `ops/loop/control/backlog.md`, or retire the command.
- `RC2-Continue.md:58,65` Gemini; `:49` Claude_Preview (memory: it refuses :8888).
- `overlay-build-continue.md` and `section-j-dispatch.md`: both drain Section J of the overlay plan. It has 3 OPEN rows left (E5, F5-L03, F6c, all T0) of about 39.
  section-j-dispatch:30 says "lines ~790-830"; the file has 351 lines and the table starts at 317. Merge the two into one command; the pasted workflow script is not needed.
- `caveman ULTRA` in RC2-Continue:24, directed:68,250,260, headless-upgrade:2,213,224, overlay-build-continue:24. "Drop articles" is a blanket style that costs clarity on Opus 5.6
  and saves little: output is short by default now. `tools/caveman.md` itself asked for an 80-90 percent cut; the second agent rewrote it in `685991a8b8`. Replace with "short, plain sentences" (medium confidence, operator preference: see Part A).

## B4. Shape of the prompts (medium confidence)

- Listing text. Four commands show only their title because they have no frontmatter: RC2-Continue, overlay-build-continue, orchestrated-run, section-j-dispatch; ship-batch and
  test-first-autopilot likewise. Add `description:` with what it does and when to use it.
- `game-monitor.md:2-18` has its whole contract in `description`, which loads in every session; the body is one dot. Move the contract to the body, keep a two-line trigger.
- `headless-upgrade` and `directed-headless-upgrade` descriptions are 100+ words of history; shorten to purpose and trigger.
- "Up to 100 parallel agents" (headless-upgrade:2,27,55,153; directed:2,88; RC2-Continue:44): a standing mandate to fan out. Opus 5.6 delegates readily without it, and parallel suites
  have run this machine out of memory. Say when to split instead: disjoint files, independent work, size by free memory.
- Verification rituals: "every substantive claim gets an independent refutation pass" is repeated in each file's header, its section on adjudication and its anti-patterns list.
  Keep one line per file that names the check (cited tests, files exist, merged tree). Keep the specific checks (mutation test for a new guard, `ls` cited files).
- Anti-pattern lists at the end of repo, true-audit, research, uiux, queue, ds, upgrade, directed repeat rules from the body one for one. Remove the repeats, keep any item that appears only there.
- Incident histories inside rules (repo:85-114,142-151,228-263; true-audit:283-311; uiux:191-200; done.md:69-75,183-188,229-230,281,415; ship-batch:67): keep the rule and its one-line reason, drop the story.
- `test-driven-development.md`: a general TDD tutorial (pyramid, AAA, DAMP) the model already knows, and a twin of the `superpowers:test-driven-development` plugin skill. Keep the tier table pointer and
  the repo's own rules, drop the rest. :94 "run full test suite" contradicts the tier table at :217.
- `sync-all-md:49-53,68-74` and weekly-hygiene:26-28,76,91-93 leave decisions to the operator ("your call", "for the operator to pick"). Under the 2026-12-05 grant these are adjudicated and recorded.
- live-gated-drain:46-51 asks which games will be played: keep. Only the operator knows that. Same for its PHYSICAL rows.
- done.md section numbering skips 4; done.md:386 MF-5 due date 2026-12-16 has passed (pin: `tests/test_w50_rc2_handoff_lanes_line.py`).

## B5. Computer use in the commands (user request: less restrictive)

- "Never screenshot to read a number / state": headless-queue:46, headless-repo:64, headless-true-audit:69, headless-uiux:50-51,113-115,263, repo-insights:57. The reason is token cost only.
  Part A changes CLAUDE.md R2 / R3 to a preference: read the API first because it is exact and cheap; use screenshots, desktop control or OCR whenever they help. Reword to match. headless-uiux:113-139 keeps its order
  (computed style first) because that is the better measurement, not because pixels are forbidden.
- headless-uiux:226-230 (RM-122): keep. The operator reserved that judgement.
- RC2-Continue:59 and overlay-build-continue:70 "Frozen-file edits AUTHORIZED": flag only. Rulings scope a frozen grant to one task or session (2026-12-20); a standing grant in a command file is not backed by any ruling found.

## B6. Kept on purpose

Race guards and scratch rule (hook-backed), live-gated and Riot limits, licence gate, frozen-file adjudication, transcripts-are-evidence, byte-pinned pair, `git mv` archive trap, `node --check` trap,
repo-root cwd rule, unique commit message file, mutation test for new guards, backfill rule, RM-122 fence, README skeleton contract.

## B7. Tests that read these files (run the ones that touch an edited file)

test_skill_dispatch_v10, test_fleet_kit_v12_race_guards, test_fleet_kit_v15, test_fleet_kit_v23, test_fleet_kit_v31, test_command_docs_suite_gate, test_command_doc_script_cites_s144p284,
test_lane_doc_sections, test_lane_doc_sections_true_audit_s144, test_lane_docs_name_pin_command_s144p1340, test_lane_docs_no_install_hooks_from_worktree, test_lane_launcher,
test_headless_ds_doc_citations_s144d19, test_headless_prompts_no_disabled_plugins, test_uiux_lane_doc_focus_citation, test_sync_all_md_readme_contract, test_done_md_push_ci_shape,
test_w50_rc2_handoff_lanes_line, test_frozen_file_list_contract, test_mirror_discipline_names_real_mirrors, test_next_session_desktop_write, test_rm2118_unique_commit_tmpfile_and_delivery,
test_skill_probe_recipes, test_bare_py_ban, test_constraint_single_source, test_no_drive_root_scratch_e2145, test_session_checklist_item13, test_subagent_prompt_flag, test_bridge_decommissioned_oq2,
test_mojibake_hygiene, test_smart_quote_hygiene, and `python tools/drift_guard.py` for mirror parity.

# PART A - CLAUDE.md, docs/AGENTS.md, verifier, memory, ~/.claude, plugins

Line numbers are those of the original files (commit `685991a8b8`, and the backups for files outside git).
"Done" means applied. Commit hashes are at the end of this part.

## A0. The three that matter most

1. **The halt boundary in CLAUDE.md was never brought in line with the 2026-12-19 grant.** Lines 403-412 told every session to halt and ping the operator before any write outside the repo root or any
   install outside one folder, and to wait without a timeout. The operator had lifted that five days earlier. Sessions stopped for a permission they already had.
2. **Memory told sessions to print the whole next-session prompt into chat.** `feedback_end_every_session_done_plus_next_prompt.md` contradicts FLEET-COMMON item 5 (hand-off file only, never in chat).
   Five more entries repeated or half-reversed the "act, don't ask" rule, each with a different list of what still waits for the operator.
3. **The verifier probed a port that Daemon Slayer left on 2026-08-01.** `verifier.md:27` named `:8893`, so a live check of the engine could only fail or be skipped.

## A1. Findings, high confidence

| # | Where | Evidence | Pattern | Why it is wrong now | Action |
|---|---|---|---|---|---|
| A1 | CLAUDE.md:406 | "halt and PING THE OPERATOR before any byte leaves the tree" | 2, approval rule by category; contradiction | 2026-12-19 and 2026-12-24 grants | rewrite: named acts only (done) |
| A2 | CLAUDE.md:407 | installs "anywhere else ... still halt" | 2, contradiction | same grants | rewrite: machine is open (done) |
| A3 | CLAUDE.md:412 | "NO TIMEOUT: RC halts and WAITS" | 2, needless stop | blocks unrelated work | rewrite: leave undone, record, go on (done) |
| A4 | CLAUDE.md:421 | attended session confirms every out-of-tree act asked for by a MAIN note | 2, contradiction | FLEET item 6 | ordinary out-of-tree work needs no confirmation; irreversible acts, joint re-pins, rewrites and other BOUNDARY acts still do (done, corrected in A8) |
| A5 | CLAUDE.md:383-384 | "never screenshot to read a number"; visual tools "only for" two rituals | 2, tool ban for token cost | operator, 2026-12-24 | rewrite as a preference for the exact source; computer use open (done) |
| A6 | CLAUDE.md:390 and `tools/text_first_guard.py` | PreToolUse hook denies screen-text tools | same | it enforced A5 and nothing else | hook now adds a one-line hint (done) |
| A7 | CLAUDE.md:377 | "under 500 output tokens" | 1b/1i, numeric output cap | FLEET item 2 already sets chat style; a cap cuts error reports | remove (done) |
| A8 | CLAUDE.md:371 | "one focused task per session; /clear between ..." | 2, contradiction | FLEET item 13 c: a session runs until no task remains | replace with "one task at a time" (done) |
| A9 | CLAUDE.md:293 | "kept as RC gates until MAIN rules" | 2, stale | MAIN answered by grant; two of the listed gates are gone | rewrite: what is stricter today (done) |
| A10 | CLAUDE.md:255, `tools/session_checklist.py:63` | board render ordered at every session start | 2, stale | kit v32 made it opt-in; RC is out, so it is a no-op | text corrected, order dropped (done) |
| A11 | `.claude/agents/verifier.md:27` | `127.0.0.1:8893/health` | 2, stale fact | DS is `:8860` | replace (done, not in git) |
| A12 | `verifier.md:24,28` | a user-profile Python path; output files in the repo root | 2, volatile specific; contradicts the scratch rule | "SCRATCH ROOT" in CLAUDE.md | replace with the scratch-root helper (done, not in git) |
| A13 | memory, 6 entries on who decides | three different lists of operator gates | 2, contradiction and repetition | one rule, stated once | merged into `feedback_operator_never_runs_commands.md` (done) |
| A14 | memory `feedback_end_every_session_...` | print the full prompt inline | 2, contradiction | FLEET item 5 | rewrite (done) |
| A15 | memory, 8 entries on the Share mirror and its doc sites | steps for `ds_share_sync.py`, `docs/HEXCORE_offline.html` | 2, retired procedure | both are gone from the tree | 7 retired, live ones trimmed (done) |
| A16 | memory `feedback_gitlock_refuses_cherry_pick.md` | "Gitlock refuses cherry-pick" | 2, stale | allowed since kit v37 (`fleet_gitlock.py:131`) | rewrite (done) |
| A17 | memory, 2 entries on `fleet_board.py calls` | advice on board version numbers | 2, stale | since kit v23 nothing is pushed, so the version no longer matters | retired (done) |

## A2. Findings, medium confidence

| # | Where | Evidence | Pattern | Action |
|---|---|---|---|---|
| A18 | CLAUDE.md:392-401, :388-389 | "multi-agent is the default shape"; "every substantive claim gets a refutation pass", stated three times | 1d, standing delegation mandate and generic verification ritual | rewrite: work that does not split goes to ONE agent; one named check (`verifier`, cited tests, defaults to refuted), stated once (done) |
| A19 | CLAUDE.md:341 | "State assumptions explicitly before coding" | 1b, scaffold | removed; assumptions go in the commit (done) |
| A20 | CLAUDE.md:389 | "Never re-Read a file just Edited", "Batch independent reads" | 1c, method detail the harness and model already cover | removed (done) |
| A21 | `tools/caveman_default.py:27` | "target 80-90 percent character reduction" and the wenyan history | 1b numeric cap, 2 history | shortened. The ULTRA dialect stays: it is the operator's own style choice (done) |
| A22 | `verifier.md:13` | "item 238" incident history | 2, history narrative | reason kept, story dropped (done, not in git) |
| A23 | memory `subagent_first`, `parallel_batch_agents`, `nested_spawn_budget`, `standing_five_item_parallel_loop` | fan-out quotas | 1d | reworded to "as far as the work splits", one retired (done) |
| A24 | memory screenshot, overlay and capture entries | "ONLY", "never", token reasons | 1a and A5 | reworded to preferences (done) |
| A25 | CLAUDE.md, Session workflow | superpowers skills stop for approval, a choice or consent | 2, conflict with FLEET item 1 | one line added: the operator has opted out of those stops. The skills themselves honour such an instruction (done) |

## A3. Flag only

- **FLEET COMMON block** (CLAUDE.md:7-231, byte-pinned, MAIN's). Six requests are in the note to MAIN: who waits, the adjudicator for every decision, a damaged sentence in item 3, the board text, length, and order of authority.
- **CLAUDE.md, kit v14 to v40 lines.** A change history that loads every session (1d / 2). Left, because each line is pinned by its own guard and names a live rule.
- **`~/.claude/commands/caveman.md` and `diagnose.md`** (load in ALL projects). No edit. Both were shortened on 2026-12-24 (00:23 and 00:00) by someone other than me, before my backup, and that removed the dead `bridge_watcher_actions.py` reference I had
  found. The words "headless cross-Claude bridge task" remain in one description. Only this project shows the bridge is retired, and that is no ground for an edit there.
- **Superpowers 7.0.2** (plugin, report only). `using-superpowers` is injected at every session start with "ABSOLUTELY MUST" and a "1% chance" rule (1a pressure). `brainstorming:269` is a hard gate on building or installing anything before a
  person approves; `writing-plans:183`, `finishing-a-development-branch:55` and `using-git-worktrees:41` also wait for a person. Handled on our side by A25. `test-driven-development` overlaps the project's own command.
- **chrome-devtools-mcp 1.11.0, cowork-plugin-management, nimble 1.7.0, ralph-loop 1.0.1 and the synced skills:** scanned for pressure words and wait-for-a-person text, not read in full. A few capitalised words each (most: `nimble-web-expert`, 8 lines).
  `ralph-loop.md:18` "CRITICAL RULE" is loud but has a real reason (never claim completion falsely). Nothing to act on.
- **Other files that still state the old boundary:** `docs/LANE_PROMPT_REFERENCE.md:32` and `docs/adr/ADR-021-amberstone-release-engineering.md:291,355`. The ruling of 2026-12-24 outranks them, so nothing stops on them.
- **`docs/AGENTS.md`:** no finding.

## A4. Decisions

| Decision | Alternatives | Why |
|---|---|---|
| Turn the text-first hook into a hint | delete it; leave it | it protected only token cost. Deleting it changes about nine exact per-file counts in other guards for no gain. No settings change was needed |
| Name the acts that need a grant, and carry on with other work | drop the boundary; keep halt-and-wait | the named acts can leak, cost money, risk an account or lose data. Waiting protects nothing |
| Say what waits for the operator once in CLAUDE.md and once in memory | repeat it in each section | six versions had already drifted apart |
| Keep all 16 frozen files listed | trim the list | all 16 exist; the operator approved edits for one task, not the end of the list |
| Retire memory entries by moving them to `_retired/` | delete them | recoverable, and outside the recall path |
| Keep the caveman dialect, drop its percentage | remove it | the dialect is the operator's stated choice; the percentage pushed out needed words |
| Opt out of the superpowers approval stops in CLAUDE.md | disable the plugin; leave it | the skills put user instructions first, so one line settles it and the useful parts stay |

## A5. Kept on purpose

League / Riot / Vanguard limits, ADR-020, the push and identity gates, the sibling-name sweep and its exact wording, pinned artifacts, Recycle Bin rule, licence gate, `taskkill` not `Stop-Process`, atomic writes, unique commit file,
the Settled list (spot-checked: 173 champions, the `commit-map` date), kit hook entries, permission rules.

## A6. If something gets worse

If reasoning looks shallow after this cleanup, raise `effort` in that agent's own settings before putting any text back.

## A7. Commit, tests, files

- Commit `1c0ccf58d0`, "docs(rules): the session does the work itself, and computer use is open": 14 files, not pushed. `tools/text_first_guard.py`, `tools/caveman_default.py`, `tools/session_checklist.py` and parts of the docs were
  written by script; `git show 1c0ccf58d0 -- <path>` shows each change.
- Selector-named guards plus every kit guard and every test that names an edited doc, through the suite gate: 4572 passed, 3 failed, 484 subtests passed.
  None of the three comes from this commit. `test_citation_drift_guard_rm171` fails because BACKLOG.md and `docs/DS_SWEEP_TRACKER.md` cite line numbers past the end of command files the second agent has shortened.
  `test_test_prose_script_cites_s144p286` has an allow-list entry for a line the second agent removed from `tests/test_command_doc_script_cites_s144p284.py`. `test_rm2118_unique_commit_tmpfile_and_delivery` counted too few commit examples in the
  same shortened files, and passed on a re-run after the second agent updated it. The first two still failed on that re-run.
- The remaining guards, which the selector added after the last two files changed: 121 passed. Touched tests plus kit conformance: 191 passed. No whole suite was run.
- `tools/drift_guard.py`: no memory-index breach. It lists 19 command files whose `tools/` and `.claude/commands/` copies differed at that moment, all in the second agent's work.
- Not in git: `.claude/agents/verifier.md` and the memory directory. Originals: `backup/` in the scratchpad.
- Diff of every applied edit: `prompt-audit.diff` in the scratchpad. Note to MAIN, not sent: `2026-12-24-0055-from-RC-FIX-to-MAIN-shared-block-machine-use-and-wording.md` in the scratchpad.
- RC was not running, so no live check of the dashboard or the hooks in a fresh session was made.

## A8. Corrections after the independent check

The check of `1c0ccf58d0` refuted it: the commit loosened limits the operator had not asked to loosen. All eight findings were right. What changed:

- Chat confirmation is back for an irreversible act, a joint re-pin, a history rewrite or any other BOUNDARY act that only a note asks for. I had read FLEET item 6 as enough on its own; RC's older, stricter line was the operator's own and none of the new words name it.
- BOUNDARY covers anything touching a League / Riot / Vanguard process, window, install or config file, locks and files that other repos' running work shares, killing a process RC did not start, and arming. "Process" alone had left installs and config files open.
- The ruling replaces older limits on three things only (install location, computer use, files outside the repo) and says the rest stand.
- The loop agents' standing rules, `atlas.html`, ADR-019 and three long-form docs are corrected in place.
- Two phrases are mine, so that the new text does not forbid what RC does today: "unchanged: the RC app's own Live Client and LCU calls, and screen capture of a game the operator is playing", and "other than through the loop or kit code that manages it" for shared locks. The first follows the 2026-12-19 ruling, except that it adds LCU, which the app already uses.
- Block size: 16,116 characters in `ops/fleet_kit/FLEET-COMMON.md`. My 16,144 and the checker's 16,141 to 16,143 come from counting the marker lines around it.

The other lines that still stated an older boundary were corrected afterwards, see A10.

## A9. Loop config, key-file rule, commit and tests

Commit `194832621e` holds A8 and this section: 14 files, not pushed.

- `ops/loop/config.json:11` `directive_suffix`: "halt and ping, and wait" is now "leave the act undone, record it in the hand-off and go on with other work", with the list of acts that need a grant. The slot approval that covered one run on 2026-09-11 is gone. The rest of the text is still the brief for that run and is stale.
- `ops/loop/config.json:13,20`: `claude-opus-5-6` and `claude-sonnet-5-6`. The 5-5 ids came from a routine bump (`21fcc7b41a`, RM-511, 2026-10-03). No order, ruling or guard asks for that version. The true-audit effort trial is complete (20 of 20 runs) and the lanes are off, so no running trial changes model midway.
  - Accepted by the CLI: both ids are in the installed 2.1.358 binary, and the headless route served `claude-sonnet-5-6` on 2026-12-21. Opus 5.6 has not been run through that route.
  - Accepted by the models: the loop sends effort high or medium, a plain JSON schema, and no thinking, sampling or forced-tool settings. If the output never matches the schema, the cycle already counts as failed.
  - Prices are the same, so `price_per_mtok` stands.
  - Moved in step: `ops/loop/run_lane.ps1:57`, `ops/loop/adjudicator.py:86`, `docs/ADJUDICATOR_SWAP.md:66` and the two guards that pin the values.
  - Alternative rejected: moving the agent, supervisor, vision and variant-config pins too. They were not asked for, and `core/cost_tracker.py` has no 5-6 prices yet.
- `CLAUDE.md:333`: the contents of `API-Key-Claude.txt` never reach a log, an exception, a fixture, a sub-agent prompt or a commit.
- `ops/loop/subagent_cli.py` stayed at 2.1.357 in this commit; A10 has the re-pin.

Tests on the final change set, with a fake `claude` first on PATH: 350 files, 7475 passed, 5 skipped, 508 subtests passed, exit 0 (`guards-run3.txt`). The CLI version test is one of the skips, because the fake reports no version. The skills agent edited its own files while this ran.

## A10. Follow-ups: CLI pin, old-boundary lines, cost tracker, loop push rule

- **CLI pin:** `tools/repin_subagent_cli.py` starts its runs through `ops/loop/fleet_route.spawn`, the kit's door. All four controls passed on 2.1.358 (evidence `ops/runtime/repin_cli/20261224T074511Z`, about 0.64 USD notional), and the tool wrote the pin.
- **Old-boundary lines:** `docs/LANE_PROMPT_REFERENCE.md` (section R2) and `docs/PORTABLE_PROJECT_CONVENTIONS.md` (R1 to R3 and section 13) are reworded. ADR-021 (both places) and the two dated copies in `docs/FLEET_KIT_ADOPTION.md` got dated pointers.
- **`core/cost_tracker.py`:** unchanged. A model it does not know is priced at 3 / 15 USD, never zero. That would be 25 percent low for Opus 5.6 and 50 percent high for Sonnet 5.6 before cache reads. Nothing RC runs reaches it with a 5.6 id, so the rows belong with the change that moves the product's own pins.
- **Loop push rule:** the controller scores the local diff and builds the next digest from local files and the local git log, so no cycle needs a push. It does need each cycle to commit its `docs/LEDGER.md` entry, so the prompt keeps that. A normal cycle now commits locally, and a closing directive runs `/done`. The brief in `config.json`, the header of `docs/ORCHESTRATION_PLAN.md` and the stall recovery text in `loop_controller.py` ordered the same per-cycle push and were changed too.
  - The director is not told `max_cycles`. A run that ends on that limit, on a deadline or on the operator's STOP file has no closing directive, so its commits stay local until the next `/done`.
  - Left alone: `config.gate.json`, `config.mdclean.json`, `config.overlay.json`, `config.rc2.json`, `config.p5.json` and `config.fixed.json` still order a push each cycle. They run only when named with `-Cfg`.
