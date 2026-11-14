# B4 design - move coach imperatives off the live surface

Status: BUILT for B4-a through B4-e; only B4-f (the build-recommendation
question) is open. Filed 2026-08-12 under RM-189; see the Status section below.
Decision it implements: `docs/OVERLAY_COMPLIANCE_PLAN.md` section 6c
(operator, 2026-08-11) - live coaching moves to pre-game and post-game; the
retained in-game behaviour is SILENT capture of decision branch points.

The body below is the 2026-08-12 design as written, measured against the tree
of that day. Its file:line cites went stale as the code moved, so they are now
symbol and selector cites; the Status section is read against the tree.
No part of this design was scaffolded against an assumed surface.

## Status (re-read against the tree 2026-11-14, S144-P-947)

The staging table in section 7 is built, not pending:

- **B4-a producer suppression: BUILT.** `dashboard/_state_builder.py`
  `LIVE_SUPPRESSED_FIELDS` (action, immediate, fight_rule, next, risk,
  target_priority, round_strategy, choices) is applied by
  `suppress_live_directives`, and `LIVE_SUPPRESSED_ENVELOPE_FIELDS` (callouts,
  lead_projection) by `suppress_live_envelope`. Both return a COPY and act only
  while `is_live_game` is true. Guard: `tests/test_b4_live_directive_suppression.py`.
- **B4-b client gate: BUILT.** `web/js/lib/live_directive_gate.js` exports
  `directivesAllowed` and is imported by `right_now.js`, `coach_choices.js` and
  `branch_review.js`. Guard: `tests/test_b4_client_directive_gate.py`.
- **B4-c voice gate: BUILT.** `coaches/voice_coach.py` `speak()` returns early on
  `core.live_game_gate.live_game_now()`. Guard: `tests/test_b4_voice_coach_gate.py`.
- **B4-d match key: BUILT, under a different name than section 2 proposed.** The
  shadow record carries `game_id` (the LCU gameflow id, None when the LCU is
  unreachable) and `game_run_id` (always present, a local run key when there is
  no `game_id`), appended at the end of the record. No key is called `match_id`.
  Guard: `tests/test_b4_shadow_match_id.py`.
- **B4-e post-game review: BUILT.** `core/branch_review.py`
  (`load_branch_series`, `list_recent_runs`, `DEFAULT_TAIL_BYTES`), the routes
  `/api/branch-review` and `/api/branch-review/runs` in `dashboard/routes_coach.py`
  and the `#lm-branch-review` card in `web/index.html`. Guards:
  `tests/test_b4_branch_review_reader.py`, `_route.py` and `_panel_dom.py`.
- **B4-f build-recommendation question: OPEN**, gated on DevRel (section 8).
- **Section 9 is resolved.** `docs/OVERLAY_COMPLIANCE_PLAN.md` section 6b2.9
  records the locked name Amberstone, so the Reliquary pick is no longer the
  last word there.
- **Correction 3's plates line is gone.** The "Plates fall 14:00" callout no
  longer exists: `core/event_callouts.py` carries no plates row (plates are
  permanent since 26.1). The other quoted callout lines still exist.
- **The byte and row figures in section 2 and section 5** (68,555,143 bytes,
  4633 legacy rows, the 4 MB tail) are 2026-08-12 measurements and are not
  re-measured here; read `core/branch_review.py` `DEFAULT_TAIL_BYTES` for the
  live bound.

This page is pinned against the tree by
`tests/test_overlay_b4_design_doc_claims_s144p947.py`.

## 1. Two corrections to the B4 row in the compliance plan

The plan's B4 row (`OVERLAY_COMPLIANCE_PLAN.md` section 2, row B4) names
`web/js/panels/right_now.js`, `coach.action` / `coach.immediate` /
`coach.fight_rule`, and `coaches/voice_coach.py`. Measurement changes the
picture in both directions, so the row must not be actioned as written.

**Correction 1 - the in-game overlay renders FEWER of those than the row
implies.** the `web/css/overlay.css` rule below hides every direct child of
`#right-now .panel-body` except three:

```
body[data-shell="overlay"] #right-now .panel-body > *:not(#rn-lead):not(#rn-choices):not(#rn-callouts)
```

