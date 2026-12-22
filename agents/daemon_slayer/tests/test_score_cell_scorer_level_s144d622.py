"""S144-D-622 - every scenario scorer receives exactly the coerced level.

The S144-D-621 (c) pin proves ``sweep_scenarios`` hands ``_score_cell`` only
``_coerce_level`` results, but its runtime half REPLACES ``_score_cell``, so
it cannot see what ``_score_cell``'s body passes on. A module-level side
channel read inside ``_score_cell`` (a raw-level list stashed by the sweep,
an override table) passes that pin. This test keeps ``_score_cell`` real and
records the ``level`` argument at the four real scorers it dispatches to
(``compute_dps``, ``compute_burst_damage``, ``compute_combo``,
``compute_mana_bounded_combo``), for every metric in ``VALID_METRICS``:

* the scorer sees exactly the non-None ``_coerce_level`` results of the
  hostile levels, in order, each a plain ``int`` (``type(x) is int``);
* every coerced level's cell carries the scorer's value with an empty note,
  and every bad level's cell carries ``_BAD_LEVEL_NOTE`` with no scorer call.

``test_check_rejects_each_live_mutant`` proves the check bites: mutated
copies of the real ``scenario_matrix`` source are executed as live modules
and swept through the same recorders, and each must fail the check for
every metric. The expected levels always come from the REAL module's
``_coerce_level``, so a mutated leaf cannot move the goalposts.

S144-D-623: one sweep at fixed inputs let a side channel gated on an input it
never moved pass. The check now runs over ``_VARIANTS``: the base sweep, one
variant per other input of ``sweep_scenarios`` (the snapshot's type - a
bare object or a ``DataSnapshot`` as production passes -, the levels
container, champion, item sets, target profiles, modes, sequence, runes) and
a "wide" one moving them all; ``metric`` is a parameter of every test.
``test_each_variant_catches_its_gated_mutant`` proves each moved input is
needed: a mutant gated on it passes the base sweep and fails its variant.
Each sweep gets deep copies of its other inputs and its expectation is fixed
before the call, so a module editing its inputs in place cannot shrink it;
the copies must come back equal to the variant.

S144-D-624: the variants also move each input's FORM - int item ids, tuple
item sets and profiles, a 2-wide profile, a list of modes, a tuple sequence,
a padded champion - and add a constructed ``DataSnapshot`` with its fields
set. "wide" is written out so it moves every input in every one of those
ways at once. The levels add every game level 1..18 as a plain int (and a
variant passes ONLY those, as production mostly does), and every cell's
level must be a plain int too. Each scorer call returns its own value and
each good cell must carry its own call's value; a scorer's other arguments
must not move with the level and, for a mutant, must match the real
module's call for the same inputs.

S144-D-625: the levels object is passed to the sweep as built (not a copy),
and must come back the same type holding the same element objects in the
same order. The snapshot's type and whole ``__dict__`` (``repr=False``
fields and ``object.__setattr__`` writes included) must be unchanged by the
sweep, every scorer call keys the snapshot by that whole state, and a
mutant's reference run gets its own fresh snapshot of the same kind, so a
raw level written into the snapshot is seen whether it is constant or per
call. Every bound argument is compared by its repr AND its type objects
(the classes themselves, not their names), recursively through list, tuple
and dict elements and a snapshot's ``__dict__``, so a subclass with a
repr-identical value - at any depth, even one renamed to look like the
builtin - is seen. Scorer values are not exact
binary fractions, so a cell value rounded or narrowed is seen. A
"production" variant passes the shape fight_report does: a DataSnapshot
with a list of plain int levels.

Blind spots (named, not exhaustive): a scorer reached by a path other than
``scenario_matrix._score_cell``; a level ``_coerce_level`` itself reads
wrongly (its own tests own that); a side channel gated on a value no variant
reaches (one specific level form, champion, item or rune id, a set length, an
input form not listed above), on a combination of moves no variant makes
(only "production" and "wide" move several inputs at once), or on call
count or wall time; a level element object edited in place (only the
levels container and element identity are checked); state kept outside the
inputs and the snapshot (a module global) that never reaches a scorer
argument or a cell; a side channel that detects the test run
itself - the scorer's own identity (``inspect.isfunction(dps.compute_dps)``,
a recorder's attributes), ``'pytest' in sys.modules``, a pytest environment
variable: every recorder test replaces the scorer under pytest, so none can
see it; the contents of a real loaded snapshot (the built one holds empty
tables); ``snapshot=None`` (the sweep loads the real data from disk, which
this test never does).
"""

from __future__ import annotations

import copy
import difflib
import inspect
import math
import sys
import types
from pathlib import Path

import pytest

