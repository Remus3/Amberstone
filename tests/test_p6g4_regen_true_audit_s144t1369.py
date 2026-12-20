"""True-audit of ops/audit/p6g4_regen.py (S144-T-1369..1375).

The script regenerates the six HZ-B1 / HZ-B2 precompute build-order tables
(data/daemon_slayer/build_orders/<patch>/build_orders_<mode>.json and
build_order_variants_<mode>.json) that the live coach reads. Measured on the
old module:

* S144-T-1369 - no engine pre-check: ``compute_cell`` swallows a dead engine
  per cell (``order=[]``), so a run with DS :8860 down overwrote all six good
  tables with full-size tables of EMPTY orders, printed "regen complete" and
  exited 0. Both generator CLIs refuse this (exit 2 / EXIT_EMPTY_TABLE).
* S144-T-1370 - no zero-cell refusal: an engine that died mid-sweep wrote an
  all-empty table.
* S144-T-1371 - no coverage check: a partial sweep wrote a table with fewer
  non-empty orders than the table it replaced.
* S144-T-1372 - not all-or-nothing: tables were written mode by mode, so a
  failure in a later mode left SR at the new engine and ARAM / Arena at the old
  one (and the SR roster source already overwritten).
* S144-T-1373 - roster input unvalidated: a missing / non-UTF-8 / non-JSON /
  non-dict roster table, or a non-dict ``build_orders``, raised a traceback.
* S144-T-1374 - import-time side effect: ``bop.resolve_patch()`` ran at import,
  so the patch was frozen at import time and an import could raise.
* S144-T-1375 - the docstring named the retired DS port 8893 (DS is :8860) and
  the HZ-B2 summary counted champions under a "variants" key no payload has.

* S144-P-1328 - the shrink check skipped a table it could not read, so a table
  saved with a BOM, locked or corrupt was replaced by a partial sweep without
  --allow-shrink. Only a missing table has no baseline now.

Every test stubs the generators and redirects the data dirs to tmp_path; no
engine, network or real table is touched.
"""

from __future__ import annotations

import importlib.util
import inspect
import json
import uuid
from pathlib import Path

import pytest

import core.build_order_precompute as bop
import core.build_order_variants as bov

_REPO = Path(__file__).resolve().parents[1]
_SCRIPT = _REPO / "ops" / "audit" / "p6g4_regen.py"
_PATCH = "9.9.9"
_MODES = ("sr", "aram", "arena")
_ROSTER = [f"Champ{i:03d}" for i in range(120)]


def _full_payload(champs, mode, *, empty=False, keep=None):
    rows = {}
    for i, champ in enumerate(champs):
        full = (not empty) and (keep is None or i < keep)
        rows[champ] = {
            "a": {"order": ["1001", "1002"] if full else []},
            "b": {"order": ["1003"] if full else []},
        }
    return {"mode": str(mode).lower(), "build_orders": rows}