`#rn-action` is a direct child (in `web/index.html`), as are `#rn-immediate`
and the `.kv` block carrying Fight/Base. All are therefore
ALREADY dark in the overlay shell. The live imperative surface is exactly
`#rn-lead`, `#rn-choices` and `#rn-callouts`.

**Correction 2 - the surface that survives is the WORST one.** `#rn-choices`
is the A/B/C decision chip set rendered by `web/js/panels/coach_choices.js`
from `state.coach.choices`. Each chip carries a `label`, a `trigger`, and a
re-branch line rendered as `-> B if <condition>`
(`rebranchLine` in `coach_choices.js`). That is a notification dictating player action
based on current game state, in the most literal possible form. It is the one
right-now surface the overlay keeps.

Net: B4 is narrower than filed but not smaller in risk.

**Correction 3, found during B4-b (2026-08-12) - ALL THREE overlay survivors
are imperative, and two of them are not coach fields at all.** `#rn-callouts`
and `#rn-lead` are fed by TOP-LEVEL `/api/state` keys (`callouts`,
`lead_projection`), not by anything under `coach`, which is why the B4-a
coach-field sweep did not reach them. Both are directive at the source:

- `core/event_callouts.py` `_SR_OBJECTIVES`: "Drake spawns 5:00 - set up vision"
- `core/event_callouts.py` (2026-08-12 only; the row is gone): "Plates fall 14:00 - shove for gold"
- `core/event_callouts.py` `_SPIKE_LEVEL_LINES`: "Your lvl-6 spike - look for all-in"
- `core/event_callouts.py` `_SPIKE_ITEM_LINES`: "2-item spike - force fights now"
- `core/lead_projection.py` `_LINES`: "Big lead: dive or roam, snowball it now."

`core/lead_projection.py` calls its `_LINES_BY_MODE` a "per-mode directive
table", and `core/event_callouts.py` describes the recall callout (the
`_RECALL_KIND` comment) as "a correct-by-construction directive". The code
says what it is.

**This also means B3 is not actually done.** B3 is recorded as
"power-spike cue - DONE, deleted" (`OVERLAY_COMPLIANCE_PLAN.md` section 1b, row B3), and it
did delete `web/js/panels/spike_cue.js`. But the level and item spike lines
above still fire live into `#rn-callouts`, which is one of the three mounts
the overlay keeps. The banned artefact survived its own removal by living on a
second mount. B4-b's producer suppression closes it in a live game; the B3 row
in the plan should be corrected rather than left reading DONE.

## 2. The capture half already exists - do not build it

Section 6c asks RC to "compute the multi-path choice set at each decision
moment DURING the game, write it to the match record, and render NOTHING
live". The compute-and-write half is SHIPPED, as the Haiku-to-ZERO validation
substrate:

- `core/hz_choice_shadow.py` `log_precomputed_choices(...)` - fail-soft
  (never raises), coarse-state dedup so the 2Hz `/api/state` poll does not
  flood, engine-version stamped, exact-`game_time_s` freshness guard.
- Sink: `data/hz_choice_shadow.jsonl` - 68,555,143 bytes on disk, newest
  record `2026-08-02T22:34:15Z` (measured 2026-08-12; the file is stale only
  because RC itself was down 08-09 to 08-12).
- A live record already carries both columns the post-game replay needs: the
  precomputed `choices` array (`key` / `label` / `expected_outcome` /
  `confidence` / `source_tag` / `trigger` / `rebranch_when` / `rebranch_to`),
  the live `native_action` and `native_choices`, plus `mode`, `my_champion`,
  `enemy`, `band`, `mana_state`, `cd_state`, `covered`, `game_time_s`,
  `level`, `item_count`, `engine_version` and `cv_override`.

So B4 is not "build a branch recorder". It is **gate the renderer, then build
the post-game reader over a stream that is already being written.** That is a
materially cheaper item than the plan's "highest-cost item" label suggests,
and it is the same convergence 6c predicted between the compliance path and
the cost path.

### Gaps in the existing stream (the only capture work B4 needs)

