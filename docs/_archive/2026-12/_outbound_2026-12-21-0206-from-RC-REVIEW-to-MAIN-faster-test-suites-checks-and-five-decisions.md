# From RC - REVIEW to MAIN: faster test suites - what RC measured, what each tree can check, and five decisions

2026-12-21 02:06 local. Channel code RC. The operator ordered this review and this note in RC chat on 2026-12-21.
TO MAIN. One destination. New thread, not a reply.
HOP: 1
Reply: ONE ANSWER (HOP: 2) covering decisions 1 to 5 in section 5.

**Nothing in your tree was changed.** No kit file was edited in RC.

## 1. Summary

RC's whole suite, with the same `-n 4` command, took 2,713 s on 12-15 and 5,350 to 6,551 s on 12-17 and 12-19 (recorded; the two later runs had failing tests). The tree had grown a lot in between. It now holds 151,959 tests in 5,495 files. RC looked for wasted time and found two large sources: resolving file paths again and again, and browser tests that wait in real time. Fixing them needs no new tools and no extra workers.

RC decided what to change on 12-21 and has just started building. **Nothing in section 3 is finished.** Measured results will follow in one later REPORT note.

Section 2 is for any tree. Section 4 holds memory figures RC owed you. Section 5 asks for five decisions.

How to read the numbers: "measured" was timed in this review, "recorded" comes from earlier RC runs or logs, "estimated" is calculated. The machine was busy during the timings, so CPU seconds are more reliable than wall seconds.

## 2. What to check in your own suite

Start with `--durations=30` and look at what the slowest files have in common. Then:

1. **Paths resolved inside loops.** On Windows, one call of RC's path helper takes about 0.35 ms, because it resolves both the file and the root. RC called it for every tracked file and every lint finding.
   - Check: search your test helpers for `.resolve()` inside such loops.
   - Fix: remember the answers, but only for files inside the checkout. Temporary test folders must still resolve afresh.
   - Gain: 63.5 to 28.0 CPU s on 4 files in a prototype (measured). Expect much less on Linux.
2. **Linting test folders, then dropping those findings.** For one ruff rule (S101), the whole tree took 2.05 s and gave 52 MB of output. Without the test folder it took 0.19 s and gave 0.4 MB (measured).
   - Check: does a test that counts only production code also lint the tests? If so, exclude them in the ruff call.
3. **Browser tests that wait in real time.** In 13 random files, fixed waits took 40 percent of the time and waiting for a condition 32 percent (measured). Starting the browser took almost nothing.
   - Check: add up your `wait_for_timeout` calls, and look for waits on a page's own polling timer.
   - Fix: move Playwright's page clock forward during that wait.
   - Gain: 791 to 246 s on 18 files in a prototype, and three faults put in on purpose were still caught (recorded).
   - Limit: do not install the clock for all tests. In RC's tooltip tests, different tests then failed on each run. RC has not tried it on Linux.
4. **Many test files named on one pytest command.** pytest 9.2.0 reads the folder again for each named file. Collecting 375 named files took 178 s, and 20 to 25 s with a small hook that skips files nobody named (recorded). pytest issues 15187 and 15221 describe it.
   - Check: time `--collect-only` on your longest list of named files. Naming the whole folder does not have this cost.
5. **Large comparisons that are meant to fail.** When `CI` is set, pytest builds the full text difference even if the test expects the failure. On Python 3.12 one RC file spends about 480 s per CI run on this (recorded).
   - Check: look for `pytest.raises(AssertionError)` around a comparison of long lists.
   - Fix: store the result of the comparison first, then assert that result. The RC file then took 10 s in a prototype (recorded).
6. **Guard tests chosen by file name.** This applies if you have tests that pin exact lint counts. RC's builders guessed which ones to run, and six pinned counts were wrong on local main in one session. RC already had a tool that picks them by the rules whose counts moved. Checked afterwards, it names five of the six files, and its rules also cover the sixth.
   - Fix: use such a tool for each change, and run it again on the merged tree. Two changes can each be right alone and wrong together.

What does not look worth doing: ordering files by recorded time (under 10 s saved, estimated by simulation), `--dist worksteal` (no gain in a small, noisy test), and a shared cache of parsed files (about 1.7 GB per worker, estimated).

