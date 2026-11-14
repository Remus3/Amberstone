# ADR-002: Daemon Slayer item ranking runs before Haiku coaching call

**Date:** 2026-04 (Daemon Slayer integration)  
**Status:** Accepted

## Context

Haiku coaching prompts included raw item lists and champion stats, but Haiku lacks the math depth to evaluate complex item interactions (e.g., Lethality stacking, Sheen proc timing, AD-scaling on ability passives). Coach prompts were long and Haiku still gave generic "build AD items" advice.

Alternative: run a separate heavier model (Sonnet) for item evaluation. Cost would be 10-20x higher per coaching tick.

## Decision

Daemon Slayer (`:8860`, pure-Python DPS math engine) evaluates all purchasable items for the current champion before the Haiku call. It ranks items by computed DPS contribution and injects a `top_items` list into the coaching prompt. Haiku sees pre-ranked items and focuses on game-state advice, not item math.

All four coach modes (ARAM, Arena, Brawl, SR-preview) are DS-before-Haiku.

## Consequences

**Good:** Coaching quality improved dramatically for itemization. DS runs locally with no API cost. Haiku token usage dropped because prompts are more focused.  
**Trade-off:** DS must be kept current with every patch (item stat changes, new items). Batch workflow exists for this (see `ROADMAP.md`).  
**Watch for:** DS `ENGINE_VERSION` must match the live patch. Stale DS = stale item recommendations. The `DS server :8860` line in `rc_facts.py` surfaces staleness.

## Update 2026-11-14 (S144-P-973)

Re-read against the tree, four lines of the Decision no longer describe what runs; the decision itself (rank first, then call Haiku) stands. The coach is handed a formatted text string, not a `top_items` list: `coach_integration/archetype_dispatch.dispatch_for_coach()` returns a `CoachDispatchResult` whose `picks_str` lands in the prompt as the line `DS top items (<scorer label> ranked, own-items-accounted): ...` (the `{ds_picks}` slot of the ARAM and Arena templates; Brawl and SR append the same line inline). `top_items` is a different thing - the adaptation-hint aggregate in `coaches/adaptation_hint_champion.py`. The ranking is by the champion's archetype scorer (carry `ds.dps`, bruiser `ds.hybrid`, tank `ds.ehp`, mage `ds.ability`, assassin `ds.burst`, enchanter `ds.hps`, plus an on-hit scorer), not "computed DPS contribution" alone. The four modes are SR (`coach_integration/_coach.py`, the live SR coach, not a "preview"), ARAM, Arena and Brawl; TFT and champ select do not call the dispatcher. The engine call is soft: when `:8860` is unreachable the helper returns `None`, the prompt carries `unavailable` and the Haiku call still runs without ranked items. `tests/test_adr002_adr008_claims_s144p973.py` pins each fact.