1. **No match identifier.** A record is keyed by wall-clock `ts` plus
   `game_time_s`. Post-game review needs to bind a branch series to one match.
   Add a `match_id` (and a per-boot `game_run_id` for event modes where
   Match-V5 returns nothing - see the ARAM Mayhem / queue-2400 fence in
   CLAUDE.md). Append at the END of the record, never mid-schema.
2. **No operator choice.** The record holds what was OFFERED, not what was
   TAKEN. The chips are already hotkey-selectable (Alt+1/2/3, see
   `tests/test_coach_choices_alt_hotkey.py`), so the selection event exists at
   the UI layer and is discarded. Post-game "here is what you chose" needs it.
   NOTE: once the chips stop rendering in-game (section 3) there is no click to
   capture, so this must instead be INFERRED post-hoc from the timeline, or
   dropped from the review copy. Recommend: drop the claim, review shows "here
   is the branch you were at and what each path was worth" only. Do not ship a
   review that asserts a choice RC did not observe.
3. **Arena column is pre-flagged poison** (`hz_choice_shadow.py`, the RM-158
   writer gate comment block). The post-game reader MUST honour that flag and exclude the
   precompute column for arena records while keeping the native observation.
   A reader that ignores it will present SR content wearing an arena label.

## 3. The gate - suppress at the PRODUCER, not the renderer

The plan says "the compliance boundary is the RENDERER"
(`OVERLAY_COMPLIANCE_PLAN.md` section 6c). Implement it one layer lower anyway.

Today the overlay/dashboard split is enforced in CSS (the `overlay.css` rule above). CSS
is a weak boundary for a compliance guarantee:

- an undefined or renamed selector fails SILENTLY and inherits instead
  (memory `reference_css_undefined_var_fails_silently`);
- the payload still reaches the client, so the banned content is one DevTools
  panel away from a reviewer;
- a future panel added to `.panel-body` is dark by accident, and a future
  refactor that flattens the DOM un-hides all three survivors at once.

The plan already set the correct precedent twice: B5 obfuscates names "at the
producer, not the renderer, so every consumer inherits it"
(`OVERLAY_COMPLIANCE_PLAN.md` section 2, row B5), and B2 leaves `summoner_cooldowns` on
`/api/state` "as a permanent null so consumers degrade"
(section 1b, row B2). B4 follows both.

**Design:** in `dashboard/_state_builder.py`, while a game is live, emit the
directive fields as null rather than populating them. Nothing to render
because nothing is sent. The shadow writer keeps the full branch set on disk,
unchanged, because it never travelled through `/api/state`.

Suppress while live:

| field | today | live-game value |
|---|---|---|
| `coach.action` | imperative headline | `null` |
| `coach.immediate` | imperative prose | `null` |
| `coach.fight_rule` | imperative | `null` |
| `coach.next` | imperative | `null` |
| `coach.choices` | A/B/C chips | `[]` |
| `coach.risk` | directive framing | `null` |
| `coach.target_priority` (arena) | "focus X" | `null` |
| `coach.round_strategy` (arena) | imperative | `null` |
| `callouts` (top level) | objective + spike imperatives | `[]` |
| `lead_projection` (top level) | macro directive line | `{}` |

Keep live (descriptive state, not a directive): `hp_pct`, `gold`, `level`,
game clock, CS, KDA, the rebuilt `cc_threat_cell` (CC durations, B10), and the
STATS block, whose rows are observations rather than instructions.

**Client-side complement, defence in depth only:** a single
`web/js/lib/live_directive_gate.js` exporting `directivesAllowed(state)`,
consumed by `right_now.js` and `coach_choices.js` so a stale cached payload
cannot paint a directive either. It must not be the only gate.

**Deliberately NOT decided here - build recommendations.** `coach.reset_item`
(`right_now.js` renders `p.reset_item`) and the next-buy panel dictate purchases, not plays. The
Riot wording bans notifications that "dictate player action based on the
current game state"; a shop recommendation is arguably outside it, and every
approved competitor ships one. Flag to DevRel with B8/B9 rather than
unilaterally deleting a core feature. See section 6.

## 4. voice_coach

