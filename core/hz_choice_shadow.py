"""core/hz_choice_shadow.py - fail-soft HZ-C1 precomputed-choice shadow writer.

The "do-not-flip-blind" validation substrate for the HZ-C1 precomputed A/B
choice-coach (``core.precomputed_laning_coach``). The live coach still answers
"trade / all-in / back off" via its Haiku call; this module records, alongside
that live output, what the PRECOMPUTED laning table WOULD have offered for the
same game state - including whether the seed table even COVERED the matchup -
so the precompute path can be validated against real games offline before any
coach is flipped off its Haiku call. WITHOUT changing any live output.

Mirrors core.det_coach_shadow / core.ds_coach_shadow: same fail-soft contract
(never raises), same default-path-under-data layout, same engine-version stamp,
same coarse-state dedup so the 2Hz /api/state poll does not flood the log.

Every record line is strict JSON with LF endings (no bare NaN / Infinity
token), and the freshness guard, the dedup check, the local run-id mint, the
append and the state updates run under one lock (s144 true-audit, S144-T-1413):
game_time_s / level / item_count outside their vocabulary are logged as null,
a choice entry strict JSON cannot carry is dropped (not the whole record), a
cv_override / verdict_blocks dict it cannot carry is null, text fields are
stripped str or null, and game_id must be a positive Riot id.
"""

from __future__ import annotations

import json
import logging
import math
import threading
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("rc.hz_choice_shadow")

# Default shadow path - project root is two levels above this file (core/).
_APP_DIR = Path(__file__).parent.parent
SHADOW_PATH: Path = _APP_DIR / "data" / "hz_choice_shadow.jsonl"

# Per-target dedup. The dashboard polls /api/state every ~500ms, so without
# this the same coarse state would be logged ~2x/sec. Keyed by str(target_path)
# so an explicit test path and the live default each dedup independently.
_LAST_SIG: dict[str, str] = {}

# Per-target last LOGGED game_time_s, for the stale-snapshot freshness guard
# (see log_precomputed_choices). Keyed by str(target_path) like _LAST_SIG.
_LAST_GT: dict[str, float] = {}

# B4-d (RM-189). Per-target (last_game_time_s, run_id) for the LOCAL fallback
# match key, used when the LCU is unreachable so no Riot game_id is available.
# Keyed by str(target_path) like _LAST_SIG so an explicit test path and the
# live default never share a run. The clock is None when the run was minted
# on a tick without a valid game_time_s.
_RUN: dict[str, tuple[float | None, str]] = {}

# Serializes the freshness guard, the dedup check, the run-id mint, the append
# and the state updates. Concurrent /api/state builds both passed the unlocked
# checks and both appended: measured at audit time, 12140 of 58808 live rows
# repeated the previous row's sig, 12114 of them within 10 ms and 896 written
# out of order (s144 true-audit F1).
_LOCK = threading.Lock()

# A backward game_time_s step larger than this is a NEW game. Measured on the
# live file at audit time: of 443 backward steps, 213 were under 30 s (a tick
# that arrived out of order, not a new game) and 206 were over 300 s; a strict
# "any step back" rule split an id-less game into several runs (s144 F8).
_NEW_GAME_DROP_S = 30.0

# Field vocabularies (s144 true-audit), the same bounds as the sibling
# core.det_coach_shadow. A live row has never exceeded 12 chars of champion,
# 6 of a band / mana / cd label or 7 item slots.
_MAX_CHAMPION_CHARS = 64
_MAX_MODE_CHARS = 32
_MAX_LABEL_CHARS = 32
_MAX_GAME_ID_CHARS = 32
_MIN_LEVEL = 1
_MAX_LEVEL = 30
_MAX_ITEMS = 100
_MAX_GAME_TIME_S = 10 ** 6


def _label(value, max_chars: int) -> str | None:
    """A stripped non-blank str of at most ``max_chars``, else None."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or len(text) > max_chars:
        return None
    return text


def _prose(value) -> str | None:
    """A non-blank str kept whole (the Haiku action prose), else None."""
    if isinstance(value, str) and value.strip():
        return value
    return None


def _count(value, lo: int, hi: int) -> int | None:
    """An int (not bool) or integral finite float in lo..hi, as an int."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        n = value
    elif isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            return None
        n = int(value)
    else:
        return None
    return n if lo <= n <= hi else None