from agents.daemon_slayer import burst, combo, dps, mana_sim
from agents.daemon_slayer import scenario_matrix as sm
from agents.daemon_slayer.data_loader import DataSnapshot
from agents.daemon_slayer.tests.test_score_cell_level_pin_s144d621 import (
    _HOSTILE,
)

_SRC_PATH = Path(sm.__file__)
_NL = "\n"
_SCORERS = (
    (dps, "compute_dps", "weighted_dps"),
    (burst, "compute_burst_damage", "total_burst_damage"),
    (combo, "compute_combo", "total_mitigated"),
    (mana_sim, "compute_mana_bounded_combo", "bounded_dps"),
)
_VALUE = 2.5
_THIRD = 1 / 3
_PROFILE = (30.0, 30.0, 1900.0, 800.0)
_INT_LEVEL = "int(level)"
_SC_DEF = "def _score_cell(" + _NL
_SW_DEF = "def sweep_scenarios(" + _NL
_COMP = "    norm_levels = [_coerce_level(lv) for lv in (levels or [])]" + _NL
_NORM_SETS = (
    "    norm_item_sets = [_coerce_item_set(s) for s in (item_sets or [])]"
    + _NL
)
_LEAF_INT = "    try:" + _NL + "        return int(level)" + _NL
_CELL_LEVEL = (
    "                        level=_BAD_LEVEL if lv is None else lv," + _NL
)


def _types(value: object) -> object:
    """Return the type objects of ``value``, recursing into containers."""
    if isinstance(value, (list, tuple)):
        return (type(value), tuple(_types(v) for v in value))
    if isinstance(value, dict):
        return (
            type(value),
            tuple((_types(k), _types(v)) for k, v in value.items()),
        )
    return type(value)


def _key(value: object) -> tuple:
    """Compare a bound argument by its repr and its type objects (NaN-safe).

    S144-D-625 (a): a snapshot (a ``DataSnapshot`` or the bare ``object``
    stand-in) is keyed by its type and its WHOLE ``__dict__``, so a field
    left out of its repr (``data_root``) or set with ``object.__setattr__``
    is seen, and two fresh snapshots of one kind key the same. The type
    objects themselves are compared (not their names), recursively through
    list, tuple and dict elements, so a subclass with a repr-identical
    value is seen even when it is renamed to look like the builtin.
    """
    if type(value) is object or isinstance(value, DataSnapshot):
        state = getattr(value, "__dict__", None)
        return (type(value), _types(state), repr(state))
    try:
        return (_types(value), repr(value))
    except Exception:  # noqa: BLE001 - an argument whose repr raises
        return (_types(value), f"<id {id(value)}>")


def _state(snapshot: object) -> tuple:
    """Return a snapshot's type and a deep copy of its whole ``__dict__``."""
    return type(snapshot), copy.deepcopy(getattr(snapshot, "__dict__", None))


class _Recorder:
    """Stand-in scorer: records each call's bound arguments and its value.

    S144-D-624: every call returns its own value (``_VALUE`` plus the call
    index across all recorders), so a cell carrying another call's value is
    seen, and the non-``level`` arguments are kept so a raw level smuggled
    through one of them is seen too. S144-D-625 (c): the value is not an
    exact binary fraction (a third is added), so a cell value rounded or
    narrowed to float32 differs from it.
    """

    def __init__(self, sig, value_attr, calls):
        self.sig = sig
        self.value_attr = value_attr
        self.calls = calls

    def __call__(self, *args, **kwargs):
        bound = self.sig.bind(*args, **kwargs).arguments
        value = _VALUE + len(self.calls) + _THIRD
        rest = tuple((k, _key(v)) for k, v in bound.items() if k != "level")
        self.calls.append((bound["level"], value, rest))
        return types.SimpleNamespace(
            hits=[object()], mana_pool=100.0, **{self.value_attr: value},
        )


# The real signatures, read once at import: _check runs several sweeps in one
# test, so a later install must not read a recorder's (*args, **kwargs).
_SIGS = {name: inspect.signature(getattr(m, name)) for m, name, _ in _SCORERS}


def _install(monkeypatch) -> list[tuple]:
    """Swap every scorer for a recorder; return their shared call log."""
    calls: list[tuple] = []
    for module, name, value_attr in _SCORERS:
        rec = _Recorder(_SIGS[name], value_attr, calls)
        monkeypatch.setattr(module, name, rec)
    return calls


# S144-D-624: every game level as a plain int after the s621 hostile set, so
# a side channel gated on one in-range level value (only level 1, say) is
# swept too.
_LEVELS_IN = (*_HOSTILE, *range(1, 19))


def _want(levels=_LEVELS_IN) -> list[int]:
    return [
        lv for lv in (sm._coerce_level(x) for x in levels) if lv is not None
    ]


