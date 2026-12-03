"""s144 true-audit cycle 531: dashboard/_writers.py second pass.

The module writes three polled files - root coaching_data.json (set_pregame
and the /api/command refresh), data/force_scan.json (force_vision_scan) and
data/screen_read.json (dashboard._screen_read._write). Cycles 19, 24 and 28
hardened the replace step, the scratch name and the lock; this pass covers
what they left open:

S144-T-2074  atomic_write_json called json.dumps at its default
             allow_nan=True, so a NaN / Infinity / -Infinity float reached
             disk as a bare NaN / Infinity token. That is not JSON: any strict
             reader (a browser JSON.parse, json.loads with a rejecting
             parse_constant) refuses the WHOLE file. The refresh path
             round-trips whatever a coach left in coaching_data.json, and
             json.loads accepts those tokens, so one non-finite field was
             re-emitted forever. Now the write is strict: a non-finite float
             is written as null (the dashboard/_diagnostics.py _encode
             precedent), and the bytes for finite data are unchanged.
S144-T-2075  atomic_write_json joined `rel` onto APP_DIR unchecked, so an
             absolute, rooted, drive-qualified or ".."-climbing rel wrote
             outside the app dir, and "" / "." aimed the write at APP_DIR
             itself. The helper is re-exported as web_dashboard
             _atomic_write_json for in-process callers. Every current caller
             passes a constant, so this is latent; now such a rel is refused
             with ValueError (a non-str / non-PathLike rel with TypeError)
             before anything touches disk.
S144-T-2076  set_pregame wrote whatever it was given into the pregame field,
             which core.coaching_payload types as str. Only the /api/input
             route checked the type. Now a non-str raises TypeError before
             the lock is taken or the file is read or written.
"""
from __future__ import annotations

import json
import math
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dashboard import _context, _writers  # noqa: E402


class _Escaped(AssertionError):
    """A write reached the disk layer aimed outside the test's app dir."""


@pytest.fixture
def root(tmp_path, monkeypatch):
    app = tmp_path / "app"
    app.mkdir()
    monkeypatch.setattr(_context, "APP_DIR", app)
    monkeypatch.setattr(_writers, "APP_DIR", app)
    # FAIL-SAFE: every write the module makes goes through
    # core.polled_json._write_then_replace. Any target not under `app` is
    # refused HERE, so a regression (or this file run against the unfixed
    # module) fails red without ever writing at a drive root or beside the
    # app dir. Measured need: the first red run of this file against HEAD,
    # before this guard existed, wrote two probe files at drive roots.
    import core.polled_json as pj
    real = pj._write_then_replace
    app_res = app.resolve()

    def _guarded(path, data, *a, **kw):
        p = Path(path)
        try:
            p.resolve().relative_to(app_res)
            inside = p.resolve() != app_res
        except ValueError:
            inside = False
        if not inside:
            raise _Escaped(f"write escaped the app dir: {path!r}")
        return real(path, data, *a, **kw)

    monkeypatch.setattr(pj, "_write_then_replace", _guarded)
    return app


def _strict_load(path: Path):
    def _refuse(token):
        raise ValueError(f"non-standard JSON token {token!r}")
    return json.loads(path.read_text(encoding="utf-8"), parse_constant=_refuse)


def _tree_files(base: Path) -> list[str]:
    return sorted(str(p.relative_to(base)) for p in base.rglob("*"))


# ---------------------------------------------------------------- S144-T-2074


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_float_is_written_as_null(root, bad):
    _writers.atomic_write_json("probe.json", {"win_pct": bad, "keep": 1.5})
    assert _strict_load(root / "probe.json") == {"win_pct": None, "keep": 1.5}


def test_non_finite_is_nulled_inside_lists_and_nested_dicts(root):
    data = {"log": [1.0, float("nan"), {"x": float("inf")}],
            "t": (float("-inf"), 2)}
    _writers.atomic_write_json("probe.json", data)
    assert _strict_load(root / "probe.json") == {
        "log": [1.0, None, {"x": None}], "t": [None, 2]}


def test_sanitizing_never_mutates_the_callers_data(root):
    data = {"a": [float("nan")], "b": {"c": float("inf")}}
    _writers.atomic_write_json("probe.json", data)
    assert math.isnan(data["a"][0])
    assert data["b"]["c"] == float("inf")


def test_finite_data_bytes_are_unchanged(root):
    payload = {"pregame": "Caitlyn vs Kai'Sa", "n": 2, "f": 0.25,
               "u": "\u00e9", "nested": {"k": [1, 2, None, True]}}
    _writers.atomic_write_json("probe.json", payload)
    assert (root / "probe.json").read_bytes() == json.dumps(
        payload, indent=2).encode("utf-8")