def _clock(value) -> int | float | None:
    """A game time in 0.._MAX_GAME_TIME_S seconds (int kept int), else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 0 <= value <= _MAX_GAME_TIME_S else None
    # The range test also rejects NaN and +-inf (every comparison is False).
    if isinstance(value, float) and 0.0 <= value <= _MAX_GAME_TIME_S:
        return value + 0.0  # -0.0 -> 0.0
    return None


def _game_id(value) -> str | None:
    """A positive Riot game id (int, or a str of ASCII digits), as a str.

    The LCU reports "no game" as 0 / "0" (lcu/snapshot_shape.py shape_snapshot
    drops both), so neither may become a match key."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        # Bounded BEFORE str(): a 5000-digit int raises ValueError there.
        if 0 < value < 10 ** _MAX_GAME_ID_CHARS:
            return str(value)
        return None
    if not isinstance(value, str):
        return None
    text = value.strip()
    if (not text or len(text) > _MAX_GAME_ID_CHARS
            or not (text.isascii() and text.isdigit()) or int(text) <= 0):
        return None
    return text


_UNCARRIED = object()


def _strict_copy(value):
    """A detached strict-JSON copy of ``value``, or _UNCARRIED.

    A NaN / inf, a set, an arbitrary object or a too-deep nest cannot ride a
    strict JSON line; the round trip also detaches the copy from the caller's
    containers, so the returned record never aliases them."""
    try:
        return json.loads(json.dumps(value, allow_nan=False))
    except (TypeError, ValueError, RecursionError):
        return _UNCARRIED


def _clean_list(value) -> list:
    """The strict-JSON entries of a list / tuple; anything else is []."""
    if not isinstance(value, (list, tuple)):
        return []
    out = []
    for entry in value:
        copy = _strict_copy(entry)
        if copy is not _UNCARRIED:
            out.append(copy)
    return out


def _clean_dict_or_none(value) -> dict | None:
    """A strict-JSON copy of a dict; a non-dict or uncarriable dict is None."""
    if not isinstance(value, dict):
        return None
    copy = _strict_copy(value)
    return copy if isinstance(copy, dict) else None


def _run_id_for(tkey: str, mode: str | None, game_time_s: float | None,
                ts: str) -> str:
    """Return a local match key that is stable for the duration of one game.

    Minted from the FIRST tick's ``ts`` and then held. A monotonic counter was
    the obvious alternative and is wrong: it resets to 1 on every RC restart,
    so a later game would reuse an earlier game's id and a post-game reader
    would silently merge two matches into one series.

    A game_time_s running BACKWARD by more than ``_NEW_GAME_DROP_S`` is the
    new-game signal - the same signal the freshness guard in
    ``log_precomputed_choices`` documents, since a new game resets the clock
    below the previous game's frozen final value. A smaller step back is a
    tick that arrived out of order and holds the run; so does a tick without a
    valid clock, which carries no new-game evidence. Call under ``_LOCK``.
    """
    prev = _RUN.get(tkey)
    gt = _clock(game_time_s)
    if prev is not None:
        prev_gt, run_id = prev
        if gt is None:
            return run_id
        if prev_gt is None or gt >= prev_gt - _NEW_GAME_DROP_S:
            _RUN[tkey] = (gt, run_id)
            return run_id
    run_id = f"local-{mode or 'unknown'}-{ts}"
    _RUN[tkey] = (gt, run_id)
    return run_id

# RM-158 writer gate. The shipped laning_scenarios_arena.json is a byte copy of
# the SR table (ARENA had no gross-income row, so the generator had nothing left
# to differentiate at schema v3), which means the PRECOMPUTE column of an arena
# record is SR content wearing an arena label. The native half of the same
# record - native_action, champion, band, level, game_time_s - is a genuine
# Arena observation and must survive, so the record is written PRE-FLAGGED
# rather than suppressed: a consumer excludes the poisoned column by testing
# this key, and keeps the observation. Self-clearing - the tag stops being
# stamped the moment a table with ARENA's own economy is served.
SR_COPY_TAG: str = "sr_copy_rm158"
PRECOMPUTE_SOURCE_KEY: str = "precompute_source"

_DS_MODE_BY_KEY: dict[str, str] = {"sr": "SR", "aram": "ARAM", "arena": "ARENA"}


