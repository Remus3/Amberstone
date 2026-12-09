---
description: Reconcile every Markdown doc in the repo against a single source of canonical facts, fix cross-doc drift, refresh the README under its locked style contract (s207, revised by the GH-HYGIENE ORDER 2026-10-18), flag broken cross-references and orphaned/stale/deprecated .md files. Use when docs have drifted (test counts, ENGINE_VERSION, patch, coverage) or after a run of sessions, before a doc audit, or when the operator asks to "sync all md".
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

The operator wants every `.md` in the repo to tell the **same story with the same numbers**. Docs drift: README says one test count, DAEMON_SLAYER.md another, WAKEUP a third. This skill establishes canonical facts ONCE from authoritative sources, propagates them everywhere, refreshes the README in its locked style, and surfaces broken/orphaned docs - without rewriting history.

This is a **documentation-only** skill. It makes NO code changes, does NOT restart RC, does NOT touch `data/`.

**Args:**
- _(none)_ > full reconcile, apply surgical edits, print report. **No commit.**
- `--dry-run` (or `preview`) > report only, zero writes. Use first if unsure.
- `commit` > after edits, stage ONLY the doc files touched + one Conventional Commit. Never `git add -A`.
- `readme` > fast path: section 1 + section 4 + section 6 + section 10 only (just reconcile + rewrite the README).

Run sections in order. Surgical edits only - never full rewrites of anything except the README body (which has an explicit style contract in section 4).

---

### 1. Establish canonical facts (the whole point - do this first)

Read these authoritative sources and write the values down. Every doc must match THESE, not each other:

| Fact | Canonical source (read at runtime - never trust a doc) |
|---|---|
| League / DDragon patch | `data/daemon_slayer/current.txt` (single line, e.g. `16.10.1`) |
| `ENGINE_VERSION` | the `ENGINE_VERSION = "x.y.z"` assignment in `agents/daemon_slayer/__init__.py`; cross-check `curl -k https://127.0.0.1:8860/health` (`engine_version` field) if DS is up |
| DS test count | `"%LOCALAPPDATA%\Programs\Python\Python314\python.exe" -m pytest agents/daemon_slayer/ -q --co 2>$null` > count collected; **collect, don't trust the doc** |
| Wider RC test count | `"%LOCALAPPDATA%\Programs\Python\Python314\python.exe" -m pytest tests/ -q --co 2>$null` > count collected |
| Purchasable item count | DS `/health` `item_count`, else the `effects.py` registry length (historically 547) |
| Champion override coverage | recompute from the four registries `agents/daemon_slayer/champion_{max_priority,combo_sequences,form_index,block_index}.json` - count distinct champions and total (champion,key) entries; **drop the `_meta` key before counting** |
| Match-history rows | `rewind_history.db` row count (sqlite) - memory historically cites ~2,8xx |
| Latest session + commits | `git -C "<repo>" log --oneline -15` + the top block of `WAKEUP_NOTES.md` + the highest-numbered item in `docs/LEDGER.md` |

Produce a **Canonical Facts table** in your working notes. This is the contract for section 3-section 5. If DS `:8860` is down, derive `ENGINE_VERSION`/items from source files and note "DS offline - values from source, not /health" in the report.

### 2. Inventory the .md ecosystem

`Glob **/*.md`. Classify every hit into one bucket (exclude `python-embed/`, `node_modules/`, `.pytest_cache/`, site-packages - third-party):

