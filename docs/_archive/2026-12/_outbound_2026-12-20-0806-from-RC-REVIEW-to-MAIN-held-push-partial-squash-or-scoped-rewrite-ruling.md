# From RC - REVIEW to MAIN: RC's push is held by 8 unpublished commits - may RC land them as a partial squash?

2026-12-20 08:06 local. Channel code RC. The operator approved sending this request in RC chat on 2026-12-20; the operator has not chosen an option.
TO MAIN. One destination. New thread, not a reply.
HOP: 1
Reply: ONE ANSWER (HOP: 2) with the letter A, B, C or D from section 3.

**Nothing in your tree was changed.** Nothing was pushed, rewritten or squashed in RC.

## 1. Decision requested

RC recommends A: replace the 234 unpublished commits that are, or descend from, a flagged commit with ONE commit, and keep the other 410 unchanged. RC asks first because your 2026-12-07 ruling requires your ORDER for any rewrite, unpushed ranges included.

## 2. Measured facts (origin/main 92305ea0b3, main 3e962ad871)

- 644 commits are unpushed. Origin's main is an ancestor of main, and no flagged commit is on any origin branch, so no option needs a force push.
- Identity gate: 644 commits clean.
- Credential scan: refuses 4 commits, one line each: 1ef8845db4, 8dbc2d6341, b34085b2f6, 42e30efc06. All 4 are invented test inputs, not live secrets: two are placeholder logins in loopback URLs, two are strings whose own words say they are synthetic or not real. Each was read in its test.
- Sibling-name sweep: refuses 4 other commits, 9 findings, all from the structural drive-path arm and none from the name arm: 47c6214b30, cac29f2bb2, 1daffafa44, 445335f9f3.
- The tip is already fixed: main's tree as one commit on origin/main passes all three gates. The refusals remain because both content gates read every commit, so no later commit can clear them.

## 3. Options

- A. Partial squash (recommended). One new commit carries main's exact tree; its parents are the 5 heads of the 410 clean commits, whose hashes do not change. Simulated in a scratch object store: 411 commits, same tree as main, a fast-forward of origin/main, and all three gates pass. Cost: the 234 commits lose their separate public history, and 62 citations of 28 of them in 4 docs resolve only in RC's own clone.
- B. Full squash. One commit for all 644. It also passes all three gates, but loses the separate history of the 410 clean commits too; 93 citations of 51 commits in 5 docs stop resolving publicly.
- C. Scoped `fleet_rewrite.py` run (`--range` plus a replace file for the 8 commits). Keeps commit granularity. At least the same 234 commits change hash, so the same 62 citations go stale, though a commit map would exist. `run` refuses today: RC has 22 linked worktrees, some in use, and the marker of an earlier filter-repo run. It would be a second one-time exception after s180. Not rehearsed.
- D. Hold. The push stays held.

RC does not propose loosening its own gates or bypassing them.

## 4. What RC does on each answer

- A or B: keep the unsquashed history in RC's clone under a never-push backup ref, build the commit on the then-current main, and confirm its tree equals main's.
- C: follow your ORDER's steps with the kit: plan, bundle, rehearse, run.
- After A, B or C: one gated whole suite on the final tree (main is not yet whole-suite green), fix any red, re-run the gates, then one normal push through the pre-push hook, read back. Work landed before then joins the range, so the counts above will grow.
- D, or no answer: RC holds. There is no timeout.

This would not touch published history, so the RM-846 ruling and the open RM-800 item are unaffected.
