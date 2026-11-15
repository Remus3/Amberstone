"""Post Game Review renderer over T2 findings, for ONE match, ONE player.

Consumes `core.event_patterns` Findings and `core.cohort_baseline.rank_of`.
Runs entirely off a Match-V5 match blob plus its timeline: no client, no API
call, no Claude.

THE ONE RULE THIS MODULE ENCODES (docs/REPLAY_T2_PARSE_CRITERIA.md section 4):
win-side and loss-side are DIFFERENT QUESTIONS, not one question with a sign
flip.

  LOSS side -> COST ATTRIBUTION. Rank the negative step changes by measured
    magnitude and attribute each to the nearest preceding decision. The
    deliverable is an ordered list of what cost the most, not a list of
    everything that went wrong.

  WIN side -> DECISION PATTERN. Report what the player did, in order, with no
    claim that any of it was correct. A winner's action is not automatically
    right: winners make mistakes they get away with. Nothing here is a coaching
    rule, and every decision line says so in its own payload - promotion needs
    a MEASURED win-vs-loss rate difference across the corpus, which is
    tools/mine_event_patterns.py's job and cannot be answered from one match.

TWO CONSTRUCTION DETAILS THAT ARE NOT COSMETIC:

1. The cost view is spined on `death_cost` alone. `early_deaths`,
   `solo_deaths` and `shutdowns_given` are the SAME deaths relabelled, so
   listing each as its own line makes one death appear up to four times, each
   carrying the full gold, and the magnitude ranking becomes fiction. They
   attach to their death as TAGS instead.

2. A cohort band is omitted, never defaulted. `rank_of` returns None for a
   metric its cohort has no table for, and rendering that as an average
   invents a comparison the corpus never made. Those metrics land in
   `unavailable` by name.

INPUT CONTRACT (s144 lane 8): the match and timeline are untrusted JSON. Every
read of them goes through core.event_patterns' strict readers, so a malformed
blob (not a dict, a junk participant entry, an unhashable teamPosition, a bool
or out-of-range seat) reads as "no data" here exactly as it does in every
criterion, and render() never raises on it. The participant, the role and the
win flag all come from that ONE seat reader, so a report can never pair one
seat's cohort with another seat's lines.
"""
from __future__ import annotations

from core import cohort_baseline as cb
from core import event_patterns as ep

# Findings that are the same death seen through another filter. They tag the
# death they came from; they never become lines of their own.
DEATH_SUBSETS = ("early_deaths", "solo_deaths", "shutdowns_given")

# Criteria that describe a CHOICE rather than a cost. These are the win-side
# view. Deliberately disjoint from the death criteria above.
DECISION_CRITERIA = ("skill_order", "objective_participation",
                     "kill_participation", "plate_share",
                     # RM-603: how long level-up points sat unspent.
                     "skill_point_latency")

# Decision criteria that summarise the WHOLE match and carry no time of their
# own (their Finding leaves t_ms at the dataclass default 0). Their lines get
# t_ms None and trail the timed lines, because dating them 0:00 printed a
# match aggregate as a game-start event and let a highlight window at game
# start claim it (S144-T-1665). skill_point_latency is timed: its t_ms is the
# level-up of the longest-held point.
UNTIMED_CRITERIA = ("skill_order", "objective_participation",
                    "kill_participation", "plate_share")

# RM-611 (external reference E): version of the render() extractor. Bump it
# whenever render()'s output for the same match + timeline changes;
# tests/test_pgr_derive_golden_rm611.py fails until the bump lands with a
# regenerated golden. render() is computed on demand and not stored.
# v2 (s144 lane 8): core.event_patterns.skill_order skips EVOLVE skill-ups,
# so a Viktor / Kha'Zix / Kai'Sa build signature changes (94 of 30050
# corpus players, all Viktor); the synthetic golden output is unchanged.
# v3 (s144 lane 8, S144-T-1665): a whole-match aggregate decision line
# (UNTIMED_CRITERIA) carries t_ms None and trails the timed lines instead of
# reading as a 0:00 event; the cost view is unchanged.
DERIVE_VERSION = 3

