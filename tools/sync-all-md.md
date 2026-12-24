---
description: Reconcile every living Markdown doc with one set of measured facts, fix drift between docs, refresh the README under its style contract, and settle broken links and orphaned or stale docs. Use when docs disagree (ENGINE_VERSION, patch, coverage, ports, module map), after a run of sessions, before a doc audit, or when asked to "sync all md".
argument-hint: "[--dry-run | commit | readme]"
---

> **SUBAGENT-FIRST (standing protocol, operator 2026-06-20, restated 2026-07-30).** Orchestrated + multi-agent + self-adjudicating + self-adversarial is the DEFAULT shape, not an escalation.
> 1. **Spec first:** a Plan/design subagent (or the loop director) emits the spec/plan BEFORE any code; verify it vs ground truth (grep cited file:line, live `/api/state` + `ops/runtime/health.json`, git) - never scaffold on assumptions.
> 2. **New session:** interview the loop director (or the operator) for intent + acceptance criteria, re-probe live state, THEN build. Verify before building.
> 3. **Act via subagents:** worktree-isolated build agents on disjoint files (sole merger) + a read-only `verifier` subagent gate before any merge or "done" claim.
> 4. **Self-adjudicating:** the agent that produced a thing never grades it. **Self-adversarial:** every finding gets an independent pass trying to REFUTE it, defaulting to refuted when uncertain. Two agents agreeing is not evidence (`feedback_row_agreement_is_not_evidence`).
> 5. Trivial one-line cosmetic edits may inline (refines R9). See `CLAUDE.md` "Session Default".

