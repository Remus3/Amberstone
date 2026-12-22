# Ruling 2026-12-22: keep main's branch protection as it is (N3, s204 merger)

Decided by the s204 merger under FLEET-COMMON item 1 (act, don't ask; the
call is taken now and recorded here). Not an operator answer in chat.

## Measured state (read back live 2026-12-22, `gh api .../branches/main/protection` and `.../rulesets`)

- Required status check: `fleet-identity-guard` only; `strict` false.
- `enforce_admins` false.
- No required pull-request reviews.
- Force pushes blocked; branch deletion blocked.
- No rulesets (the rulesets list is empty).

## Decision

Keep main's current protection unchanged.

## Alternatives considered

1. `enforce_admins` true. Rejected: it blocks the operator's own direct
   pushes, which are the workflow (push at /done, `tools/done.md`).
2. Require pull requests (with or without reviews). Rejected: it breaks the
   push-at-/done step; every landing would need a PR the operator does not
   use.
3. Require `ci` and / or `docs-guards` as status checks. Rejected for now:
   `ci` is red on main today (RM-2036, RM-2280 and the hosted Linux reds),
   so requiring it would refuse every push until it is green.

## Why

Direct operator pushes are the workflow. The identity guard still covers
every PR (FLEET-COMMON item 17, kit v32: `fleet_identity_guard.yml` is the
required check), and the local `.githooks/pre-push` identity check runs
first on every push. Known gap, accepted: on a direct push the required
check runs AFTER the push lands (GitHub prints "Bypassed rule violations
... Required status check "fleet-identity-guard" is expected", as recorded
in `docs/rulings/2026-12-21-held-push-pragma-rewrite.md` addendum), so on a
direct push it is a read-back, not a gate.

## Reverses if

A non-operator commit reaches main (then tighten, starting with option 1 or
a ruleset that refuses it before landing), or the operator moves to a PR
workflow (then re-decide options 2 and 3).
