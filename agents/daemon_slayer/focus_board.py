"""Focus board (RM-841, s133) - per-enemy time-to-kill both ways, kill order, danger list.

For MY champion (level + items) against EACH enemy (level + items) this module
answers the team-fight targeting questions the 1v1 ``matchup`` engine cannot:

* ``my_ttk_s`` - seconds for me alone to kill that enemy from full HP;
* ``team_ttk_s`` - the same with every supplied ally's sustained DPS added;
* ``their_ttk_on_me_s`` - seconds for that enemy alone to kill me;
* ``combo_lethal_hp_pct`` - my one-combo burst as a fraction of their HP
  ("your combo kills Lux below 62 percent HP"), capped at 1;
* ``focus_value`` - their DPS on me divided by ``team_ttk_s``: threat removed
  per second of team focus.

The board orders the rows two ways: ``kill_order`` (focus_value descending)
and ``danger_order`` (their_ttk_on_me_s ascending - who kills me fastest).

Pure + deterministic: composes ONLY existing scorers. No LLM, no network, no
new data. Purely additive - a new module with no route; it changes no
existing scorer's output, so ENGINE_VERSION does not move (item-374
precedent). The HTTP route, the version bump and the docs rows belong to
later slices (see DEFERRED below).

Composition (cite before changing - each was re-grepped at RM-841):

* Defences: ``matchup._defensive_stats`` (armor / MR / max HP / bonus HP via
  ``engine.build_champion``), the same resolution the EHP scorer and the 1v1
  matchup use, so every side is scored off one stat line.
* Sustained DPS = ``dps.compute_dps(...).weighted_dps`` PLUS
  ``ability_dps.compute_ability_dps(...).total_ability_dps``. ``compute_dps``
  is auto-attack DPS ONLY (its docstring: "Ability damage is **not**
  included"); its rotation durations already include casting time, so the AA
  term is diluted by the casts rather than double-counting them. Leaving the
  ability term out ranks every mage as harmless (adjudicator correction).
  Both scorers mitigate against the target's armor / MR with the attacker's
  own penetration, so the DPS figures here are POST-resist damage.
* Burst: ``burst.compute_burst_damage(...).total_burst_damage``, also
  post-resist (matchup.py module docstring: "do not re-apply armor").
* Effective HP = max HP / damage-taken multiplier. Resists are already in
  the DPS, so the only thing left to fold into the HP pool is the mode's
  per-champion damage-taken multiplier, resolved exactly as
  ``ehp.compute_ehp`` resolves it: ARAM ``aramDamageTaken`` through
  ``ehp._aram_damage_taken``; for any other mode the wiki sidecar's
  ``dmg_taken`` only when ``apply_mode_modifiers`` is on. In SR it is 1.0, so
  effective HP is the resolved max HP.

MODE. ``mode`` is folded once through ``data_loader.canonical_mode`` and,
with ``apply_mode_modifiers``, reaches BOTH sides and BOTH halves of each
side: my offence into each enemy's defences, each enemy's offence into mine,
every ally's offence, and both damage-taken multipliers. That is the RM-172
rule (matchup.py docstring): arming a subset scores one side off the ARENA
stat line and the other off the SR one, which is worse than blind.
``apply_mode_modifiers`` stays DEFAULT-OFF, like every other DS seam. Only
the public ``compute_focus_board`` carries the kwarg by that name; the private
helpers take it as ``mode_flag``, so the RM-172 GATE A census
(``tests/test_rm172_mode_modifier_seam_characterization.py``
``EXPECTED_GATE_A``, measured by ``inspect.signature`` over every DS function)
widens by exactly one entry.

LIMITS (stated in every board's ``notes``):

* Every HP is assumed FULL. The Live Client API exposes no enemy current HP,
  so TTK is from full; ``combo_lethal_hp_pct`` is the mitigation - the player
  reads it against the live HP bar.
* This is an ORDERING of computed quantities, not an outcome prediction. No
  healing, shields, CC, positioning or focus-switching is modelled, and the
  RM-12 standing finding (the matchup engine is a coin-flip against real
  outcomes) applies: any consumer stays shadow until agreement data says
  otherwise.

Never raises, in two layers:

* INPUT is validated and normalised at the public boundary, explicitly. A
  non-iterable (or string) ``enemies`` / ``allies`` becomes a note plus an
  empty list; ``None`` is an empty list. A malformed fighter tuple, an
  unknown champion id or a level that is not a usable finite number becomes
  a note and that fighter is skipped; an out-of-range level is clamped to
  1-18 with a note (``stats.clamp_level`` RAISES on out-of-range, it does
  not clamp, so the clamp is done here). An unknown item id is dropped from
  the build with a note. Ids a note names are ``ascii()``-escaped and cut,
  and a long dropped-item list is counted, not listed (RM-960); an item
  id whose ``str()`` raises (an int past the int-to-str digit limit) is
  dropped, and a clamp note prints a huge level in ``:g`` form (RM-961).
* ENGINE calls (``_defence`` for me, ``_score_row`` per enemy) sit behind
  the DS fail-soft idiom - ``except Exception`` with a FIXED note and the
  cause logged repr()-escaped, exactly as ``combo.compute_combo`` and
  ``mana_sim.compute_mana_bounded_combo`` wrap the same burst walker. Notes
  never carry exception text (RM-835), only the exception class name; the
  log keeps the cause, so an engine bug is reported, not hidden.

DEFERRED (owned by the merger / later rows): the ``/focus-board`` route in
``server.py`` + ENGINE bump + ``docs/DAEMON_SLAYER.md`` / ``docs/API.md``
rows (RM-843); the Arena 2v2 partner variant (pass the partner as the one
ally today).

SHIPPED since RM-841: the live adapter ``core/focus_board_live.py`` (RM-844;
it reads each player's level from the Live Client ``allPlayers`` list) and
its shadow-only ``focus_board`` column in ``core/arena_coach_shadow.py``
(RM-844 / RM-854). ``core/arena_target_rule.py`` ``target_priority`` stays
the authoritative served rule.
"""