def test_unserialisable_data_still_raises_and_writes_nothing(root):
    with pytest.raises(TypeError):
        _writers.atomic_write_json("probe.json", {"s": {1, 2}})
    assert _tree_files(root) == []


def test_a_circular_reference_with_a_nan_is_a_value_error_not_recursion(root):
    # The strict dump fails, the sanitizer runs; it must re-raise the same
    # ValueError json.dumps gives for a cycle, not recurse without bound.
    loop = {"x": float("nan")}
    loop["self"] = loop
    with pytest.raises(ValueError, match="Circular"):
        _writers.atomic_write_json("probe.json", loop)
    assert _tree_files(root) == []


def test_a_shared_non_circular_subtree_is_not_mistaken_for_a_cycle(root):
    shared = [float("inf"), 1]
    _writers.atomic_write_json("probe.json", {"a": shared, "b": shared})
    assert _strict_load(root / "probe.json") == {"a": [None, 1], "b": [None, 1]}


def test_a_non_finite_dict_key_raises_and_writes_nothing(root):
    with pytest.raises(ValueError):
        _writers.atomic_write_json("probe.json", {float("nan"): 1})
    assert _tree_files(root) == []


def test_refresh_round_trip_drops_a_nan_left_by_another_writer(root):
    # json.loads accepts the token, so read_json_checked returns ok=True with
    # a float('nan') inside - the old writer re-emitted it on every refresh.
    (root / "coaching_data.json").write_bytes(
        b'{"immediate": "push", "win_pct": NaN}')
    _writers.set_pregame("lane safe")
    assert _strict_load(root / "coaching_data.json") == {
        "immediate": "push", "win_pct": None, "pregame": "lane safe"}


# ---------------------------------------------------------------- S144-T-2075


_ESCAPES = [
    "../outside.json",
    "data/../../outside.json",
    "..",
    "",
    ".",
    "./",
]
if os.name == "nt":
    _ESCAPES += ["C:/fake/outside.json", "/outside.json", "\\outside.json",
                 "C:outside.json", "..\\outside.json"]
else:
    _ESCAPES += ["/srv/outside.json"]


@pytest.mark.parametrize("rel", _ESCAPES)
def test_a_rel_outside_the_app_dir_is_refused_before_disk(root, rel):
    before = _tree_files(root.parent)
    with pytest.raises(ValueError):
        _writers.atomic_write_json(rel, {"a": 1})
    assert _tree_files(root.parent) == before


def test_an_absolute_rel_naming_a_real_outside_path_is_refused(root):
    target = root.parent / "outside.json"
    with pytest.raises(ValueError):
        _writers.atomic_write_json(str(target), {"a": 1})
    assert not target.exists()


@pytest.mark.parametrize("rel", [None, 3, b"probe.json", ["probe.json"]])
def test_a_non_path_rel_is_a_type_error(root, rel):
    with pytest.raises(TypeError):
        _writers.atomic_write_json(rel, {"a": 1})
    assert _tree_files(root) == []


@pytest.mark.parametrize("rel", [
    "probe.json", "data/force_scan.json", "data/screen_read.json",
    "coaching_data.json", Path("data") / "p.json", "data/./p2.json",
])
def test_the_real_rels_still_write_inside_the_app_dir(root, rel):
    (root / "data").mkdir()
    _writers.atomic_write_json(rel, {"a": 1})
    assert _strict_load(root / rel) == {"a": 1}


def test_force_vision_scan_still_lands_in_data(root):
    (root / "data").mkdir()
    _writers.force_vision_scan()
    doc = _strict_load(root / "data" / "force_scan.json")
    assert isinstance(doc["force"], float) and math.isfinite(doc["force"])


# ---------------------------------------------------------------- S144-T-2076


@pytest.mark.parametrize("bad", [None, 123, 1.5, True, b"x", ["a"], {"t": "a"}])
def test_set_pregame_refuses_a_non_str_before_touching_the_file(
        root, monkeypatch, bad):
    original = b'{"immediate": "push", "pregame": "old"}'
    (root / "coaching_data.json").write_bytes(original)
    taken = []
    import core.coaching_data_lock as cdl
    real_lock = cdl.coaching_data_lock

    def _spy_lock(*a, **kw):
        taken.append(1)
        return real_lock(*a, **kw)

    monkeypatch.setattr(cdl, "coaching_data_lock", _spy_lock)
    with pytest.raises(TypeError):
        _writers.set_pregame(bad)
    assert (root / "coaching_data.json").read_bytes() == original
    assert taken == [], "the lock was taken for a call that cannot write"


def test_set_pregame_str_subclass_and_empty_still_write(root):
    class _S(str):
        __slots__ = ()

    _writers.set_pregame(_S("x"))
    assert _strict_load(root / "coaching_data.json") == {"pregame": "x"}
    _writers.set_pregame("")
    assert _strict_load(root / "coaching_data.json") == {"pregame": ""}