def precompute_source_tag(mode: object) -> str | None:
    """``SR_COPY_TAG`` when ``mode``'s served laning table carries SR's economy.

    The test is the ROOT CAUSE, not a content heuristic: a per-mode table whose
    ``dimensions.economy.income_per_min`` equals the SR rate, for a mode whose
    registered rate is NOT the SR rate, was generated without that mode's income
    row and is the SR table. Cheap on the hot path - ``load_laning_scenarios``
    is mtime-cached and the caller has already loaded the same payload to build
    ``choices``. Fail-soft ``None`` on any error (never raises).
    """
    try:
        from core import lead_projection as _lead  # noqa: PLC0415
        from core.laning_scenario_precompute import (  # noqa: PLC0415
            load_laning_scenarios,
        )

        mode_key = str(mode or "").lower()
        ds_mode = _DS_MODE_BY_KEY.get(mode_key)
        if ds_mode is None:
            return None
        sr_rate = float(_lead.gold_income_per_min("SR"))
        registered = float(_lead.gold_income_per_min(ds_mode))
        if registered == sr_rate:
            # SR itself, or a mode that legitimately shares the SR rate - the
            # signature cannot distinguish a copy from a correct table here.
            return None
        economy = (load_laning_scenarios(mode_key).get("dimensions") or {}).get(
            "economy"
        ) or {}
        income = economy.get("income_per_min")
        if income is None:
            return None
        return SR_COPY_TAG if float(income) == sr_rate else None
    except Exception:  # noqa: BLE001 - the coach hot path must never raise
        return None


