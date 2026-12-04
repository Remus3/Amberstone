"""
core/augment_recommender.py - data-driven Mayhem/Arena augment ranking.

CLAUDE.md #88 / plan `Desktop/MAYHEM_AUGMENT_RECOMMENDER_PLAN_2026-05-17.md`.
The augment-OCR -> coach path is already live (item 86): vision reads *which
augments are offered*; this module decides *which to take* by historical
win-rate, conditioned on the augments already taken this game.

Algorithm - re-implemented from the plan's math spec (S4/S5), NOT vendored
from `ReformedDoge/Mayhem-Doctor` (no LICENSE - algorithm only, S7):

  * Per-augment own win-rate, Laplace/Beta-smoothed toward 0.5:
        own_wr(a) = (wins[a] + alpha) / (games[a] + 2alpha)
  * External per-augment marginal prior (Task 2, Overlay App E Mayhem data).
  * S4 blend (Option B external-seed):
        score_0(a) = w*own_wr(a) + (1-w)*ext_wr(a),  w = n_own/(n_own+K)
    Zero own games => w=0 => 100 % external prior; shifts to own history
    smoothly as ingest grows (Task-1 reality: n_own ~ 0-2 today).
  * Pairwise co-occurrence synergy (own-history only - the external source
    has no augment-pair data), shrunk by its own sample count:
        syn(a) = mean_{pinpicked} [ m/(m+K) * (pair_wr(a,p) - own_wr(a)) ]
    Conditioning on the already-picked set === the plan's "greedy synergy".
  * Final: score(a) = score_0(a) + lambda*syn(a).

Confidence surfaced for S6 is the blend weight w (how much own-history is
trusted). Never raises into callers; with neither own nor external data the
result is a neutral 0.5 ranking at confidence 0, so the coach keeps its LLM
augment prompt as the primary signal (S5: parallel, not fallback).
"""
from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import threading
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path
from typing import Optional, Sequence

from core import augment_external_source as _ext
from core import smoothed_rates as _sr
from core.failed_load_gate import FailedLoadGate

_log = logging.getLogger("rc.augment_recommender")

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_DB_PATH = _PROJECT_ROOT / "data" / "match_history.db"

# Mode -> (gameMode, queueId set) for filtering lcu_match_detail.
_MODE_FILTERS = {
    "mayhem": ("KIWI", {2400}),
    "arena": ("CHERRY", {1700, 1710, 1750}),
}

# Smoothed-rate family defaults sourced from the shared primitive so
# the augment recommender, pick/ban synergy, and the PGR score stay
# statistically coherent (CLAUDE.md #90). Re-exported under the
# recommender's long-standing public names for callers/tests.
DEFAULT_ALPHA = _sr.DEFAULT_ALPHA   # Laplace/Beta prior strength (-> 0.5)
DEFAULT_K = _sr.DEFAULT_K           # n/(n+K) shrinkage (the n/(n+5) family)
DEFAULT_SYNERGY_WEIGHT = 1.0        # lambda on the (already-shrunk) synergy term

_lock = threading.Lock()
_own_cache: dict[str, "OwnHistory"] = {}
_own_cache_key: dict[str, tuple] = {}
_own_gates: dict[str, FailedLoadGate] = {}  # RM-443: per-mode, see load_own_history


@dataclass(frozen=True)
class OwnHistory:
    """Tracked-player augment outcomes for one mode, from
    match_history.db `raw_data.lcu_match_detail`."""

    mode: str
    games: dict[int, int] = field(default_factory=dict)       # aug -> games taken
    wins: dict[int, int] = field(default_factory=dict)        # aug -> games won
    pair_games: dict[tuple, int] = field(default_factory=dict)  # (a<b) -> games
    pair_wins: dict[tuple, int] = field(default_factory=dict)
    total_games: int = 0
    total_wins: int = 0
    n_matches: int = 0

    def n_own(self, a: int) -> int:
        return int(self.games.get(a, 0))


@dataclass(frozen=True)
class AugmentScore:
    augment_id: int
    name: str
    rarity: Optional[str]
    score: float            # final blended + synergy score
    base: float             # blended marginal (pre-synergy)
    own_wr: float
    ext_wr: Optional[float]
    blend_w: float          # = confidence
    n_own: int
    synergy: float

    @property
    def confidence(self) -> float:
        return self.blend_w


