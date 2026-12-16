> **RACE GUARDS (FLEET-KIT v12, FLEET-COMMON item 16; MAIN 2026-10-08 2031 ORDER step 5).** Enforced by the kit hook `ops/fleet_kit/fleet_claims.py` (PreToolUse + SubagentStop in the project settings), not by this text.
> 1. Every `git commit` / `git push` runs through the tree's git lock: `python ops/fleet_kit/fleet_gitlock.py run --owner <id> -- git commit -F <tmpfile>` (same shape for `git push ...`). Python code uses `fleet_gitlock.git_lock(dir, owner)`. A bare commit or push is denied.
> 2. A WHOLE suite (pytest naming no test file) runs through the machine-wide gate: `python ops/fleet_kit/fleet_suite_gate.py run --owner <id> -- <suite cmd>`. A slice that names its test files needs no gate.
> 3. `<id>` is your own claims owner id, `<session_id>.<agent_id>` (`.main` in a main thread); a deny reason names it. The hook also denies an edit, a redirect or a `git add` of a file another live agent holds - leave that file to its agent.

> **SCRATCH (CLAUDE.md SCRATCH ROOT, MAIN ORDER 2026-11-16 2145).** Put every scratch / temp / probe / tmpfile under `<scratch>` (`python ops/loop/scratch_root.py`) or the session scratchpad; absolute paths only; never `..` out of a worktree; never write at a drive root or through `/mnt/<x>/`; MSYS paths keep their leading slash.

LANE R - DEEP RESEARCH (2026-07-16 night run, headless, autonomous, zero questions).
You are in a dedicated git worktree on branch docs/research-20260716. Wall-clock target
3h max: at cap, commit what exists, push, exit cleanly. Chat output caveman ultra.

TASKS (fan out subagents; web research via WebSearch/WebFetch):
1. DS meta-valuation: real-meta build habits vs DS ranking for the champs flagged in
   memory feedback_ds_sweep_meta_valuation_research. START with Kai'Sa poke -> Manamune
   (memory project_ds_sweep_kaisa_poke_manamune): does the current meta run it, at what
   win/pick rate, and does the DS poke build value it - cite DS scorer file:line for the
   current treatment. Then 4-6 more champs where meta habit and DS reco likely diverge.
2. Patch 16.15 lookahead: item/champ changes that will hit DS ENGINE ingest next patch,
   including the shield-lerp next-patch-gated item. Sources: official patch preview,
   reliable patch-note aggregators.
3. Competitor feature lifts (Section 7b 6-point depth): findings go ONLY to
   %USERPROFILE%\Desktop\research-20260716.md - NEVER into the repo (name-scrub
   rule; no competitor names in repo content or commit messages).

OUTPUT: NEW files only, under docs/_archive/2026-07-28-research-consolidation/2026-07-16-*.md (one per task 1 and 2),
cited (URL + access date), 7-bit ASCII, no em/en dashes. NO edits to existing files,
NO engine/code changes, NO restarts, NO test-suite runs (Tier-0).

LANDING: commit on this branch (git commit -F tmpfile, ASCII msg; a UNIQUE tmpfile
commitmsg-<session>-<task>.txt written in its own call, read back with git diff --cached
--stat before the commit - RM-2118). Then try landing to
main: git fetch origin; git merge origin/main (never rebase); git push origin HEAD:main - retry x3 on
race (other autonomous lanes push tonight). If still refused, push the branch
(git push -u origin docs/research-20260716) and stop. Final act: append a 5-line summary
to ops/loop/reports/lane_research.done.txt in the MAIN checkout (the repo root, not this worktree).