from __future__ import annotations

import logging
import math
import sys
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
from typing import Any, Iterable, Optional, Sequence

from .ability_dps import compute_ability_dps
from .burst import compute_burst_damage
from .data_loader import DataSnapshot, canonical_mode, is_aram_family
from .dps import compute_dps
from .ehp import _aram_damage_taken
from .matchup import _defensive_stats
from .stats import LEVEL_MAX, LEVEL_MIN

# S144-D-611 / S144-D-612 (b): the exact bound a finite level past the float
# range lies beyond, as each exact type compares without a float operation.
_FLOAT_MAX = sys.float_info.max
_DEC_FLOAT_MAX = Decimal(_FLOAT_MAX)
_FRAC_FLOAT_MAX = Fraction(_FLOAT_MAX)

_LOG = logging.getLogger(__name__)

# A fighter as callers pass it: (champion_id, level, item_ids).
Fighter = tuple[str, int, Sequence[str | int]]

_FULL_HP_NOTE = (
    "all HP assumed full: the Live Client exposes no enemy current HP, so every "
    "TTK is from full HP - read combo_lethal_hp_pct against the live HP bar"
)
_DPS_NOTE = (
    "sustained DPS = auto-attack DPS (compute_dps weighted_dps) + ability DPS "
    "(compute_ability_dps total_ability_dps), post armor / MR"
)
_ORDERING_NOTE = (
    "an ordering of computed quantities, not an outcome prediction: no healing, "
    "shields, CC or positioning is modelled"
)


@dataclass(frozen=True)
class _Fighter:
    """A validated fighter: snapshot champion id, clamped level, known items."""

    champion_id: str
    champion_name: str
    level: int
    item_ids: tuple[str, ...]


@dataclass(frozen=True)
class _Defence:
    """One fighter's resolved defensive line plus its damage-taken multiplier."""

    armor: float
    mr: float
    max_hp: float
    bonus_hp: float
    damage_taken_mult: float

    @property
    def effective_hp(self) -> float:
        # Resists are already folded into every DPS / burst figure (both
        # scorers mitigate against target armor / MR), so only the mode's
        # damage-taken multiplier is left to fold into the pool.
        return self.max_hp / self.damage_taken_mult