@dataclass(frozen=True)
class RecommendationResult:
    mode: str
    ranked: list[AugmentScore]
    used_external: bool
    n_matches: int
    stage: Optional[int] = None

    @property
    def top(self) -> Optional[AugmentScore]:
        return self.ranked[0] if self.ranked else None


def _ro_uri(path: Path) -> str:
    """Read-only SQLite URI for ``path`` (S144-T-2109).

    ``as_uri()`` percent-encodes the path. The raw f-string
    ``file:{path}?mode=ro`` it replaces let a '#' cut the URI short (SQLite then
    opened - and CREATED, read-write - a different file, so the scan read an
    empty history and cached it as valid) and a '%xx' decode into another name.
    Plain ``mode=ro``, never ``immutable=1``: RC's MatchDB writes this database
    live, so an immutable open could read a torn snapshot.
    """
    return path.absolute().as_uri() + "?mode=ro"


def _augment_id(value: object) -> int | None:
    """Return a positive augment id from an LCU field or a caller value, else None.

    S144-T-2111 / -2113: ``int()`` read True as augment 1, truncated 12.7 to 12
    and let -4 through; a non-numeric value raised. Accepts an int (not a bool)
    above zero or a string of ASCII digits (the long-standing "77" form).
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str):
        v = value.strip()
        if v.isascii() and v.isdigit():
            n = int(v)
            return n if n > 0 else None
    return None


def _ids(values: object) -> list[int]:
    """Return the valid, de-duplicated augment ids of ``values``, first-seen order.

    S144-T-2113: one bad element used to drop the WHOLE list (the coercion was
    all-or-nothing) and a repeated id was ranked, or weighted in the synergy
    mean, twice. A non-iterable reads as empty.
    """
    if isinstance(values, (str, bytes)) or not hasattr(values, "__iter__"):
        return []
    out: list[int] = []
    seen: set[int] = set()
    try:
        for x in values:
            a = _augment_id(x)
            if a is not None and a not in seen:
                seen.add(a)
                out.append(a)
    except TypeError:
        return out
    return out


def _participant_for_puuid(detail: dict, puuid: str) -> Optional[dict]:
    """Return the participant dict whose identity carries ``puuid``, or None.

    S144-T-2110: a non-list participant / identity field, a non-dict entry or
    player, or an unhashable puuid used to raise out of the scan; each is now
    a non-match.
    """
    idents = detail.get("participantIdentities")
    parts = detail.get("participants")
    if not isinstance(idents, list) or not isinstance(parts, list):
        return None
    target_pid = None
    for pi in idents:
        if not isinstance(pi, dict):
            continue
        pl = pi.get("player")
        if isinstance(pl, dict) and pl.get("puuid") == puuid:
            target_pid = pi.get("participantId")
            break
    if target_pid is None:
        return None
    for p in parts:
        if isinstance(p, dict) and p.get("participantId") == target_pid:
            return p
    return None


def _row_outcome(
    raw: object, gm: str, qids: set,
) -> tuple[list[int], int] | None:
    """Return (sorted augment ids, won 0/1) for one ``matches.raw_data`` row.

    None when the row is not a usable game of this mode for the tracked player.

    Never raises on a malformed row (S144-T-2110): a non-UTF-8 blob, a
    too-deep JSON, a wrong-typed field each skip THIS row only, where one used
    to raise out of the whole scan and blank the recommender for every pick.
    S144-T-2112: ``stats.win`` must be a real bool - a truthy "Fail" counted as
    a win - and a row without one has no known outcome, so it is skipped.
    """
    try:
        rd = json.loads(raw or "{}")
    except (ValueError, TypeError, RecursionError):
        return None
    if not isinstance(rd, dict):
        return None
    d = rd.get("lcu_match_detail")
    tp = rd.get("tracked_puuid")
    if not isinstance(d, dict) or not isinstance(tp, str) or not tp:
        return None
    qid = d.get("queueId")
    qid_ok = isinstance(qid, int) and not isinstance(qid, bool) and qid in qids
    if d.get("gameMode") != gm and not qid_ok:
        return None
    me = _participant_for_puuid(d, tp)
    if me is None:
        return None
    st = me.get("stats")
    if not isinstance(st, dict):
        return None
    won = st.get("win")
    if not isinstance(won, bool):
        return None
    augs = sorted({
        a for i in (1, 2, 3, 4, 5, 6)
        if (a := _augment_id(st.get(f"playerAugment{i}"))) is not None
    })
    if not augs:
        return None
    return augs, int(won)


def _scan_own_history_checked(
    mode: str, db_path: Path,
) -> tuple[OwnHistory, Optional[str]]:
    """(history, error). ``error`` is None for a completed scan (an absent db
    included - no history yet is a normal state) and a message when the db
    could not be opened or queried (RM-443: the caller must not cache that)."""
    gm, qids = _MODE_FILTERS.get(mode, ("", set()))
    games: dict[int, int] = {}
    wins: dict[int, int] = {}
    pair_games: dict[tuple, int] = {}
    pair_wins: dict[tuple, int] = {}
    total_games = total_wins = n_matches = 0

    if not db_path.exists():
        return OwnHistory(mode=mode), None
    try:
        conn = sqlite3.connect(_ro_uri(db_path), uri=True)
    except sqlite3.Error as exc:
        return OwnHistory(mode=mode), f"cannot open {db_path}: {exc}"
    try:
        # P2-5: a db file with no `matches` table yet (0 bytes, or created but
        # not yet schema'd by MatchDB) is "no history yet", the same normal
        # state as an absent file - NOT a failure. Reported as a failure it
        # armed the backoff gate, so the first real game saved right after
        # was invisible to the next read.
        has_matches = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='matches'"
        ).fetchone() is not None
        rows = conn.execute(
            "SELECT raw_data FROM matches "
            "WHERE raw_data LIKE '%lcu_match_detail%'"
        ).fetchall() if has_matches else []
    except sqlite3.Error as exc:
        return OwnHistory(mode=mode), f"query failed: {exc}"
    finally:
        try:
            conn.close()
        except sqlite3.Error:
            pass

    for (raw,) in rows:
        outcome = _row_outcome(raw, gm, qids)
        if outcome is None:
            continue
        augs, won = outcome
        n_matches += 1
        total_games += 1
        total_wins += won
        for a in augs:
            games[a] = games.get(a, 0) + 1
            wins[a] = wins.get(a, 0) + won
        for a, b in combinations(augs, 2):  # augs already sorted -> a<b
            pair_games[(a, b)] = pair_games.get((a, b), 0) + 1
            pair_wins[(a, b)] = pair_wins.get((a, b), 0) + won

    return OwnHistory(
        mode=mode,
        games=games,
        wins=wins,
        pair_games=pair_games,
        pair_wins=pair_wins,
        total_games=total_games,
        total_wins=total_wins,
        n_matches=n_matches,
    ), None


def _history_key(path: Path) -> tuple:
    """RM-454: cache key = the database path plus a digest of EXACTLY the
    rows the scan consumes (count + blake2b over each raw_data, length-
    prefixed, in rowid order).

    Content, not metadata, so it is exact by construction: any write that
    changes what the scan would read moves the key, whatever it does to
    mtime / size / row count, and it survives close and reopen (nothing
    per-connection). The previous (mtime, size, row count) key served stale
    history for same-count writes inside one mtime tick (measured 19/30).
    REJECTED alternatives: a stat memo and a raw SQLite header token (both
    refuted in RM-450), and PRAGMA data_version on a persistent read
    connection - on Windows an open handle blocks unlink of the database
    (WinError 32, measured), which would pin the live match_history.db.
    The query text deliberately does not start with "SELECT raw_data" so it
    never counts as a scan attempt in the RM-443 retry tests.
    """
    p = str(path)
    if not path.exists():
        return (p, "absent")
    try:
        conn = sqlite3.connect(_ro_uri(path), uri=True)
    except sqlite3.Error:
        return (p, "unreadable")
    try:
        h = hashlib.blake2b(digest_size=16)
        n = 0
        for (raw,) in conn.execute(
            "SELECT CAST(raw_data AS BLOB) FROM matches "
            "WHERE raw_data LIKE '%lcu_match_detail%' ORDER BY rowid"
        ):
            b = bytes(raw) if raw is not None else b""
            h.update(len(b).to_bytes(8, "little"))
            h.update(b)
            n += 1
        return (p, n, h.hexdigest())
    except sqlite3.Error:
        return (p, "unreadable")
    finally:
        try:
            conn.close()
        except sqlite3.Error:
            pass


def load_own_history(mode: str = "mayhem", *, db_path: Optional[Path] = None) -> OwnHistory:
    """Cached own-history scan. Re-scans only when the content key changes
    (see _history_key) - the JSON parse of every row is the expensive half
    and is skipped on a hit."""
    path = db_path or _DB_PATH
    key = _history_key(path)
    # An unreadable key says nothing about content, so it neither hits nor
    # is stored (else a transient lock could pin whatever it was cached with).
    keyed = key[1] != "unreadable"
    with _lock:
        if (keyed and _own_cache.get(mode) is not None
                and _own_cache_key.get(mode) == key):
            return _own_cache[mode]
        gate = _own_gates.setdefault(mode, FailedLoadGate())
    if not gate.should_attempt():
        return OwnHistory(mode=mode)
    hist, error = _scan_own_history_checked(mode, path)
    if error is not None:
        # RM-443: not cached - the key only moves when a game is ingested, so
        # a cached failure (a locked db) would stand until the next game.
        if gate.record_failure():
            _log.warning("augment_recommender: %s", error)
        return hist
    gate.record_success()
    if keyed:
        with _lock:
            _own_cache[mode] = hist
            _own_cache_key[mode] = key
    return hist


def _own_wr(hist: OwnHistory, a: int, alpha: float) -> float:
    g = hist.games.get(a, 0)
    w = hist.wins.get(a, 0)
    return _sr.laplace_rate(w, g, alpha)


def _pair_wr(hist: OwnHistory, a: int, b: int, alpha: float) -> tuple[float, int]:
    key = (a, b) if a < b else (b, a)
    m = hist.pair_games.get(key, 0)
    w = hist.pair_wins.get(key, 0)
    # Beta-smoothed pairwise == Laplace on the pair counts.
    return _sr.laplace_rate(w, m, alpha), m


def recommend(
    offered_ids: Sequence[int],
    picked_ids: Sequence[int] = (),
    *,
    mode: str = "mayhem",
    stage: Optional[int] = None,
    alpha: float = DEFAULT_ALPHA,
    k: float = DEFAULT_K,
    synergy_weight: float = DEFAULT_SYNERGY_WEIGHT,
    db_path: Optional[Path] = None,
) -> RecommendationResult:
    """Rank `offered_ids` for the operator given `picked_ids` already taken
    this game. Pure function of (cached external prior, cached own history,
    inputs). Never raises."""
    offered = _ids(offered_ids)
    if not offered:
        return RecommendationResult(mode=mode, ranked=[], used_external=False,
                                    n_matches=0, stage=stage)
    picked = _ids(picked_ids)

    if mode not in _MODE_FILTERS:
        mode = "mayhem"

    priors = _ext.get_priors(mode)
    meta = _ext.get_augment_meta()
    hist = load_own_history(mode, db_path=db_path)
    used_external = False

    scored: list[AugmentScore] = []
    for a in offered:
        n = hist.n_own(a)
        own = _own_wr(hist, a, alpha)

        ext = None
        if stage is not None:
            ext = priors.stage_win_rate(a, stage)
        if ext is None:
            ext = priors.win_rate(a)

        if ext is not None:
            used_external = True
            w = _sr.shrink(n, k)
            base = _sr.blend(own, ext, w)
            conf = w
        elif n > 0:
            w = _sr.shrink(n, k)
            base = own            # own-only (no external prior for this id)
            conf = w
        else:
            w = 0.0
            base = 0.5            # neutral - coach keeps LLM path primary
            conf = 0.0

        syn = 0.0
        if picked:
            contribs = []
            for p in picked:
                if p == a:
                    continue
                pwr, m = _pair_wr(hist, a, p, alpha)
                shrink = _sr.shrink(m, k)
                contribs.append(shrink * (pwr - own))
            if contribs:
                syn = sum(contribs) / len(contribs)

        score = base + synergy_weight * syn
        scored.append(
            AugmentScore(
                augment_id=a,
                name=meta.name(a) or str(a),
                rarity=meta.rarity(a),
                score=score,
                base=base,
                own_wr=own,
                ext_wr=ext,
                blend_w=conf,
                n_own=n,
                synergy=syn,
                # preserve input order as the stable tiebreak
            )
        )

    # Sort by score desc, stable on original offered order for ties.
    order = {a: i for i, a in enumerate(offered)}
    scored.sort(key=lambda s: (-s.score, order.get(s.augment_id, 0)))

    return RecommendationResult(
        mode=mode,
        ranked=scored,
        used_external=used_external,
        n_matches=hist.n_matches,
        stage=stage,
    )


def reset_cache() -> None:
    """Test hook - clear the own-history process cache."""
    with _lock:
        _own_cache.clear()
        _own_cache_key.clear()
        _own_gates.clear()
