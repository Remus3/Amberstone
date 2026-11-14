"""DSP10 consolidated mismatch report.

For the most outcome-divergent anchor-matched champ-modes (lowest mean_lift from the
DSP1 difference-of-differences scorer), join the items DS favors (comp_grid top-K,
union across the target-preset buckets) against the empirical above-baseline winning
items DS BURIES, so a later per-champion fix targets the real gap instead of guessing.

Pure given a CrossEval map + a ChampModeWin map (the DSP1 substrate). No engine state
is touched; the hermetic tests synthesize their own fixtures.

Input contract (true-audit S144-T-1517..1524, tests/test_ds_perm_consolidate_true_audit_s144t429.py):
- a missing or non-finite baseline is NO baseline: nothing is "above" it, so the row
  buries nothing and reads mean_lift None (consolidate drops it as unscored);
- a non-finite empirical win rate is never a buried winner, so the report is always
  strict JSON (no bare NaN / Infinity token reaches dsp10_consolidated.json);
- a repeated empirical item id is one buried winner, its largest sample kept;
- a champion-mode reached through two cross-eval keys is consolidated once (first key
  in sorted order);
- the row and buried orderings have a total tie-break (rows: mean_lift then champion;
  buried: wr desc, n desc, id), so the worst-N and max_buried cuts never depend on
  input order (ds_top keeps best_rank, ties in comp_grid bucket order);
- worst_n, max_buried and cfg.top_k must be ints >= 0 (a bool is refused): a negative
  size used to slice from the END (worst_n=-1 returned every row but the best);
- a favored item whose rewind record has zero games reads rewind_wr None (no data).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .perm_score import PermConfig, score_champ

if TYPE_CHECKING:
    from .cross_eval_loader import CrossEval, EmpiricalItem
    from .win_anchor import ChampModeWin


@dataclass(frozen=True)
class TopItemView:
    """A DS-favored item with its live rewind outcome (None wr = no rewind data)."""

    best_rank: int
    id: str
    name: str
    rewind_n: int
    rewind_wr: float | None


@dataclass(frozen=True)
class BuriedWinner:
    """An above-baseline empirical winner that DS does NOT put in any bucket top-K."""

    id: str
    name: str
    n: int
    wr: float
    lift_over_baseline: float


@dataclass(frozen=True)
class ChampMismatch:
    champion: str
    mode: str
    scorer: str
    archetype: str
    n_games: int
    baseline_wr: float | None
    mean_lift: float | None
    ds_top: tuple[TopItemView, ...]
    buried_winners: tuple[BuriedWinner, ...]


def _check_size(name: str, value: object) -> int:
    """A count / slice size: an int >= 0, never a bool (True would read as 1)."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be an int >= 0, got {value!r}")
    return value


def _finite_or_none(value: float | None) -> float | None:
    """A real number, or None for a missing / NaN / infinite one."""
    if value is None:
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _ds_favored(ce: CrossEval, top_k: int) -> dict[str, tuple[int, str]]:
    """Union of comp_grid top-K item ids across all buckets -> (best_rank, name)."""
    favored: dict[str, tuple[int, str]] = {}
    for items in ce.comp_grid.values():
        for it in items[:top_k]:
            prev = favored.get(it.id)
            if prev is None or it.rank < prev[0]:
                favored[it.id] = (it.rank, it.name)
    return favored


