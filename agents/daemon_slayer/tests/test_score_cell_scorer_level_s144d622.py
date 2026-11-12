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

Blind spots (named, not exhaustive): a scorer reached by a path other than
``scenario_matrix._score_cell``; a level ``_coerce_level`` itself reads
wrongly (its own tests own that).
"""

from __future__ import annotations

import inspect
import math
import sys
import types
from pathlib import Path

import pytest

from agents.daemon_slayer import burst, combo, dps, mana_sim
from agents.daemon_slayer import scenario_matrix as sm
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
_PROFILE = (30.0, 30.0, 1900.0, 800.0)
_INT_LEVEL = "int(level)"
_SC_DEF = "def _score_cell(" + _NL
_SW_DEF = "def sweep_scenarios(" + _NL
_COMP = "    norm_levels = [_coerce_level(lv) for lv in (levels or [])]" + _NL
_LEAF_INT = "    try:" + _NL + "        return int(level)" + _NL


class _Recorder:
    """Stand-in scorer: records the bound ``level`` argument."""

    def __init__(self, real, value_attr):
        self.sig = inspect.signature(real)
        self.value_attr = value_attr
        self.levels: list[object] = []

    def __call__(self, *args, **kwargs):
        self.levels.append(self.sig.bind(*args, **kwargs).arguments["level"])
        return types.SimpleNamespace(
            hits=[object()], mana_pool=100.0, **{self.value_attr: _VALUE},
        )


def _install(monkeypatch) -> list[_Recorder]:
    recs = []
    for module, name, value_attr in _SCORERS:
        rec = _Recorder(getattr(module, name), value_attr)
        monkeypatch.setattr(module, name, rec)
        recs.append(rec)
    return recs


def _want() -> list[int]:
    return [
        lv for lv in (sm._coerce_level(x) for x in _HOSTILE) if lv is not None
    ]


def _check(module, metric, monkeypatch) -> None:
    """Sweep ``_HOSTILE`` through ``module`` and assert the scorer contract."""
    recs = _install(monkeypatch)
    cells = module.sweep_scenarios(
        "Annie", list(_HOSTILE), [["1001"]], [_PROFILE],
        modes=("SR",), metric=metric, snapshot=object(),
    )
    seen = [lv for rec in recs for lv in rec.levels]
    want = _want()
    assert want, "no level coerced: the recorders saw nothing to compare"
    assert all(type(lv) is int for lv in seen), f"{metric}: {seen!r}"
    assert seen == want, f"{metric}: scorers saw {seen!r}, want {want!r}"
    assert len(cells) == len(_HOSTILE)
    good = [c for c in cells if c.note != module._BAD_LEVEL_NOTE]
    assert [c.level for c in good] == want, f"{metric}: cell levels"
    assert all(c.value == _VALUE and c.note == "" for c in good), metric
    bad = [c for c in cells if c.note == module._BAD_LEVEL_NOTE]
    assert len(bad) == len(_HOSTILE) - len(want)
    assert all(math.isnan(c.value) for c in bad), metric


def test_sanity_hostile_set_mixes_good_and_bad_levels():
    want = _want()
    assert 0 < len(want) < len(_HOSTILE)
    assert len(set(want)) > 1


@pytest.mark.parametrize("metric", sm.VALID_METRICS)
def test_every_scorer_receives_only_coerced_ints(metric, monkeypatch):
    _check(sm, metric, monkeypatch)


def _src() -> str:
    return _SRC_PATH.read_text(encoding="utf-8")


def _in_score_cell(new: str):
    """Replace every ``int(level)`` inside ``_score_cell`` with ``new``."""

    def mutate(src: str) -> str:
        head, sep, rest = src.partition(_SC_DEF)
        body, sep2, tail = rest.partition(_SW_DEF)
        assert sep, "anchor gone: re-anchor _score_cell"
        assert sep2, "anchor gone: re-anchor sweep_scenarios"
        assert body.count(_INT_LEVEL) == len(sm.VALID_METRICS), (
            "_score_cell no longer holds one int(level) per metric"
        )
        return head + sep + body.replace(_INT_LEVEL, new) + sep2 + tail

    return mutate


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


MUTATIONS = {
    # S144-D-622 acceptance: the round-3 verifier's stash_helper_in_iterable.
    "stash_raw_levels_in_iterable": _chain(
        _before_score_cell(
            "_RAW_LEVELS: List[object] = []" + _NL + _NL + _NL
            + "def _remember(xs):" + _NL
            + "    _RAW_LEVELS[:] = list(xs)" + _NL
            + "    return _RAW_LEVELS"
        ),
        _rep(_COMP, _COMP.replace("(levels or [])", "_remember(levels or [])")),
        _in_score_cell("(_RAW_LEVELS[0] if _RAW_LEVELS else level)"),
    ),
    "stash_raw_levels_pop_in_order": _chain(
        _before_score_cell(
            "_RAW_LEVELS: List[object] = []" + _NL + _NL + _NL
            + "def _remember(xs):" + _NL
            + "    _RAW_LEVELS[:] = list(xs)" + _NL
            + "    return _RAW_LEVELS"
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
    _check(_load(_src(), monkeypatch), metric, monkeypatch)


@pytest.mark.parametrize("metric", sm.VALID_METRICS)
@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_check_rejects_each_live_mutant(name, metric, monkeypatch):
    src = _src()
    mutated = MUTATIONS[name](src)
    assert mutated != src, f"mutation {name!r} no longer applies"
    mod = _load(mutated, monkeypatch)
    with pytest.raises(AssertionError):
        _check(mod, metric, monkeypatch)