def log_precomputed_choices(
    mode: str,
    my_champion: str,
    enemy: str | None,
    *,
    choices: list | None,
    band: str | None = None,
    mana_state: str | None = None,
    cd_state: str | None = None,
    covered: bool = False,
    native_action: str | None = None,
    native_choices: list | None = None,
    game_time_s: float | None = None,
    level=None,
    item_count=None,
    cv_override: dict | None = None,
    verdict_blocks: dict | None = None,
    path: Path | None = None,
    now_iso: str | None = None,
    game_id: str | None = None,
) -> dict | None:
    """Append one HZ-C1 validation record to the shadow jsonl.

    Returns the record dict on a fresh write, None on a gate miss, a dedup
    skip, or any failure (fail-soft). Never raises - safe on the hot path.

    A record is written even when the seed table did NOT cover the matchup
    (``covered=False``, ``enemy`` may be None and ``choices`` empty): the
    coverage rate of the seed table on real games is itself a validation
    signal. The gate only requires an operator champion (a real in-game tick);
    ``enemy`` None is allowed for the coverage-miss record.

    ``native_action`` / ``native_choices`` capture the LIVE coach output (the
    Haiku prose action + its native A/B choices) for the same tick, so the
    precompute can be compared against what Haiku actually said before any
    flip - the comparison the do-not-flip-blind gate ultimately needs.

    Field rules (s144 true-audit): ``my_champion`` stripped and 1..64 chars
    (else a gate miss); ``enemy`` the same, else null; ``mode`` 1..32 chars and
    ``band`` / ``mana_state`` / ``cd_state`` 1..32 chars stripped, else null;
    ``native_action`` a non-blank str kept whole, else null; ``game_time_s`` a
    number in 0..10**6, ``level`` 1..30 and ``item_count`` 0..100 (int or
    integral float), else null; ``choices`` / ``native_choices`` keep the
    entries of a list / tuple that strict JSON can carry (anything else is
    []); ``cv_override`` / ``verdict_blocks`` a strict-JSON-carriable dict,
    else null; ``game_id`` a positive Riot id (int or digit str), else null.
    A non-str ``now_iso`` uses the real clock; ``path`` may be a str.
    """
    try:
        champ = _label(my_champion, _MAX_CHAMPION_CHARS)
        if champ is None:
            return None

        mode_label = _label(mode, _MAX_MODE_CHARS)
        enemy_name = _label(enemy, _MAX_CHAMPION_CHARS)
        band_l = _label(band, _MAX_LABEL_CHARS)
        mana_l = _label(mana_state, _MAX_LABEL_CHARS)
        cd_l = _label(cd_state, _MAX_LABEL_CHARS)
        action = _prose(native_action)
        gt = _clock(game_time_s)
        level_n = _count(level, _MIN_LEVEL, _MAX_LEVEL)
        items_n = _count(item_count, 0, _MAX_ITEMS)
        choice_list = _clean_list(choices)
        native_list = _clean_list(native_choices)
        cv = _clean_dict_or_none(cv_override)
        blocks = _clean_dict_or_none(verdict_blocks)
        gid = _game_id(game_id)
        is_covered = bool(covered)

        target = Path(path) if path is not None else SHADOW_PATH
        tkey = str(target)

        gt_bucket = None if gt is None else int(gt // 5)
        # The CV override (enemy dead/missing, my low HP) flips intra-bucket
        # without any band/mana/cd change, so its kind is part of the coarse
        # sig - a CV transition (e.g. enemy laner dies) logs a fresh row rather
        # than being deduped away. None when CV adds nothing (RC2 P5.1).
        cv_kind = cv.get("kind") if cv is not None else None
        sig = str((
            mode_label, champ, enemy_name, band_l, mana_l, cd_l,
            level_n, items_n, gt_bucket, is_covered, len(choice_list),
            cv_kind,
        ))

        # RM-158: stamp the provenance of the PRECOMPUTE column when the served
        # table for this mode carries SR's economy. Only a record that actually
        # HAS a precompute column can carry a poisoned one, so a coverage-miss
        # record (empty choices - a pure native observation) is never tagged.
        # Resolved outside the lock: it reads the mtime-cached table.
        tag = precompute_source_tag(mode_label) if choice_list else None

        try:
            from agents.daemon_slayer import ENGINE_VERSION  # noqa: PLC0415
        except Exception:  # noqa: BLE001
            ENGINE_VERSION = "?"  # type: ignore[assignment]

        with _LOCK:
            # Stale-snapshot freshness guard: a post-game liveclient cache
            # keeps serving the final snapshot at a FROZEN game_time_s (cycle
            # 54 observed a ~22-min WAIT-RESPAWN tail at one identical
            # game_time after a game ended). The coarse-state sig re-logs such
            # a tick whenever an incidental field (item_count) drifts, bloating
            # the jsonl + diluting the coverage/dedup denominator. Suppress a
            # tick whose game_time_s equals the last LOGGED tick for this
            # target. Exact equality ONLY - a new game resets game_time below
            # the frozen value, so a "<=" test would wrongly suppress the
            # entire opening of the next game.
            if gt is not None and _LAST_GT.get(tkey) == gt:
                return None
            if _LAST_SIG.get(tkey) == sig:
                return None

            if isinstance(now_iso, str):
                ts = now_iso
            else:
                ts = datetime.now(timezone.utc).isoformat()

            record: dict = {
                "ts": ts,
                "mode": mode_label,
                "my_champion": champ,
                "enemy": enemy_name,
                "band": band_l,
                "mana_state": mana_l,
                "cd_state": cd_l,
                "covered": is_covered,
                "game_time_s": gt,
                "level": level_n,
                "item_count": items_n,
                "engine_version": ENGINE_VERSION,
                "choices": choice_list,
                "native_action": action,
                "native_choices": native_list,
                # RC2 P5.1 CV override ({verdict,confidence,reason,kind}) or
                # None. Shadow-only: hz_shadow_report re-measures agreement
                # WITH this layer applied before any served flip.
                "cv_override": cv,
                # v4 (Lane A) cooldown_window + spike_timing blocks for the
                # resolved cell ({cooldown_window:{...}, spike_timing:{...}})
                # or None when the cell is uncovered / v3. Shadow-only: lets a
                # future hz_shadow_report pass measure cooldown-window /
                # spike-timing agreement (spec 7.4) before any served flip.
                "verdict_blocks": blocks,
                # B4-d (RM-189): bind this branch series to ONE match so the
                # post-game review can replay it. Appended at the END - 68 MB
                # of records already on disk carry the keys above, and a
                # mid-schema insert breaks an ordered consumer. `game_id` is
                # the canonical Riot id from the LCU gameflow session and is
                # None when the LCU is unreachable; `game_run_id` is always
                # present. Only an id-less row touches the local run state.
                "game_id": gid,
                "game_run_id": (gid if gid is not None
                                else _run_id_for(tkey, mode_label, gt, ts)),
            }
            if tag:
                record[PRECOMPUTE_SOURCE_KEY] = tag
            line = json.dumps(record, allow_nan=False)

            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(line + "\n")
            _LAST_SIG[tkey] = sig
            if gt is not None:
                _LAST_GT[tkey] = gt

        return record

    except Exception:
        log.debug("hz_choice_shadow.log_precomputed_choices failed", exc_info=True)
        return None
