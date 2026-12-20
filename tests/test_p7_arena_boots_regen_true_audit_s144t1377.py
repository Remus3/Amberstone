"""True-audit of ops/audit/p7_arena_boots_regen.py (S144-T-1377..1382).

The script regenerates the three Arena build-order tables the live coach reads:
the flat display-keyed data/daemon_slayer/<patch>/build_orders_arena.json and the
canonical-keyed HZ-B1 / HZ-B2 tables under data/daemon_slayer/build_orders/<patch>/.
It is the Arena sibling of ops/audit/p6g4_regen.py (S144-T-1369..1375, filed as
S144-T-1376). Measured on the old module:

* S144-T-1377 - no engine pre-check: the planners swallow a dead engine per cell
  (an empty order), so a run with DS :8860 down overwrote all three good Arena
  tables with full-size tables of EMPTY orders, printed "Arena regen complete"
  and exited 0. tools/daemon_slayer_build_orders_generate.py main() refuses
  this, but the script calls its generate_mode() directly and skipped the check.
* S144-T-1378 - no zero-cell and no coverage refusal: an engine that died
  mid-sweep wrote an all-empty table, and a partial sweep wrote a table with
  fewer non-empty orders than the one it replaced.
* S144-T-1379 - not all-or-nothing: the flat table was WRITTEN before the HZ
  roster was even read, so a bad roster (or any later failure) left the flat
  table at the new run and HZ-B1 / HZ-B2 at the old one; a failed write was a
  traceback naming nothing.
* S144-T-1380 - roster inputs unvalidated: a missing / non-UTF-8 / non-JSON /
  non-dict HZ roster table, a non-dict ``build_orders``, or a flat DDragon
  roster that cannot be read raised a traceback.
* S144-T-1381 - the docstring named the retired DS port 8893 (DS is :8860) and
  the HZ-B2 summary counted champions under a "variants" key no payload has.
* S144-T-1382 - no --dry-run: there was no way to run the checks without
  writing.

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
from types import SimpleNamespace

import pytest

import core.build_order_precompute as bop
import core.build_order_variants as bov

_REPO = Path(__file__).resolve().parents[1]
_SCRIPT = _REPO / "ops" / "audit" / "p7_arena_boots_regen.py"
_PATCH = "9.9.9"
_ROSTER = [f"Champ{i:03d}" for i in range(120)]
_FLAT_ROSTER = [f"Champ {i:03d}" for i in range(130)]
_HZ_NAMES = ("build_orders_arena.json", "build_order_variants_arena.json")
# Tables a regen must leave byte-identical (the non-Arena modes).
_UNTOUCHED = ("build_orders_sr.json", "build_orders_aram.json",
              "build_order_variants_sr.json", "build_order_variants_aram.json")


def _hz_payload(champs, mode, *, empty=False, keep=None):
    rows = {}
    for i, champ in enumerate(champs):
        full = (not empty) and (keep is None or i < keep)
        rows[champ] = {
            "a": {"order": ["1001", "2223111"] if full else []},
            "b": {"order": ["1003"] if full else []},
        }
    return {"mode": str(mode).lower(), "build_orders": rows}


def _flat_payload(champs, mode, *, empty=False, keep=None, version=_PATCH):
    rows = {}
    for i, champ in enumerate(champs):
        full = (not empty) and (keep is None or i < keep)
        rows[champ] = {"a": ["1001", "2223111"] if full else [],
                       "b": ["1003"] if full else []}
    return {"version": version, "mode": mode, "build_orders": rows}


def _write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(payload, sort_keys=True) + "\n").encode("ascii"))


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Redirect every generator's data dir into tmp_path and seed full tables
    (the committed state a regen must never degrade)."""
    ds_dir = tmp_path / "daemon_slayer"
    out = ds_dir / bop._OUT_SUBDIR / _PATCH
    flat_dir = ds_dir / _PATCH
    out.mkdir(parents=True)
    flat_dir.mkdir(parents=True)
    monkeypatch.setattr(bop, "_DS_DIR", ds_dir)
    monkeypatch.setattr(bov, "_DS_DIR", ds_dir)
    monkeypatch.setattr(bop, "resolve_patch", lambda: _PATCH)
    monkeypatch.setattr(bop, "engine_version", lambda: "0.0.0-test")
    for name in _HZ_NAMES + _UNTOUCHED:
        _write_json(out / name, _hz_payload(_ROSTER, "SR"))
    _write_json(flat_dir / "build_orders_arena.json",
                _flat_payload(_FLAT_ROSTER, "arena", version="seed"))
    state = {"engine_up": True, "calls": [], "b1": None, "b2": None,
             "flat": None, "flat_roster": None, "out": out,
             "flat_dir": flat_dir, "ds_dir": ds_dir}

    def _up():
        state["calls"].append("engine_up")
        return state["engine_up"]

    def _gen(kind):
        def gen(champs, *, mode="SR", **_kw):
            state["calls"].append((kind, mode))
            hook = state[kind]
            if hook is not None:
                return hook(champs, mode)
            return _hz_payload(champs, mode)
        return gen

    def _load_champions():
        state["calls"].append("flat_roster")
        hook = state["flat_roster"]
        if hook is not None:
            return hook()
        return list(_FLAT_ROSTER)

    def _generate_mode(mode, champs, patch, **_kw):
        state["calls"].append(("flat", mode))
        hook = state["flat"]
        if hook is not None:
            return hook(list(champs), mode)
        return _flat_payload(list(champs), mode)

    def _flat_write(payload, out_path):
        _write_json(Path(out_path), payload)

    state["flatgen"] = SimpleNamespace(
        load_champions=_load_champions,
        generate_mode=_generate_mode,
        out_dir_for=lambda patch, override: ds_dir / patch,
        atomic_write=_flat_write,
        resolve_patch=lambda: _PATCH,
    )
    monkeypatch.setattr(bop, "_engine_up", _up)
    monkeypatch.setattr(bop, "generate_table", _gen("b1"))
    monkeypatch.setattr(bov, "generate_table", _gen("b2"))
    return state