@dataclass(frozen=True)
class FocusRow:
    """One enemy on the focus board, scored both ways.

    ``slot`` is the enemy's index in the caller's ``enemies`` sequence, so a
    consumer can tell apart two rows of the same champion (One For All).
    Times are seconds; ``math.inf`` means "never" (zero DPS) and serialises to
    ``None`` in ``to_dict``. ``my_burst`` is one full combo, post-resist.
    """

    slot: int
    champion_id: str
    champion_name: str
    level: int
    item_ids: tuple[str, ...]
    target_max_hp: float
    target_effective_hp: float
    my_dps: float
    team_dps: float
    my_ttk_s: float
    team_ttk_s: float
    their_dps_on_me: float
    their_ttk_on_me_s: float
    my_burst: float
    combo_lethal_hp_pct: float
    focus_value: float

    def to_dict(self) -> dict:
        return {
            "slot": self.slot,
            "champion_id": self.champion_id,
            "champion_name": self.champion_name,
            "level": self.level,
            "item_ids": list(self.item_ids),
            "target_max_hp": _num(self.target_max_hp),
            "target_effective_hp": _num(self.target_effective_hp),
            "my_dps": _num(self.my_dps),
            "team_dps": _num(self.team_dps),
            "my_ttk_s": _num(self.my_ttk_s),
            "team_ttk_s": _num(self.team_ttk_s),
            "their_dps_on_me": _num(self.their_dps_on_me),
            "their_ttk_on_me_s": _num(self.their_ttk_on_me_s),
            "my_burst": _num(self.my_burst),
            "combo_lethal_hp_pct": _num(self.combo_lethal_hp_pct),
            "focus_value": _num(self.focus_value),
        }


@dataclass(frozen=True)
class FocusBoard:
    """The whole board: one row per scorable enemy plus the two orderings.

    ``kill_order`` / ``danger_order`` hold champion ids (ties broken by input
    slot). ``me`` is "" and ``rows`` is empty when my own fighter could not be
    resolved; ``notes`` then says why.
    """

    me: str
    me_level: int
    mode: str
    apply_mode_modifiers: bool
    my_max_hp: float
    my_effective_hp: float
    allies: tuple[str, ...]
    rows: tuple[FocusRow, ...]
    kill_order: tuple[str, ...]
    danger_order: tuple[str, ...]
    notes: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict:
        return {
            "me": self.me,
            "me_level": self.me_level,
            "mode": self.mode,
            "apply_mode_modifiers": self.apply_mode_modifiers,
            "my_max_hp": _num(self.my_max_hp),
            "my_effective_hp": _num(self.my_effective_hp),
            "allies": list(self.allies),
            "rows": [r.to_dict() for r in self.rows],
            "kill_order": list(self.kill_order),
            "danger_order": list(self.danger_order),
            "notes": list(self.notes),
        }


def _num(value: float) -> Optional[float]:
    """Finite float, or None for inf / NaN so ``to_dict`` stays strict JSON."""
    return float(value) if math.isfinite(value) else None


# RM-960: ids in a note are caller-typed (an HTTP body, a live inventory),
# so they are ascii()-escaped and cut, and a long dropped-item list is counted
# rather than listed - a control character or a megabyte id never rides into a
# reply verbatim (the RM-838 (d) rule for engine text, applied to echoes).
_ID_SHOWN_MAX = 24
_IDS_SHOWN_MAX = 5


def _shown_id(value: str) -> str:
    """``ascii()`` of a caller-typed id, cut to ``_ID_SHOWN_MAX`` characters."""
    shown = ascii(value)
    return shown if len(shown) <= _ID_SHOWN_MAX else shown[:_ID_SHOWN_MAX] + "..."


def _as_fighters(value: Any, label: str) -> tuple[list[Any], list[str]]:
    """Normalise the ``enemies`` / ``allies`` argument to a plain list.

    ``None`` -> empty. A string / bytes is NOT iterated character by
    character, and a non-iterable (an int, say) is not iterated at all: both
    become a note plus an empty list. Materialised once here so a generator
    is consumed at the boundary, not halfway through scoring.
    """
    if value is None:
        return [], []
    if isinstance(value, (str, bytes)):
        return [], [f"{label}: expected a list of fighters, got a string - ignored"]
    try:
        return list(value), []
    except TypeError:
        return [], [
            f"{label}: expected a list of fighters, got "
            f"{type(value).__name__} - ignored"
        ]