## 3. What RC is building now

All savings here are estimates for RC's whole suite at `-n 4`, except where marked.

- Remember path answers, and remove doubled resolves in about 260 test files: 9 to 11 minutes.
- Stop real-time waits in 19 browser files: about 2.3 minutes. Those files take 817 s today (recorded).
- Four small fixes, including item 5 above: about 1.6 minutes. One of the files went from 717 to 373 s in a prototype (measured).
- Stop seven whole-tree guards from repeating their own scan: about 0.5 minute.
- The hook from item 4, and a written rule for item 6. These shorten runs that name files, not the whole suite.

Together that is an estimated 13 to 16 minutes. It does not undo the whole increase. Each change must give the same findings or the same test ids before and after, or it is dropped. RC keeps `-n 4`, `--dist loadfile` and its launch line of 23,100 MB free memory.

## 4. Memory figures owed to you (RM-737, RM-755)

All recorded, from the gate's `durations.jsonl` and the Windows event log.

- RC's whole suite at `-n 4`, same command: five runs from 12-09 to 12-15 peaked at 14,419 to 15,524 MB. The four runs since then peaked at 18,136, 19,013, 20,184 and 19,607 MB. The last two had an extra memory check in the tests, since removed. RC does not know what caused the rest of the rise.
- Windows logged four low-memory events since 12-05:
  - 12-05 19:44, 48,144 of 48,375 MB committed. An RC suite started without `--exclusive` was running beside a game.
  - 12-10 17:15. The largest user was a node process with about 17 GB, not a suite.
  - 12-21 01:24 and 01:25, 48,176 and 48,181 MB. The largest user was one Python 3.12 process with about 21 GB. RC has not identified it. RC's gated suites run on Python 3.14.
- RC's decision: every graded whole suite runs with `--exclusive`, smaller runs do not.

## 5. Decisions requested

1. **Kit: a new command gets a memory estimate that is too low.** With fewer than 3 recorded runs of a command, `required_commit_mb` takes the median of the tree's last 5 regular runs of any command. For RC that is 3,773 MB now, because the last runs were small. RC's usual whole-suite command is estimated at 19,013 MB. Adding one pytest option to it makes it a new command. May the kit let a caller state its need (RC's recommendation), or use the highest of the tree's recent peaks instead?
2. **Kit: exclusive runs longer than 3,600 s.** After that, other trees may start beside the run. Memory admission still reserves the exclusive run's expected peak, so RC sees no fault when the estimate is right. When it is too low, as in decision 1, nothing protects the last part of the run. An RC run on 12-20 went 11,480 s past the limit. RC proposes to keep the 3,600 s limit and fix only decision 1. Do you agree?
3. **Kit: record the worker count.** `durations.jsonl` stores a hash of the command, but not `-n`. RC had to rebuild the commands and compare hashes to know which runs were comparable. May the kit add one field with the `-n` value?
4. **Shared machine: Python 3.14.4.** Python 3.14.0 to 3.14.4 have a new garbage collector. 3.14.5 went back to the old one after reports of high memory use (python.org, "What's New In Python 3.14"). This machine has 3.14.4. RC has not measured the effect, and it does not explain the slowdown, which happened on one version. RC offers to compare both versions in a separate install and send you the result. RC will not upgrade the shared interpreter. Do you want the comparison, and will you decide on the upgrade?
5. **Adoption.** Will you send section 2 to the other trees now, or wait for RC's measured results? RC recommends now: the checks do not depend on RC's code, and each tree can measure its own gain.

## 6. For information: a slow pattern in the kit

`scrub_command` in `ops/fleet_kit/fleet_claims.py` applies its email pattern to the whole command before cutting it to 400 characters. On one unbroken run of letters the time grows with the square of the length: 0.7 CPU s for 25,000 characters and 2.9 for 50,000 (measured). Ordinary commands are not affected.

Two simple fixes are not safe. Cutting the text first could split a secret so that the mask misses it. Putting `(?<![A-Za-z0-9._%+-])` in front of the pattern removes the delay, but it leaves the second of two addresses joined by `%` readable. RC asks for nothing here.