def _snapshot(state) -> dict:
    files = {}
    for root in (state["out"], state["flat_dir"]):
        for p in sorted(root.iterdir()):
            if p.is_file():
                files[f"{root.name}/{p.name}"] = p.read_bytes()
    return files


def _load(state=None):
    name = f"_p7_arena_regen_{uuid.uuid4().hex}"
    spec = importlib.util.spec_from_file_location(name, _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if state is not None:
        mod._load_flatgen = lambda: state["flatgen"]
    return mod


def _run(mod, *argv):
    """Call main with argv when it accepts one (the hardened module), else bare
    (the old module). Tests that use it assert the on-disk snapshot BEFORE the
    exit code, so on the old module they fail because the tables were
    overwritten, not on a signature mismatch or a missing EXIT_* name."""
    if inspect.signature(mod.main).parameters:
        return mod.main(list(argv))
    return mod.main()


def _code(fn):
    try:
        return fn()
    except SystemExit as exc:
        return exc.code
    except Exception as exc:  # noqa: BLE001 - the old module raised; report it
        return f"raised {type(exc).__name__}"


# --------------------------------------------------------------------------- #
# S144-T-1377 - a dead engine never overwrites good tables
# --------------------------------------------------------------------------- #
def test_engine_down_refuses_before_generating_and_writes_nothing(env, capsys):
    env["engine_up"] = False
    env["b1"] = lambda c, m: _hz_payload(c, m, empty=True)
    env["b2"] = lambda c, m: _hz_payload(c, m, empty=True)
    env["flat"] = lambda c, m: _flat_payload(c, m, empty=True)
    before = _snapshot(env)
    mod = _load(env)
    rc = _code(lambda: _run(mod))
    assert _snapshot(env) == before
    assert rc == mod.EXIT_ENGINE_DOWN
    assert not [c for c in env["calls"] if isinstance(c, tuple)]
    assert "8860" in capsys.readouterr().err


# --------------------------------------------------------------------------- #
# S144-T-1378 - an all-empty table or a coverage shrink is refused
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("kind", "needle"),
    [("flat", "flat"), ("b1", "build_orders_arena.json"),
     ("b2", "build_order_variants_arena.json")],
)
def test_all_empty_table_is_refused_and_nothing_written(env, kind, needle, capsys):
    if kind == "flat":
        env["flat"] = lambda c, m: _flat_payload(c, m, empty=True)
    else:
        env[kind] = lambda c, m: _hz_payload(c, m, empty=True)
    before = _snapshot(env)
    mod = _load(env)
    rc = _code(lambda: _run(mod))
    assert _snapshot(env) == before
    assert rc == mod.EXIT_EMPTY_TABLE
    assert needle in capsys.readouterr().err