`coaches/voice_coach.py` `speak(text, *, dedup=True, rate=0)` is a live TTS
imperative channel and is the single most reviewer-visible form of "dictates
player action" - a reviewer does not have to read a panel, they hear it. It is
hard-gated on the same live-game predicate as the producer above, not merely
muted by config. `is_available()` is a capability probe and is deliberately
NOT gated.

SHIPPED B4-c. Two details that are load-bearing:

- The gate sits inside `speak()`, not on a caller (the only one, the
  `/api/speak` route, was removed in RM-762), so any future caller inherits
  it.
- It sits BEFORE the dedup / rate-limit bookkeeping. A suppressed in-game line
  must not consume the dedup slot, or the first legitimate post-game utterance
  of the same text is silently swallowed as a duplicate.

B4-c also moved the predicate to `core/live_game_gate.py`, which is now its
single home: `dashboard/_state_builder.py` re-exports `is_live_game` rather
than defining its own, and the voice path (which holds no `/api/state`
envelope) uses the sibling `live_game_now()`, reading `ops/runtime/health.json`
directly. That file always carries the RAW flags - `apply_preflip_mirror`
stamps the champ-select mirror onto the served copy only - so the disk reader
needs no `preflip_active` argument. `live_game_now()` is fail-safe: an
unreadable health.json answers False, since "I cannot tell" is not evidence of
a game and failing closed would permanently silence the legitimate pre-game
and post-game surfaces the first time the file went missing.

## 5. Post-game review surface

Consumes `data/hz_choice_shadow.jsonl` filtered to one `match_id` (gap 1),
renders a time-ordered branch list: at `game_time_s`, the branch set offered,
each path's `expected_outcome` and `confidence`, and the `trigger` that put
the operator at that branch. Arena records honour the RM-158 flag (gap 3).

This is a NEW view, not a re-skin of `#right-now`. It must not mount inside
the overlay shell under any state, so it belongs on the dashboard's post-game
route alongside the surviving `spike_curve` / `spike_markers` analysis that
B3 kept for exactly this reason (`OVERLAY_COMPLIANCE_PLAN.md` section 1b, row B3).

Reader tooling already exists to model against: `tools/hz_shadow_report.py`,
which also documents a real corpus hazard - "~8.3k false comparable leaks +
~20.8k mislabeled" (the comment above the non-laning native-state filter in `hz_shadow_report.py`). Read that before trusting a
naive filter over the corpus. That hazard is about scoring native-vs-precompute
AGREEMENT, which the review does not do - it renders what was offered - so it
does not constrain the reader, but a future scoring pass over the same corpus
must honour it.

SHIPPED B4-e. `core/branch_review.py` + `GET /api/branch-review` (and
`/runs` for the match picker) + the `#lm-branch-review` card inside
`#view-last-match`. Three properties worth keeping:

- **Bounded read.** The corpus is 68 MB and this serves an HTTP route, so the
  reader takes a 4 MB tail and reports `truncated` rather than serving a short
  series as if it were complete.
- **Legacy rows are counted, not guessed at.** Measured against the live
  corpus the moment the route went up: 4633 rows in the tail, ZERO with a
  `game_run_id`, so it answers `reason: "legacy-only"`. Almost the whole
  corpus predates B4-d; inventing a grouping for it would invent matches.
- **RM-158 exclusion drops the COLUMN, not the row**, and the card says so
  in place rather than leaving an unexplained gap in the timeline.

The 5-phase UI audit ran against the live dashboard before the commit.
STRUCTURE: mounts inside `#view-last-match`, hidden by default, empty state
present, follows the sibling `lm-wpa-*` card shape. TYPOGRAPHY: 29 / 22 / 18 /
16 px straight off the tokens, all resolving under the live theme (the
computed values come back as theme oklch, which is what proves no token fell
back). HIT-TARGETS: not applicable - the card has ZERO focusable elements by
design, since it is render-only. ASCII: clean per the web sweep. HIERARCHY:
fixed 108 px clock column so the timeline reads as a column, confidence
colour-coded, caveats warn-tinted and non-blocking, and no horizontal overflow
at a forced 400-character label.