def _parse_level(level: Any, label: str) -> tuple[Optional[int], list[str]]:
    """Coerce a caller level to an int in [LEVEL_MIN, LEVEL_MAX].

    ``float()`` is the first coercion, so the error family is what it can
    raise: TypeError (None, a list), ValueError (a non-numeric string) and
    OverflowError (an int too large for a float, e.g. ``10 ** 400``). A bool
    is rejected (``True`` is an int, never a level). NaN / +-inf -> skipped.
    A finite value outside the range is clamped with a note.

    S144-D-611 (adjudicated, option A): a FINITE exact number past the float
    range - an int or Fraction ``float()`` overflows on, a finite Decimal it
    reads as inf - is clamped with a note like any finite level; it was
    skipped as "not a usable number" while 10**300 clamped to 18, which is
    not monotone. ``_past_float_range_sign`` decides it by exact comparison;
    everything else that overflows or reads inf (text such as "1e400", a
    true infinity, any other type) keeps the skip note it had.
    """
    if isinstance(level, bool):
        return None, [f"{label}: level is not a number - skipped"]
    try:
        as_float = float(level)
    except OverflowError:
        return _clamp_past_float_range(
            level, label, f"{label}: level is not a usable number - skipped",
        )
    except (TypeError, ValueError):
        return None, [f"{label}: level is not a usable number - skipped"]
    if not math.isfinite(as_float):
        if math.isinf(as_float):
            return _clamp_past_float_range(
                level, label, f"{label}: level is not finite - skipped",
            )
        return None, [f"{label}: level is not finite - skipped"]
    notes: list[str] = []
    lvl = int(as_float)  # finite float -> int never raises
    if lvl != as_float:
        notes.append(f"{label}: level {as_float:g} truncated to {lvl}")
    clamped = max(LEVEL_MIN, min(LEVEL_MAX, lvl))
    if clamped != lvl:
        # :g, not the int: int(1e300) is 301 digits (RM-961 (b)); a small
        # level prints exactly as before ("level 25 outside ...").
        notes.append(
            f"{label}: level {float(lvl):g} outside {LEVEL_MIN}-{LEVEL_MAX}, "
            f"clamped to {clamped}"
        )
    return clamped, notes


def _past_float_range_sign(level: Any) -> int:
    """+1 / -1 for a finite exact number past the float range, else 0.

    Only an int (read through int's own slots, so a subclass's lying
    ``__float__`` / ``__abs__`` is never consulted), an exact ``Fraction`` and
    an exact finite ``Decimal`` qualify; every other type is 0. Never calls
    ``int()`` on a Decimal or Fraction: ``int(Decimal("1e10000000"))`` builds a
    ten-million-digit integer and hangs (S144-D-612 (b)). Each comparison is
    exact and type-native (no float operation, no Decimal context rounding).
    """
    try:
        if isinstance(level, int):
            exact: Any = int.__pos__(level)
            bound: Any = _FLOAT_MAX
        elif type(level) is Fraction:
            exact, bound = level, _FRAC_FLOAT_MAX
        elif type(level) is Decimal and level.is_finite():
            if level.copy_abs() <= _DEC_FLOAT_MAX:
                return 0
            return -1 if level.is_signed() else 1
        else:
            return 0
        if exact > bound:
            return 1
        if exact < -bound:
            return -1
    except Exception:  # noqa: BLE001 - an unreadable level keeps its skip note
        return 0
    return 0


def _clamp_past_float_range(
    level: Any, label: str, skip_note: str,
) -> tuple[Optional[int], list[str]]:
    """Clamp a finite level ``float()`` cannot hold to its band end (S144-D-611).

    Reached when ``float(level)`` overflowed or read inf. A level
    ``_past_float_range_sign`` does not recognise keeps ``skip_note``, the
    note the caller gave before S144-D-611. The note never prints the value:
    it can be hundreds of digits (RM-961 (b)).
    """
    sign = _past_float_range_sign(level)
    if sign == 0:
        return None, [skip_note]
    clamped = LEVEL_MAX if sign > 0 else LEVEL_MIN
    return clamped, [
        f"{label}: level past the float range is outside "
        f"{LEVEL_MIN}-{LEVEL_MAX}, clamped to {clamped}"
    ]