def test_hz_coverage_shrink_is_refused(env, capsys):
    env["b1"] = lambda c, m: _hz_payload(c, m, keep=60)
    before = _snapshot(env)
    mod = _load(env)
    rc = _code(lambda: _run(mod))
    assert _snapshot(env) == before
    assert rc == mod.EXIT_SHRINK
    err = capsys.readouterr().err
    assert "build_orders_arena.json" in err
    assert "120" in err and "240" in err


def test_flat_coverage_shrink_is_refused(env, capsys):
    env["flat"] = lambda c, m: _flat_payload(c, m, keep=65)
    before = _snapshot(env)
    mod = _load(env)
    rc = _code(lambda: _run(mod))
    assert _snapshot(env) == before
    assert rc == mod.EXIT_SHRINK
    err = capsys.readouterr().err
    assert "flat" in err
    assert "130" in err and "260" in err


def test_allow_shrink_writes_the_smaller_tables(env):
    env["b1"] = lambda c, m: _hz_payload(c, m, keep=60)
    env["flat"] = lambda c, m: _flat_payload(c, m, keep=65)
    mod = _load(env)
    assert mod.main(["--allow-shrink"]) == mod.EXIT_OK
    b1 = json.loads((env["out"] / "build_orders_arena.json").read_text("utf-8"))
    assert mod.count_nonempty_orders(b1) == 120
    flat = json.loads((env["flat_dir"] / "build_orders_arena.json").read_text("utf-8"))
    assert mod.count_flat_cells(flat) == 130


def test_no_existing_table_has_no_shrink_baseline(env):
    (env["flat_dir"] / "build_orders_arena.json").unlink()
    (env["out"] / "build_order_variants_arena.json").unlink()
    mod = _load(env)
    assert mod.main([]) == mod.EXIT_OK
    flat = json.loads((env["flat_dir"] / "build_orders_arena.json").read_text("utf-8"))
    assert mod.count_flat_cells(flat) == 260
    b2 = json.loads((env["out"] / "build_order_variants_arena.json").read_text("utf-8"))
    assert mod.count_nonempty_orders(b2) == 240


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

# (directory key, file name, generator hook) of the three tables.
_TABLES = [
    pytest.param("flat_dir", "build_orders_arena.json", "flat", id="flat"),
    pytest.param("out", "build_orders_arena.json", "b1", id="HZ-B1"),
    pytest.param("out", "build_order_variants_arena.json", "b2", id="HZ-B2"),
]


@pytest.mark.parametrize(("raw", "why"), _UNCOUNTABLE)
@pytest.mark.parametrize(("where", "name", "kind"), _TABLES)
def test_uncountable_existing_table_is_refused(env, where, name, kind, raw, why,
                                               capsys):
    (env[where] / name).write_bytes(raw)
    before = _snapshot(env)
    mod = _load(env)
    rc = _code(lambda: _run(mod))
    assert _snapshot(env) == before
    assert rc == mod.EXIT_SHRINK
    err = capsys.readouterr().err
    assert name in err
    assert ("flat " in err) == (kind == "flat")
    assert why in err
    assert "delete it" in err


def test_allow_shrink_replaces_an_uncountable_table(env):
    (env["flat_dir"] / "build_orders_arena.json").write_bytes(b"{not json")
    mod = _load(env)
    assert mod.main(["--allow-shrink"]) == mod.EXIT_OK
    flat = json.loads((env["flat_dir"] / "build_orders_arena.json").read_text("utf-8"))
    assert mod.count_flat_cells(flat) == 260


