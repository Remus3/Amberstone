"""RM-171: the broken-`file:line`-citation set may not silently GROW.

WHY
---
This repo's don't-redo discipline rests on a reader being able to follow a
`path.py:<N>` citation to the thing its prose claims lives there. Nothing in
the toolchain reads line numbers, so they rot in silence. RM-171 was filed on
a one-file measurement: of 8 places citing `core/build_order_precompute.py:<N>`
only 2 pointed at what their text claimed, and one reader citation moved
`:569` -> `:684` -> `:722` across two commits in a SINGLE session.

The measurement lives in `tools/citation_audit.py` (read its docstring for the
classes and, importantly, for the honest limits of the claim matcher). This
module is the BUDGET.

WHAT IS BUDGETED, AND WHY IT IS ONLY THE HARD FAILURES
------------------------------------------------------
Only ``FILE_MISSING`` and ``PAST_EOF`` are pinned. Those are pure filesystem
facts - the path is not tracked, or the file is shorter than the cited line.
They cannot be argued with.

The audit ALSO grades resolving citations as CONFIRMED / MOVED / ABSENT via a
prose heuristic, and that grading is where most real rot lives. It is
deliberately NOT pinned here. A guard whose red/green depends on a substring
heuristic over English prose goes red when someone rewords a sentence, and a
guard that cries wolf gets deleted. Pinning the hard half gives a guard that
is always right when it fires; the soft half is reported by the tool for a
human to read.

WHY A PINNED SET RATHER THAN A COUNT
-------------------------------------
A count-only budget lets a fix silently pay for a new break. This asserts SET
EQUALITY against `_KNOWN_BROKEN`, so the guard fails in BOTH directions:

* a citation breaks that was not already known    -> RED (the point)
* a known-broken citation gets fixed and the      -> RED (the baseline may not
  baseline is not shrunk                             rot into a blanket pass)

Set equality is also the only shape that actually breaks in this repo - a
subset/count assertion is how `reference_repo_root_guard_worktree_blind` went
green while blind.

EVERY BASELINE ENTRY CARRIES A REASON. An entry with no reason is a bug in
this file. Four reason families, none of which is "we could not be bothered":

  EXTERNAL   the cited file was never in this repo (a third-party package
             internal, an external repo under review, a memory file that
             lives outside the tree). Nothing here can ever resolve.
  DELETED    the file was deliberately removed and the prose is describing
             that removal. Re-pointing it would destroy the record.
  HISTORICAL the citation describes a state that has since changed, in a
             point-in-time spec / plan / QA doc. Re-pointing it would make
             the doc assert something it never asserted.
  ROT        genuine drift that could NOT be repaired mechanically because
             the named symbol is gone or the target is ambiguous. These are
             the ones a human should actually action.

Keying is (doc, raw-citation-text), not the line the citation sits ON, so a
doc reflow does not churn the baseline. Two identical citations in one file
collapse to one entry - accepted, because the guard's job is "is this citation
broken", not "how many times is it written".

SCOPE
-----
`tools.citation_audit.scope_of` splits docs THREE ways, not two, and the guard
budgets exactly the GUARDED group. HISTORY (`docs/_archive/**`,
`docs/LEDGER.md`, `docs/history_notes.md`, `docs/ROADMAP_HISTORY.md`, the
ORCHESTRATION history files) is append-only by policy and never budgeted: a
stale citation there is CORRECT, and editing one is a history rewrite
(`feedback_no_history_rewrite`). UNGUARDED (`ops/**`, `agents/**`,
`tools/*.md`) is neither - the broken citations that live there are reported on
every run rather than being allowed to read as history. (The exact number is
prose and nothing asserts it, so it is deliberately not recited here -
re-measure with `python tools/citation_audit.py` rather than quoting one.)

`WAKEUP_NOTES.md`, `docs/handoff/` and `docs/qa/` were moved INTO the budget
on 2026-08-06. The first two cost nothing (0 broken). `docs/qa/` cost three
baseline entries and bought coverage of 122 further live citations, which is
the better trade than a blanket exclusion.

Not to be confused with COMMIT-HASH citations. The repo already accepts that
~34 percent of pre-2026-07 8-hex commit citations are unresolvable and that
this is EXPECTED, not rot (CLAUDE.md Settled). This guard never looks at them.
"""
from __future__ import annotations

import unittest
from pathlib import Path

from tools import citation_audit as ca

REPO_ROOT = Path(__file__).resolve().parent.parent

