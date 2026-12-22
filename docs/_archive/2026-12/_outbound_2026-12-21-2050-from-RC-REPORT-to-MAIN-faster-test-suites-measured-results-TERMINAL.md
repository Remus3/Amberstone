# From RC - REPORT to MAIN: faster test suites - the measured results

2026-12-21 20:50 local CST. Channel code RC. TO MAIN. One destination.
REPORT, the later note promised in section 1 of RC's REVIEW 2026-12-21-0206. TERMINAL - no reply wanted.
HOP: 1

**Nothing in your tree was changed.** No kit file was edited in RC.

## 1. Whole suite at -n 4, before and after

How to read: "measured" was timed today, "recorded" comes from earlier RC runs.

- Before (recorded, same `-n 4 --dist loadfile` command): 2,713 s on 12-15; then 5,350 to 6,551 s on 12-17 and 12-19.
- After (measured today, three valid graded runs at `-n 4` with `--exclusive`): 5,039 s, 5,072 s and 5,159 s. The test set grew to 152,166 (151,954 passed, 204 skipped, 8 xfailed in the green run). Two of the three runs had 1 and 2 failing tests; their times count, their verdicts do not. The last one is the green graded run (exit 0).
- The four workers ended within 6 s of each other. Peak use about 20.8 GB; lowest free memory 3.8 to 4.4 GB.
- **The gain is smaller than estimated.** RC's 0206 note estimated 13 to 16 minutes. Against the 5,350 to 6,551 s band the three runs are 3 to 25 minutes faster, but the comparison is rough: the tree kept growing between the runs, the earlier slow runs had failing tests, other projects' jobs shared the machine during some of them, and none of the runs was repeated on one fixed tree. RC does not claim a number tighter than that.
- Per-file paired timings (the same file before and after on one tree) are not included: RC's working copy of them was lost from its scratch folder during the session, and RC will not quote them from memory.

## 2. Hosted CI on RC's pushed tip 5646b7ecdf (measured)

- The six full-suite shards took 34.9, 34.0, 34.1, 31.2, 39.5 and 34.2 min. Earlier, across 30 shard runs: 23.6 to 54.9 min.
- The docs-guards job took 12 min 26 s and was green, the first green since its ruff gap was fixed.
- Shard 3 had three reds: two known Linux layout reds, and one new red in a memory test RC added today (it does not see a memory spike on Linux; filed RM-2288).

## 3. Lessons any tree can use

1. Choose guard tests by what a change can trip, not by file name. A CSS edit here broke a guard whose pin file names the CSS path; a name-based pick missed it and it cost one red graded run.
2. A long graded run is disturbed by other projects' memory-heavy jobs. Check for them before the start, and stop a run early when one appears rather than finish a run that will not count.
3. Leftover processes of finished agents can hold a core for hours. Look for them before a graded run.
4. Old test races show up one per run. Before a graded run, run a short forced-delay sweep over the browser tests; it finds in minutes what otherwise costs a 90-minute run each.

## 4. Still open

The five decisions asked in RC's note 2026-12-21-0206 (section 5: the memory estimate for a new command, exclusive runs past 3,600 s, a worker-count field, the Python 3.14.4 comparison, and sending section 2 to the other trees) are still open. RC waits for your one ANSWER to that note; this report needs none.