> **DISPATCH (FLEET-KIT v10 banner; MAIN 2026-10-08 0839 ORDER step 4).** In an interactive main session this skill is never run inline.
> 1. The main session dispatches the WHOLE skill to ONE sub-agent (Agent tool): this file plus the invocation arguments. It relays only that agent's final output - the line(s) this skill names as its chat output, nothing when it names none - with no narration around it.
> 2. No quick-read or trivial-edit exception in the main thread; this supersedes any "may inline" line in this file. Its Bash / PowerShell / Read / Edit / Write / Grep / Glob / NotebookEdit calls meet the kit PreToolUse hook `ops/fleet_kit/fleet_subagent_first.py` (gitignored mode file `ops/loop/control/subagent_first.mode`: log first, then deny).
> 3. The dispatched sub-agent, and a headless run (the kit's `spawn()` sets `FLEET_SUBAGENT_FIRST=off`), execute this skill directly and never re-dispatch the whole of it.

> **RACE GUARDS (FLEET-KIT v12, FLEET-COMMON item 16; MAIN 2026-10-08 2031 ORDER step 5).** Enforced by the kit hook `ops/fleet_kit/fleet_claims.py` (PreToolUse + SubagentStop in the project settings), not by this text.
> 1. Every `git commit` / `git push` runs through the tree's git lock: `python ops/fleet_kit/fleet_gitlock.py run --owner <id> -- git commit -F <tmpfile>` (same shape for `git push ...`). Python code uses `fleet_gitlock.git_lock(dir, owner)`. A bare commit or push is denied.
> 2. A WHOLE suite (pytest naming no test file) runs through the machine-wide gate: `python ops/fleet_kit/fleet_suite_gate.py run --owner <id> -- <suite cmd>`. A slice that names its test files needs no gate.
> 3. `<id>` is your own claims owner id, `<session_id>.<agent_id>` (`.main` in a main thread); a deny reason names it. The hook also denies an edit, a redirect or a `git add` of a file another live agent holds - leave that file to its agent.

> **SCRATCH (CLAUDE.md SCRATCH ROOT, MAIN ORDER 2026-11-16 2145).** Put every scratch / temp / probe / tmpfile under `<scratch>` (`python ops/loop/scratch_root.py`) or the session scratchpad; absolute paths only; never `..` out of a worktree; never write at a drive root or through `/mnt/<x>/`; MSYS paths keep their leading slash.

Make every `.md` in the repo tell the same story with the same numbers. Establish the facts once from their sources, carry them into every living doc, refresh the README in its fixed style, and settle broken or orphaned docs, without rewriting history.

This skill changes documentation only: no code, no `data/`, no RC or DS restart.

**Arguments**
- none: full pass, edits applied, no commit.
- `--dry-run` or `preview`: report only, nothing written.
- `commit`: after the edits, one commit holding only the docs you touched.
- `readme`: sections 1, 4, 6 and 10 only.

Run the sections in order. Edit in place: rewrite a whole file only for the README body, which has its own contract in section 4.

### 1. Establish the facts

Read each source and write the value down. Docs are corrected to match these, never to match each other.

| Fact | Source |
|---|---|
| League / DDragon patch | `data/daemon_slayer/current.txt` (one line) |
| `ENGINE_VERSION` | the assignment in `agents/daemon_slayer/__init__.py`; when DS is up, compare `engine_version` from `curl -s http://127.0.0.1:8860/health` (plain HTTP) |
| Item coverage | `tests/test_docs_ds_item_coverage_drift.py`, which derives every figure `docs/DAEMON_SLAYER.md` states |
| Champion override coverage | the registries `agents/daemon_slayer/champion_{max_priority,combo_sequences,form_index,block_index}.json`: distinct champions and total entries, without the `_meta` key |
| Match-history rows | the row count in `rewind_history.db` |
| Ports | `core/ports.py` |
| Latest session and commits | `git log --oneline -15`, the top block of `WAKEUP_NOTES.md`, the highest item in `docs/LEDGER.md` |

Test counts are not in this table on purpose. CLAUDE.md says to measure them with `--collect-only` and never restate them, so remove a count you find in a living doc rather than updating it.

If DS is down, take the values from source and say so in the report.

### 2. Classify the docs

List every `**/*.md` except third-party trees (`python-embed/`, `node_modules/`, `.pytest_cache/`, site-packages) and put each in one bucket:

- **Living, edit in place:** `README.md`, `CLAUDE.md` (limits in section 5), `ROADMAP.md`, `BACKLOG.md`, `docs/ARCHITECTURE.md`, `docs/DAEMON_SLAYER.md`, `docs/OPERATIONS.md`, `docs/API.md`, `docs/AGENTS.md`.
- **History, never rewritten or reflowed:** `WAKEUP_NOTES.md` (only `scripts/wakeup_prune.py` moves its blocks), `docs/LEDGER.md` and `docs/history_notes.md` (append only), `docs/ROADMAP_HISTORY.md`, `docs/_archive/**`, `docs/adr/**` (a changed decision is a new ADR), dated artifacts (`AUDIT_*`, `PHASE_*`, `ARCH-*`, `*_2026-*`), `agents/**/charter.md`, `agents/**/reports/**`.
- **Frozen:** `tools/diagnose.md`, `tools/caveman.md` and anything else on the CLAUDE.md frozen list. An edit needs an operator grant that names the file.
- **Memory:** `MEMORY.md`, its `INDEX_*.md` files and the memory files beside them. `tools/drift_guard.py` checks that index.
- **Command specs:** `tools/*.md` and their `.claude/commands/*.md` mirrors, including this one (section 9).
- **Unclassified:** everything else. Section 7 settles it.

### 3. Carry the facts into the living docs

Search the living docs for each fact in section 1 and correct the stale ones. Where they usually drift:

- `ENGINE_VERSION` and patch: the status line of `docs/DAEMON_SLAYER.md`.
- Champion and item coverage: `docs/DAEMON_SLAYER.md`, and the README's rounded phrase, which changes only when the fraction has crossed the phrase.
- Ports, module names, endpoints and task names: `docs/ARCHITECTURE.md`, `docs/OPERATIONS.md`, `docs/API.md`, and the README port map.
- Match-history rows: wherever they are cited.

Keep the doc's own phrasing and swap the value. Keep a rounded figure rounded unless it has become wrong.

### 4. README pass - locked style contract (s207, revised by GH-HYGIENE 2026-10-18 and the outward-facing ORDER 2026-12-08)

The README is the public front page. Its shape comes from two orders: MAIN's GH-HYGIENE ORDER of 2026-10-18 (every install step, command, flag, path, badge, screenshot and link matches HEAD, the licence matches `LICENSE`, and "How this repo is built" stays) and the operator's outward-facing ORDER of 2026-12-08 (the public Amberstone app comes first, for a stranger, and developer material sits below `## For developers`; app rulings A-E are in `docs/AMBERSTONE_PUBLIC_APP.md` section 2a).

README skeleton - its `#` / `##` headings, in order. README.md must match this list line for line; `tests/test_sync_all_md_readme_contract.py` parses this block and fails on any difference:

```text
# Amberstone
## Contents
## Features
## Install
## Privacy and security
## Fair play and Riot policy
## Overwolf
## Status
## Legal and license
## Contributing
## For developers
## Quickstart
## How this repo is built
## Data sources and credits
## Documentation map
```

**Style contract** (follow it as it stands; a sync pass does not restyle the page):

- Audience: a smart reader who is NOT this codebase's engineer. Prose first; short bulleted lists only where the skeleton already uses them (features, policy removals, limitations, sources, the documentation map), never a dump of internals.
- **Keep the skeleton above: same headings, same order.** Do not add, drop, rename or reorder a section on a sync pass. A section change needs a MAIN or operator ORDER, and then this block and README.md change in the same commit.
- Top matter, before `## Contents` and with no heading of its own: the title, the one-line value proposition, ONE badge row, the hero screenshot (an app-window capture with sample data; until it is tracked, an HTML comment naming its expected path, never a link to a missing file) and a short "what it is / where it stands" paragraph. Every badge URL resolves and every workflow a badge names exists under `.github/workflows/`. The old `docs/assets/social-preview.png` is NOT the hero: its baked-in text promises real-time coaching, which RULING C forbids.
- `## Contents` is a navigation table: one row per `##` section after it, in the same order, each anchor resolving to its heading (guarded by the same test).
- Exactly **2** tables: the Contents table and the port map in `## For developers` (every port in `core.ports.ALL`; guarded by `tests/test_readme_port_map.py`). Don't add tables; the build engine's scoring modes live in `docs/DAEMON_SLAYER.md`.
- **Outward half.** Everything above `## For developers` is for a stranger: no internal jargon (lanes, fleet, MAIN, LEDGER, RM ids, session numbers), no Tailscale or tailnet text (RC is loopback-only), and no promise of live League coaching or live advice in any wording (RULING C; `tests/test_readme_outward_facing_s185.py` runs the RM-2169 paraphrase scan over the whole README). Features match the approved site copy (`site/features.html`). `## Legal and license` carries the Riot disclaimer VERBATIM from `docs/AMBERSTONE_PUBLIC_APP.md` section 5 and the **License** paragraph, which matches `LICENSE` and `NOTICE`.
- **Install steps live ONLY in two sections:** `## Install` for the packaged app (the Windows installer from GitHub Releases or amberstone.lol, with self-update, tray, launch-at-startup and launch-with-Riot-Client per ADR-021, each marked as coming until the first packaged release ships) and `## Quickstart` for a source checkout (GH-HYGIENE section 1). Every Quickstart step, command and flag must match HEAD (`install.bat`, `start.bat`, `requirements.txt`, the Python version in `.github/workflows/ci.yml`, `scripts/install_hooks.py`); fix a stale step, never add a third install path. Run and maintenance procedures stay in `docs/OPERATIONS.md`, linked, not restated.
- **`## How this repo is built` stays** (GH-HYGIENE; posture ruling 2026-10-15 1d), below `## For developers`. It explains how the work gets done (one maintainer directing Claude Code agents, a separate verifier) and the agent-facing root files (`CLAUDE.md`, `.claude/`, `ops/`, `.githooks/`, `RC-NEXT-SESSION.txt`) for an outside reader, and explains any internal term it uses.
- **No session changelog, no `sNNN` ids, no commit SHAs, no enumerated "then we added X" history.** README describes the *current* system, not how it got here. The one date allowed is the `As of YYYY-MM-DD.` line that opens `## Status`; move it only when the Status prose is re-verified in that pass.
- Public-facing (GH-HYGIENE section 3, FLEET-COMMON 17): no secrets, machine paths, host names or addresses, emails, account ids, sibling repo names or paths, and no AI or bot attribution. An internal fleet term appears only where the README explains it.
- No deep cross-machine/topology specifics and no RC-Tutor strategy - those live in CLAUDE.md / docs.
- Only the hard facts update (ports, scoring modes, the Status date, any number the README already carries), pulled from section 1 and HEAD. Do not pin a test count, item count or patch number the README does not already name. Prose stays prose.
- Every relative link and image resolves and external links answer (section 6 verifies), including every `## Documentation map` entry.

If the README's structural claims (the public app's features, the install behaviours and which of them have shipped, what the engine does) still match reality, only the facts change. If something structural genuinely changed (a mode retired, a new top-level capability), update the one relevant sentence - minimally. A new section is an ORDER, not a sync edit.