@pytest.mark.parametrize(("where", "name", "kind"), _TABLES)
def test_bom_table_is_counted_so_a_shrink_is_refused(env, where, name, kind,
                                                     capsys):
    path = env[where] / name
    path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
    make = _flat_payload if kind == "flat" else _hz_payload
    env[kind] = lambda c, m: make(c, m, keep=60)
    before = _snapshot(env)
    mod = _load(env)
    rc = _code(lambda: _run(mod))
    assert _snapshot(env) == before
    assert rc == mod.EXIT_SHRINK
    err = capsys.readouterr().err
    assert name in err
    assert "120" in err
    assert ("260" if kind == "flat" else "240") in err


# --------------------------------------------------------------------------- #
# S144-T-1379 - every table is generated and checked before ANY is written
# --------------------------------------------------------------------------- #
def test_late_table_failure_leaves_the_flat_table_untouched(env):
    env["b2"] = lambda c, m: _hz_payload(c, m, empty=True)
    before = _snapshot(env)
    mod = _load(env)
    rc = _code(lambda: _run(mod))
    assert _snapshot(env) == before
    assert rc == mod.EXIT_EMPTY_TABLE


def test_generator_exception_writes_nothing(env):
    def boom(c, m):
        raise RuntimeError("engine fell over")
    env["b2"] = boom
    before = _snapshot(env)
    mod = _load(env)
    rc = _code(lambda: _run(mod))
    assert _snapshot(env) == before
    assert rc == "raised RuntimeError"


def test_write_failure_midway_is_reported_not_raised(env, monkeypatch, capsys):
    seen = []

    def flaky(payload, path):
        seen.append(Path(path).name)
        raise PermissionError("locked")

    monkeypatch.setattr(bop, "atomic_write", flaky)
    monkeypatch.setattr(bov, "atomic_write",
                        lambda payload, path: seen.append(Path(path).name))
    mod = _load(env)
    rc = _code(lambda: _run(mod))
    assert rc == mod.EXIT_WRITE_FAILED
    err = capsys.readouterr().err
    assert "build_orders_arena.json" in err
    assert "PermissionError" in err
    assert "flat" in err  # the table already written is named
    # the write after the failure is not attempted
    assert "build_order_variants_arena.json" not in seen


# --------------------------------------------------------------------------- #
# S144-T-1380 - both roster inputs are validated, never a traceback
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
        (json.dumps({"build_orders": {f"C{i}": {} for i in range(10)}}).encode(),
         "only 10 champions"),
        (json.dumps({"build_orders": {" ": {}, **{f"C{i}": {} for i in range(120)}}}).encode(),
         "blank champion name"),
        (b"[" * 100000 + b"]" * 100000, "not valid JSON"),
    ],
)
def test_bad_hz_roster_table_refuses_cleanly(env, raw, needle, capsys):
    roster = env["out"] / "build_orders_sr.json"
    if raw is None:
        roster.unlink()
    else:
        roster.write_bytes(raw)
    before = _snapshot(env)
    mod = _load(env)
    rc = _code(lambda: _run(mod))
    assert _snapshot(env) == before
    assert rc == mod.EXIT_NO_ROSTER
    assert needle in capsys.readouterr().err
    assert env["calls"] == []  # engine never probed, nothing generated


@pytest.mark.parametrize(
    "exc",
    [bop.RosterUnavailableError("registry yielded no champions"),
     FileNotFoundError("ddragon_champions.json"),
     json.JSONDecodeError("Expecting value", "x", 0),
     UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte"),
     RecursionError("maximum recursion depth exceeded")],
    ids=["roster-unavailable", "missing", "not-json", "not-utf8", "over-nested"],
)
def test_bad_flat_roster_refuses_cleanly(env, exc, capsys):
    def raise_it():
        raise exc
    env["flat_roster"] = raise_it
    before = _snapshot(env)
    mod = _load(env)
    rc = _code(lambda: _run(mod))
    assert _snapshot(env) == before
    assert rc == mod.EXIT_NO_ROSTER
    assert "flat roster" in capsys.readouterr().err
    assert "engine_up" not in env["calls"]
    assert not [c for c in env["calls"] if isinstance(c, tuple)]