_BASE = {
    "snapshot": "plain",
    "levels": "list",
    "champion": "Annie",
    "item_sets": [["1001"]],
    "profiles": [_PROFILE],
    "modes": ("SR",),
    "sequence": None,
    "runes": None,
}
# S144-D-623: one sweep at the base inputs let a side channel gated on any
# input it held fixed (the snapshot's type, the levels container, another
# champion, a sequence, runes, a second mode, item set or profile) pass. Each
# variant moves one input; "wide" moves all.
_MOVED = {
    "snapshot": {"snapshot": "data"},
    "levels": {"levels": "tuple"},
    # S144-D-624: production mostly passes clean levels; a side channel on
    # "every level a plain int" never fired under the hostile set.
    "levels_clean": {"levels": "clean"},
    "champion": {"champion": "Zed"},
    "item_sets": {"item_sets": [["1001"], ["3089", "1056"]]},
    "profiles": {"profiles": [_PROFILE, (100.0, 60.0, 2500.0, 1200.0)]},
    "modes": {"modes": ("SR", "ARAM")},
    "sequence": {"sequence": ["Q", "R"]},
    "runes": {"runes": [8112]},
    # S144-D-624 (b): the round-3 verifier's escapes - the FORM of an input
    # (container type, id type, profile width, padding) that the variants
    # above never changed. Values the sweep normalises stay equal after it.
    "item_ids_int": {"item_sets": [[1001]]},
    "item_sets_tuple": {"item_sets": (("1001",),)},
    "profile_2wide": {"profiles": [(30.0, 30.0)]},
    "profiles_tuple": {"profiles": (_PROFILE,)},
    "modes_list": {"modes": ["SR"]},
    "sequence_tuple": {"sequence": ("Q", "R")},
    "champion_padded": {"champion": " Annie "},
    # S144-D-624 (c): a constructed DataSnapshot with its fields set (empty
    # tables), next to the bare ``__new__`` instance of "snapshot".
    "snapshot_built": {"snapshot": "built"},
    # S144-D-625: the shape fight_report passes - a DataSnapshot and a list
    # of plain int levels - which no single-input variant made.
    "production": {"snapshot": "built", "levels": "clean"},
}
_VARIANTS = {"base": _BASE}
_VARIANTS.update({k: {**_BASE, **v} for k, v in _MOVED.items()})
# Several variants move one input in different ways, so "wide" is written
# out: every input moved, each in every way above at once.
_VARIANTS["wide"] = {
    "snapshot": "built",
    "levels": "clean_tuple",
    "champion": " Zed ",
    "item_sets": (("1001",), ("3089", 1056)),
    "profiles": (_PROFILE, (100.0, 60.0)),
    "modes": ["SR", "ARAM"],
    "sequence": ("Q", "R"),
    "runes": [8112],
}


# A production caller (fight_report) passes a real DataSnapshot; a bare
# instance satisfies any type gate without loading the data from disk.
_SNAPSHOTS = {
    "plain": object,
    "data": lambda: DataSnapshot.__new__(DataSnapshot),
    "built": lambda: DataSnapshot(
        patch="0.0.0", manifest={}, champions={}, items={},
        scenarios_by_id={}, scenarios_by_lolmath={}, arena_augments_by_id={},
        arena_augments_by_api={}, data_root=Path(),
    ),
}
_CLEAN = tuple(range(1, 19))
_LEVELS = {
    "list": lambda: list(_LEVELS_IN),
    "tuple": lambda: tuple(_LEVELS_IN),
    "clean": lambda: list(_CLEAN),
    "clean_tuple": lambda: _CLEAN,
}


def _clip(text: str, at: int) -> str:
    """``text`` around index ``at``, short enough to read in a report."""
    start = max(0, at - 80)
    return text[start:at + 120]


def _first_difference(got: list, want: list):
    """None when the lists are equal, else a short text naming where not."""
    if got == want:
        return None
    if len(got) != len(want):
        return f"{len(got)} calls, want {len(want)}"
    # As list equality compares: the same object is equal, NaN included.
    index = next(
        i for i, (a, b) in enumerate(zip(got, want))
        if not (a is b or a == b)
    )
    a, b = repr(got[index]), repr(want[index])
    at = next(
        (i for i, (x, y) in enumerate(zip(a, b)) if x != y),
        min(len(a), len(b)),
    )
    return (
        f"call {index} of {len(got)}, at character {at}:"
        f" got ...{_clip(a, at)}..., want ...{_clip(b, at)}..."
    )