PROMOTION_NOTE = ("observed, not validated - promotion to a coaching rule "
                  "requires a measured win-vs-loss rate difference across the "
                  "corpus (tools/mine_event_patterns.py)")


def _by_criterion(match, timeline, pid) -> dict:
    out: dict = {}
    for f in ep.analyse(match, timeline, pid):
        out.setdefault(f.criterion, []).append(f)
    return out


def _purchases(by: dict) -> list:
    """(t_ms, item_id) for every undo-corrected purchase, in event order."""
    return [(int(t_ms), int(item_id))
            for f in by.get("item_order", [])
            for t_ms, item_id in f.detail.get("purchases", [])]


def _decision_history(by: dict) -> list:
    """Every timestamped decision the player made, ascending.

    Purchases are the only timestamped decision: they come from `item_order`,
    which is undo-corrected, so a bought and immediately undone item is not
    offered as an explanation for anything. Skill points are NOT here -
    `skill_order` records the first six slots with no time, and an undated
    decision cannot precede anything (the old skill entries were built with
    t_ms None and then filtered out every time, S144-T-1667).
    """
    hist = [{"decision": "item_purchased", "t_ms": t_ms, "item_id": item_id}
            for t_ms, item_id in _purchases(by)]
    return sorted(hist, key=lambda h: h["t_ms"])


def _attribute(history: list, t_ms: int):
    """Nearest decision strictly BEFORE t_ms, or None.

    None is a real answer. A death before the player's first decision has no
    preceding decision, and manufacturing one out of an empty history would be
    a fabricated cause.
    """
    prior = [h for h in history if h["t_ms"] < t_ms]
    if not prior:
        return None
    nearest = prior[-1]
    return dict(nearest, gap_ms=t_ms - nearest["t_ms"])


# ----------------------------------------------------------- loss side

def cost_attribution(match, timeline, pid) -> list:
    """Ordered list of what cost the most, each attributed to a decision."""
    return _cost_lines(_by_criterion(match, timeline, pid))


def _cost_lines(by: dict) -> list:
    history = _decision_history(by)
    tags: dict = {}
    for name in DEATH_SUBSETS:
        for f in by.get(name, []):
            tags.setdefault(f.t_ms, []).append(name)

    lines = []
    for f in by.get("death_cost", []):
        lines.append({
            "criterion": f.criterion,
            "t_ms": f.t_ms,
            "magnitude_gold": f.magnitude_gold,
            "tags": sorted(tags.get(f.t_ms, [])),
            "attributed_to": _attribute(history, f.t_ms),
            "tier": f.tier,
            "detail": dict(f.detail),
        })
    # Magnitude first; a tie breaks on time so the order is deterministic.
    lines.sort(key=lambda ln: (-ln["magnitude_gold"], ln["t_ms"]))
    return lines


# ------------------------------------------------------------ win side

def decision_pattern(match, timeline, pid) -> list:
    """What the player did, in order, with no correctness claim attached.

    Timed lines come first, ascending; whole-match aggregates
    (UNTIMED_CRITERIA) follow with t_ms None, ordered by name.
    """
    return _decision_lines(_by_criterion(match, timeline, pid))


def _decision_lines(by: dict) -> list:
    lines = []
    for f in by.get("item_order", []):
        for t_ms, item_id in f.detail.get("purchases", []):
            lines.append({"criterion": "item_purchased", "t_ms": int(t_ms),
                          "value": 0.0, "detail": {"item_id": int(item_id)},
                          "tier": f.tier})
    for name in DECISION_CRITERIA:
        for f in by.get(name, []):
            t_ms = None if name in UNTIMED_CRITERIA else f.t_ms
            lines.append({"criterion": name, "t_ms": t_ms, "value": f.value,
                          "detail": dict(f.detail), "tier": f.tier})
    lines.sort(key=lambda ln: (ln["t_ms"] is None, ln["t_ms"] or 0,
                               ln["criterion"]))
    for ln in lines:
        ln["validated"] = False
        ln["promotion"] = PROMOTION_NOTE
    return lines


# ------------------------------------------------------- cohort context