def _parse_fighter(
    snapshot: DataSnapshot, fighter: Any, role: str,
) -> tuple[Optional[_Fighter], list[str]]:
    """Validate one ``(champion_id, level, item_ids)`` tuple.

    Returns ``(None, notes)`` for a malformed tuple, an unknown champion id or
    an unusable level (see ``_parse_level``). Unknown item ids are dropped
    (live inventories carry wards and consumables the snapshot may not price)
    and named in a note.
    """
    try:
        champion_id, level, item_ids = fighter
    except (TypeError, ValueError):
        return None, [
            f"{role}: malformed fighter, expected (champion_id, level, item_ids)"
            " - skipped"
        ]
    if not isinstance(champion_id, str) or champion_id not in snapshot.champions:
        shown = champion_id if isinstance(champion_id, str) else type(champion_id).__name__
        return None, [f"{role}: unknown champion id {_shown_id(shown)} - skipped"]
    lvl, notes = _parse_level(level, f"{role} {champion_id}")
    if lvl is None:
        return None, notes

    if item_ids is None:
        raw: Iterable[Any] = ()
    elif isinstance(item_ids, (str, int)):
        raw = (item_ids,)
    else:
        raw = item_ids
    kept: list[str] = []
    dropped: list[str] = []
    try:
        for iid in raw:
            try:
                key = str(iid)
            except ValueError:
                # RM-961 (a): str() of an int past
                # sys.get_int_max_str_digits() raises; drop it, never raise.
                dropped.append(f"<{type(iid).__name__} too long to show>")
                continue
            (kept if key in snapshot.items else dropped).append(key)
    except TypeError:
        return None, notes + [
            f"{role} {champion_id}: item_ids is not a sequence - skipped"
        ]

    if dropped:
        listed = ", ".join(_shown_id(d) for d in dropped[:_IDS_SHOWN_MAX])
        extra = len(dropped) - _IDS_SHOWN_MAX
        more = f" (+{extra} more)" if extra > 0 else ""
        notes.append(
            f"{role} {champion_id}: dropped unknown item id(s) {listed}{more}"
        )
    name = str(snapshot.champion(champion_id).get("name") or champion_id)
    return _Fighter(champion_id, name, lvl, tuple(kept)), notes


def _damage_taken_multiplier(
    snapshot: DataSnapshot, champion_id: str, mode: str, mode_flag: bool,
) -> float:
    """The receiving side's mode damage multiplier, resolved as ``compute_ehp`` does.

    Mirrors ehp.py's inline block after ``_aram_damage_taken`` (the item-232
    opt-in): ARAM keeps its authoritative lolmath ``aramDamageTaken``; any
    other mode reads the wiki sidecar's ``dmg_taken`` ONLY when the flag is
    on, and never routes ARAM through the sidecar (double-count). A
    non-positive value falls back to 1.0 so a corrupt row cannot divide by
    zero.
    """
    mult = _aram_damage_taken(snapshot, champion_id, mode)
    if not is_aram_family(mode) and mode_flag:
        mm = snapshot.mode_modifier(champion_id, mode)
        if isinstance(mm, dict) and "dmg_taken" in mm:
            mult = float(mm["dmg_taken"])
    return mult if mult > 0 else 1.0


def _defence(
    snapshot: DataSnapshot, f: _Fighter, mode: str, mode_flag: bool,
) -> _Defence:
    armor, mr, max_hp, bonus_hp = _defensive_stats(
        snapshot, f.champion_id, f.level, f.item_ids, mode,
        apply_mode_modifiers=mode_flag,
    )
    return _Defence(
        armor=armor,
        mr=mr,
        max_hp=max_hp,
        bonus_hp=bonus_hp,
        damage_taken_mult=_damage_taken_multiplier(
            snapshot, f.champion_id, mode, mode_flag,
        ),
    )