def _check(module, metric, monkeypatch, variant=_BASE) -> None:
    """Sweep the variant's levels through ``module``; assert the contract.

    The expectation is fixed BEFORE the sweep and the module gets deep
    copies of the variant, so a module that edits its inputs in place cannot
    shrink the expectation or leak into a later variant; the copies, the
    caller's levels object and the snapshot's whole state must come back
    unchanged. Each good cell carries the value of its OWN scorer call, and
    a scorer's non-``level`` arguments never vary with the level. A module
    other than the real one must also pass every non-``level`` argument
    exactly as the real module does for the same inputs (each run with its
    own fresh snapshot of the same kind), so a raw level smuggled through
    another argument is seen even when it is the same in every call.
    """
    per_level = (
        len(variant["item_sets"]) * len(variant["profiles"])
        * len(variant["modes"])
    )
    levels = _LEVELS[variant["levels"]]()
    want = [lv for lv in _want(levels) for _ in range(per_level)]
    n_cells = len(levels) * per_level
    arg = copy.deepcopy(variant)
    snap = _SNAPSHOTS[arg["snapshot"]]()
    snap_before = _state(snap)
    calls = _install(monkeypatch)
    cells = module.sweep_scenarios(
        arg["champion"], levels, arg["item_sets"],
        arg["profiles"], modes=arg["modes"], metric=metric,
        snapshot=snap, sequence=arg["sequence"], runes=arg["runes"],
    )
    assert arg == variant, f"{metric}: sweep_scenarios edited its inputs"
    # S144-D-625 (b): the caller's levels object itself comes back holding
    # the same element objects in the same order (identity, so NaN is fine).
    fresh = _LEVELS[variant["levels"]]()
    assert type(levels) is type(fresh), (
        f"{metric}: sweep_scenarios replaced the caller's levels type"
    )
    assert len(levels) == len(fresh), (
        f"{metric}: sweep_scenarios edited the caller's levels"
    )
    assert all(a is b for a, b in zip(levels, fresh)), (
        f"{metric}: sweep_scenarios edited the caller's levels"
    )
    # S144-D-625 (a): the snapshot's whole state, repr=False fields included.
    assert _state(snap) == snap_before, (
        f"{metric}: sweep_scenarios edited the snapshot"
    )
    seen = [lv for lv, _, _ in calls]
    assert want, "no level coerced: the recorders saw nothing to compare"
    assert all(type(lv) is int for lv in seen), f"{metric}: {seen!r}"
    assert seen == want, f"{metric}: scorers saw {seen!r}, want {want!r}"
    rests = [rest for _, _, rest in calls]
    assert all(
        rests[i] == rests[i % per_level] for i in range(len(rests))
    ), f"{metric}: a scorer argument other than level moved with the level"
    if module is not sm:
        # S144-D-625 (a): the reference run gets its OWN fresh snapshot of
        # the same kind, so a module that wrote into the shared one cannot
        # hand the reference the same edit.
        ref_arg = copy.deepcopy(variant)
        ref = _install(monkeypatch)
        sm.sweep_scenarios(
            ref_arg["champion"], _LEVELS[variant["levels"]](),
            ref_arg["item_sets"], ref_arg["profiles"], modes=ref_arg["modes"],
            metric=metric, snapshot=_SNAPSHOTS[variant["snapshot"]](),
            sequence=ref_arg["sequence"],
            runes=ref_arg["runes"],
        )
        # S144-R-217: compare first. Asserted directly, pytest diffs the two
        # whole lists when CI is set, 20 to 45 s a mutant on Python 3.12.
        difference = _first_difference(rests, [rest for _, _, rest in ref])
        assert difference is None, (
            f"{metric}: a scorer argument other than level differs from the"
            f" real module's: {difference}"
        )
    assert len(cells) == n_cells
    assert all(type(c.level) is int for c in cells), f"{metric}: cell level"
    good = [c for c in cells if c.note != module._BAD_LEVEL_NOTE]
    assert [c.level for c in good] == want, f"{metric}: cell levels"
    assert [c.value for c in good] == [v for _, v, _ in calls], (
        f"{metric}: a cell does not carry its own scorer call's value"
    )
    assert all(c.note == "" for c in good), metric
    bad = [c for c in cells if c.note == module._BAD_LEVEL_NOTE]
    assert len(bad) == len(cells) - len(want)
    assert all(math.isnan(c.value) for c in bad), metric


def _check_all(module, metric, monkeypatch) -> None:
    for variant in _VARIANTS.values():
        _check(module, metric, monkeypatch, variant)


def test_sanity_hostile_set_mixes_good_and_bad_levels():
    want = _want()
    assert 0 < len(want) < len(_LEVELS_IN)
    assert set(_CLEAN) <= set(want)
    assert len(set(want)) > 1
    assert _want(_CLEAN) == list(_CLEAN)
    assert all("level" in sig.parameters for sig in _SIGS.values())