# (doc, raw citation, reason family, why)
_KNOWN_BROKEN: tuple[tuple[str, str, str, str], ...] = (
    # --- DS external-review package removal, 2026-09-07 ---------------------
    # The generated `Share/` mirror (548 tracked files), `tools/ds_share_sync.py`
    # and `tools/gist_share_sync.py` were deleted before the public flip
    # (operator ruling, scope B). Live engine code never depended on the mirror.
    #
    # Every citation below sits in a point-in-time SPEC, PLAN or SHIPPED-row
    # body that was describing the package as it stood when the doc was written.
    # Re-pointing them is not possible - there is no surviving file to point AT -
    # and rewriting the surrounding prose would make each doc assert something it
    # never asserted. HISTORICAL rather than DELETED because the prose is
    # describing the package's CONTENT, not its removal.
    #
    # Deliberately NOT baselined, and corrected in the same commit instead:
    # `BACKLOG.md -> pytest.ini:6` and `docs/_research_refill_2026-09-05.md ->
    # pytest.ini:8`. Those rows claimed pytest.ini carried a comment about the
    # mirror exclusion, which the deletion made materially FALSE rather than
    # merely unresolvable - the same distinction the CodSpeed block below drew
    # for benchmarks/conftest.py:23.
    (
        "BACKLOG.md",
        "tests/test_ds_share_doc_route_counts.py:39",
        "HISTORICAL",
        "RM-208's retained shipped body cites the mirror-side route-count twin "
        "as the ast-parsing pattern to copy. That test was deleted with the "
        "package it guarded; the row records what was true when RM-208 shipped.",
    ),
    (
        "BACKLOG.md",
        "tools/ds_share_sync.py:1149-1157",
        "HISTORICAL",
        "RM-335's retained shipped body quotes the sync tool's own docstring "
        "contract (absent file is a SKIP, present-but-stale is drift) as the "
        "reason not to 'fix' the behaviour. The tool is gone.",
    ),
    (
        "BACKLOG.md",
        "tools/ds_share_sync.py:1162",
        "HISTORICAL",
        "Same RM-335 row - the exact line whose printed path did not resolve "
        "from the repo root, which is the defect the row exists to record.",
    ),
    (
        "BACKLOG.md",
        "tools/ds_share_sync.py:957",
        "HISTORICAL",
        "RM-284's retained closed body names the write_text call that emitted "
        "CRLF into the tracked MANIFEST.md, as one of two collateral fixes the "
        "eol=lf rule forced. The record of that fix outlives the file.",
    ),
    (
        "docs/LIVE_GAME_GATED_SYNC.md",
        "Share/docs/05_AUDIT_AND_REFACTOR.md:20-21",
        "HISTORICAL",
        "A gated row citing the shipped package's own audit doc as the source "
        "of a claim. Point-in-time; the doc shipped inside the mirror.",
    ),
    # 2026-11-07, RM-712: the ORCHESTRATION_PLAN.md entries for
    # Share/README.md:19-32 and tools/ds_share_sync.py:60 (both deleted
    # 2026-09-07) left the budget with the DONE rows that carried them (now
    # in docs/ORCHESTRATION_PLAN_HISTORY.md, HISTORY scope). The citations
    # were not re-pointed.
    (
        "docs/specs/DECISION_cdragon_cross_reference.md",
        "Share/src/agents/daemon_slayer/abilities.py:622",
        "HISTORICAL",
        "A decision spec citing the MIRROR copy of abilities.py rather than the "
        "source. Both the mirror and that line number are gone; the live file "
        "is agents/daemon_slayer/abilities.py, but re-pointing would silently "
        "change which artifact the decision was taken against.",
    ),
    (
        "docs/specs/SPEC_data_provenance_AUDIT_rev2.md",
        "Share/docs/03_DATA_AND_SOURCES.md:249-252",
        "HISTORICAL",
        "A provenance audit quoting the shipped package's data-sources doc.",
    ),
    (
        "docs/specs/SPEC_data_provenance_AUDIT_rev2.md",
        "Share/docs/03_DATA_AND_SOURCES.md:30",
        "HISTORICAL",
        "Same audit, second citation into the same deleted doc.",
    ),
    (
        "docs/specs/SPEC_data_provenance_AUDIT_rev2.md",
        "ds_share_sync.py:62",
        "HISTORICAL",
        "Same audit, bare-filename form of the sync-tool citation - the guard "
        "keys on raw citation text, so each spelling is its own entry.",
    ),
    (
        "docs/specs/SPEC_data_provenance_guard_and_index.md",
        "Share/docs/03_DATA_AND_SOURCES.md:30",
        "HISTORICAL",
        "The guard-and-index spec quoting the same deleted data-sources doc.",
    ),
    (
        "docs/specs/SPEC_data_provenance_guard_and_index.md",
        "ds_share_sync.py:62",
        "HISTORICAL",
        "Same spec, bare-filename form of the sync-tool citation.",
    ),
    (
        "docs/specs/SPEC_data_provenance_guard_and_index.md",
        "tools/ds_share_sync.py:256-260",
        "HISTORICAL",
        "Same spec, citing the sync tool's data-selection rules as the reason a "
        "provenance index had to live outside the mirror.",
    ),
    (
        "docs/specs/SPEC_data_provenance_guard_and_index.md",
        "tools/ds_share_sync.py:62",
        "HISTORICAL",
        "Same spec, full-path form of the same citation.",
    ),
    # --- CodSpeed removal, 2026-09-06 ---------------------------------------
    # .github/workflows/codspeed.yml and the benchmarks/ tree were deleted after
    # the value was measured: the benchmarks watched two modules that took 3 and
    # 1 commits in 90 days while agents/daemon_slayer/ took 310 and had no perf
    # coverage at all. See docs/OPERATIONS.md "Why CodSpeed was dropped".
    #
    # Both citations below sit in prose that is DESCRIBING the workflow's role
    # in a past CI census - RM-322's retained historical body and RM-294b's
    # correction history. Re-pointing them would make those rows assert a CI
    # shape that never existed. The third broken citation from this deletion
    # (benchmarks/conftest.py:23, in RM-273) is deliberately NOT baselined: that
    # row's claim was "the only in-tree reference is X", which the deletion made
    # materially false rather than merely unresolvable, so the row was corrected
    # instead.
    (
        "BACKLOG.md",
        ".github/workflows/codspeed.yml:51",
        "DELETED",
        "The CodSpeed workflow was removed 2026-09-06. The prose cites it as "
        "proof that `benchmarks` was run by a CI job, which was true until that "
        "day and is the correction the row exists to record.",
    ),
    (
        "BACKLOG.md",
        "codspeed.yml:51",
        "DELETED",
        "Same removal, bare-filename form of the citation above - the guard "
        "keys on raw citation text, so the two spellings are separate entries.",
    ),
    # --- Riot compliance removals, 2026-08-11 -------------------------------
    # All five cite files deleted to satisfy Riot's third-party rules (enemy
    # summoner-spell cooldown tracking, ultimate timers, power-spike
    # notifications). The prose in each doc describes the pre-removal design and
    # is a point-in-time record; re-pointing it would make those docs assert
    # something they never asserted. See docs/OVERLAY_COMPLIANCE_PLAN.md.
    (
        "BACKLOG.md",
        "web/js/panels/spike_cue.js:45",
        "DELETED",
        "The ultimate power-spike cue was removed 2026-08-11 - Riot bans "
        "notifications that alert a player when a power spike hits.",
    ),
    # 2026-10-09 (MAIN 2246 ORDER sec 3, dated reports to docs/_archive/<yyyy-mm>/):
    # the entries for docs/REFUTATION_GATE_BACKTEST_2026-09-12.md (spike_cue.js:45),
    # docs/COMPETITOR_LIFT_2026-07-28.md (_state_cooldowns.py:18) and
    # docs/SKIPIF_AUDIT_2026-07-27.md (test_pengu_plugin_skeleton.py:22) left the
    # budget with their docs: the archive is HISTORY scope, where a dated record's
    # citation stays as written. The citations themselves were not re-pointed.
    # 2026-11-07, RM-712: the ORCHESTRATION_PLAN.md entries for
    # spike_cue.js:109-112 and dashboard/_state_cooldowns.py:18 (removed
    # 2026-08-11) left the budget with the DONE rows that carried them (now in
    # docs/ORCHESTRATION_PLAN_HISTORY.md, HISTORY scope).
    (
        "docs/LIVE_GAME_GATED_SYNC.md",
        "dashboard/_state_cooldowns.py:18",
        "DELETED",
        "The summoner + ultimate cooldown ledger backend was removed "
        "2026-08-11 - Riot bans tracking enemy summoner-spell cooldowns and "
        "forbids ultimate timers for every player.",
    ),
    (
        "CLAUDE.md",
        "dashboard.js:5055",
        "DELETED",
        "The Settled fence records that web/js/dashboard.js was quarantined "
        "(90c54ef5 -> docs/_archive/2026-05-18-dead-dashboard-js/) and that the "
        "_replayQueueLabel 920 bug died with it. The whole point of the line is "
        "that the file no longer exists.",
    ),
    (
        "docs/CHERRY_AUGMENT_SCAFFOLD_NOTES.md",
        "tools/gamepc_lcu_agent.py:1179",
        "DELETED",
        "Game-PC was retired from the pipeline (ADR-011) and the agent removed. "
        "The notes describe a handler that lived on the retired box.",
    ),
    (
        "docs/COST_TRACE.md",
        "dashboard/_champ_select.py:92",
        "ROT",
        "The row is stale in CONTENT, not just in line number: that file is now "
        "a 26-line facade delegating to _champ_select_deterministic, and its "
        "docstring says ZERO Anthropic call - while this row still claims "
        "HAIKU / record_anthropic_response. RE-STATED 2026-08-06: the row is "
        "now struck through and carries a dated CORRECTION paragraph below the "
        "matrix. The dead citation is KEPT ON PURPOSE so the champ_select_brief "
        "purpose key in old data/spend/*.json ledgers stays explainable - do "
        "not re-point it, there is no line 92 to point at.",
    ),
    (
        "docs/DS_COMPLETENESS_GAP.md",
        "docs/DAEMON_SLAYER.md:185-187",
        "HISTORICAL",
        "Same compaction of docs/DAEMON_SLAYER.md.",
    ),
    (
        "docs/DS_COMPLETENESS_GAP.md",
        "docs/DAEMON_SLAYER.md:191-193",
        "HISTORICAL",
        "Same compaction of docs/DAEMON_SLAYER.md.",
    ),
    (
        "docs/LIVE_GAME_GATED_SYNC.md",
        "docs/OVERLAY_BUILD_MASTER_PLAN.md:806-816",
        "HISTORICAL",
        "OVERLAY_BUILD_MASTER_PLAN.md was compacted to 351 lines and its tables "
        "relocated (the doc says so itself at :44).",
    ),
    (
        "docs/LIVE_GAME_GATED_SYNC.md",
        "tools/gamepc_lcu_agent.py:1179",
        "DELETED",
        "Same retired Game-PC agent. This row already flags itself PATH IS "
        "STALE in its own prose.",
    ),
    (
        "docs/LIVE_GAME_GATED_SYNC.md",
        "OVERLAY_BUILD_MASTER_PLAN.md:666",
        "HISTORICAL",
        "Same master-plan compaction. Cited as a PAIR with :828, so re-pointing "
        "only the flagged half would split a two-sided comparison.",
    ),
    (
        "docs/LIVE_GAME_GATED_SYNC.md",
        "docs/OVERLAY_BUILD_MASTER_PLAN.md:416",
        "HISTORICAL",
        "Same; F1-06 now sits at :90 but the row cites :416 vs :828 as a pair.",
    ),
    (
        "docs/LIVE_GAME_GATED_SYNC.md",
        "docs/OVERLAY_BUILD_MASTER_PLAN.md:817",
        "HISTORICAL",
        "Same; WP-E5 now sits at :64/:338 but the row cites :817 vs :823 as a "
        "pair.",
    ),
    # 2026-11-07, RM-712: the ORCHESTRATION_PLAN.md entries for
    # gemini_audit.ps1:32, _sync_base.py:114 and _connection.py:319 left the
    # budget with the DONE rows that carried them (now in
    # docs/ORCHESTRATION_PLAN_HISTORY.md, HISTORY scope).
    # RESOLVED 2026-08-31 (lane 8 cycle 41). The file grew from 1235 to 1310
    # lines when the id-list cap landed, so :1263 came back into range. The
    # verifier's caveat is why the doc row was ALSO re-pointed rather than
    # just un-listed here: :1263 landed on a COMMENT line, inside the right
    # function only by coincidence of an unrelated 75-line growth, and would
    # re-break on the next size change. docs/RC2_QA_CONSOLIDATED.md row 25
    # now reads `routes_pickban.py:1231 _serve_counter_picks` - the def line
    # plus the symbol, the same self-checking shape row 22 already uses, so
    # future drift grades MOVED instead of passing by luck.
    (
        "docs/research/RESEARCH_CONSOLIDATED_2026-07-28.md",
        "analysis.js:129-134",
        "EXTERNAL",
        "Third-party plugin under license review, not vendored (CLAUDE.md "
        "third-party lift gate). Never in this repo.",
    ),
    (
        "docs/research/RESEARCH_CONSOLIDATED_2026-07-28.md",
        "cache.js:64-65",
        "EXTERNAL",
        "Same external plugin under license review; never vendored here.",
    ),
    (
        "docs/research/RESEARCH_CONSOLIDATED_2026-07-28.md",
        "globalCache.js:77-78",
        "EXTERNAL",
        "Same external plugin under license review; never vendored here.",
    ),
    (
        "docs/research/RESEARCH_CONSOLIDATED_2026-07-28.md",
        "lcu.js:42",
        "EXTERNAL",
        "Same external plugin under license review; never vendored here.",
    ),
    (
        "docs/specs/FORWARD_LEAP_PLAN.md",
        "DS.md:15",
        "ROT",
        "No DS.md is tracked. Probably shorthand for docs/DAEMON_SLAYER.md, "
        "but that doc has since been compacted so the shorthand cannot be "
        "expanded AND re-pointed without asserting a line nobody wrote.",
    ),
    # DISCHARGED 2026-08-31 (lane 8 cycle 46). The entry below read
    # ("docs/specs/SPEC_data_provenance_guard_and_index.md", "ROADMAP.md:231",
    # "HISTORICAL", ...) and was removed because the guard asserts exact set
    # equality and the citation stopped being broken - but NOT because anything
    # was repaired. It was broken only because ROADMAP.md was 230 lines long, so
    # line 231 did not exist; a routine 2-line ROADMAP append made it resolve, and
    # it now points at an unrelated row. The cited string is a MENTION, not a live
    # pointer: the sentence at SPEC_data_provenance_guard_and_index.md:2005 exists
    # to record that this very cite went stale during an audit, so the spec must
    # NOT be "corrected". EXPECT THIS ENTRY TO RETURN the next time ROADMAP.md
    # drops below 231 lines. If the guard then reports it as NET-NEW, that is this
    # same historical debt resurfacing, not fresh rot - re-add it with this reason.
    # RE-ADDED 2026-09-01. The prediction above came true: the 2026-09-01 ROADMAP
    # size-budget relocation pass moved 24 closed pointer stubs to
    # docs/ROADMAP_HISTORY.md, dropping ROADMAP.md from 234 to 194 lines, so line
    # 231 no longer exists and the MENTION at SPEC_..._index.md:2005 is PAST_EOF
    # again. Same historical debt resurfacing, not fresh rot; the spec records that
    # this cite went stale during an audit and must NOT be "corrected".
    (
        "docs/specs/SPEC_data_provenance_guard_and_index.md",
        "ROADMAP.md:231",
        "HISTORICAL",
        "The cited string is a MENTION recording that this cite went stale during "
        "an audit, not a live pointer; ROADMAP.md is now 194 lines so line 231 is "
        "past EOF. Re-pointing it would falsify the spec's own record. Returns "
        "whenever ROADMAP.md drops below 231 lines (see the DISCHARGED note above).",
    ),
    (
        "docs/specs/SPEC_rm98_cast_rate_time_base.md",
        "project_ds_rm98_cast_rate_time_base.md:46-49",
        "EXTERNAL",
        "Perseus/memory file under ~/.claude/projects/.../memory/, outside the "
        "repo tree by design.",
    ),
    (
        "docs/specs/SPEC_rm98_cast_rate_time_base.md",
        "project_ds_ability_haste_measured_inert.md:43-45",
        "EXTERNAL",
        "Same Perseus/memory store outside the repo tree by design.",
    ),
    (
        "docs/specs/WP_C2_SPEC.md",
        "OVERLAY_BUILD_MASTER_PLAN.md:645",
        "HISTORICAL",
        "Master-plan compaction. Also content-stale: the spec says B4 is OPEN "
        "and the plan now records B4 DONE 2026-06-29, so a re-point would "
        "carry a false claim to a real line.",
    ),
    (
        "docs/specs/WP_C2_SPEC.md",
        "OVERLAY_BUILD_MASTER_PLAN.md:808",
        "HISTORICAL",
        "Same master-plan compaction; B4 status is now DONE, not OPEN.",
    ),
    (
        "docs/specs/WP_C2_SPEC.md",
        "docs/OVERLAY_BUILD_MASTER_PLAN.md:645",
        "HISTORICAL",
        "Same citation written with the docs/ prefix.",
    ),
    (
        "docs/specs/leap/LEAP-02-ds-staged-passives-gwen-kaisa.md",
        "DS.md:71",
        "ROT",
        "Same untracked DS.md shorthand as FORWARD_LEAP_PLAN.md.",
    ),
    (
        "docs/specs/leap/LEAP-03-onhit-consumer-completion.md",
        "docs/DAEMON_SLAYER.md:169-172",
        "HISTORICAL",
        "The spec's premise is that DAEMON_SLAYER.md STILL says six archetypes. "
        "It now says seven (line 81) and the work shipped, so re-pointing the "
        "number would preserve a claim that is measurably false.",
    ),
    (
        "docs/specs/leap/LEAP-03-onhit-consumer-completion.md",
        "docs/DAEMON_SLAYER.md:169",
        "HISTORICAL",
        "Same - the six-archetype line was corrected to seven.",
    ),
    (
        "docs/specs/leap/LEAP-03-onhit-consumer-completion.md",
        "docs/DAEMON_SLAYER.md:172",
        "HISTORICAL",
        "The 6-button picker-grid text was the second half of a :169 + :172 "
        "edit plan; both halves are now done (the :172 half on 2026-10-26, "
        "RM-922, which rewrote the UI bullet), so the spec's citation "
        "records a finished plan and re-pointing it would revive a fixed claim.",
    ),
    (
        "docs/specs/leap/LEAP-03-onhit-consumer-completion.md",
        "DAEMON_SLAYER.md:169",
        "HISTORICAL",
        "Same citation written without the docs/ prefix.",
    ),
    (
        "docs/qa/LOBBY_QA_2026-07-04.md",
        "ops/runtime/ui_recon/recon.py:40",
        "EXTERNAL",
        "ops/runtime/ is GITIGNORED runtime state, so this recon script was "
        "never tracked and no revision of this repo can host the line.",
    ),
    (
        "docs/qa/PGR_QA_2026-07-04.md",
        "recon.py:40",
        "EXTERNAL",
        "Same gitignored ops/runtime/ui_recon/recon.py, written here without "
        "its directory prefix.",
    ),
    (
        "docs/qa/PGR_QA_2026-07-04.md",
        "ops/runtime/ui_recon/recon.py:40",
        "EXTERNAL",
        "Same gitignored ops/runtime/ recon script, never tracked.",
    ),
    #
    # 2026-09-11. docs/ORCHESTRATION_PLAN.md shed its R227 and R226 findings
    # blocks to docs/ORCHESTRATION_PLAN_HISTORY.md (verbatim, sha256-proved) to
    # pull the newest | R<n> | row back inside the director's tail window. That
    # cut the plan from 948 lines to 796, which turned both citations below
    # PAST_EOF. Note the guard could not see them BEFORE the relocation even
    # though they were already content-stale: at 948 lines, :916-919 resolved to
    # the "STEP 3 DEFECT-CLASS ENUMERATION" paragraph, not the one quoted. A
    # resolvable-but-wrong line number is invisible to this guard by
    # construction; only running off the end exposed it.
    #
    (
        "docs/ORCHESTRATION_PLAN.md",
        "docs/ORCHESTRATION_PLAN.md:916-919",
        "HISTORICAL",
        "The R229 row cites the lines that CARRIED the self-staled 'exercised "
        "by no test of its own' premise, and says in the same breath that the "
        "sentence 'is struck and corrected in this commit'. The prose survives "
        "at docs/ORCHESTRATION_PLAN_HISTORY.md:986-989, but in its CORRECTED "
        "form - so a re-point would aim a 'said X' claim at lines that now say "
        "the opposite, which is the WP_C2_SPEC failure mode above: a false "
        "claim carried to a real line. The citation records a pre-correction "
        "state and cannot be repaired by renumbering.",
    ),
    (
        "docs/audits/LF_WRITER_DIRECT_COVERAGE_2026-09-11.md",
        "docs/ORCHESTRATION_PLAN.md:916-919",
        "HISTORICAL",
        "The same lines, cited by the dated audit that found the defect. This "
        "one is explicitly SHA-QUALIFIED in its own prose - 'at ca6f42554; "
        ":915-918 at 8ad4b6678' - and is followed by a blockquote of the "
        "pre-correction text. Re-pointing it at the history file would break "
        "the sha qualifier (that block did not exist there at ca6f42554) and "
        "leave the blockquote disagreeing with the lines it cites. A dated "
        "audit artifact records the tree it audited.",
    ),
    #
    # 2026-09-12's WAKEUP_NOTES.md -> ORCHESTRATION_PLAN.md:916-919 entry was
    # DISCHARGED on 2026-09-15 exactly as its own reason predicted: the wrap
    # block quoting that citation relocated to docs/history_notes.md (HISTORY
    # scope) under `scripts/wakeup_prune.py --keep 3`, the guard reported the
    # entry as no longer broken, and it was deleted here. That is the baseline
    # shrinking with the debt, not a regression - do not re-add it.
    #
) + tuple(
    # 2026-09-20. THE MISSION CONTROL WEB UI WAS RETIRED, so `web/mc/` and the
    # three panel test files are gone from the tree. Every citation below was
    # CORRECT when it was written and points into a file this change deleted.
    #
    # WHY THESE ARE BASELINED RATHER THAN REPAIRED, stated once for all 32.
    # Each cited line is EVIDENCE INSIDE A DATED ARTIFACT. The gap analysis
    # (docs/specs/mission_control_removal_gap_analysis.md) is the measurement
    # that the removal decision was taken FROM, and the two S10 documents are
    # the design and plan of the change that created the deleted files. Their
    # value is that they say what was true at the HEAD they were written
    # against - `0945ff334` for the analysis. Re-pointing any of these at a
    # surviving file would convert a true historical claim into a false
    # current one, which is RM-171's own failure class. Deleting the prose
    # would destroy the record of why the UI could be removed at all.
    #
    # THIS BLOCK IS NOT A LICENCE TO GROW. A LIVING doc must never be added
    # here for the same reason: the arm-then-confirm gate that these citations
    # describe was PORTED, not deleted, and it is documented where it now
    # lives (dashboard/_arm_confirm.py, tests/test_arm_confirm_server_gate.py)
    # with citations that resolve. If a future removal of `web/mc` prose in
    # any of these three files makes an entry stop being broken, the guard
    # will say so and the entry must be deleted here - the budget shrinks with
    # the debt.
    (doc, raw, "HISTORICAL",
     "Points into web/mc/ or a Mission Control panel test, all deleted when "
     "the MC web UI was retired on 2026-09-20. Evidence inside a dated "
     "artifact - see the block comment above for why it is not re-pointed.")
    for doc, raw in (
        # The gap analysis: the pre-removal surface inventory, as-of 0945ff334.
        ("docs/specs/mission_control_removal_gap_analysis.md", "mc.js:509"),
        ("docs/specs/mission_control_removal_gap_analysis.md", "web/mc/arm_confirm.js:21"),
        ("docs/specs/mission_control_removal_gap_analysis.md", "web/mc/arm_confirm.js:45"),
        ("docs/specs/mission_control_removal_gap_analysis.md", "web/mc/index.html:1-21"),
        ("docs/specs/mission_control_removal_gap_analysis.md", "web/mc/index.html:7"),
        ("docs/specs/mission_control_removal_gap_analysis.md", "web/mc/index.html:19"),
        ("docs/specs/mission_control_removal_gap_analysis.md", "web/mc/mc.js:92"),
        ("docs/specs/mission_control_removal_gap_analysis.md", "web/mc/mc.js:101"),
        ("docs/specs/mission_control_removal_gap_analysis.md", "web/mc/mc.js:133"),
        ("docs/specs/mission_control_removal_gap_analysis.md", "web/mc/mc.js:172-194"),
        ("docs/specs/mission_control_removal_gap_analysis.md", "web/mc/mc.js:320-343"),
        ("docs/specs/mission_control_removal_gap_analysis.md", "web/mc/mc.js:384-447"),
        ("docs/specs/mission_control_removal_gap_analysis.md", "web/mc/mc.js:537-538"),
        ("docs/specs/mission_control_removal_gap_analysis.md", "web/mc/mc.js:542-543"),
        ("docs/specs/mission_control_removal_gap_analysis.md", "web/mc/mc.js:544"),
        ("docs/specs/mission_control_removal_gap_analysis.md", "web/mc/mc.js:554-557"),
        ("docs/specs/mission_control_removal_gap_analysis.md", "web/mc/mc.js:560"),
        ("docs/specs/mission_control_removal_gap_analysis.md", "web/mc/mc.js:566"),
        ("docs/specs/mission_control_removal_gap_analysis.md", "web/mc/mc.js:567"),
        ("docs/specs/mission_control_removal_gap_analysis.md", "web/mc/mc.js:572-579"),
        ("docs/specs/mission_control_removal_gap_analysis.md", "web/mc/mc.js:583-590"),
        ("docs/specs/mission_control_removal_gap_analysis.md", "web/mc/mc.js:595-599"),
        ("docs/specs/mission_control_removal_gap_analysis.md", "web/mc/mc.js:617-637"),
        ("docs/specs/mission_control_removal_gap_analysis.md", "web/mc/mc.js:643-644"),
        ("docs/specs/mission_control_removal_gap_analysis.md", "web/mc/mc.js:687-690"),
        ("docs/specs/mission_control_removal_gap_analysis.md", "web/mc/mc.js:700-703"),
        ("docs/specs/mission_control_removal_gap_analysis.md", "web/mc/mc.js:894-895"),
        # The S10 plan and design: they created the panel tests now deleted.
        ("docs/superpowers/plans/2026-07-31-mission-control-s10-decouple.md",
         "test_mission_control_panel.py:4-5"),
        ("docs/superpowers/plans/2026-07-31-mission-control-s10-decouple.md",
         "test_interrupt_panel.py:5"),
        ("docs/superpowers/plans/2026-07-31-mission-control-s10-decouple.md",
         "test_interrupt_panel.py:213"),
        ("docs/superpowers/specs/2026-07-31-mission-control-s10-decouple-design.md",
         "test_mission_control_panel.py:4"),
        ("docs/superpowers/specs/2026-07-31-mission-control-s10-decouple-design.md",
         "test_interrupt_panel.py:5"),
    )
) + tuple(
    # 2026-10-25, RM-292 (b). THE TFT PBE COACH SUBSYSTEM WAS DELETED:
    # coaches/tft_pbe_coach.py and tft/tft_pbe_engine.py are gone, and
    # coaches/__init__.py lost its dead loader (so its :66 is past the end).
    # Adjudicated DELETE: reachable only through coaches/__init__.py
    # load_coach, which had no caller since the initial commit (pinned by
    # tests/test_rm292b_pbe_coach_retired.py).
    #
    # Every BACKLOG.md citation below sits in a retained shipped / closed /
    # filed row body (RM-130, RM-211, RM-258, RM-286, RM-292, RM-314, RM-316,
    # RM-364, RM-845, RM-858) recording what was measured in those files
    # when the row was written. Re-pointing them is not possible - no
    # surviving file holds that code - and rewriting the bodies would make
    # each row assert something it never asserted. The research refill is a
    # dated artifact. Same treatment as the MC block above, and the same
    # rule: a living doc does not belong in this family (the one living-doc
    # citation, the docs/COST_TRACE.md tft_pbe matrix row, was removed from
    # the doc instead, and its ROT entry with it).
    (doc, raw, "HISTORICAL",
     "Points into the TFT PBE coach subsystem deleted by RM-292 (b) on "
     "2026-10-25, from a retained row body or dated artifact - see the "
     "block comment above for why it is not re-pointed.")
    for doc, raw in (
        ("BACKLOG.md", "coaches/__init__.py:66"),            # RM-292
        ("BACKLOG.md", "coaches/tft_pbe_coach.py:100"),      # RM-292
        ("BACKLOG.md", "tft/tft_pbe_engine.py:395"),         # RM-292
        ("BACKLOG.md", "tft/tft_pbe_engine.py:423"),         # RM-292
        ("BACKLOG.md", "coaches/tft_pbe_coach.py:4-10"),     # RM-845
        ("BACKLOG.md", "tft/tft_pbe_engine.py:24-25"),       # RM-845
        ("BACKLOG.md", "tft/tft_pbe_engine.py:189"),         # RM-364
        ("BACKLOG.md", "tft/tft_pbe_engine.py:357"),         # RM-364
        ("BACKLOG.md", "tft/tft_pbe_engine.py:348"),         # RM-314
        ("BACKLOG.md", "tft/tft_pbe_engine.py:353"),         # RM-286
        ("BACKLOG.md", "tft/tft_pbe_engine.py:422"),         # RM-258
        ("BACKLOG.md", "tft/tft_pbe_engine.py:428"),         # RM-211
        ("BACKLOG.md", "tft/tft_pbe_engine.py:433"),         # RM-316
        ("BACKLOG.md", "tft/tft_pbe_engine.py:86"),          # RM-858
        ("BACKLOG.md", "tft_pbe_engine.py:118"),             # RM-130
        ("docs/_research_refill_2026-09-05.md", "tft/tft_pbe_engine.py:420"),
    )
) + tuple(
    # 2026-10-28, RM-721 (c) and (d) (session 144 repo lane). Three dead
    # launchers were ARCHIVED with git mv: ops/loop/spawn_lanes.ps1 to
    # docs/_archive/2026-07/ (pinned by
    # tests/test_orphan_ops_loop_spawn_lanes_rm721.py), and
    # ops/autostart_on_login.bat + ops/launch_new_system.bat to
    # docs/_archive/2026-10/ (pinned by
    # tests/test_orphan_ops_legacy_bat_chain_rm721.py). The archived copies
    # keep the cited lines, but the guard resolves the ops/ path, which is no
    # longer tracked.
    #
    # Every citation below sits in a retained row body (BACKLOG RM-721), a
    # dated audit / spec, or a dated "verified 2026-07-26" snapshot list
    # (docs/handoff/POWERSHELL_7_MIGRATION.md) recording the file as it stood
    # when measured; re-pointing them at the archive would make each say it
    # measured a path it never measured. ONE is a living doc:
    # docs/PACKAGING_PLAN.md S7 lists launch_new_system.bat:18 among the
    # kill-by-image scripts. That file is the main session's in s144 (lane
    # exclusions), so its sentence is a merger follow-up; when it is
    # re-worded, the guard reports the entry as no longer broken and it is
    # deleted here.
    (doc, raw, "HISTORICAL",
     "Points into a launcher archived by RM-721 (c) / (d) on 2026-10-28, "
     "from a retained row body or dated artifact - see the block comment "
     "above for why it is not re-pointed.")
    for doc, raw in (
        ("BACKLOG.md", "ops/autostart_on_login.bat:19"),
        ("BACKLOG.md", "ops/launch_new_system.bat:37"),
        ("BACKLOG.md", "ops/launch_new_system.bat:9-10"),
        ("docs/PACKAGING_PLAN.md", "ops/launch_new_system.bat:18"),
        ("docs/audits/2026-10-09-repo-review-findings.md", "ops/loop/spawn_lanes.ps1:20"),
        ("docs/audits/2026-10-09-repo-review-findings.md", "ops/loop/spawn_lanes.ps1:21"),
        ("docs/audits/2026-10-09-repo-review-findings.md", "ops/loop/spawn_lanes.ps1:26"),
        ("docs/audits/2026-10-09-repo-review-findings.md", "ops/loop/spawn_lanes.ps1:27"),
        ("docs/handoff/POWERSHELL_7_MIGRATION.md", "ops/launch_new_system.bat:36"),
        ("docs/specs/2026-09-20-shared-git-root-bucket-rc-share-scan.md",
         "ops/autostart_on_login.bat:7"),
        ("docs/specs/mission_control_removal_gap_analysis.md", "ops/loop/spawn_lanes.ps1:7"),
    )
) + tuple(
    # 2026-11-06, RM-713 (a) slice (session 144 repo lane, cycle 301). Two
    # dated no-reader artifacts were ARCHIVED with git mv:
    # ops/loop/CDRAGON_FLIP_FINDINGS.md to docs/_archive/2026-06/ and
    # ops/tls/_bridge_msg.txt to docs/_archive/2026-04/ (pinned by
    # tests/test_rm713_dated_artifact_archive_s144p301.py). The cited lines
    # sit in the RM-713 row body and the dated 2026-10-09 repo-review findings,
    # which record the files as they stood where they were measured;
    # re-pointing them would make each say it measured a path it never
    # measured. BACKLOG.md is the research lane's in s144, so the RM-713 row
    # refresh is a merger follow-up; when it is re-worded the guard reports
    # the entry as no longer broken and it is deleted here.
    # 2026-11-08, RM-713 (a) remainder (session 144 queue lane, cycle 179):
    # tools/AUTO_OPS_VERB_EXPANSION_GATE_PROBE.md moved with git mv to
    # docs/_archive/2026-05/ (pinned by tests/test_rm713_a_remainder_archive.py);
    # its one guarded cite in the RM-713 row body was re-worded by the s156 C1
    # row refresh, so that entry is deleted (s156 C9 merger). The living plan
    # doc's two cites were re-pointed to the archived path instead.
    (doc, raw, "HISTORICAL",
     "Points into an artifact archived by RM-713 (a) (2026-11-06 / 2026-11-08), from the "
     "retained RM-713 row body or a dated findings doc - see the block "
     "comment above for why it is not re-pointed.")
    for doc, raw in (
        ("BACKLOG.md", "ops/loop/CDRAGON_FLIP_FINDINGS.md:1"),
        ("BACKLOG.md", "ops/loop/CDRAGON_FLIP_FINDINGS.md:7"),
        ("BACKLOG.md", "ops/tls/_bridge_msg.txt:1-3"),
        ("docs/audits/2026-10-09-repo-review-findings.md", "ops/tls/_bridge_msg.txt:3"),
        ("docs/audits/2026-10-09-repo-review-findings.md", "ops/tls/_bridge_msg.txt:7"),
        ("docs/audits/2026-10-09-repo-review-findings.md", "ops/tls/_bridge_msg.txt:12"),
    )
) + tuple(
    # 2026-11-07, RM-712 (session 144 queue lane). docs/ORCHESTRATION_PLAN.md
    # moved every DONE round, the old findings entries and the R229 findings
    # block VERBATIM into docs/ORCHESTRATION_PLAN_HISTORY.md (four blocks, each
    # sha256-pinned by tests/test_orchestration_plan_relocation_rm712.py), so
    # the plan shrank from 818 lines to about 108 and the plan line numbers
    # below now run past its end. Each one is a dated citation of the plan as
    # it stood: the RM-712 row body naming the duplicate heading it was filed
    # against, a gated row's SOURCE line, and two LEAP specs' "Closes:" /
    # evidence lines. Re-pointing them at the history file would make each
    # claim a line number in a file it never cited. BACKLOG.md is the research
    # lane's and docs/LIVE_GAME_GATED_SYNC.md the gated lane's in s144; when a
    # row there is re-worded the guard reports the entry as no longer broken
    # and it is deleted here.
    (doc, raw, "HISTORICAL",
     "Cites a docs/ORCHESTRATION_PLAN.md line that RM-712 relocated verbatim "
     "to docs/ORCHESTRATION_PLAN_HISTORY.md on 2026-11-07 - see the block "
     "comment above for why it is not re-pointed.")
    for doc, raw in (
        ("BACKLOG.md", "docs/ORCHESTRATION_PLAN.md:243"),
        ("docs/LIVE_GAME_GATED_SYNC.md", "docs/ORCHESTRATION_PLAN.md:296"),
        ("docs/specs/leap/LEAP-04-build-order-precompute-backfill.md",
         "docs/ORCHESTRATION_PLAN.md:358"),
        ("docs/specs/leap/LEAP-04-build-order-precompute-backfill.md",
         "docs/ORCHESTRATION_PLAN.md:362"),
        ("docs/specs/leap/LEAP-07-build-coherence-calibration-r2.md",
         "ORCHESTRATION_PLAN.md:354"),
        ("docs/specs/leap/LEAP-07-build-coherence-calibration-r2.md",
         "docs/ORCHESTRATION_PLAN.md:360"),
        ("docs/specs/leap/LEAP-07-build-coherence-calibration-r2.md",
         "docs/ORCHESTRATION_PLAN.md:362"),
    )
) + (
    # 2026-11-09, S144-U-258 (session 144 uiux lane). The never-rendered
    # minimap canvas stack and its painters were retired, so map_state.js
    # shrank from 752 lines to 464 and main.js from 8419 to 8400, and the two
    # citations below now run past the end of their file. Both are dated
    # reads, not live pointers: the RM-125 table is the glyph census "measured
    # at commit 35c6730f" (that map_state.js glyph is gone - the module left
    # the ASCII baseline at S144-U-256), and the BACKLOG.md RM-1658 row says
    # "file:line as read at b0eb6698b". Re-pointing either would make it
    # claim a line it never read. BACKLOG.md is the research lane's in s144;
    # when that row is re-worded the guard reports the entry as no longer
    # broken and it is deleted here.
    (
        "docs/RM125_web_live_glyph_adjudication.md",
        "web/js/panels/map_state.js:699",
        "HISTORICAL",
        "The RM-125 live-glyph census row for a map_state.js separator, as "
        "measured at 35c6730f; the module is 464 lines after S144-U-258 and "
        "carries no live glyph since S144-U-256.",
    ),
    (
        "BACKLOG.md",
        "main.js:8390-8405",
        "HISTORICAL",
        "The RM-1658 row's main.js cite is 'file:line as read at b0eb6698b'; "
        "main.js is 8400 lines after S144-U-258 removed two dead blocks, so "
        "the sha-qualified range runs past the end of today's file.",
    ),
) + tuple(
    # 2026-11-09, S144-U-260 (session 144 uiux lane). The never-rendered
    # WHAT WENT view was retired, so right_now.js shrank from 577 lines to
    # 552 and web/index.html from 2513 to 2501. The RM-125 census rows below
    # are the same dated read as the S144-U-258 entry above ("measured at
    # 35c6730f"): their glyph lines already sat elsewhere before this cut
    # (today 474-477), so re-pointing them would make the census claim a
    # line it never read.
    (doc, raw, "HISTORICAL",
     "An RM-125 live-glyph census cite into right_now.js as measured at "
     "35c6730f; the module is 552 lines after S144-U-260 retired the WHAT "
     "WENT render.")
    for doc, raw in (
        ("docs/RM125_web_live_glyph_adjudication.md", "web/js/panels/right_now.js:563"),
        ("docs/RM125_web_live_glyph_adjudication.md", "web/js/panels/right_now.js:563-565"),
        ("docs/RM125_web_live_glyph_adjudication.md", "web/js/panels/right_now.js:564"),
        ("docs/RM125_web_live_glyph_adjudication.md", "web/js/panels/right_now.js:565"),
        ("docs/RM125_web_live_glyph_adjudication.md", "web/js/panels/right_now.js:566"),
    )
) + (
    # Same cut: docs/PACKAGING_PLAN.md S15 is a LIVING doc whose second
    # inline <script> now sits at web/index.html:2494, so this one IS
    # repairable - but the plan is main-session-owned in s144 (lane
    # exclusions). Merger follow-up: re-point it to :2494, then delete this
    # entry (the guard reports it as no longer broken).
    (
        "docs/PACKAGING_PLAN.md",
        "web/index.html:2507",
        "ROT",
        "S15's CSP blocker cites the second inline <script>, which is at "
        "web/index.html:2494 (it was already at 2506, not 2507, before "
        "S144-U-260 cut the file to 2501 lines and pushed the cite past the "
        "end); the plan is the main session's in s144, so a lane cannot "
        "re-point it.",
    ),
) + tuple(
    # 2026-11-09, S144-U-261 (session 144 uiux lane). The dead tower / team
    # score / game time chip writes were retired, so map_state.js shrank
    # from 464 lines to 446. These RM-125 census rows are the same dated
    # read as the S144-U-258 entry above ("measured at 35c6730f"); the zone
    # labels they name already sat elsewhere before this cut, so
    # re-pointing them would make the census claim a line it never read.
    (doc, raw, "HISTORICAL",
     "An RM-125 live-glyph census cite into map_state.js as measured at "
     "35c6730f; the module is 446 lines after S144-U-261 retired the dead "
     "chip writes.")
    for doc, raw in (
        ("docs/RM125_web_live_glyph_adjudication.md", "web/js/panels/map_state.js:452"),
        ("docs/RM125_web_live_glyph_adjudication.md", "web/js/panels/map_state.js:456"),
    )
) + (
    # 2026-11-09, S144-U-262 (session 144 uiux lane). The never-rendered
    # Map State objective rows, their 1 s countdown tick and their CSS were
    # retired: map_state.js shrank from 446 lines to 348, item_build.css
    # from 500 to 454 and grid.css from 88 to 58. Each cite below is a
    # dated read that named lines this cut removed or moved, so re-pointing
    # would make it claim a line it never read.
    (
        "docs/RM125_web_live_glyph_adjudication.md",
        "web/js/panels/map_state.js:439",
        "HISTORICAL",
        "An RM-125 live-glyph census cite into map_state.js as measured at "
        "35c6730f; the module is 348 lines after S144-U-262 retired the "
        "objective rows and their countdown tick.",
    ),
    (
        "docs/qa/DESIGN_SYSTEM_MAP_2026-07-22.md",
        "grid.css:68",
        "HISTORICAL",
        "The 2026-07-22 design-system map's fintech-RGB census; grid.css is "
        "58 lines after S144-U-262 retired the dead objective column and "
        "chip-row rules that sat near the cited line.",
    ),
    (
        "docs/qa/DESIGN_SYSTEM_MAP_2026-07-22.md",
        "item_build.css:163-498",
        "HISTORICAL",
        "The 2026-07-22 design-system map's fintech-RGB census range; "
        "item_build.css is 454 lines after S144-U-262 retired the objective "
        "countdown cues and progress fill (two of the cited halos).",
    ),
) + tuple(
    # 2026-11-09, S144-U-265 (session 144 uiux lane). The never-rendered
    # NEXT panel was retired and its module web/js/panels/next.js deleted.
    # These RM-125 census rows are the same dated read as the S144-U-258
    # entry above ("measured at 35c6730f"); the glyphs they name left the
    # tree with the module, so there is no line to re-point them to.
    (doc, raw, "DELETED",
     "An RM-125 live-glyph census cite into web/js/panels/next.js as "
     "measured at 35c6730f; S144-U-265 deleted the module with the "
     "never-rendered NEXT panel.")
    for doc, raw in (
        ("docs/RM125_web_live_glyph_adjudication.md", "web/js/panels/next.js:36"),
        ("docs/RM125_web_live_glyph_adjudication.md", "web/js/panels/next.js:62"),
        ("docs/RM125_web_live_glyph_adjudication.md", "web/js/panels/next.js:66"),
        ("docs/RM125_web_live_glyph_adjudication.md", "web/js/panels/next.js:150"),
        ("docs/RM125_web_live_glyph_adjudication.md", "web/js/panels/next.js:151"),
        ("docs/RM125_web_live_glyph_adjudication.md", "web/js/panels/next.js:173"),
    )
) + (
    # Same cut: web/index.html shrank from 2481 lines to 2469, so the
    # BACKLOG.md RM-1658 row's badge cite ("file:line as read at
    # b0eb6698b") now runs past the end. It is a sha-qualified read like
    # the main.js:8390-8405 entry above; BACKLOG.md is the research
    # lane's in s144, so a lane does not re-word it.
    (
        "BACKLOG.md",
        "web/index.html:2475",
        "HISTORICAL",
        "The RM-1658 row's #advisory-badge cite is 'file:line as read at "
        "b0eb6698b'; web/index.html is 2469 lines after S144-U-265 retired "
        "the NEXT panel markup, so the sha-qualified line runs past the end.",
    ),
) + tuple(
    # S144-R-19 (a) (lane queue, 7fadbe3f99) moved vision_server/_game_window.py
    # to core/game_window.py with no re-export shim. These BACKLOG.md research
    # cites are dated reads of the file at its old path (the cycle 123 / 245
    # blocks and the swallow census); the research lane owns that prose, so a
    # lane does not re-word it. The code is unchanged at the new path.
    (doc, raw, "HISTORICAL",
     "A dated BACKLOG research read of vision_server/_game_window.py at its "
     "old path; S144-R-19 (a) moved the file to core/game_window.py with no "
     "shim, so the old path no longer resolves.")
    for doc, raw in (
        ("BACKLOG.md", "vision_server/_game_window.py:61"),
        ("BACKLOG.md", "vision_server/_game_window.py:134-169"),
        ("BACKLOG.md", "_game_window.py:188"),
        ("BACKLOG.md", "_game_window.py:292"),
    )
)

