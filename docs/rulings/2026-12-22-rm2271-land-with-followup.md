# Ruling 2026-12-22: land the RM-2271 item-engine batch, with follow-ups (s204 adjudicator)

Decided by a distinct s204 adjudicator agent under FLEET-COMMON item 1 (act,
don't ask; the call is taken now and recorded here). Not an operator answer in
chat. The s204 merger carried it out.

## Subject

RM-2271: the held Daemon Slayer item-engine batch S144-R-176 to S144-R-192
(branch `s204-rm2271`: held tip `8ab5ce0582` on base `af150920c2`, plus
`a0557446df`, Runaan's Hurricane bolts paid min(2, targets - 1) by the Hydra
rule, and `4c2b189d68`, the regenerated tables). ENGINE 1.293.0 -> 1.294.0.

## Measured state (adjudicator, 16.10-16.21 Arena sample, 1406 games)

- First items that no recorded player of the champion owned,
  main / held tip / fix (`a0557446df`):
  - Arena: 29 / 42 / 35
  - Rift (SR): 164 / 139 / 139
- Six-item Arena builds, share of items owned by recorded players,
  main / held / fix: 62.6 / 57.6 / 59.0 percent.

So the fix keeps every Rift and ARAM gain of the batch and takes back most,
not all, of the Arena loss.

## Decision

LAND-WITH-FOLLOWUP: squash-land the batch with the Runaan's fix now, and
carry the remaining Arena gap as named follow-ups:

1. Folded into RM-2273: Arena Spellblade / %HP over-ranks Divine Sunderer.
   Acceptance: Yasuo, Yone, Diana and Ekko open an item that >= 20 percent of
   16.x owners own, via a scorer rule that keeps 6 percent / 4 percent; Arena
   never-owned <= 29 and six-item share >= 62.6.
2. New row: cleave target count by mode (Runaan's for Zeri, Yunara, Jinx in
   SR but not Varus, Vayne, Xayah; Arena bolts never exceed 1; Graves never
   opens it).
3. New row: Fiora ARAM opens Trinity Force (34/57 owners) instead of Blade
   (3/57), or the row says why.

RM-2272 (ARAM Mayhem reads the ARAM Blade values) stays deferred.

## Alternatives considered

1. LAND as held (`8ab5ce0582` without the fix). Rejected: Arena never-owned
   42 against main's 29, and the six-item share falls to 57.6.
2. HOLD until Arena is at or under main. Rejected: it keeps the measured Rift
   gain (164 -> 139) and the ARAM gain off main for an Arena gap the fix
   already narrows, and the branch goes on drifting from main (the census
   pins conflicted on the trial merge).

## Why

The batch is a net gain: on the Rift it removes 25 never-owned first items,
and the fix removes 7 of the 13 Arena ones the held tip added. The rest of
the Arena gap has a named cause (Spellblade / %HP valuation of Divine
Sunderer) and a measured acceptance, so it is tracked work, not a reason to
hold correct engine data off main.

## Reverses if

The merged gated suite is red for a cause inside the batch, or the merged
tables measure Arena above 35, SR above 139 or ARAM above 575 never-owned
first items on the 16.x sample.