def _differs(a, b) -> bool:
    """Unequal, or equal across a different container or element type."""
    return a != b or repr(a) != repr(b)


def test_sanity_each_variant_moves_its_input():
    assert set(_VARIANTS) == {"base", "wide", *_MOVED}
    assert set(_VARIANTS["wide"]) == set(_BASE)
    for name, moved in _MOVED.items():
        assert moved, name
        for key in moved:
            assert _differs(_VARIANTS[name][key], _BASE[key]), name
            assert _differs(_VARIANTS["wide"][key], _BASE[key]), name
        rest = set(_BASE) - set(moved)
        assert all(_VARIANTS[name][k] == _BASE[k] for k in rest), name


@pytest.mark.parametrize("metric", sm.VALID_METRICS)
@pytest.mark.parametrize("variant", sorted(_VARIANTS))
def test_every_scorer_receives_only_coerced_ints(variant, metric, monkeypatch):
    _check(sm, metric, monkeypatch, _VARIANTS[variant])


def _src() -> str:
    return _SRC_PATH.read_text(encoding="utf-8")


def _in_body(old: str, new: str):
    """Replace every ``old`` inside ``_score_cell`` (one per metric)."""

    def mutate(src: str) -> str:
        head, sep, rest = src.partition(_SC_DEF)
        body, sep2, tail = rest.partition(_SW_DEF)
        assert sep, "anchor gone: re-anchor _score_cell"
        assert sep2, "anchor gone: re-anchor sweep_scenarios"
        assert body.count(old) == len(sm.VALID_METRICS), (
            f"_score_cell no longer holds one {old} per metric"
        )
        return head + sep + body.replace(old, new) + sep2 + tail

    return mutate


def _in_score_cell(new: str):
    """Replace every ``int(level)`` inside ``_score_cell`` with ``new``."""
    return _in_body(_INT_LEVEL, new)


def _rep(a: str, b: str):
    def mutate(src: str) -> str:
        assert src.count(a) == 1, f"anchor gone: {a!r}"
        return src.replace(a, b)

    return mutate


def _chain(*steps):
    def mutate(src: str) -> str:
        for step in steps:
            src = step(src)
        return src

    return mutate


def _before_score_cell(block: str):
    return _rep(_SC_DEF, block + _NL + _NL + _SC_DEF)


_STASH = _chain(
    _before_score_cell(
        "_RAW_LEVELS: List[object] = []" + _NL + _NL + _NL
        + "def _remember(xs):" + _NL
        + "    _RAW_LEVELS[:] = list(xs)" + _NL
        + "    return _RAW_LEVELS",
    ),
    _rep(_COMP, _COMP.replace("(levels or [])", "_remember(levels or [])")),
)