Two independent barriers keep it off the in-game surface, and they are worth
stating precisely: the overlay shell computes `display: none` on the whole
`#view-last-match` SECTION (so the card is hidden by its ancestor, not by a
rule of its own), and `branch_review.js` additionally refuses to render when
`live_directive_gate` says a game is live.

## 6. Guard tests

Follow the B1-B3 precedent exactly: every removal leaves an INVERTED guard
behind rather than a hole, so reinstating the surface turns a test red
(`OVERLAY_COMPLIANCE_PLAN.md` section 1b). Model on the existing
`tests/test_cc_threat_cell_riot_compliance.py`.

1. Producer: with a live-game state, assert each field in the section-3 table
   is null/empty on the built envelope. Assert the descriptive fields SURVIVE
   in the same test, so a future over-broad suppression also turns it red.
2. Producer, negative control: with a NON-live state (client / post-game),
   assert the same fields are populated. Without this the suppression test
   passes trivially against an always-null builder
   (memory `feedback_negative_assertion_rules_out_without_pinning_down`).
3. Renderer: node-executed DOM test asserting `#rn-choices` and `#rn-callouts`
   stay empty under a live-game payload. `web/js` is node-executable in tests
   (memory `reference_web_js_node_subprocess_harness`); note
   `node --check` is blind on import-leading files, so use the ESM sweep
   (memory `reference_node_check_blind_on_import_files`).
4. voice_coach: assert `speak()` is a no-op under a live-game state. Do NOT
   write this as a raise-based spy - a raising spy is vacuous under a
   fail-soft caller (memory `reference_raise_based_spy_is_vacuous_under_fail_soft`).
5. Capture: assert the shadow writer STILL records the full branch set while
   the producer is suppressed. This is the test that proves compliance did not
   silently kill the Haiku-to-ZERO substrate.

## 7. Staging

| slice | content | tier | gated on |
|---|---|---|---|
| B4-a | producer suppression + guards 1/2/5 | 2 (schema) | no |
| B4-b | client gate module + guard 3 | 1 | no |
| B4-c | voice_coach gate + guard 4 | 1 | no |
| B4-d | `match_id` / `game_run_id` on the shadow record | 1 | no |
| B4-e | post-game branch review view + UI fixture ritual | 2 | no |
| B4-f | build-recommendation question | - | DevRel, with B8/B9 |

B4-a through B4-e are all executable without a live game: the fixtures under
`web/data/ui_mock/` plus the 68 MB existing corpus cover every state. Only
end-to-end confirmation that the live overlay is clean during a real match is
live-gated, and that belongs in `docs/LIVE_GAME_GATED_SYNC.md`, not as a
blocker on the code.

## 8. Open questions for DevRel

1. Build/shop recommendations during a live game - in or out? (section 3.)
   INTERIM (ruling 43, s146, `docs/_archive/2026-10/s146_rulings_40-51.md`):
   until DevRel answers IN, any build that goes to anyone other than the
   operator treats build and shop recommendations as OUT during a live game,
   withheld through the existing B4 live-game predicate
   (`core/live_game_gate.py`), the way TFT engine recommendations already are
   (`dashboard/routes_tft.py` `_live_game_now`, used by
   `build_engine_recommend`). The operator's own box keeps today's behaviour.
   It binds at distribution time only: a first-Release checklist item
   (`docs/PACKAGING_PLAN.md`), not a code change now. An OUT answer applies
   it to every build, the operator's included.
2. Does a post-game replay of branch points RC computed live count as a live
   notification? Plain reading says no; 6c already flags that a reviewer sees
   the UI and not the design intent.
3. Does a purely descriptive live overlay (HP, CC durations, clock, CS) remain
   acceptable once every imperative is gone?

## 9. Doc drift found while measuring

RESOLVED (see Status). `OVERLAY_COMPLIANCE_PLAN.md` section 6b2 recorded the
operator product-name pick as "Reliquary"; its section 6b2.9 now locks the name
as Amberstone. The rename that actually shipped (RM-189 Tiers 0+1, LEDGER
1238/1239) is **Amberstone**, appId `com.amberstone.shell`, repo
`Remus3/Amberstone`. Section 6b2 is stale and should be corrected to match the
shipped name so a future reader does not re-open a settled decision. Tier-0
doc fix, not part of B4 proper.