def test_seed_sized_flat_roster_is_refused(env, capsys):
    env["flat_roster"] = lambda: ["Annie", "Ahri"]
    before = _snapshot(env)
    mod = _load(env)
    rc = _code(lambda: _run(mod))
    assert _snapshot(env) == before
    assert rc == mod.EXIT_NO_ROSTER
    assert "only 2 champions" in capsys.readouterr().err


# --------------------------------------------------------------------------- #
# Happy path, S144-T-1381 (doc + summary truth), S144-T-1382 (dry run)
# --------------------------------------------------------------------------- #
def test_happy_path_writes_the_three_arena_tables_only(env, capsys):
    untouched = {n: (env["out"] / n).read_bytes() for n in _UNTOUCHED}
    mod = _load(env)
    assert mod.main([]) == mod.EXIT_OK
    out = capsys.readouterr().out
    for name in _HZ_NAMES:
        payload = json.loads((env["out"] / name).read_text("utf-8"))
        assert sorted(payload["build_orders"]) == sorted(_ROSTER)
        assert payload["mode"] == "arena"
    flat = json.loads((env["flat_dir"] / "build_orders_arena.json").read_text("utf-8"))
    assert sorted(flat["build_orders"]) == sorted(_FLAT_ROSTER)
    assert {n: (env["out"] / n).read_bytes() for n in _UNTOUCHED} == untouched
    gens = [c for c in env["calls"] if isinstance(c, tuple)]
    assert gens == [("flat", "arena"), ("b1", "ARENA"), ("b2", "ARENA")]
    assert env["calls"].index("engine_up") < env["calls"].index(gens[0])
    # HZ-B2 summary reports its non-empty orders, not a champion count
    assert "HZ-B2 120ch/240cells" in out
    assert "flat 130ch/260cells" in out
    assert "Arena regen complete" in out


def test_dry_run_generates_but_writes_nothing(env, capsys):
    before = _snapshot(env)
    mod = _load(env)
    assert mod.main(["--dry-run"]) == mod.EXIT_OK
    assert _snapshot(env) == before
    assert len([c for c in env["calls"] if isinstance(c, tuple)]) == 3
    assert "dry run" in capsys.readouterr().out


def test_dry_run_still_reports_a_refusal(env):
    env["flat"] = lambda c, m: _flat_payload(c, m, empty=True)
    mod = _load(env)
    assert mod.main(["--dry-run"]) == mod.EXIT_EMPTY_TABLE


def test_patch_is_resolved_at_run_time(env, monkeypatch):
    mod = _load(env)
    other = env["out"].parent / "8.8.8"
    other.mkdir()
    (other / "build_orders_sr.json").write_bytes(
        (env["out"] / "build_orders_sr.json").read_bytes()
    )
    monkeypatch.setattr(bop, "resolve_patch", lambda: "8.8.8")
    assert mod.main([]) == mod.EXIT_OK
    assert sorted(p.name for p in other.iterdir()) == sorted(
        ("build_orders_sr.json",) + _HZ_NAMES)
    assert (env["ds_dir"] / "8.8.8" / "build_orders_arena.json").is_file()


def test_count_flat_cells_tolerates_junk():
    mod = _load()
    assert mod.count_flat_cells(None) == 0
    assert mod.count_flat_cells({"build_orders": []}) == 0
    assert mod.count_flat_cells({"build_orders": {"A": None, "B": [1]}}) == 0
    assert mod.count_flat_cells(
        {"build_orders": {"A": {"x": None, "y": "1", "z": ["1"], "w": []}}}
    ) == 1


def test_docstring_names_the_live_ds_port_not_the_retired_one():
    src = _SCRIPT.read_text(encoding="utf-8")
    assert "8893" not in src
    assert "8860" in src
    assert 'get("variants")' not in src


def test_exit_codes_are_distinct_and_nonzero():
    mod = _load()
    codes = [mod.EXIT_NO_ROSTER, mod.EXIT_EMPTY_TABLE, mod.EXIT_ENGINE_DOWN,
             mod.EXIT_SHRINK, mod.EXIT_WRITE_FAILED]
    assert len(set(codes)) == len(codes)
    assert all(c not in (0, 1, 2) for c in codes)  # 2 = argparse usage error