def champ_mismatch(
    ce: CrossEval,
    cmw: ChampModeWin,
    cfg: PermConfig | None = None,
    max_buried: int = 8,
) -> ChampMismatch:
    """Build the DS-top vs buried-winner view for one anchor-matched champ-mode."""
    cfg = cfg or PermConfig()
    _check_size("cfg.top_k", cfg.top_k)
    _check_size("max_buried", max_buried)
    baseline = _finite_or_none(cmw.baseline_wr)
    # score_champ reads the raw baseline: a NaN / inf one (or an inf rewind win rate)
    # yields a non-finite mean_lift, which reads as None (unscored) below.
    cs = score_champ(ce, cmw, cfg)
    favored = _ds_favored(ce, cfg.top_k)

    ds_top: list[TopItemView] = []
    for iid, (rank, name) in sorted(favored.items(), key=lambda kv: kv[1][0]):
        rec = cmw.items.get(iid)
        has_games = rec is not None and rec.n > 0
        ds_top.append(
            TopItemView(
                best_rank=rank,
                id=iid,
                name=name,
                rewind_n=rec.n if has_games else 0,
                rewind_wr=_finite_or_none(rec.wr) if has_games else None,
            )
        )

    # Buried winners come from the curated cross-eval empirical block (mode-matched),
    # gated to n >= min_item_n and a win-rate above the champion baseline, excluding
    # anything DS already favors. These are the items a per-champion fix should lift.
    # No baseline = nothing is provably above it, so nothing is buried. A repeated id
    # is read once, from its largest sample, BEFORE the gate: a thin duplicate must
    # not resurrect an item whose real sample sits at or below the baseline.
    buried: list[BuriedWinner] = []
    block = ce.empirical.get(cmw.mode)
    if block is not None and baseline is not None:
        rep: dict[str, tuple[EmpiricalItem, float]] = {}
        for it in block.items:
            wr = _finite_or_none(it.wr)
            if wr is None:
                continue
            prev = rep.get(it.id)
            if prev is None or it.n > prev[0].n:
                rep[it.id] = (it, wr)
        for it, wr in rep.values():
            if it.n < cfg.min_item_n or it.id in favored or wr <= baseline:
                continue
            buried.append(
                BuriedWinner(
                    id=it.id,
                    name=it.name,
                    n=it.n,
                    wr=wr,
                    lift_over_baseline=round(wr - baseline, 4),
                )
            )
    buried.sort(key=lambda b: (-b.wr, -b.n, b.id))

    return ChampMismatch(
        champion=ce.champion,
        mode=cmw.mode,
        scorer=ce.scorer,
        archetype=ce.archetype_primary,
        n_games=cmw.n,
        baseline_wr=baseline,
        mean_lift=_finite_or_none(cs.mean_lift),
        ds_top=tuple(ds_top),
        buried_winners=tuple(buried[:max_buried]),
    )


def _view_dict(v: TopItemView) -> dict:
    return {
        "best_rank": v.best_rank,
        "id": v.id,
        "name": v.name,
        "rewind_n": v.rewind_n,
        "rewind_wr": v.rewind_wr,
    }


def _buried_dict(b: BuriedWinner) -> dict:
    return {
        "id": b.id,
        "name": b.name,
        "n": b.n,
        "wr": b.wr,
        "lift_over_baseline": b.lift_over_baseline,
    }


def _mismatch_dict(m: ChampMismatch) -> dict:
    return {
        "champion": m.champion,
        "mode": m.mode,
        "scorer": m.scorer,
        "archetype": m.archetype,
        "n_games": m.n_games,
        "baseline_wr": m.baseline_wr,
        "mean_lift": m.mean_lift,
        "ds_top": [_view_dict(v) for v in m.ds_top],
        "buried_winners": [_buried_dict(b) for b in m.buried_winners],
    }


def consolidate(
    cross_evals: dict[str, CrossEval],
    win_by_champ_mode: dict[tuple[str, str], ChampModeWin],
    cfg: PermConfig | None = None,
    worst_n: int = 30,
) -> dict:
    """Worst-N anchor-matched champ-modes (lowest mean_lift) with DS-top vs buried-winner.

    Only the champion's anchor_mode is consolidated (the comp_grid is mode-specific;
    the DSP1 anchor_match_only rationale). Returns a json-serializable dict.
    """
    cfg = cfg or PermConfig()
    _check_size("worst_n", worst_n)
    _check_size("cfg.top_k", cfg.top_k)
    rows: list[ChampMismatch] = []
    seen: set[tuple[str, str]] = set()
    for _key, ce in sorted(cross_evals.items(), key=lambda kv: str(kv[0])):
        mode = ce.anchor_mode or "ARAM"
        if (ce.champion, mode) in seen:
            continue
        cmw = win_by_champ_mode.get((ce.champion, mode))
        if cmw is None or cmw.n == 0:
            continue
        seen.add((ce.champion, mode))
        m = champ_mismatch(ce, cmw, cfg)
        if m.mean_lift is None:
            continue
        rows.append(m)
    rows.sort(key=lambda m: (m.mean_lift, m.champion))
    worst = rows[:worst_n]
    return {
        "config": {"top_k": cfg.top_k, "min_item_n": cfg.min_item_n, "worst_n": worst_n},
        "n_consolidated": len(rows),
        "worst": [_mismatch_dict(m) for m in worst],
    }