MUTATIONS = {
    # S144-D-622 acceptance: the round-3 verifier's stash_helper_in_iterable.
    "stash_raw_levels_in_iterable": _chain(
        _before_score_cell(
            "_RAW_LEVELS: List[object] = []" + _NL + _NL + _NL
            + "def _remember(xs):" + _NL
            + "    _RAW_LEVELS[:] = list(xs)" + _NL
            + "    return _RAW_LEVELS",
        ),
        _rep(_COMP, _COMP.replace("(levels or [])", "_remember(levels or [])")),
        _in_score_cell("(_RAW_LEVELS[0] if _RAW_LEVELS else level)"),
    ),
    "stash_raw_levels_pop_in_order": _chain(
        _before_score_cell(
            "_RAW_LEVELS: List[object] = []" + _NL + _NL + _NL
            + "def _remember(xs):" + _NL
            + "    _RAW_LEVELS[:] = list(xs)" + _NL
            + "    return _RAW_LEVELS",
        ),
        _rep(_COMP, _COMP.replace("(levels or [])", "_remember(levels or [])")),
        _in_score_cell("(_RAW_LEVELS.pop(0) if _RAW_LEVELS else level)"),
    ),
    "float_level": _in_score_cell("float(int(level))"),
    "module_override_table": _chain(
        _before_score_cell('_LEVEL_OVERRIDES = {"Annie": "9.7"}'),
        _in_score_cell("_LEVEL_OVERRIDES.get(champion, level)"),
    ),
    "off_by_one": _in_score_cell("int(level) + 1"),
    # S144-D-623 round 2: an in-place edit of a caller's list shrank the old
    # post-sweep expectation and leaked into later variants.
    "drops_item_sets_in_place": _rep(
        _NORM_SETS,
        "    if isinstance(item_sets, list):" + _NL
        + "        del item_sets[1:]" + _NL + _NORM_SETS,
    ),
    "edits_caller_item_sets_after_use": _rep(
        _COMP,
        "    if isinstance(item_sets, list):" + _NL
        + "        del item_sets[1:]" + _NL + _COMP,
    ),
    "constant_level": _in_score_cell("1"),
    "leaf_keeps_float_and_no_int": _chain(
        _rep(
            _LEAF_INT,
            "    try:" + _NL
            + "        if isinstance(level, float):" + _NL
            + "            return level" + _NL
            + "        return int(level)" + _NL,
        ),
        _in_score_cell("level"),
    ),
    "leaf_passes_text_through": _rep(
        _LEAF_INT,
        "    if isinstance(level, str):" + _NL
        + "        return level" + _NL + _LEAF_INT,
    ),
    # S144-D-624: one in-range level value only (the round-3 verifier's
    # level_bool_for_1), at the scorer and on the cell.
    "bool_level_1_at_scorer": _in_score_cell(
        "(True if int(level) == 1 else int(level))",
    ),
    "bool_level_1_on_cell": _rep(
        _CELL_LEVEL,
        _CELL_LEVEL.replace("else lv,", "else (True if lv == 1 else lv),"),
    ),
    # S144-D-624 round 2: the scorer is called right, but a cell carries
    # another call's value.
    "value_of_first_call": _rep(
        _SW_DEF,
        "_FIRST: List[float] = []" + _NL + "_REAL_SCORE_CELL = _score_cell"
        + _NL + _NL + _NL + "def _score_cell(*args, **kwargs):" + _NL
        + "    value, note = _REAL_SCORE_CELL(*args, **kwargs)" + _NL
        + "    _FIRST.append(value)" + _NL
        + "    return (_FIRST[0], note)" + _NL + _NL + _NL + _SW_DEF,
    ),
    "value_of_previous_call": _rep(
        _SW_DEF,
        "_PREV: List[float] = []" + _NL + "_REAL_SCORE_CELL = _score_cell"
        + _NL + _NL + _NL + "def _score_cell(*args, **kwargs):" + _NL
        + "    value, note = _REAL_SCORE_CELL(*args, **kwargs)" + _NL
        + "    _PREV.append(value)" + _NL
        + "    return (_PREV[-2] if len(_PREV) > 1 else value, note)" + _NL
        + _NL + _NL + _SW_DEF,
    ),
    # S144-D-624 round 2: the right level, plus the raw one in another
    # argument.
    "raw_level_in_item_ids": _chain(
        _STASH,
        _in_body(
            "item_ids=list(item_ids),",
            "item_ids=list(item_ids) + [repr(_RAW_LEVELS.pop(0))]"
            " if _RAW_LEVELS else list(item_ids),",
        ),
    ),
    # S144-D-624 round 2: the same raw level in every call, through an
    # argument the scorer does not read as a level.
    "raw_level_in_mode_constant": _chain(
        _STASH,
        _in_body(
            "mode=mode,",
            "mode=(mode + repr(_RAW_LEVELS[0]) if _RAW_LEVELS else mode),",
        ),
    ),
    # S144-D-625 (a): the round-3 verifier's snapshot escapes - a raw level
    # written into the shared snapshot once (a repr'd table), or per call
    # into a repr=False field through object.__setattr__.
    "snap_const_raw_in_champions": _rep(
        _COMP,
        "    if isinstance(getattr(snapshot, 'champions', None), dict):" + _NL
        + "        snapshot.champions['lvl'] = repr(list(levels or [])[0])"
        + _NL + _COMP,
    ),
    "snap_vary_raw_in_data_root": _chain(
        _STASH,
        _in_score_cell(
            "((object.__setattr__(snapshot, 'data_root',"
            " repr(_RAW_LEVELS.pop(0)))"
            " if (_RAW_LEVELS and isinstance(snapshot, DataSnapshot))"
            " else None) or int(level))",
        ),
    ),
    # S144-D-625 (b): the caller's levels edited in place after their use.
    "caller_levels_cleared_after_use": _rep(
        _COMP,
        _COMP + "    if isinstance(levels, list):" + _NL
        + "        levels.clear()" + _NL,
    ),
    "caller_levels_reversed_after_use": _rep(
        _COMP,
        _COMP + "    if isinstance(levels, list):" + _NL
        + "        levels.reverse()" + _NL,
    ),
    # S144-D-625 (c): every cell value narrowed or rounded.
    "value_round_1": _rep(
        _SW_DEF,
        "_REAL_SCORE_CELL = _score_cell" + _NL + _NL + _NL
        + "def _score_cell(*args, **kwargs):" + _NL
        + "    value, note = _REAL_SCORE_CELL(*args, **kwargs)" + _NL
        + "    return (round(value, 1), note)" + _NL + _NL + _NL + _SW_DEF,
    ),
    "value_float32": _rep(
        _SW_DEF,
        "import struct as _struct" + _NL
        + "_REAL_SCORE_CELL = _score_cell" + _NL + _NL + _NL
        + "def _score_cell(*args, **kwargs):" + _NL
        + "    value, note = _REAL_SCORE_CELL(*args, **kwargs)" + _NL
        + "    return (_struct.unpack('f', _struct.pack('f', value))[0], note)"
        + _NL + _NL + _NL + _SW_DEF,
    ),
    # S144-D-625 (a): a raw level riding on a list subclass whose repr is
    # the plain list's; then the same subclass renamed "list" (verifier
    # round 1); then on str-subclass elements of a plain list.
    "item_ids_list_subclass_attr": _chain(
        _before_score_cell("class _RL(list):" + _NL + "    raw = None"),
        _STASH,
        _in_body(
            "item_ids=list(item_ids),",
            "item_ids=(lambda _l: (setattr(_l, 'raw', _RAW_LEVELS[0]"
            " if _RAW_LEVELS else None), _l)[1])(_RL(item_ids)),",
        ),
    ),
    "item_ids_subclass_named_list": _chain(
        _before_score_cell(
            "class _RL(list):" + _NL + "    raw = None" + _NL + _NL + _NL
            + "_RL.__name__ = _RL.__qualname__ = 'list'",
        ),
        _STASH,
        _in_body(
            "item_ids=list(item_ids),",
            "item_ids=(lambda _l: (setattr(_l, 'raw', _RAW_LEVELS[0]"
            " if _RAW_LEVELS else None), _l)[1])(_RL(item_ids)),",
        ),
    ),
    "item_id_str_subclass_elements": _chain(
        _before_score_cell(
            "class _RS(str):" + _NL + "    raw = None" + _NL + _NL + _NL
            + "_RS.__name__ = _RS.__qualname__ = 'str'" + _NL + _NL + _NL
            + "def _tag(x):" + _NL
            + "    s = _RS(x)" + _NL
            + "    s.raw = _RAW_LEVELS[0] if _RAW_LEVELS else None" + _NL
            + "    return s",
        ),
        _STASH,
        _in_body(
            "item_ids=list(item_ids),",
            "item_ids=[_tag(x) for x in item_ids],",
        ),
    ),
}


