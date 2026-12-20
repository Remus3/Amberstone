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