def _table_names():
    for mk in _MODES:
        yield f"build_orders_{mk}.json"
        yield f"build_order_variants_{mk}.json"


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Redirect both generators' data dirs into tmp_path and seed six full
    tables (the committed state a regen must never degrade)."""
    ds_dir = tmp_path / "daemon_slayer"
    out = ds_dir / bop._OUT_SUBDIR / _PATCH
    out.mkdir(parents=True)
    monkeypatch.setattr(bop, "_DS_DIR", ds_dir)
    monkeypatch.setattr(bov, "_DS_DIR", ds_dir)
    monkeypatch.setattr(bop, "resolve_patch", lambda: _PATCH)
    monkeypatch.setattr(bop, "engine_version", lambda: "0.0.0-test")
    for name in _table_names():
        payload = _full_payload(_ROSTER, "SR")
        (out / name).write_bytes(json.dumps(payload).encode("ascii"))
    state = {"engine_up": True, "calls": [], "b1": None, "b2": None}

    def _up():
        state["calls"].append("engine_up")
        return state["engine_up"]

    def _gen(kind):
        def gen(champs, *, mode="SR", **_kw):
            state["calls"].append((kind, mode))
            hook = state[kind]
            if hook is not None:
                return hook(champs, mode)
            return _full_payload(champs, mode)
        return gen

    monkeypatch.setattr(bop, "_engine_up", _up)
    monkeypatch.setattr(bop, "generate_table", _gen("b1"))
    monkeypatch.setattr(bov, "generate_table", _gen("b2"))
    state["out"] = out
    return state


def _snapshot(out: Path) -> dict:
    return {p.name: p.read_bytes() for p in sorted(out.iterdir()) if p.is_file()}


def _load():
    name = f"_p6g4_regen_{uuid.uuid4().hex}"
    spec = importlib.util.spec_from_file_location(name, _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run(mod, *argv):
    """Call main with argv when it accepts one (the hardened module), else bare
    (the old module). The four tests that use it assert the on-disk snapshot
    BEFORE the exit code, so on the old module they fail because the tables
    were overwritten, not on a signature mismatch or a missing EXIT_* name."""
    if inspect.signature(mod.main).parameters:
        return mod.main(list(argv))
    return mod.main()


def _code(fn):
    try:
        return fn()
    except SystemExit as exc:
        return exc.code


# --------------------------------------------------------------------------- #
# S144-T-1369 - a dead engine never overwrites good tables
# --------------------------------------------------------------------------- #
def test_engine_down_refuses_before_generating_and_writes_nothing(env, capsys):
    env["engine_up"] = False
    env["b1"] = lambda c, m: _full_payload(c, m, empty=True)
    env["b2"] = lambda c, m: _full_payload(c, m, empty=True)
    before = _snapshot(env["out"])
    mod = _load()
    rc = _code(lambda: _run(mod))
    assert _snapshot(env["out"]) == before
    assert rc == mod.EXIT_ENGINE_DOWN
    assert not [c for c in env["calls"] if isinstance(c, tuple)]
    assert "8860" in capsys.readouterr().err


# --------------------------------------------------------------------------- #
# S144-T-1370 - an engine that dies mid-sweep (all-empty table) is refused
# --------------------------------------------------------------------------- #
def test_all_empty_table_is_refused_and_nothing_written(env, capsys):
    env["b2"] = lambda c, m: _full_payload(c, m, empty=True)
    before = _snapshot(env["out"])
    mod = _load()
    rc = _code(lambda: _run(mod))
    assert _snapshot(env["out"]) == before
    assert rc == mod.EXIT_EMPTY_TABLE
    assert "build_order_variants_sr.json" in capsys.readouterr().err


# --------------------------------------------------------------------------- #
# S144-T-1371 - a partial sweep never shrinks a table's coverage
# --------------------------------------------------------------------------- #
def test_coverage_shrink_is_refused(env, capsys):
    env["b1"] = lambda c, m: _full_payload(c, m, keep=60)
    before = _snapshot(env["out"])
    mod = _load()
    rc = _code(lambda: _run(mod))
    assert _snapshot(env["out"]) == before
    assert rc == mod.EXIT_SHRINK
    err = capsys.readouterr().err
    assert "build_orders_sr.json" in err
    assert "120" in err and "240" in err


def test_allow_shrink_writes_the_smaller_table(env):
    env["b1"] = lambda c, m: _full_payload(c, m, keep=60)
    mod = _load()
    assert mod.main(["--allow-shrink"]) == 0
    sr = json.loads((env["out"] / "build_orders_sr.json").read_text("utf-8"))
    assert mod.count_nonempty_orders(sr) == 120


def test_no_existing_table_has_no_shrink_baseline(env):
    for p in env["out"].iterdir():
        if p.name != "build_orders_sr.json":
            p.unlink()
    mod = _load()
    assert mod.main([]) == 0
    assert sorted(_snapshot(env["out"])) == sorted(_table_names())


# --------------------------------------------------------------------------- #
# S144-P-1328 - only a MISSING table has no baseline
# --------------------------------------------------------------------------- #
# A table on disk that exists but cannot be counted (S144-P-1328).
_UNCOUNTABLE = [
    pytest.param(b"{not json", "JSONDecodeError", id="not-json"),
    pytest.param(b"\xff\xfe{\x00}\x00", "UnicodeDecodeError", id="utf-16"),
    pytest.param(b"[" * 100000 + b"]" * 100000, "RecursionError", id="too-deep"),
    pytest.param(b"[1, 2]", "no build_orders object", id="list"),
    pytest.param(b'{"build_orders": null}', "no build_orders object", id="null-rows"),
]


@pytest.mark.parametrize(("raw", "why"), _UNCOUNTABLE)
def test_uncountable_existing_table_is_refused(env, raw, why, capsys):
    (env["out"] / "build_orders_aram.json").write_bytes(raw)
    before = _snapshot(env["out"])
    mod = _load()
    rc = _code(lambda: _run(mod))
    assert _snapshot(env["out"]) == before
    assert rc == mod.EXIT_SHRINK
    err = capsys.readouterr().err
    assert "build_orders_aram.json" in err
    assert why in err
    assert "delete it" in err


def test_locked_existing_table_is_refused(env, monkeypatch, capsys):
    real = Path.read_bytes

    def locked(self):
        if self.name == "build_order_variants_sr.json":
            raise PermissionError("locked")
        return real(self)

    before = _snapshot(env["out"])
    mod = _load()
    with monkeypatch.context() as patched:
        patched.setattr(Path, "read_bytes", locked)
        rc = mod.main([])
    assert _snapshot(env["out"]) == before
    assert rc == mod.EXIT_SHRINK
    err = capsys.readouterr().err
    assert "build_order_variants_sr.json" in err
    assert "PermissionError" in err


def test_allow_shrink_replaces_an_uncountable_table(env):
    (env["out"] / "build_orders_aram.json").write_bytes(b"{not json")
    mod = _load()
    assert mod.main(["--allow-shrink"]) == 0
    aram = json.loads((env["out"] / "build_orders_aram.json").read_text("utf-8"))
    assert mod.count_nonempty_orders(aram) == 240


@pytest.mark.parametrize("name", list(_table_names()))
def test_bom_table_is_counted_so_a_shrink_is_refused(env, name, capsys):
    path = env["out"] / name
    path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
    kind = "b2" if "variants" in name else "b1"
    env[kind] = lambda c, m: _full_payload(
        c, m, keep=60 if name.endswith(f"_{m.lower()}.json") else None)
    before = _snapshot(env["out"])
    mod = _load()
    rc = _code(lambda: _run(mod))
    assert _snapshot(env["out"]) == before
    assert rc == mod.EXIT_SHRINK
    err = capsys.readouterr().err
    assert name in err
    assert "120" in err
    assert "240" in err


def test_zero_order_table_is_a_readable_baseline(env):
    # What a dead-engine run left behind before S144-T-1369: a real table with
    # no orders. A regen repairs it without a flag.
    (env["out"] / "build_orders_aram.json").write_bytes(
        json.dumps(_full_payload(_ROSTER, "ARAM", empty=True)).encode("ascii"))
    mod = _load()
    assert mod.main([]) == 0
    aram = json.loads((env["out"] / "build_orders_aram.json").read_text("utf-8"))
    assert mod.count_nonempty_orders(aram) == 240


# --------------------------------------------------------------------------- #
# S144-T-1372 - all six tables are generated and checked before ANY is written
# --------------------------------------------------------------------------- #
def test_late_mode_failure_leaves_every_table_untouched(env):
    env["b2"] = lambda c, m: _full_payload(c, m, empty=(m == "ARENA"))
    before = _snapshot(env["out"])
    mod = _load()
    rc = _code(lambda: _run(mod))
    assert _snapshot(env["out"]) == before
    assert rc == mod.EXIT_EMPTY_TABLE


def test_generator_exception_writes_nothing(env):
    def boom(c, m):
        if m == "ARENA":
            raise RuntimeError("engine fell over")
        return _full_payload(c, m)
    env["b1"] = boom
    before = _snapshot(env["out"])
    mod = _load()
    with pytest.raises(RuntimeError):
        mod.main([])
    assert _snapshot(env["out"]) == before


def test_write_failure_midway_is_reported_not_raised(env, monkeypatch, capsys):
    real = bov.atomic_write
    seen = []

    def flaky(payload, path):
        seen.append(Path(path).name)
        if Path(path).name == "build_order_variants_aram.json":
            raise PermissionError("locked")
        return real(payload, path)

    monkeypatch.setattr(bov, "atomic_write", flaky)
    mod = _load()
    rc = mod.main([])
    assert rc == mod.EXIT_WRITE_FAILED
    err = capsys.readouterr().err
    assert "build_order_variants_aram.json" in err
    assert "PermissionError" in err
    # the writes after the failure are not attempted
    assert "build_order_variants_arena.json" not in seen


# --------------------------------------------------------------------------- #
# S144-T-1373 - the roster table is validated, never a traceback
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("raw", "needle"),
    [
        (None, "missing or unreadable"),
        (b"\xff\xfe\x00junk", "missing or unreadable"),
        (b"{not json", "not valid JSON"),
        (b"[1, 2, 3]", "not a JSON object"),
        (b'{"build_orders": ["Annie"]}', "not an object"),
        (b'{"build_orders": null}', "not an object"),
        (b'{"nothing": 1}', "not an object"),
        (json.dumps({"build_orders": {f"C{i}": {} for i in range(10)}}).encode(),
         "only 10 champions"),
        (json.dumps({"build_orders": {" ": {}, **{f"C{i}": {} for i in range(120)}}}).encode(),
         "blank champion name"),
    ],
)
def test_bad_roster_table_refuses_cleanly(env, raw, needle, capsys):
    roster = env["out"] / "build_orders_sr.json"
    if raw is None:
        roster.unlink()
    else:
        roster.write_bytes(raw)
    before = _snapshot(env["out"])
    mod = _load()
    rc = mod.main([])
    assert rc == mod.EXIT_NO_ROSTER
    assert needle in capsys.readouterr().err
    assert _snapshot(env["out"]) == before
    assert env["calls"] == []  # engine never probed, nothing generated


def test_deep_nested_roster_is_refused_not_recursion_error(env, capsys):
    (env["out"] / "build_orders_sr.json").write_bytes(b"[" * 100000 + b"]" * 100000)
    mod = _load()
    assert mod.main([]) == mod.EXIT_NO_ROSTER
    assert "not valid JSON" in capsys.readouterr().err


def test_roster_is_read_from_the_sr_table_in_order(env):
    mod = _load()
    assert mod.load_roster(mod.roster_table_path(_PATCH)) == _ROSTER


# --------------------------------------------------------------------------- #
# S144-T-1374 - importing the script has no side effect
# --------------------------------------------------------------------------- #
def test_import_does_not_resolve_the_patch(monkeypatch):
    def explode():
        raise AssertionError("resolve_patch called at import")
    monkeypatch.setattr(bop, "resolve_patch", explode)
    mod = _load()
    assert callable(mod.main)


def test_patch_is_resolved_at_run_time(env, monkeypatch):
    mod = _load()
    other = env["out"].parent / "8.8.8"
    other.mkdir()
    (other / "build_orders_sr.json").write_bytes(
        (env["out"] / "build_orders_sr.json").read_bytes()
    )
    monkeypatch.setattr(bop, "resolve_patch", lambda: "8.8.8")
    assert mod.main([]) == 0
    assert sorted(_snapshot(other)) == sorted(_table_names())


# --------------------------------------------------------------------------- #
# Happy path, dry run, and S144-T-1375 (doc + summary truth)
# --------------------------------------------------------------------------- #
def test_happy_path_writes_all_six_tables(env, capsys):
    mod = _load()
    assert mod.main([]) == 0
    out = capsys.readouterr().out
    for name in _table_names():
        payload = json.loads((env["out"] / name).read_text("utf-8"))
        assert sorted(payload["build_orders"]) == sorted(_ROSTER)
    modes = [c[1] for c in env["calls"] if isinstance(c, tuple) and c[0] == "b1"]
    assert modes == ["SR", "ARAM", "ARENA"]
    assert env["calls"][0] == "engine_up"
    # HZ-B2 summary reports its non-empty orders, not a champion count
    assert "HZ-B2 120ch/240cells" in out
    assert "regen complete" in out


def test_dry_run_generates_but_writes_nothing(env, capsys):
    before = _snapshot(env["out"])
    mod = _load()
    assert mod.main(["--dry-run"]) == 0
    assert _snapshot(env["out"]) == before
    assert "dry run" in capsys.readouterr().out


def test_dry_run_still_reports_a_refusal(env):
    env["b1"] = lambda c, m: _full_payload(c, m, empty=True)
    mod = _load()
    assert mod.main(["--dry-run"]) == mod.EXIT_EMPTY_TABLE


def test_count_nonempty_orders_tolerates_junk():
    mod = _load()
    assert mod.count_nonempty_orders(None) == 0
    assert mod.count_nonempty_orders({"build_orders": []}) == 0
    assert mod.count_nonempty_orders({"build_orders": {"A": None, "B": [1]}}) == 0
    assert mod.count_nonempty_orders(
        {"build_orders": {"A": {"x": None, "y": {"order": "1"}, "z": {"order": ["1"]}}}}
    ) == 1


def test_docstring_names_the_live_ds_port_not_the_retired_one():
    src = _SCRIPT.read_text(encoding="utf-8")
    assert "8893" not in src
    assert "8860" in src


def test_exit_codes_are_distinct_and_nonzero():
    mod = _load()
    codes = [mod.EXIT_NO_ROSTER, mod.EXIT_EMPTY_TABLE, mod.EXIT_ENGINE_DOWN,
             mod.EXIT_SHRINK, mod.EXIT_WRITE_FAILED]
    assert len(set(codes)) == len(codes)
    assert all(c not in (0, 1, 2) for c in codes)  # 2 = argparse usage error
