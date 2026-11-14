# ADR-017: Git hooks run the CHECKOUT'S OWN gate tools (worktree-relative), as a documented exposure

**Date:** 2026-10-04
**Status:** Accepted (closes RM-432 by decision; self-adjudicated under the 2026-10-04 drain order)

## Context

`core.hooksPath` is absolute and lives in the shared `.git/config`, so every
worktree runs the PRIMARY tree's `.githooks/` scripts. Those scripts resolve
the tools they call with `git rev-parse --show-toplevel`, so in a worktree the
verdict is decided by THAT worktree's copy of `tools/precommit_gate.py`,
`tools/sibling_name_sweep.py`, and so on - uncommitted edits included. RM-432
measured it with controls: a neutered worktree gate tool let an em-dash commit
land.

Alternatives considered:

- **(a) Fixed path.** Hooks call tools from the main working tree, resolved via
  `git rev-parse --git-common-dir`. A lane could not weaken the gate by editing
  its own copy.
- **(b) Keep worktree-relative resolution and record the exposure.** (chosen)
- **(c) Run the tool from the committed `HEAD` blob** (`git show HEAD:tools/x`).
  Rejected: a lane can commit a neutered tool once and every later commit uses
  it, so it moves the hole by one commit without closing it, at the cost of a
  temp-file extraction on every hook run.

## Decision

Keep (b). Hooks resolve gate tools from the checkout that is committing or
pushing. The exposure is recorded here, not closed.

Why (a) was not taken:

1. **It does not create a boundary a lane cannot cross.** Every hook is already
   skippable with `--no-verify`, and a lane runs with the same account and the
   same write access to the main working tree that (a) would trust. (a) stops
   ACCIDENTAL neutering in a worktree only - and the main working tree's copy is
   just as editable, so the fixed path is not a fixed TRUST root.
2. **It breaks the normal way a gate tool changes.** A slice that edits a gate
   tool (this drain's RM-492 wired a new pre-push scan; RM-399 wired the sibling
   sweep) must exercise its OWN copy before merge. Under (a) a slice's commits
   would be gated by the OLD tool and its change would first run on the merged
   tree, after the commit that introduced it - which is the opposite of
   test-first.
3. **The authoritative backstop is already merge-time, not commit-time.** Slices
   are cut from origin and repo-wide guards run on the MERGED tree before push
   (memory `feedback_parallel_slices_merge_time_guards_and_origin_base`), and CI
   runs the suite and the tree-arm sweep on what is pushed. A worktree-local
   neutered tool cannot survive those unless the neutering is itself merged,
   and a merged change to a gate tool is a reviewed diff.

## Consequences

**Good:** gate-tool changes are exercised by the commits that make them; no
extraction or path magic in `.githooks/`; no change to what gates a push.
**Trade-off:** a worktree's commit-time gate is only as strong as that
worktree's copy of the tools. "The hook passed in a lane" is evidence about that
lane's tools, not about `main`'s.
**Watch for:** a merger must treat any diff under `tools/` that a hook calls
(`precommit_gate.py`, `sibling_name_sweep.py`, `credential_history_scan.py`,
`stop_claim_gate.py`) as a gate change and review it as one. Reverses if: lanes
gain a write-scope boundary that makes the main working tree genuinely
read-only to them (then (a) becomes a real trust root and should be revisited),
or a neutered-tool commit is measured surviving the merge-time guard run.
`tests/test_hook_tool_resolution_adr017.py` pins the resolution this ADR
describes, so a hook edit that changes it fails until this record is revised.

## Update 2026-11-14 (S144-P-980)

The Decision above is unchanged and the sections above are left as written (an ADR is dated). Read against the tree, the
"Watch for" list is wrong in one name and short in several, and one exposure the Context does not mention exists:

- **`tools/stop_claim_gate.py` is not a git-hook tool.** No file under `.githooks/` mentions it; it is a Claude Stop
  hook, so a diff to it is not a commit-time gate change in the sense of this ADR.
- **What the hooks DO call from the committing checkout, each through `"$ROOT/..."`:** `pre-commit` runs
  `tools/precommit_gate.py`, `scripts/precommit_pycompile.py`, `tools/gen_archmap.py` and `tools/gen_state_schema.py`;
  `commit-msg` runs `tools/precommit_gate.py` and `scripts/precommit_msg_check.py`; `pre-push` runs
  `tools/sibling_name_sweep.py` and `tools/credential_history_scan.py`. A merger treats a diff to any of these seven as a
  gate change. The `post-checkout`, `post-commit` and `post-merge` hooks call no tool.
- **The kit identity gate is addressed by the working directory, not `$ROOT`.** `commit-msg` and `pre-push` run
  `python "ops/fleet_kit/fleet_identity.py"` (the kit's wiring string verbatim; the hook runs at the top of the work
  tree), the first gate in `pre-push` after the git-lfs presence check. It is still the committing checkout's own copy, but a vendored one: `ops/fleet_kit/MANIFEST.json`
  pins its bytes, so a neutered copy fails the kit conformance test at merge rather than passing as an ordinary diff.
- **The exposure includes deleting a gate.** `pre-push` wraps the sibling sweep and the credential scan in
  `if [ -f "$ROOT/tools/<name>.py" ]; then`, so a checkout that lacks either file skips that gate silently (an absent
  Python is a FAULT, exit 3; an absent file is a skip). `pre-commit` and `commit-msg` have no such guard: a missing
  `tools/precommit_gate.py` fails the commit. The merge-time backstop in the third reason above covers a deletion the same
  way it covers an edit.

`tests/test_adr017_adr018_claims_s144p980.py` pins the per-hook script sets, the cwd-relative kit line, the `-f` guards and
the absence of `stop_claim_gate` from every hook, against the tree.
