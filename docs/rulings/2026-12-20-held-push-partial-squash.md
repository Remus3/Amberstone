# Ruling 2026-12-20: RC's held push lands as a partial squash (operator, chat)

Question put to the operator: may the unpublished commits that the per-commit
push gates refuse, and the commits built on them, become one commit? The files
stay the same, no force push is needed, the full history is kept in a local
backup, GitHub does not show those commits separately, and their citations
resolve only on this machine. Answer: "yes". The operator also said "when
completed merge push commit all".

- Done: 234 commits became `3f492fbe60`; 410 clean commits kept their hashes.
- Scope: a one-time exception for this one unpublished range. It does not allow a force push, a hook or
  gate bypass, or a rewrite of a published commit. The rule that a rewrite needs
  a MAIN ORDER stands for every later case.
- MAIN had been asked for this ruling (note 2026-12-20-0806); the operator
  answered first.
- Lookup of the replaced commits: `docs/SHA_CITATION_MAP.md`, "S202 partial squash".
- Reverses if: never for the landed range once it is pushed; the next case is a
  new question.

## Departure: the landed tip passed in two parts, not one whole suite

The push rule wants one whole suite on the exact sha. For tip `35c6e68936`
the operator ordered otherwise, in chat: "continue from the safety guard
point".

- Run 3, whole suite, `-n 4`: started 15:39:48, stopped 16:48:52 at 96 percent
  with 0 failures. It is VOID: the landing sampler's memory stop fired at
  976 MB free on 2 reads (test tree 17.4 GB) and killed its own run.
- Tail run, same flags at `-n 3`: the test files in run 3's `--dist loadfile`
  queue from the 89 percent point on (2511 files, 16639 tests), so it repeats
  at least the last 837 s of run 3 as a margin (first run sample 15:40:08 to
  the stop at 16:48:52). That no earlier file was unfinished at the stop rests
  on a timing bound, no single file running 800 s or more, not on a record;
  the hosted CI full run checks it. Run 17:34:39 to 18:27:18, exit 0:
  "16618 passed, 19 skipped, 2 xfailed, 95 warnings, 3138 subtests passed in
  3140.84s"; junit 19777 cases, 0 failures, 0 errors.
- The complete check is the hosted CI full run after the push.