def cohort_context(match, pid, baselines) -> dict:
    """Percentile bands for this player's outcome metrics vs their role cohort.

    `unavailable` names every metric the cohort had no table for, so a missing
    comparison is visible instead of silently reading as average.

    The participant and the role come from core.event_patterns' strict seat
    reader (S144-T-1663 / S144-T-1664): a malformed match, a junk participant
    entry or a non-seat pid (a bool, 0, 11+, a string) finds no participant
    instead of raising or, for True, borrowing seat 1.
    """
    participant = ep._participant(match, pid)
    if not participant:
        return {"ranked": [], "unavailable": [], "role": ""}
    role = ep.role_of(match, pid)
    metrics = cb.participant_metrics(participant)
    ranked, unavailable = [], []
    for name in sorted(metrics):
        band = cb.rank_of(baselines or {}, role, name, metrics[name])
        (ranked if band else unavailable).append(band or name)
    return {"ranked": ranked, "unavailable": unavailable, "role": role}


# ---------------------------------------------------------- the report

def render(match, timeline, pid, baselines=None) -> dict:
    """One player's PGR. The outcome selects the VIEW, never a sign."""
    win = ep.won(match, pid)
    # One analyse() pass feeds both the view and the gold profile
    # (S144-T-1666: it used to run twice per player).
    by = _by_criterion(match, timeline, pid)
    lines = _decision_lines(by) if win else _cost_lines(by)
    gold = by.get("gold_deficit_profile") or []
    return {
        "participant_id": pid,
        "role": ep.role_of(match, pid),
        "win": win,
        "view": "decisions" if win else "cost",
        "lines": lines,
        "cohort": cohort_context(match, pid, baselines),
        "gold_profile": dict(gold[0].detail) if gold else None,
        "notes": [PROMOTION_NOTE] if win else [
            "costs are measured gold (bounty plus shutdown), not a severity "
            "score"],
    }


def _fmt_attr(attr) -> str:
    if not attr:
        return "no preceding decision"
    if attr["decision"] == "item_purchased":
        what = f"bought {attr['item_id']}"
    else:
        what = str(attr["decision"])
    return f"{what} {attr['gap_ms'] // 1000}s earlier"


def _fmt_time(t_ms) -> str:
    """m:ss as `12m05s`, or `whole match` for an untimed aggregate line."""
    if t_ms is None:
        return "whole match"
    return f"{t_ms // 60000:>2}m{t_ms // 1000 % 60:02d}s"


def render_text(report: dict) -> str:
    """Plain 7-bit ASCII. The dashboard renders the dict; this is for logs."""
    head = (f"PGR participant {report['participant_id']} "
            f"{report['role'] or '-'} "
            f"{'WIN' if report['win'] else 'LOSS'} -> "
            f"{report['view'].upper()} VIEW")
    out = [head, "=" * len(head)]
    if report["view"] == "cost":
        out.append("what it cost, most expensive first:")
        for ln in report["lines"]:
            tags = (" [" + ",".join(ln["tags"]) + "]") if ln["tags"] else ""
            out.append(f"  {ln['magnitude_gold']:>6}g  "
                       f"{_fmt_time(ln['t_ms'])}"
                       f"  {ln['criterion']}{tags}  "
                       f"after {_fmt_attr(ln['attributed_to'])}")
        if not report["lines"]:
            out.append("  none")
    else:
        out.append("decisions in order (NOT validated as correct):")
        for ln in report["lines"]:
            out.append(f"  {_fmt_time(ln['t_ms'])}  {ln['criterion']}  "
                       f"{ln['detail']}")
    cohort = report["cohort"]
    if cohort["ranked"]:
        out.append("cohort:")
        for r in cohort["ranked"]:
            # A tied band means most of the cohort scored the same value, so
            # the percentile separates nothing - say so rather than implying
            # a real standing.
            tied = "  [tied - cohort mostly level here]" if r.get("tied") else ""
            out.append(f"  {r['metric']:<26} {r['value']:>9.2f}  "
                       f"at or above p{r['at_or_above_p']}  "
                       f"(median {r['median']}, n={r['n']}){tied}")
    if cohort["unavailable"]:
        out.append("no cohort table: " + ", ".join(cohort["unavailable"]))
    for note in report["notes"]:
        out.append("NOTE: " + note)
    return "\n".join(out)
