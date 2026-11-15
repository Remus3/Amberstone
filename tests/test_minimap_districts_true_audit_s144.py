"""s144 true-audit of core/minimap_districts.py (S144-T-1772..1779).

core.minimap_districts is the district substrate behind the live ZOI presence
vector (core/minimap_presence.py ``current_presence``, called from
dashboard/_state_builder.py) and the scouting route's opening tendency
(core/opening_tendency.py ``_district``). Its contract is fail-soft: never
raise, and degrade to the MODE's fallback id / [] / set() / None.

Each class below pins one finding; every test failed on the module as it
stood before this audit.
"""
from __future__ import annotations

import json
import math
from fractions import Fraction

import pytest

import core.minimap_districts as md


@pytest.fixture(autouse=True)
def _fresh_cache():
    md._reset_cache()
    yield
    md._reset_cache()


def _sr_ids():
    return {d.id for d in md.load_grid("sr").districts}


def _write(tmp_path, mode, doc):
    (tmp_path / f"{mode}.json").write_text(json.dumps(doc), encoding="utf-8")


def _sq(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


# --- S144-T-1772: district_of must return an id of the mode's own grid ----------

class TestCoordinateValidation:
    """A coordinate is a real, finite, non-bool number; anything else is the
    mode's fallback district (an id IN the mode's grid), never "map"."""

    def test_int_beyond_float_range_is_the_modes_fallback(self):
        # float(10**400) raised OverflowError past the narrow except, and the
        # catch-all answered "map" - an id the SR grid does not hold.
        did = md.district_of(10**400, 0.5, "sr")
        assert did in _sr_ids()
        assert did == md.load_grid("sr").districts[0].id
        assert md.district_of(0.5, -(10**400), "sr") in _sr_ids()

    @pytest.mark.parametrize("bad", [True, False, "0.5", "nan", b"0.5", None,
                                     [0.5], complex(0.5, 0)])
    def test_non_number_is_the_fallback_not_a_position(self, bad):
        fallback = md.load_grid("sr").districts[0].id
        assert md.district_of(bad, 0.5, "sr") == fallback
        assert md.district_of(0.5, bad, "sr") == fallback

    def test_bool_true_is_not_the_far_corner(self):
        # True read as 1.0 and False as 0.0: a stray flag put a dot in red_base.
        assert md.district_of(True, False, "sr") != md.district_of(1.0, 0.0, "sr")

    def test_real_numbers_still_read(self):
        assert md.district_of(Fraction(1, 2), Fraction(1, 2), "sr") == \
            md.district_of(0.5, 0.5, "sr")
        assert md.district_of(1, 0, "sr") == md.district_of(1.0, 0.0, "sr")


# --- S144-T-1773: flip is a flag, not truthiness ---------------------------------

class TestFlipFlag:
    @pytest.mark.parametrize("junk", ["false", "0", "no", "", [1], object(), 0.0, 1.5, None])
    def test_non_flag_never_mirrors(self, junk):
        assert md.district_of(0.1, 0.9, "sr", flip=junk) == md.district_of(0.1, 0.9, "sr")

    @pytest.mark.parametrize("flag", [True, 1, -1])
    def test_true_or_nonzero_int_mirrors(self, flag):
        assert md.district_of(0.1, 0.9, "sr", flip=flag) == md.district_of(0.9, 0.9, "sr")

    def test_false_and_zero_do_not_mirror(self):
        for flag in (False, 0):
            assert md.district_of(0.1, 0.9, "sr", flip=flag) == md.district_of(0.1, 0.9, "sr")


# --- S144-T-1774: reachable's hop count ------------------------------------------

class TestReachableHops:
    def _start(self):
        return md.load_grid("sr").districts[0].id

    def test_infinite_hops_is_the_whole_component(self):
        # int(inf) raised OverflowError and the catch-all answered set().
        whole = md.reachable(self._start(), "sr", hops=99)
        assert md.reachable(self._start(), "sr", hops=math.inf) == whole
        assert len(whole) > 1

    @pytest.mark.parametrize("junk", [math.nan, "3", True, False, None, 2.5, [2]])
    def test_junk_hops_is_the_default_one_hop(self, junk):
        assert md.reachable(self._start(), "sr", hops=junk) == md.reachable(self._start(), "sr")

    def test_integral_float_and_negative(self):
        s = self._start()
        assert md.reachable(s, "sr", hops=2.0) == md.reachable(s, "sr", hops=2)
        assert md.reachable(s, "sr", hops=-4) == {s}
        assert md.reachable(s, "sr", hops=-math.inf) == {s}
        assert md.reachable(s, "sr", hops=10**400) == md.reachable(s, "sr", hops=99)


# --- S144-T-1775 / 1776: one district per id; adjacency names real neighbours ----

class TestGraphConsistency:
    def _grid(self, tmp_path, monkeypatch):
        monkeypatch.setattr(md, "_CONFIG_DIR", tmp_path)
        _write(tmp_path, "g", {"districts": [
            {"id": "a", "poly": _sq(0, 0, 0.5, 1), "adjacent": ["b", "b", "zz", "a", 7],
             "shortcuts": ["b", "c"]},
            {"id": "b", "poly": _sq(0.5, 0, 1, 1), "adjacent": ["a"]},
            {"id": "a", "poly": _sq(0, 0, 1, 1), "adjacent": ["c"]},
            {"id": "c", "poly": _sq(0.9, 0.9, 1, 1), "adjacent": []},
        ]})
        return md.load_grid("g")

    def test_duplicate_id_keeps_the_first(self, tmp_path, monkeypatch):
        grid = self._grid(tmp_path, monkeypatch)
        ids = [d.id for d in grid.districts]
        assert ids == ["a", "b", "c"]

    def test_neighbors_and_reachable_agree(self, tmp_path, monkeypatch):
        self._grid(tmp_path, monkeypatch)
        nb = md.neighbors("a", "g")
        assert nb == ["b", "c"]
        assert md.reachable("a", "g", 1) == {"a", *nb}

    def test_neighbors_deduped_known_and_never_self(self, tmp_path, monkeypatch):
        self._grid(tmp_path, monkeypatch)
        nb = md.neighbors("a", "g")
        assert len(nb) == len(set(nb))
        assert "a" not in nb and "zz" not in nb

    def test_bbox_is_the_first_definition(self, tmp_path, monkeypatch):
        self._grid(tmp_path, monkeypatch)
        assert md.district_bbox_frac("a", "g") == (0.0, 0.0, 0.5, 1.0)


# --- S144-T-1777: grid_hint and poly vertices are numbers, not coercible text -----

class TestConfigShape:
    def test_hint_bool_or_str_dims_build_no_cells(self, tmp_path, monkeypatch):
        monkeypatch.setattr(md, "_CONFIG_DIR", tmp_path)
        _write(tmp_path, "h", {"grid_hint": {"cols": True, "rows": "3"}, "districts": []})
        grid = md.load_grid("h")
        assert grid is None or not any(d.role == "cell" for d in grid.districts)

    def test_hint_fractional_dims_build_no_cells(self, tmp_path, monkeypatch):
        monkeypatch.setattr(md, "_CONFIG_DIR", tmp_path)
        _write(tmp_path, "h", {"grid_hint": {"cols": 3.9, "rows": 2.5}, "districts": []})
        grid = md.load_grid("h")
        assert grid is None or not any(d.role == "cell" for d in grid.districts)

    def test_hint_integral_float_dims_still_build(self, tmp_path, monkeypatch):
        monkeypatch.setattr(md, "_CONFIG_DIR", tmp_path)
        _write(tmp_path, "h", {"grid_hint": {"cols": 3.0, "rows": 2}, "districts": []})
        assert len(md.load_grid("h").districts) == 6
        assert md.district_of(0.99, 0.99, "h") == "cell_2_1"

    def test_cell_lookup_refuses_bool_hint(self):
        assert md._cell_id_at(0.5, 0.5, {"cols": True, "rows": True}) is None

    @pytest.mark.parametrize("vert", [[True, 0], ["0.5", 0], [0, 0, 9], [0], "ab", None])
    def test_bad_vertex_drops_the_district(self, tmp_path, monkeypatch, vert):
        monkeypatch.setattr(md, "_CONFIG_DIR", tmp_path)
        _write(tmp_path, "p", {"districts": [
            {"id": "bad", "poly": [vert, [1, 0], [1, 1], [0, 1]]},
            {"id": "ok", "poly": _sq(0, 0, 1, 1)},
        ]})
        assert [d.id for d in md.load_grid("p").districts] == ["ok"]


# --- S144-T-1778: the mode names a file INSIDE the grid directory -----------------

class TestModeContainment:
    def test_absolute_path_mode_reads_nothing(self, tmp_path):
        _write(tmp_path, "x", {"districts": [{"id": "leak", "poly": _sq(0, 0, 1, 1)}]})
        assert md.load_grid(str(tmp_path / "x")) is None
        assert md.district_of(0.5, 0.5, str(tmp_path / "x")) == md.FALLBACK_DISTRICT_ID

    def test_relative_escape_reads_nothing(self, tmp_path, monkeypatch):
        grids = tmp_path / "grids"
        grids.mkdir()
        _write(tmp_path, "outside", {"districts": [{"id": "leak", "poly": _sq(0, 0, 1, 1)}]})
        monkeypatch.setattr(md, "_CONFIG_DIR", grids)
        assert md.load_grid("../outside") is None
        assert md.load_grid("..\\outside") is None

    @pytest.mark.parametrize("mode", ["sr\nfake log line", "sr/../sr", "s r", "", "x" * 65, "sr.json"])
    def test_non_slug_mode_has_no_grid(self, mode):
        assert md.load_grid(mode) is None

    def test_normalised_known_modes_still_load(self):
        assert md.load_grid(" SR ") is not None
        assert md.load_grid("Aram") is not None
        assert md.load_grid("tft") is None


# --- S144-T-1779: the per-mode cache is bounded ------------------------------------

class TestCacheBound:
    def test_distinct_junk_modes_do_not_grow_the_cache_without_bound(self):
        for i in range(500):
            md.load_grid(f"junk{i}")
        assert len(md._CACHE) <= md._MAX_CACHED_MODES
        assert len(md._GATES) <= md._MAX_CACHED_MODES
        assert md.load_grid("sr") is not None
        assert md.district_of(0.5, 0.5, "sr") in _sr_ids()