def _target_kwargs(d: _Defence, mode: str, mode_flag: bool) -> dict:
    return {
        "mode": mode,
        "target_armor": d.armor,
        "target_mr": d.mr,
        "target_max_hp": d.max_hp,
        "target_bonus_hp": d.bonus_hp,
        "apply_mode_modifiers": mode_flag,
    }


def _sustained_dps(
    snapshot: DataSnapshot, attacker: _Fighter, target: _Defence,
    mode: str, mode_flag: bool,
) -> float:
    """Auto-attack DPS + ability DPS of ``attacker`` into ``target``, post-resist."""
    kw = _target_kwargs(target, mode, mode_flag)
    aa = compute_dps(
        snapshot, attacker.champion_id, attacker.level, attacker.item_ids, **kw,
    ).weighted_dps
    ability = compute_ability_dps(
        snapshot, attacker.champion_id, attacker.level, attacker.item_ids, **kw,
    ).total_ability_dps
    return float(aa) + float(ability)


def _ttk(effective_hp: float, dps: float) -> float:
    """Seconds to remove ``effective_hp`` at ``dps``; inf when dps is zero."""
    if effective_hp <= 0:
        return 0.0
    return effective_hp / dps if dps > 0 else math.inf


def _focus_value(their_dps_on_me: float, team_ttk_s: float) -> float:
    """Threat removed per second of focus. A target the team cannot hurt
    (team_ttk inf) is worth 0; a zero-HP target (team_ttk 0) is worth inf."""
    if math.isinf(team_ttk_s):
        return 0.0
    if team_ttk_s <= 0:
        return math.inf
    return their_dps_on_me / team_ttk_s


def _score_row(
    snapshot: DataSnapshot,
    slot: int,
    me: _Fighter,
    my_def: _Defence,
    enemy: _Fighter,
    allies: Sequence[_Fighter],
    mode: str,
    mode_flag: bool,
) -> FocusRow:
    e_def = _defence(snapshot, enemy, mode, mode_flag)
    e_eff_hp = e_def.effective_hp

    my_dps = _sustained_dps(snapshot, me, e_def, mode, mode_flag)
    team_dps = my_dps + sum(
        _sustained_dps(snapshot, a, e_def, mode, mode_flag)
        for a in allies
    )
    my_burst = float(compute_burst_damage(
        snapshot, me.champion_id, me.level, me.item_ids,
        target_current_hp_pct=1.0,
        **_target_kwargs(e_def, mode, mode_flag),
    ).total_burst_damage)
    combo_pct = 1.0 if e_eff_hp <= 0 else min(1.0, max(0.0, my_burst / e_eff_hp))

    their_dps = _sustained_dps(snapshot, enemy, my_def, mode, mode_flag)
    team_ttk = _ttk(e_eff_hp, team_dps)

    return FocusRow(
        slot=slot,
        champion_id=enemy.champion_id,
        champion_name=enemy.champion_name,
        level=enemy.level,
        item_ids=enemy.item_ids,
        target_max_hp=e_def.max_hp,
        target_effective_hp=e_eff_hp,
        my_dps=my_dps,
        team_dps=team_dps,
        my_ttk_s=_ttk(e_eff_hp, my_dps),
        team_ttk_s=team_ttk,
        their_dps_on_me=their_dps,
        their_ttk_on_me_s=_ttk(my_def.effective_hp, their_dps),
        my_burst=my_burst,
        combo_lethal_hp_pct=combo_pct,
        focus_value=_focus_value(their_dps, team_ttk),
    )