- **LIVING - sync targets (surgical edits OK):** `README.md`, `CLAUDE.md` (only the one-line DS reference + the `### Settled` summary (the "Active priorities" block is a static pointer - do NOT add items) in "Living docs"/topology header), `ROADMAP.md`, `BACKLOG.md`, `docs/ARCHITECTURE.md`, `docs/DAEMON_SLAYER.md`, `docs/OPERATIONS.md`, `docs/API.md`, `docs/AGENTS.md`.
- **APPEND-ONLY - never rewrite, never reflow:** `WAKEUP_NOTES.md` (append + prune via `scripts/wakeup_prune.py` only), `docs/history_notes.md`, everything under `docs/_archive/**`, `docs/adr/**` (ADRs are immutable - add a new ADR, never edit an old one), any dated artifact (`AUDIT_*`, `PHASE_*`, `ARCH-*`, `*_2026-*`), `agents/**/charter.md`, `agents/**/reports/**`. Per memory `feedback_no_history_rewrite` + `reference_archive_dir`: **only sync the living docs; never rewrite a ledger.**
- **FROZEN - do not edit (CLAUDE.md hard rule):** `tools/diagnose.md`, `tools/caveman.md`, plus anything else on the CLAUDE.md frozen list. Read-only here.
- **INDEX:** `MEMORY.md` (index of memory files - one line per entry, <=150 chars, never write memory bodies into it) and the memory `*.md` under `%USERPROFILE%/.claude/projects/<project-slug>/memory/`.
- **SKILL/COMMAND specs:** `.claude/commands/*.md`, `tools/*.md` (the done/diagnose/caveman family), `.claude/skills/*/SKILL.md` - including **this skill's own two files** (see section 9 self-congruence).
- **CANDIDATE - unclassified:** anything else > section 7 disposition.

### 3. Reconcile cross-cutting facts across LIVING docs

For every fact in the section 1 table, grep all LIVING docs for stale instances and replace with the canonical value. The usual offenders:

