# Skills upgrade report, 2026-12-24

Archived 2026-12-24 (session 206). The text below is as written during the session, except this paragraph. Originals and the full diff: `<sidecar>\RC\Backup\s206-prompt-audit-2026-12-24\` (outside git). The note to MAIN was sent at the end of the session, reached 1/1; its copy is `_outbound_2026-12-24-0055-from-RC-FIX-to-MAIN-shared-block-machine-use-and-wording.md` in this folder. The commits named here went out with the session's /done push.

Scope: `.claude/commands/`, `.claude/workflows/`, the `tools/*.md` prompt files behind them, their guards, and the installed plugins. Operator words: "self adjudicate and implement", "correct any anti-progression behaviors and instructions that are redundant or outdated", "be less restrictive on computer/machine usage", "research and implement any skill updates/upgrades/optimizations", "frozen edit allowed", "you do it".

`tools/<name>.md` is the tracked source. `.claude/commands/<name>.md` is a gitignored byte copy of it. `.claude/skills/` is empty.

## 1. What the documentation says (and what I took from it)

Read on code.claude.com and platform.claude.com; copies in `docs-research\` beside this file. No project details were sent.

- A command file takes the same frontmatter as a skill, except `name` and `paths`. Decision: stay with command files. Alternative: move to `.claude/skills/<name>/SKILL.md`. Why not: nothing here needs bundled files, and the mirror check, the lane driver and about 20 guards read the present paths.
- The description decides when a skill is used, and long ones are cut. Every description now says what the command does and when to use it.
- After a compaction only the start of a skill is put back (about 5,000 tokens). Lane docs of 40-50 KB lost their second half; all but `done.md` and `sync-all-md.md` are now under 17 KB.
- `disable-model-invocation` is not used. `/done` must run unprompted, and lanes start their own command.
- Current model guidance: state the goal and the reason, drop stacked emphasis and step-by-step method the model already knows, do not force fan-out, keep one named check instead of a generic "verify everything".

## 2. Changes, file by file

Sizes are bytes before -> after.

### Session commands
- `RC2-Continue` 5823 -> 5514: names the first unfinished stage as the job; dropped the fan-out quota and the reply-style line.
- `game-monitor` 5830 -> 5566: the description was the whole prompt; now two sentences. The vision probe recipe and the symptom table stay.
- `live-gated-drain` 10664 -> 7476: dropped the pinned model and its fallback, and the printed next-session prompt.
- `overlay-build-continue` 7614 -> 6204: now also covers "dispatch section J".
- `repo-insights` 6513 -> 4831: dropped the screenshot ban.
- `root-cause-fix` 6649 -> 5126: same method, no incident stories.
- `ship-batch` 10070 -> 8201: picks the batch itself; no test counts written into docs.
- `test-first-autopilot` 7943 -> 5554: kept for "I have a spec", with `ship-batch` for "pick the next batch".
- `test-driven-development` 10461 -> 5630: kept only this repo's own test rules. Alternative: retire it, because the superpowers plugin has a skill of the same name. Why not: that skill does not know the tiers, the gate or the guard selector, and the plugin is switched off for new sessions (section 4).
- `weekly-hygiene` 7154 -> 5588: decides and records instead of listing choices for the operator.
- `caveman`, `diagnose` (frozen; operator approval 2026-12-24): shortened earlier in commit 685991a8b8.
- **Retired** `orchestrated-run` (drove a Gemini director and a bridge that no longer exist) and `section-j-dispatch` (absorbed). Checked first: no lane, loop config or test calls either. Recover with `git show 685991a8b8:tools/<name>.md`.

### Lanes and loops
- `headless-upgrade` 44655 -> 16474, `directed-headless-upgrade` 29480 -> 7507, `headless-uiux` 24806 -> 13246, `headless-research` 22671 -> 12213, `headless-ds` 28338 -> 14036, `headless-repo` 42324 -> 15208, `headless-true-audit` 39331 -> 13720, `headless-gated` 20514 -> 11895, `headless-queue` 51341 -> 13393.
- One ending for every lane: commit locally, report under the R7 headings of `docs/LANE_PROMPT_REFERENCE.md`; the merger pushes, writes the hand-off and runs `/done`. Alternative: let each lane push. Why not: the push tier allows one push at `/done`, and `docs/LANE_PROMPT_REFERENCE.md` already says it this way.
- "Operator decision" alone no longer parks a row. The lane decides and records the alternatives.
- Screenshots, browsers and desktop tools are open. Exact values still come from computed styles or the API, for accuracy and not for cost.
- Work outside the repo is open under the 2026-12-24 ruling: one path at a time, agreed by an agent that did not propose it, deletes to the Recycle Bin, transcripts and sibling data left alone.
- Frozen files in a lane still need a grant that names them, and an independent adjudicator. The present approval covers this task only.
- `headless-upgrade` used to say that starting the run is itself a grant for frozen files. That conflicts with the committed frozen-file rule, so it now asks for an approval that names the file and the task. Alternative: keep the run-wide grant. Why not: no ruling in `docs/rulings/` holds it.
- `headless-uiux`, `headless-upgrade`, `headless-gated` and `live-gated-drain` say that no desktop input is sent while a game runs (ADR-019 rail a). Looking is open.
- Section numbers stayed, because `tools/lane_doc_sections.py` maps them.

### The two ritual docs
- `done` 53436 -> 43979. A suspected secret or an ungranted frozen file is left out and recorded, and the ritual goes on; neither was ever committed and neither is now. An oversized hand-off is trimmed on the spot. A running game no longer blocks the last line. The board step applies only when RC opts in. The CI and suite histories are gone; the rules they led to stay.
- `sync-all-md` 25401 -> 17763. Settles broken links, orphans and dead docs itself. Removes test counts instead of syncing them. DS health is plain http. README contract unchanged.

### Workflow
- `.claude/workflows/live-gated-resync.js` (gitignored; backup in `backup\workflows\`): pointed at a repo path that no longer exists and at a folder removed in September, and told its writer to rebuild a 10,000-line file into a layout the file no longer has. It now takes the repo root as an argument and corrects rows in place. Syntax checked with `node --check`; not run, because a run starts dozens of agents.

### Guards changed with the text
- `test_skill_dispatch_v10`, `test_fleet_kit_v12_race_guards`, `test_command_docs_suite_gate`: 21 commands instead of 23; subagent-banner floor 20.
- `test_rm2118_unique_commit_tmpfile_and_delivery`: site floor 12 -> 7, then 8 after the independent check (section 10). 8 are left, because the lane docs stopped restating the commit recipe. Every remaining site must still carry the rule.
- `test_command_doc_script_cites_s144p284` and `test_test_prose_script_cites_s144p286`: dropped the `tools/x.py` exceptions; the example is gone.

### Citations into the shortened docs
- `BACKLOG.md` (RM-964, RM-754, RM-727, RM-192) and `docs/DS_SWEEP_TRACKER.md:797`: the citations past the end of a file now name the section, or say that the text is gone since 2026-12-24. Section names were chosen over new line numbers because they survive the next edit. Alternative: list them in the guard's `_KNOWN_BROKEN`. Why not: that hides them.
- RM-727 recorded per-cycle lane pushes as an operator order of 2026-10-24. The later push tier (MAIN FIX 2026-10-25 1935 sec 4a) has lanes commit locally, and the row now says so.
- Not changed: 70 older line cites into these docs, 47 of them into `done.md`, nearly all in dated history rows. They still fall inside the file, so no guard flags them, but many no longer point at the text they describe. Most had already moved before today: `done.md:83`, cited for a pytest call, was a table row at `685991a8b8`. Read them against the commit each row names.

## 3. Reload

Command files are read live: this session listed the new descriptions right after they were copied in. A plugin change needs `/reload-plugins` or a new session. `/clear` is not documented as a trigger.

## 4. Plugins

Marketplace: `claude-plugins-official` only, refreshed first.

- `superpowers` 7.0.2, commit 22f0b463e7a5: equals the marketplace pin. No update.
- `chrome-devtools-mcp` 1.11.0, commit a878bcad3958: equals the pin. No update. Server connects.
- `playwright` c9308d8f85c0: equals the bundled version. No update. Server connects.
- `cowork-plugin-management` 0.2.2: synced from claude.ai, nothing to update here.
- `nimble` 1.7.0: enabled for this project but never installed, so every start reported a load failure. It needs its own account sign-in, so installing it was skipped. I set that one key to false in the project settings. Rollback: `backup\plugins\project-settings.json.before-nimble`.
- Other projects on this machine hold older pinned copies (chrome-devtools-mcp 1.6.0 to 1.9.0, playwright b78ac49cdc6b). They belong to those projects, so I left them.
- Installed new: nothing. The gaps I found were in our own text, not in missing tools.
- `superpowers` is switched off in the user settings. That file was last written at 00:24 on 2026-12-24, and an October backup still has it on. I did not do that, and I left it. This session still has it because it was loaded at the start.

Not done: a paid run of each command in a fresh process. No plugin changed, so there was nothing new to load.

## 5. Left alone

- SUBAGENT-FIRST, DISPATCH, RACE GUARDS and SCRATCH banners (pinned by hash or exact text). SUBAGENT-FIRST still says "interview the loop director (or the operator)" and "trivial edits may inline", which the DISPATCH banner below it overrules.
- Kit hooks, permission rules, display keys, frozen Python files.
- The push, identity, secret and sibling-name checks; the League, Riot and Vanguard limits; the unique commit message file.
- `docs/PORTABLE_PROJECT_CONVENTIONS.md` still names `/orchestrated-run`: it is a template for other projects.

## 6. Seen outside my files

- `ops/loop/config.json:13,20` name `claude-opus-5-5` and `claude-sonnet-5-5`; current ids are `claude-opus-5-6` and `claude-sonnet-5-6`. The `directive_suffix` in the same file still orders a 2026-09-11 run to "HALT AND PING THE OPERATOR, AND WAIT" and names a finished work list. The rules agent is editing this file.
- `ops/loop/config.rc2.json` and `config.overlay.json`: `cycle_command` text names a retired preview tool.
- `ops/loop/launch_loop.ps1:15` still loads a Gemini key; that director is retired.
- `ops/loop/director_prompt.md`: stale line cites. `docs/MISSION_CONTROL_PLAN.md`: stale Desktop hand-off text.
- `docs/DS_SWEEP_TRACKER.md`: the next free id, RM-2321, is already taken, so `tests/test_rm_id_registry_drift.py` fails at HEAD (1 failed, 22 passed).
- `ops/loop/subagent_cli.py` pins CLI 2.1.357 and the machine runs 2.1.358, so `tests/test_subagent_prompt_flag.py` fails on the version check. Its own re-pin tool is `tools/repin_subagent_cli.py`.
- `tools/perseus_sync.py` ignores `--help` and syncs. I ran it that way once, so the recall mirror holds a CLAUDE.md text from before the commits. I did not run it again, because CLAUDE.md had new uncommitted edits by the rules agent at the end. `/done` section 7 now runs it.

## 7. Who shortened `~/.claude/commands/caveman.md` and `diagnose.md`

Not me, and nothing in the repo copies `tools/` there: `tools/drift_guard.py` only compares the repo's own `.claude/commands/`.

- File times: `diagnose.md` 2026-12-24 00:00:04, `caveman.md` 00:23:58. This session's transcripts have no tool call that wrote either.
- The copy went the other way. At 00:24:40 I copied the user-level `diagnose.md` into `tools/diagnose.md`. I wrote `tools/caveman.md` myself, and it differs from the user-level one.
- I have no copy from before the change. The one in `backup\user-claude-commands\` was taken after it.
- Both files apply to every project on this machine. Who wrote them is not known.

## 8. Commits (not pushed)

- `685991a8b8` docs(prompts): shorten the diagnose and caveman prompt files
- `278bf55dda` docs(commands): bring the session commands up to date, retire two
- `79587a5f9d` docs(lanes): rewrite the lane and loop prompts around the work
- `5bd00daa54` docs(done): /done and /sync-all-md finish without waiting for anyone

## 9. Tests

- Selector-named guards, `python tools/census_pins_for.py --base HEAD`, in three runs: 1131 passed; 1 failed and 1611 passed; 815 passed and 1 skipped. The failure was `test_test_prose_script_cites_s144p286.py::test_allowlist_is_exact`, fixed afterwards.
- The first two runs were in progress while I made the citation fixes and the frozen-file edit. The guards closest to the text were run again on the final version: 15 files, 255 passed, 342 subtests passed. It includes both guards that had failed.
- `ruff check` on the six edited test files: clean. `tools/drift_guard.py`: 0 breaches.
- No whole suite was run.
- Red at HEAD and not from this work: `tests/test_rm_id_registry_drift.py` (1 failed, 22 passed) and `tests/test_subagent_prompt_flag.py::test_cli_version_still_matches_the_pin`.

## 10. After the independent check (2026-12-24)

The check refuted two points and found smaller ones. Decisions, alternatives and why:

- **Misfiled gated rows.** Restored: a lane marks a "Not actually live-gated" candidate and leaves the row in its gate (`headless-gated.md` section 0 item 2 and the misfiled-rows bullet; `live-gated-drain.md` section 4; the untracked workflow `live-gated-resync.js`, which had said "move" before my edits too). Alternative: let a second agent approve the move. Rejected, because the doc reserves it for a human in many rows.
- **BOUNDARY exception.** Every prompt that says "decide, act and record" now excepts acts on the CLAUDE.md BOUNDARY list. Alternative: one line in CLAUDE.md. Rejected, because a lane follows its own prompt first and CLAUDE.md is another agent's file.
- **Transcripts.** Every compressed file is restored and compared; one still being written is left out.
- **Directed loop limits.** No limit of its own. The run cap applies to each headless run (`ops/fleet_kit/fleet_headless.py:3569-3576`). The daily dollar ceiling is checked only in a lane acquire (`ops/fleet_kit/fleet_lanes.py:1404-1414`), which this loop never makes; its cost counts toward the sum (`spent_today`, `fleet_lanes.py:631`). So "the ceiling still applies" would have been wrong, and the text says what happens.
- **STOP files.** R4 holds for a worker. The rotating driver does not read `ops/loop/control/STOP`; `ops/loop/queue_loop.py:237` does, before it starts a worker. The prompt names the files for both drivers.
- **CSS guard.** `tests/test_mission_control_panel.py` was deleted by `fbcf8474d4`. The live guard is `tests/test_css_var_definitions_rm209.py`.
- **Test count.** `docs/DAEMON_SLAYER.md` holds none and no test asks for one. Dropped.
- **Regression stop, site floor 8, RM-2328.** As asked. `tools/rm_id_registry.py` finds RM-2328 free.
- **Citations.** 35 lines in open BACKLOG rows now name a section. RM-709 lines 6167-6173 were already wrong before my commits; I changed them too, because the row is open. Left: shipped or closed rows (RM-754, RM-755, RM-710, RM-490) and dated cycle-log lines.
- **Added by me:** `weekly-hygiene.md` sends an emptied memory file to the Recycle Bin (FLEET-COMMON item 9); my rewrite had said "delete".
- **RM-727** (BACKLOG.md:6936, open): the cite now gives both model ids, old when filed and new since `194832621e`. The dated notes under it keep the old id.
- **Exception wording:** "an act on the BOUNDARY list that no grant names", which is the rule in CLAUDE.md. My first wording would have blocked granted acts too.

Commit: `d7b0bf6e32`, 18 files, not pushed.

Tests: 45 files that read an edited doc: 922 passed, 358 subtests. Selector-named guards in two halves: 1456 passed, 3 skipped, 50 subtests; 1156 passed, 93 subtests. Other agents' edits and a commit landed while the halves ran, and I made the RM-709, RM-727 and exception-wording edits after they started. Re-runs after those: the BACKLOG guards 190 passed, 358 subtests; the command-doc guards 260 passed on the exact committed text; 12 citation guards 212 passed before the last two edits. No whole suite.

## 11. Last round before /done (2026-12-24)

- `/done` section 2 lists unpushed commits with `origin/main..HEAD`. No other prompt, and no script `/done` calls, uses `@{u}`.
- The regression item, and the bot-identity item in section 2, sit right after the CI read in the hand-off.
- CLAUDE.md: new League exception, who can grant, push tier in the Daemon Slayer batch line. I cut duplicate wording: at 55,528 bytes it had crossed the drift guard's 90 percent warning, which would have shown up in `/done`. Now 55,289 of 61,440.
- Loop configs: no push or `/done` per cycle in gate, mdclean, overlay, rc2, p5 and fixed; no standing frozen-file grant in gate. The p5 note records what was removed.
- Brief in `config.json`: closing `/done`, then `NO_WORK`. I kept its "do not invent scope" limit. The director prompt's refill rule is wider; the brief is the operator's narrower run focus. Alternative: drop the limit. Rejected, because that widens a run nobody asked to widen.
- Left, outside the files named for this commit: `docs/RC2_PLAN.md:62,64` and `docs/specs/2026-07-16-md-cleanup-headless-directive.md:33` still describe a push per stage or cluster. The configs now say to ignore that.