def compute_focus_board(
    snapshot: DataSnapshot,
    me: Fighter,
    enemies: Iterable[Fighter],
    allies: Iterable[Fighter] = (),
    mode: str = "SR",
    apply_mode_modifiers: bool = False,
) -> FocusBoard:
    """Score every enemy against me (and my allies) both ways and order them.

    Each fighter is ``(champion_id, level, item_ids)`` with a snapshot
    champion id (``"Jinx"``, ``"MonkeyKing"``). See the module docstring for
    the composition, the effective-HP definition and the mode rule. Never
    raises: input is normalised here (module docstring, "Never raises") and
    every skipped fighter is named in ``notes``.
    """
    notes: list[str] = [_FULL_HP_NOTE, _DPS_NOTE, _ORDERING_NOTE]
    if isinstance(mode, str) and mode.strip():
        mode_s = canonical_mode(mode.strip())
    else:
        mode_s = "SR"
        notes.append("mode missing or not a string - scored as SR")
    # bool, or the 0 / 1 ints a form encoder may send; anything else is OFF
    # with a note (DEFAULT-OFF is the safe reading of an unreadable flag).
    if isinstance(apply_mode_modifiers, bool):
        flag = apply_mode_modifiers
    elif isinstance(apply_mode_modifiers, int) and apply_mode_modifiers in (0, 1):
        flag = bool(apply_mode_modifiers)
    else:
        flag = False
        if apply_mode_modifiers is not None:
            notes.append("apply_mode_modifiers is not a bool - treated as False")
    enemy_list, enemy_notes = _as_fighters(enemies, "enemies")
    ally_list, ally_notes = _as_fighters(allies, "allies")
    notes.extend(enemy_notes)
    notes.extend(ally_notes)
    if not enemy_list:
        notes.append("enemies: none supplied - empty board")

    def _empty(reason_notes: list[str]) -> FocusBoard:
        return FocusBoard(
            me="", me_level=0, mode=mode_s, apply_mode_modifiers=flag,
            my_max_hp=0.0, my_effective_hp=0.0, allies=(), rows=(),
            kill_order=(), danger_order=(), notes=tuple(notes + reason_notes),
        )

    me_f, me_notes = _parse_fighter(snapshot, me, "me")
    notes.extend(me_notes)
    if me_f is None:
        return _empty(["no board: my own champion could not be resolved"])
    try:
        my_def = _defence(snapshot, me_f, mode_s, flag)
    except Exception as exc:  # noqa: BLE001 - fail-soft: surface a note, never raise
        # DS fail-soft idiom (combo.compute_combo, mana_sim): a FIXED note
        # (RM-835 - no exception text in a reply), the cause to the log
        # repr()-escaped, so an engine bug is reported rather than hidden.
        _LOG.warning("compute_focus_board me %s: defence failed: %s: %r",
                     me_f.champion_id, type(exc).__name__, str(exc))
        return _empty([
            f"me {me_f.champion_id}: engine could not resolve this build "
            f"({type(exc).__name__}) - no board, see logs"
        ])

    ally_fs: list[_Fighter] = []
    for i, ally in enumerate(ally_list):
        a_f, a_notes = _parse_fighter(snapshot, ally, f"ally {i}")
        notes.extend(a_notes)
        if a_f is not None:
            ally_fs.append(a_f)

    rows: list[FocusRow] = []
    for slot, enemy in enumerate(enemy_list):
        e_f, e_notes = _parse_fighter(snapshot, enemy, f"enemy {slot}")
        notes.extend(e_notes)
        if e_f is None:
            continue
        try:
            rows.append(_score_row(
                snapshot, slot, me_f, my_def, e_f, ally_fs, mode_s, flag,
            ))
        except Exception as exc:  # noqa: BLE001 - fail-soft: surface a note, never raise
            # Same idiom as the defence guard above.
            _LOG.warning("compute_focus_board enemy %d %s: row failed: %s: %r",
                         slot, e_f.champion_id, type(exc).__name__, str(exc))
            notes.append(
                f"enemy {slot} {e_f.champion_id}: engine could not score this row "
                f"({type(exc).__name__}) - skipped, see logs"
            )

    kill_order = tuple(
        r.champion_id for r in sorted(rows, key=lambda r: (-r.focus_value, r.slot))
    )
    danger_order = tuple(
        r.champion_id
        for r in sorted(rows, key=lambda r: (r.their_ttk_on_me_s, r.slot))
    )
    return FocusBoard(
        me=me_f.champion_id,
        me_level=me_f.level,
        mode=mode_s,
        apply_mode_modifiers=flag,
        my_max_hp=my_def.max_hp,
        my_effective_hp=my_def.effective_hp,
        allies=tuple(a.champion_id for a in ally_fs),
        rows=tuple(rows),
        kill_order=kill_order,
        danger_order=danger_order,
        notes=tuple(notes),
    )
