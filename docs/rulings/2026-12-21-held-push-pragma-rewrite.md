# Ruling 2026-12-21: one missing fixture comment, the held push lands as a partial squash (operator, chat)

Question put to the operator: the pre-push credential scan refused RC's push
because one added test line in the unpublished commit `6804d30d21`
(`tests/test_key_file_bom_rm827.py` line 35, an invented test token) lacked
the `# rc-credential-scan: allow-fixture` comment that the two lines above it
carry. The scan reads every commit in the push, so no later commit can clear
it, and its reviewed baseline is used by `--all` only, never by `--pre-push`.
Answer, verbatim: "Rewrite, push now". In full, as relayed by the session
coordinator: rebuild the unpushed commits adding ONLY that comment, prove the
new tree equals the tested `477519c4b5` apart from that line, and push without
another full run.

- Range: `6804d30d21^..477519c4b5`, 67 commits, linear. The 20 unpushed commits
  before `6804d30d21` (`49b40ca423..e5f2c26f57`) keep their hashes, so the three
  kept branches that fork at `af150920c2` (commit 13 of the 87) stay valid.
- Done: the 67 commits became `6cce6a3907`, whose tree is `477519c4b5`'s tree
  plus that one comment, on parent `e5f2c26f57`. Its message lists all 67 by
  hash and subject. The originals stay in RC's clone under
  `refs/backup/s203/pre-rewrite-main` (never pushed, never deleted). Lookup:
  `docs/SHA_CITATION_MAP.md`, "S203 partial squash".
- Method: yesterday's (`2026-12-20-held-push-partial-squash.md`), scoped to the
  flagged commit and its descendants. The kit's `fleet_rewrite.py` was not
  used: its `run` refuses while any linked worktree exists, a `--range` run
  included, and 19 kept worktrees hold unlanded work (the HELD RM-2271
  branch among them). Getting round that refusal was not done.
- Tests: the graded whole suite ran green on `477519c4b5` (exit 0, 151954
  passed, 204 skipped, 8 xfailed, 5159 s). The landed tree differs from it
  only by the comment; per the operator, no second full run.
- Scope: a one-time exception for this one unpublished range. It allows no
  force push, no hook or gate bypass and no rewrite of a published commit.
  Every later rewrite still needs a MAIN ORDER or the operator's word.
- Reverses if: never for the landed range once it is pushed; the next case is
  a new question.

## Addendum (s203 /done, 2026-12-21)

- Push: `49b40ca423..5646b7ecdf`, a normal fast-forward through the hooks.
  GitHub printed: "Bypassed rule violations for refs/heads/main: Required
  status check "fleet-identity-guard" is expected." (the push went in before
  the check had run). The fleet-identity-guard run on `5646b7ecdf` then ended
  green (run 50949393007, 01:57:35Z to 01:58:44Z UTC).
- Read back at /done: `docs/SHA_CITATION_MAP.md` holds the section "S203
  partial squash" with all 67 rows, and `6cce6a3907`'s message lists the same
  67 hashes. Every s203 hash after `6804d30d21` cited in LEDGER 2148, BACKLOG
  or the hand-off resolves only through that map (or
  `refs/backup/s203/pre-rewrite-main` in RC's clone).