_REASON_FAMILIES = frozenset({"EXTERNAL", "DELETED", "HISTORICAL", "ROT"})


class CitationBaselineIntegrity(unittest.TestCase):
    """The baseline itself must stay honest."""

    def test_every_entry_carries_a_real_reason(self) -> None:
        for doc, raw, family, why in _KNOWN_BROKEN:
            with self.subTest(entry=f"{doc} {raw}"):
                self.assertIn(family, _REASON_FAMILIES, "unknown reason family")
                self.assertGreaterEqual(
                    len(why), 40, "a one-word excuse is not a reason"
                )

    def test_no_duplicate_entries(self) -> None:
        keys = [(d, r) for d, r, _, _ in _KNOWN_BROKEN]
        self.assertEqual(len(keys), len(set(keys)), "duplicate baseline key")

    def test_baseline_is_confined_to_the_guarded_scope(self) -> None:
        # An entry outside `in_scope` could never be produced by the audit, so
        # it would sit here forever looking like coverage while guarding air.
        for doc, raw, _, _ in _KNOWN_BROKEN:
            with self.subTest(entry=f"{doc} {raw}"):
                self.assertTrue(ca.in_scope(doc), f"{doc} is not a guarded doc")


class CitationDriftGuard(unittest.TestCase):
    def setUp(self) -> None:
        self.rows = ca.audit(REPO_ROOT)

    def test_the_audit_actually_found_citations(self) -> None:
        # Anti-vacuity floor. If the extractor regex or the scope fence ever
        # breaks, every assertion below passes trivially against an empty
        # census. The living docs carried 1918 citations when this was
        # written; 500 is a floor, not a target.
        self.assertGreater(
            len(self.rows), 500, "citation extraction collapsed - guard is blind"
        )

    def test_no_net_new_broken_citation(self) -> None:
        observed = {(r.doc, r.raw) for r in ca.broken(self.rows)}
        expected = {(d, r) for d, r, _, _ in _KNOWN_BROKEN}

        new = sorted(observed - expected)
        fixed = sorted(expected - observed)

        msg = []
        if new:
            msg.append(
                "NET-NEW broken citations (a doc now cites a file that is not "
                "tracked, or a line past the end of one). Fix the citation, or "
                "add it to _KNOWN_BROKEN WITH A REASON:\n"
                + "\n".join(f"    {d}  ->  {c}" for d, c in new)
            )
        if fixed:
            msg.append(
                "These baseline entries are NO LONGER broken. Delete them from "
                "_KNOWN_BROKEN so the budget shrinks with the debt:\n"
                + "\n".join(f"    {d}  ->  {c}" for d, c in fixed)
            )
        self.assertEqual(observed, expected, "\n\n".join(msg))