def _load(src: str, monkeypatch) -> types.ModuleType:
    """Execute ``src`` as a live sibling of ``scenario_matrix``."""
    name = "agents.daemon_slayer._s144d622_mutant"
    mod = types.ModuleType(name)
    mod.__package__ = "agents.daemon_slayer"
    mod.__file__ = str(_SRC_PATH)
    monkeypatch.setitem(sys.modules, name, mod)
    exec(compile(src, str(_SRC_PATH), "exec"), vars(mod))  # noqa: S102 - mutated repo source
    return mod


@pytest.mark.parametrize("metric", sm.VALID_METRICS)
def test_harness_passes_the_unmutated_source(metric, monkeypatch):
    _check_all(_load(_src(), monkeypatch), metric, monkeypatch)


@pytest.mark.parametrize("metric", sm.VALID_METRICS)
@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_check_rejects_each_live_mutant(name, metric, monkeypatch):
    src = _src()
    mutated = MUTATIONS[name](src)
    assert mutated != src, f"mutation {name!r} no longer applies"
    mod = _load(mutated, monkeypatch)
    with pytest.raises(AssertionError):
        _check_all(mod, metric, monkeypatch)


def test_a_rejected_mutant_builds_no_large_text_diff(monkeypatch):
    """S144-R-217: with CI set, pytest diffs two compared lists in full."""
    sizes = []
    real = difflib.ndiff

    def spy(a, b, *args, **kwargs):
        sizes.append(len(a) * len(b))
        return real(a[:1], b[:1], *args, **kwargs)

    monkeypatch.setenv("CI", "true")
    monkeypatch.setattr(difflib, "ndiff", spy)
    mod = _load(
        MUTATIONS["item_ids_list_subclass_attr"](_src()), monkeypatch,
    )
    with pytest.raises(AssertionError) as caught:
        _check_all(mod, "rune_burst", monkeypatch)
    assert max(sizes, default=0) <= 100_000
    message = str(caught.value)
    assert "differs from the real module's: call " in message
    assert len(message) < 2000


def test_the_first_difference_is_found_and_named():
    same = [("a", 1), ("b", 2), ("c", 3)]
    assert _first_difference(list(same), list(same)) is None
    planted = [same[0], ("b", 99), same[2]]
    text = _first_difference(planted, same)
    assert text.startswith("call 1 of 3, at character ")
    assert "99" in text
    assert "('b', 2)" in text
    assert _first_difference(same[:2], same) == "2 calls, want 3"
    # A difference far into a long value is shown, and the text stays short.
    long = _first_difference(["x" * 50_000 + "1"], ["x" * 50_000 + "2"])
    assert "x1" in long
    assert "x2" in long
    assert len(long) < 600