- **Test counts** - `docs/DAEMON_SLAYER.md` (status line **and** the `tests/` module-map row - they drift independently), CLAUDE.md DS reference line. The README carries no test count; do not add one (section 4).
- **`ENGINE_VERSION`** - DAEMON_SLAYER.md status line, CLAUDE.md DS reference line. (WAKEUP carries it too but is append-only - leave it.)
- **Patch** - DAEMON_SLAYER.md, README ("current League patch" stays prose; don't hard-pin a number in the README unless it already names one).
- **Champion coverage** - DAEMON_SLAYER.md ("N entries / N champions" + the prose %), README ("covers most of the roster" - keep it as a rounded prose phrase, only correct it if the fraction crossed a boundary).
- **Item count / match-history count** - wherever cited.

Rule: pick the phrasing already in the doc and swap only the number/version. Do not restructure sentences. If a doc rounds ("~3,000 matches", "about two-thirds") keep the rounding unless it's now wrong.

### 4. README pass - locked style contract (s207, revised by GH-HYGIENE 2026-10-18 and the outward-facing ORDER 2026-12-08)

The README was deliberately rewritten in s207 to a plain-English summary. MAIN's GH-HYGIENE ORDER of 2026-10-18 12:15 (an operator order relayed under FLEET-COMMON 6) then made it the public front page and validated it against HEAD: the "How this repo is built" heading stays (posture ruling 2026-10-15 1d), the licence is stated plainly and matches `LICENSE`, and every install step, command, flag, path, badge, screenshot and link is checked against the current code. The old s207 skeleton (8 sections, exactly one 6-row table, no install steps) would strip the Quickstart and "How this repo is built", so it is RETIRED. The operator's outward-facing ORDER (chat, 2026-12-08: "github needs to be updated for outward facing reading as well") then reframed the page for a stranger: the public Amberstone app (TFT-focused, rulings A-E of `docs/AMBERSTONE_PUBLIC_APP.md` section 2a) first - features, install, privacy and security, fair play, Overwolf, status, legal, contributing - and the developer and agent-facing material below a `## For developers` boundary. The contract below is the README as that ORDER left it. Every earlier constraint that does not conflict is kept.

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

**Style contract - enforce, do not "improve":**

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

### 5. Per-doc congruence pass (LIVING only)

- **CLAUDE.md** - touch ONLY: (a) the one DS reference line if `ENGINE_VERSION`/items/patch moved; (b) the `### Settled` summary if a decision changed. The "Active priorities" block is now a STATIC POINTER - per-item completion entries go to `docs/LEDGER.md` (newest-first), NEVER into CLAUDE.md (CI size-budgeted < 60KB). Leave Topology / Paths / Hard rules / everything else alone.
- **ROADMAP.md** - Now+Next ledger. Mark shipped items `[x]` + SHA; ensure the top reflects the latest session from section 1. Do not delete completed items (history lives elsewhere); do not rewrite older entries.
- **BACKLOG.md** - strike (`~~...~~`) anything that shipped this period with the SHA; don't reorder.
- **docs/ARCHITECTURE.md / OPERATIONS.md / API.md / AGENTS.md** - **structural sync only.** Verify module map / endpoints / ports / task names against the actual code & CLAUDE.md. Update a line only if code changed it. These are not changelogs - don't add session notes.
- **docs/DAEMON_SLAYER.md** - the highest-drift doc. Reconcile the status line (`ENGINE_VERSION - N tests - items - patch`), the `tests/` module-map row, the "Phase 3 ... implemented today" sentence (all 6 scorers are wired now - verify against CLAUDE.md/code, fix if it still says "three"), and the coverage numbers.
- **MEMORY.md** - verify every linked memory file exists and each line is <=150 chars; if a LIVING doc fact contradicts a memory, the memory is stale > note it in the report (do NOT auto-edit memory bodies here; that's `/consolidate-memory`'s job - just flag).
- **Lessons** - there is no `LESSONS.md`, and there is no live lesson-schema surface left to reconcile. The cross-Claude lesson-sync flow was decommissioned with the rest of the RC<->Peer bridge on 2026-06-24 (ADR-012): `/process-incoming-lessons` and `core/bridge_envelope.py` are both gone, and `RC_PHASE1_LESSON_SCHEMA_2026-05-02.md` now sits under `docs/_archive/2026-07-07-peer-bridge-decommissioned/` (append-only - do NOT rewrite). The only live lesson surface is the memory `feedback_*` entries, already covered by the MEMORY.md bullet above. Do not re-pitch a bridge or a lessons-sync (ROADMAP standing fence).

### 6. Cross-reference integrity

For every LIVING doc, extract every relative link `](path)` and every backticked file path, and verify the target exists.

- **Referenced-but-missing** > report each (path, the doc(s) citing it). **Resolved historical case - do NOT re-flag or repoint:** `docs/_archive/CHANGELOG.md` never existed; its real cross-references were repointed to `docs/history_notes.md` in s222 (the live `Completed work:` pointer in `CLAUDE.md` is already correct). Every remaining match is a *narrative mention inside a session-ledger entry* (CLAUDE.md / ROADMAP.md Active-priorities prose - some literally describing the s222 fix). Those are history: rewriting them is a `feedback_no_history_rewrite` violation for zero benefit and does not stop the re-flag. Treat the CHANGELOG string as closed; only report a genuinely-new missing ref. For other missing refs: **do not silently rewrite** - surface the decision with options; only apply if the operator has a standing preference in memory/CLAUDE.md.
- **Orphaned** > a LIVING-looking doc that nothing links to and that isn't in the section 2 living set > section 7.
- Broken anchors / renamed files > list them.

### 7. Other .md - update / deprecate / complete

For each CANDIDATE (and any orphan from section 6), decide and report a disposition (apply only the safe ones; surface the rest):

- **Stale but live** > reconcile facts (section 3) if it's effectively a living doc that escaped the section 2 list; recommend adding it to this skill's section 2 list.
- **Superseded / dead** > recommend moving to `docs/_archive/YYYY-MM-DD-<reason>/` (the quarantine pattern from memory `reference_archive_dir` - **move, never delete; reversible**). Do not move without operator confirmation unless it's already obviously dated and unreferenced.
- **Incomplete** (TODO/TBD/`<placeholder>`/empty sections) > list the file + the gap; don't fabricate content to fill it.
- **Duplicate** (two docs claiming to be the source of truth for the same thing) > name both, recommend which is canonical.

Never delete a `.md`. Quarantine is the only removal.

### 8. Append-only / history protection (hard invariant)

Before any write, re-confirm the target is in the LIVING set. If a fact is wrong in `WAKEUP_NOTES.md`, `docs/history_notes.md`, `docs/_archive/**`, an ADR, or any dated artifact: **do not fix it there.** History records what was true *then*. Note the discrepancy in the report and fix only the LIVING doc. The only sanctioned WAKEUP mutation is `"%LOCALAPPDATA%\Programs\Python\Python314\python.exe" "<repo>/scripts/wakeup_prune.py" --keep 3` (idempotent; run only if WAKEUP has >3 sessions and the operator asked for a prune - otherwise just report the count).

### 9. Self-congruence

This skill ships as two files that MUST stay byte-identical (house pattern, like `done.md`):
- `tools/sync-all-md.md` - the **tracked canonical** (committed; survives `/clear`)
- `.claude/commands/sync-all-md.md` - the operative slash command, **gitignored local runtime** (regenerated per machine)

> **RULE CORRECTED 2026-07-26 (operator-directed). The old "tracked always wins" rule was
> measured WRONG and it cost a month of dead content.** All five mirror pairs had drifted with
> the RUNTIME copy larger in every case, because edits flow runtime-first. Blindly re-mirroring
> `tools/` onto `.claude/commands/` would have destroyed newer operational logic, and in
> `done.md` it had already preserved seven lines of the cross-Claude bridge - `/process-incoming-lessons`
> and its banner row - that ADR-012 decommissioned on 2026-06-24. **The correct rule: promote the
> NEWER copy, whichever side that is, and ASCII-clean it in the same step.** The glyph risk the
> old rule was protecting against is real but is a cleaning problem, not a direction problem.
> Verify before promoting: diff both copies with glyphs normalized FIRST, because the s244
> em-dash purge makes nearly every prose line differ and hides whether content actually diverged.
> If lines exist only in the tracked copy after that normalization, it is a genuine divergence -
> merge it by hand, do not copy either way. (`headless-upgrade.md` is exactly that case, 109
> tracked-only lines, and is deliberately left unmerged.)

Diff them. If they differ, promote the newer side after ASCII-cleaning it. Historical rule, retained for context: the **tracked canonical `tools/` copy wins** - re-mirror it onto `.claude/commands/`. Never re-mirror the other direction: the gitignored runtime copy can predate a repo-wide pass (e.g. the s244 em-dash purge) and pushing it onto `tools/` would re-introduce rule-violating content into a tracked file. Before reporting "identical", also confirm BOTH copies satisfy the no-em-dash / no-smart-quote hard rule - that (not structural drift) was the only legitimate divergence this skill itself ever caused. Report the action + direction. (A doc-sync skill that lets its own two copies drift, or that re-injects banned glyphs into the repo, is self-refuting.)

### 10. Final report banner

Print exactly this shape:

```
==================================================================
  /sync-all-md - md congruence pass
==================================================================
  canonical facts   : patch=<p> engine=<v> ds_tests=<n> rc_tests=<n>
                      items=<n> champ_cov=<entries>/<champs> matches=<n>
  living docs edited : <list of files + one-line what-changed each>
  facts reconciled   : <N stale numbers/versions fixed across M docs>
  readme             : <numbers-only | +1 structural line | unchanged>
  broken refs        : <N>  (genuinely-missing only; CHANGELOG = closed, see 6)
  orphans / stale    : <N flagged>  deprecation moves proposed: <N>
  history protected  : <N stale-in-ledger noted, not edited>
  self-congruence    : <identical | re-mirrored tools/ copy>
  commit             : <none | docs: sync living docs - <topic> (SHA)>
==================================================================
  Decisions needing operator: <broken-ref resolutions, deprecation moves, ...>
==================================================================
```

List anything needing a human call (broken-ref resolution, deprecation moves, history discrepancies) under the bottom rule. If `--dry-run`, every "edited"/"commit" line says `(preview)` and nothing was written.

### Safety rails

- Documentation only. NO code edits, NO `data/` writes, NO RC restart, NO DS restart.
- Never rewrite history (WAKEUP / history_notes / _archive / ADRs / dated artifacts) - section 8 is non-negotiable.
- Never touch a CLAUDE.md frozen file. Never edit a memory body (only flag stale; defer to `/consolidate-memory`).
- README: enforce the section 4 contract (s207 style, revised by GH-HYGIENE 2026-10-18); resist the urge to "polish" beyond fact reconciliation.
- `commit` arg: stage only the explicit doc files you edited (list them by path), never `git add -A`/`.`. Conventional Commit subject (`docs: sync living docs - <topic>`). **No `Co-Authored-By: Claude` trailer** - operator policy 2026-06-03, this repo never emits one and `.githooks/commit-msg` strips it. Never `--amend`, never force-push, never `--no-verify`.
- Broken-ref and deprecation decisions are surfaced, not silently applied, unless the operator has a standing preference recorded in memory/CLAUDE.md.
- Preserve file encodings and line endings. Surgical edits - minimal diff.