class CitationAuditMechanics(unittest.TestCase):
    """Pin the extractor's behaviour so the guard cannot go quietly blind."""

    def test_extracts_plain_and_range_citations(self) -> None:
        got = ca.extract_citations("see `core/foo.py:12` and `a/b.js:5-9`", "d.md")
        self.assertEqual(
            [(c.path, c.start, c.end) for c in got],
            [("core/foo.py", 12, 12), ("a/b.js", 5, 9)],
        )

    def test_ignores_host_port_and_version_shapes(self) -> None:
        # These are the shapes that made an open-ended suffix regex unusable.
        noise = "https://127.0.0.1:8888/api  ENGINE 1.235.0  DS :8860  at 12:30"
        self.assertEqual(ca.extract_citations(noise, "d.md"), [])

    def test_append_only_history_is_not_guarded(self) -> None:
        for doc in (
            "docs/LEDGER.md",
            "docs/history_notes.md",
            "docs/ROADMAP_HISTORY.md",
            "docs/_archive/anything.md",
        ):
            with self.subTest(doc=doc):
                self.assertEqual(ca.scope_of(doc), ca.HISTORY)

    def test_dated_measurement_artifacts_are_not_guarded(self) -> None:
        # Added 2026-09-12 with the exclusion itself. `docs/_rescore/**`,
        # `docs/_overlap/**`, `docs/_rsc_score/**` and `docs/_scratch_*.md` are
        # single-run working
        # files that QUOTE broken citations as their subject matter, including
        # two FABRICATED NEEDLES a false-positive measurement invented as
        # positive controls. Budgeting them would force a fabricated citation
        # into the baseline. `docs/_overlap/**` is additionally FROZEN - its
        # result is published, so the quoted citation cannot be repaired at
        # source without invalidating the measurement.
        #
        # `docs/_rsc_score/**` joined the class 2026-09-12 for the SAME reason
        # and by the same mechanism, one commit after `docs/_overlap/**` did:
        # `rc198_blinded.md:1121` is a blinded corpus row whose own `claim`
        # text quotes `ORCHESTRATION_PLAN.md:916-919`. Its pre-registration
        # states in its first paragraph that it is not amended after the
        # numbers come in, so repairing the citation at source would invalidate
        # a completed measurement. The gate did not cover what was added after
        # it (`feedback_gate_does_not_cover_what_you_add_after_it`).
        for doc in (
            "docs/_rescore/ROWS_PINNED.md",
            "docs/_rescore/chunk4_rows.md",
            "docs/_overlap/sample_60_blinded.md",
            "docs/_overlap/scores_A.md",
            "docs/_rsc_score/rc198_blinded.md",
            "docs/_rsc_score/scores_cal_1.md",
            "docs/_scratch_fparm_B.md",
            "docs/_scratch_gitbucket_D.md",
        ):
            with self.subTest(doc=doc):
                self.assertEqual(ca.scope_of(doc), ca.HISTORY)

    def test_the_artifact_exclusion_is_not_too_wide(self) -> None:
        # The failure mode of any exclusion is that it quietly swallows the
        # living docs and the guard degrades into an always-pass. These names
        # are all adjacent to the excluded class - a DATED consolidated file, a
        # dated audit, and three other `docs/_` names - and every one of them
        # must stay budgeted. A blanket `docs/_` or `docs/*2026-*` rule fails
        # here, which is the point.
        for doc in (
            "docs/REFUTATION_GATE_BACKTEST_2026-09-12.md",
            "docs/audits/LF_WRITER_DIRECT_COVERAGE_2026-09-11.md",
            "docs/_outbound_2026-09-12-2100-from-RC.md",
            "docs/_draft_fleet_reply_2026-09-12.md",
            "docs/_research_refill_2026-09-05.md",
            # Near-miss on the 2026-09-12 `docs/_rsc_score/` prefix: a FILE
            # whose name starts with the same characters is NOT the directory,
            # and a prefix written without its trailing slash would swallow it.
            "docs/_rsc_score_notes.md",
        ):
            with self.subTest(doc=doc):
                self.assertEqual(ca.scope_of(doc), ca.GUARDED)

    def test_the_artifact_exclusion_still_matches_real_files(self) -> None:
        # An exclusion whose prefixes match nothing is dead rule text that
        # reads as coverage. Assert from the git INDEX that the class is
        # non-empty, and that it is a bounded slice rather than the tree.
        docs = [p for p in ca.tracked_files(REPO_ROOT) if p.endswith(".md")]
        self.assertGreater(len(docs), 100, "tracked-doc enumeration collapsed")
        # RM-496: read the REAL exclusion (`ca._HISTORY_PREFIXES` through
        # `ca.scope_of`) rather than a retyped copy of the prefix list - a
        # copy kept this test green with the real prefixes emptied.
        artifact_prefixes = tuple(
            p for p in ca._HISTORY_PREFIXES if p != "docs/_archive/")
        self.assertTrue(artifact_prefixes, "artifact prefixes emptied")
        excluded = [
            d
            for d in docs
            if d.startswith(artifact_prefixes)
            and ca.scope_of(d) == ca.HISTORY
        ]
        self.assertGreater(len(excluded), 0, "artifact exclusion matches nothing")
        guarded = [d for d in docs if ca.scope_of(d) == ca.GUARDED]

        # The "did it eat the guarded corpus" half was a RATIO
        # (guarded > excluded * 4) until 2026-09-12, when it went red at
        # excluded 40 / guarded 143 without any living doc having been
        # excluded. The ratio was the wrong instrument: it couples a guard on
        # the LIVING corpus to the size of an APPEND-ONLY artifact class that
        # grows every time a measurement is run, so a single busy session can
        # red it while the property it names is untouched. Loosening the
        # constant would only defer the same false red. Both halves below
        # assert the property directly instead.
        #
        # (a) The exclusion is bounded BY CONSTRUCTION: every prefix-excluded
        #     doc lives under `docs/_`, so it can never reach a living doc at
        #     the repo root or under a guarded subtree.
        stray = sorted(d for d in excluded if not d.startswith("docs/_"))
        self.assertEqual(stray, [], "artifact exclusion reached outside docs/_")

        # (b) Every doc the guard exists FOR is still guarded, named
        #     explicitly rather than counted.
        for living in (
            "CLAUDE.md",
            "ROADMAP.md",
            "BACKLOG.md",
            "README.md",
            "WAKEUP_NOTES.md",
            "docs/ARCHITECTURE.md",
            "docs/OPERATIONS.md",
        ):
            with self.subTest(living=living):
                self.assertIn(living, guarded)
        self.assertGreater(len(guarded), 100, "guarded corpus collapsed")

    def test_living_docs_are_guarded(self) -> None:
        for doc in (
            "CLAUDE.md",
            "BACKLOG.md",
            "docs/ARCHITECTURE.md",
            "WAKEUP_NOTES.md",
            "docs/handoff/x.md",
            "docs/qa/x.md",
        ):
            with self.subTest(doc=doc):
                self.assertEqual(ca.scope_of(doc), ca.GUARDED)

    def test_unguarded_is_a_distinct_scope_not_history(self) -> None:
        # The whole point of the three-way split: `ops/loop/director_prompt.md`
        # is LIVE LOOP INPUT carrying a broken citation. If it collapsed into
        # HISTORY it would read as "correct as written", which it is not.
        for doc in (
            "ops/audit/P2_FINDINGS.md",
            "ops/loop/director_prompt.md",
            "agents/daemon_slayer/CHANGELOG.md",
        ):
            with self.subTest(doc=doc):
                self.assertEqual(ca.scope_of(doc), ca.UNGUARDED)

    def test_scope_is_total(self) -> None:
        # Every tracked .md must land in exactly one of the three groups; a
        # doc that classified as nothing would be silently uncounted.
        valid = {ca.GUARDED, ca.HISTORY, ca.UNGUARDED}
        docs = [p for p in ca.tracked_files(REPO_ROOT) if p.endswith(".md")]
        self.assertGreater(len(docs), 100, "tracked-doc enumeration collapsed")
        self.assertTrue(all(ca.scope_of(d) in valid for d in docs))


if __name__ == "__main__":
    unittest.main()