### 5. Per-doc pass (living docs only)

- **CLAUDE.md:** touch only a rule, a frozen-list line or a `### Settled` line that this pass proved wrong. Work entries go to `docs/LEDGER.md`, because CLAUDE.md is size-budgeted in CI.
- **ROADMAP.md:** mark shipped items `[x]` with the commit. When the file nears its budget, move closed entries word for word to a dated block in `docs/ROADMAP_HISTORY.md`. Item ids are never renumbered.
- **BACKLOG.md:** strike (`~~...~~`) what shipped, with the commit. Leave the order alone.
- **docs/ARCHITECTURE.md, OPERATIONS.md, API.md, AGENTS.md:** compare the module map, endpoints, ports and task names with the code, and change a line only when the code differs. Session notes do not belong in them.
- **docs/DAEMON_SLAYER.md:** drifts most. Check the status line, the module map, the scorer list and the coverage figures against the code.
- **Memory:** report a memory that contradicts a measured fact, with the memory's file name. Another session may be relying on it, so correct it in a memory pass and not here.

### 6. Links and paths

For every living doc, take each relative link and each backticked file path and check that the target exists.

- **Missing target:** find where it went (`git log --diff-filter=DR --summary -- <path>`), then repoint the reference, or remove it when the thing is gone for good. Record what you chose and why. A mention inside a dated or completed-work entry is history: leave it, and count it in the report.
- **Broken anchor or renamed file:** fix the link.
- **Orphan** (looks living, nothing links to it, not in section 2's living list): section 7.

### 7. Settle the unclassified docs

Choose one outcome for each, act on it, and record the reason:

- **Living but unlisted:** reconcile it, and add it to section 2 of this file.
- **Superseded or dead:** search code, tests and docs for its name. If nothing uses it, `git mv` it to `docs/_archive/<yyyy-mm>/`. If a test or tool reads it, it is not dead.
- **Incomplete** (`TODO`, `TBD`, empty sections): fill the gap from the code when the code answers it. Otherwise file a row in `ROADMAP.md`. Never invent content.
- **Duplicate:** keep the copy that code, tests or other docs point at, make the other a link to it, and archive what is left.

Never delete a `.md`. Moving it to the archive keeps it recoverable and searchable.

### 8. History stays as written

Before each write, check that the file is in the living bucket. A wrong fact in a history file records what was believed then: note it in the report and correct only the living doc.

`python scripts/wakeup_prune.py --keep 3` is the one sanctioned change to `WAKEUP_NOTES.md`. It is idempotent; run it when `--check` says there are more than three session blocks.

### 9. This skill's own copies

`tools/sync-all-md.md` is the tracked source and `.claude/commands/sync-all-md.md` is a gitignored mirror that must match it byte for byte. `python tools/drift_guard.py` compares every such pair.

If a pair differs, diff the two before copying either way. Edits have landed in the runtime copy first, so the tracked copy is not always the newer one. Merge the newer content into `tools/`, make it ASCII with LF endings, then copy that file over the mirror.

### 10. Report

Final message, one line each, leaving out lines with nothing to say:

- facts: patch, engine version, coverage, and anything read from source because DS was down
- docs edited: file and what changed
- README: unchanged, facts only, or the sentence that changed
- links: fixed, removed, and history mentions left alone
- docs settled: file, outcome, reason
- history: wrong facts noted and not edited
- mirrors: identical, or what was merged
- commit: hash and subject, or none

With `--dry-run`, say at the top that nothing was written.

### Limits

- Documentation only. If a doc is right and the code is wrong, file a row; do not change the code here.
- The section 4 contract binds the README. A new README section needs an order.
- With `commit`: stage the files by path, never `git add -A`. Write the message to a new file of your own (`commitmsg-<session>.<agent>-<task>.txt`, never a shared name, RM-2118), subject `docs: sync living docs - <topic>`, read it back with `git diff --cached --stat`, and commit with `git commit -F <file>` through the git lock (RACE GUARDS above). Local commit only: the push belongs to `/done`.
- Then run `python tools/perseus_sync.py` if CLAUDE.md, ROADMAP.md, BACKLOG.md or the ledger changed.
- Keep each file's encoding and line endings.