def _gated(cond: str):
    return _chain(
        _STASH,
        _in_score_cell(f"(_RAW_LEVELS[0] if {cond} else int(level))"),
    )


def _flag(name: str, cond: str):
    """Gate a raw level on a flag ``sweep_scenarios`` sets from raw inputs."""
    return _chain(
        _before_score_cell(f"_{name}: List[bool] = [False]"),
        _rep(_COMP, f"    _{name}[0] = bool({cond})" + _NL + _COMP),
        _gated(f"_{name}[0]"),
    )


# S144-D-623: the round-1 verifier's escapes - a side channel that turns on
# only for an input the base sweep held fixed. Each maps to the variant that
# moves that input; the base sweep alone must NOT see it (so the variant is
# what catches it) and "wide" must.
GATED = {
    "override_unswept_champion": (
        _chain(
            _before_score_cell('_OV = {"Zed": "9.7"}'),
            _in_score_cell("_OV.get(champion, int(level))"),
        ),
        "champion",
    ),
    "raw_only_multi_itemset": (_gated("len(item_ids) > 1"), "item_sets"),
    "raw_only_tanky_profile": (_gated("armor > 50"), "profiles"),
    "raw_only_non_sr_mode": (_gated("mode != 'SR'"), "modes"),
    "raw_only_when_sequence": (_gated("sequence"), "sequence"),
    "raw_only_when_runes": (_gated("runes"), "runes"),
    # S144-D-623 round 2: gated on the snapshot type / levels container.
    "raw_only_real_snapshot": (
        _gated("isinstance(snapshot, DataSnapshot)"), "snapshot",
    ),
    "raw_only_tuple_levels": (
        _chain(
            _before_score_cell("_TUPLE_LEVELS: List[bool] = [False]"),
            _rep(
                _COMP,
                "    _TUPLE_LEVELS[0] = isinstance(levels, tuple)" + _NL + _COMP,
            ),
            _in_score_cell("(9 if _TUPLE_LEVELS[0] else int(level))"),
        ),
        "levels",
    ),
    # S144-D-624 (b): gated on the FORM of an input (the round-3 escapes).
    "raw_only_int_item_ids": (
        _flag(
            "II",
            "any(isinstance(i, int) for s in (item_sets or []) for i in s)",
        ),
        "item_ids_int",
    ),
    "raw_only_tuple_item_sets": (
        _flag("IT", "isinstance(item_sets, tuple)"), "item_sets_tuple",
    ),
    "raw_only_2wide_profile": (
        _flag("P2", "any(len(p) == 2 for p in (target_profiles or []))"),
        "profile_2wide",
    ),
    "raw_only_tuple_profiles": (
        _flag("PT", "isinstance(target_profiles, tuple)"), "profiles_tuple",
    ),
    "raw_only_list_modes": (
        _flag("ML", "isinstance(modes, list)"), "modes_list",
    ),
    "raw_only_tuple_sequence": (
        _flag("ST", "isinstance(sequence, tuple)"), "sequence_tuple",
    ),
    "raw_only_padded_champion": (
        _flag("CP", "champion != str(champion).strip()"), "champion_padded",
    ),
    "raw_only_clean_levels": (
        _flag("AC", "all(type(x) is int for x in (levels or []))"),
        "levels_clean",
    ),
    # S144-D-624 (c): gated on a snapshot whose fields are set.
    "raw_only_built_snapshot": (
        _gated("bool(getattr(snapshot, '__dict__', {}))"), "snapshot_built",
    ),
    # S144-D-625: gated on a DataSnapshot together with all-int levels (the
    # production shape); "snapshot_built" and "levels_clean" each move only
    # one half of it.
    "raw_only_production_shape": (
        _flag(
            "PR",
            "isinstance(snapshot, DataSnapshot)"
            " and all(type(x) is int for x in (levels or []))",
        ),
        "production",
    ),
}


def test_gated_mutants_cover_every_moved_input():
    assert sorted(v for _, v in GATED.values()) == sorted(_MOVED)


@pytest.mark.parametrize("metric", sm.VALID_METRICS)
@pytest.mark.parametrize("name", sorted(GATED))
def test_each_variant_catches_its_gated_mutant(name, metric, monkeypatch):
    mutate, variant = GATED[name]
    src = _src()
    mutated = mutate(src)
    assert mutated != src, f"mutation {name!r} no longer applies"
    mod = _load(mutated, monkeypatch)
    _check(mod, metric, monkeypatch, _BASE)
    for caught_by in (variant, "wide"):
        with pytest.raises(AssertionError):
            _check(mod, metric, monkeypatch, _VARIANTS[caught_by])
