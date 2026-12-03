"""Lane-8 true-audit regressions for tools/gated_g232_layout_diff.py (s144 t535).

Each test pins one audited weakness of the G2-32 overlay drag-persist reader:
the sanitizer mirror (non-finite numbers, Math.round, a junk BEFORE snap), the
clamp lower bound per axis, a dropped-coordinate entry read as a move, an empty
registry read as "nothing moved", path-free error output, the --width / --height
pair, deep JSON nesting and an empty --state.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools import gated_g232_layout_diff as g232

REG = {"w-build": "league", "w-call": "league", "w-tft-hud": "tft", "w-launcher": "*"}


def _state(layout: dict) -> dict:
    return {"overlay": {"widgetLayout": layout}}


def _write_text(p: Path, text: str) -> Path:
    p.write_text(text, encoding="utf-8", newline="\n")
    return p


def _write(p: Path, obj) -> Path:
    return _write_text(p, json.dumps(obj))


# ---- F1: non-finite numbers are dropped like Number.isFinite drops them ------

@pytest.mark.parametrize("token", ["NaN", "Infinity", "-Infinity", "1e400", "9" * 400])
def test_non_finite_coordinate_is_dropped_not_crashing(token):
    entry = '{"x": ' + token + ', "y": 5, "scale": ' + token + "}"
    raw = '{"overlay": {"widgetLayout": {"w-build": ' + entry + "}}}"
    st = json.loads(raw)
    assert g232.layout_from_state(st) == {"w-build": {"y": 5}}


def test_snap_on_nan_state_exits_ok_with_strict_json(tmp_path, capsys):
    st = _write_text(tmp_path / "state.json",
                     '{"overlay": {"widgetLayout": {"w-build": {"x": NaN, "y": 3, '
                     '"scale": Infinity}}}}')
    assert g232.main(["snap", "--state", str(st)]) == 0
    out = capsys.readouterr().out
    snap = json.loads(out, parse_constant=lambda c: pytest.fail(f"non-strict {c}"))
    assert snap["widgetLayout"] == {"w-build": {"y": 3}}


def test_diff_on_infinite_state_does_not_traceback(tmp_path, capsys):
    before = _write(tmp_path / "before.json", {"widgetLayout": {"w-build": {"x": 1, "y": 2}}})
    st = _write_text(tmp_path / "state.json",
                     '{"overlay": {"widgetLayout": {"w-build": {"x": 1e400, "y": 2}}}}')
    rc = g232.main(["diff", str(before), "--state", str(st), "--json"])
    out = json.loads(capsys.readouterr().out)
    row = next(r for r in out["rows"] if r["id"] == "w-build")
    assert rc == 0 and row["tags"] == ["MOVED"] and row["after"] == [None, 2]


# ---- F2: Math.round is half-up, not Python's half-even ---------------------------

@pytest.mark.parametrize("v,want", [(2.5, 3), (0.5, 1), (-2.5, -2), (-0.5, 0), (1.4, 1),
                                    (0.49999999999999994, 0), (-1.6, -2), (7, 7)])
def test_round_mirrors_math_round(v, want):
    got = g232.layout_from_state(_state({"w-build": {"x": v, "y": 0}}))["w-build"]["x"]
    assert got == want and isinstance(got, int)


# ---- F3: a BEFORE snap goes through the same sanitizer --------------------------

def test_junk_before_entry_does_not_traceback(tmp_path, capsys):
    before = _write(tmp_path / "before.json",
                    {"widgetLayout": {"w-build": "junk", "w-call": [1, 2]}})
    st = _write(tmp_path / "state.json", _state({"w-build": {"x": 5, "y": 6}}))
    assert g232.main(["diff", str(before), "--state", str(st), "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["moved"] == ["w-build"]


def test_string_coordinate_in_before_is_not_a_phantom_move():
    b = g232.sanitize_layout({"w-build": {"x": "70", "y": 470}})
    assert b == {"w-build": {"y": 470}}
    res = g232.diff({"w-build": {"x": 70, "y": 470}},
                    g232.sanitize_layout({"w-build": {"x": 70.0, "y": 470}}), REG, "league")
    assert res["verdict"] == "NO_EVIDENCE"


def test_sanitize_layout_refuses_non_dict():
    assert g232.sanitize_layout(None) == {}
    assert g232.sanitize_layout([{"x": 1}]) == {}


# ---- F4: the lower bound binds each axis on its own -----------------------------

def test_negative_x_with_no_y_is_a_breach():
    assert g232.clamp_problem({"x": -5}, None, None) == "below 0"
    assert g232.clamp_problem({"y": -1}, None, None) == "below 0"
    assert g232.clamp_problem({"x": 1900}, 1920, 1080) == "past 1920x1080 minus 48"
    assert g232.clamp_problem({"y": 5}, 1920, 1080) is None


# ---- F9: losing both coordinates is not a drop ----------------------------------

def test_dropped_coordinates_are_not_moved():
    tags = g232.classify({"x": 1, "y": 2}, {"hidden": True})
    assert "MOVED" not in tags and "COORDS_DROPPED" in tags
    res = g232.diff({"w-build": {"x": 1, "y": 2}}, {"w-build": {"hidden": True}}, REG, "league")
    assert res["verdict"] == "NO_EVIDENCE" and res["moved"] == []


# ---- F6: an empty registry is unreadable input, not "nothing moved" -------------

def test_empty_registry_exits_bad_input(tmp_path, capsys, monkeypatch):
    js = _write_text(tmp_path / "overlay_layout.js", "const WIDGETS = [];\n")
    monkeypatch.setattr(g232, "LAYOUT_JS", js)
    before = _write(tmp_path / "before.json", {"widgetLayout": {}})
    st = _write(tmp_path / "state.json", _state({"w-build": {"x": 5, "y": 6}}))
    assert g232.main(["diff", str(before), "--state", str(st)]) == 2
    assert "registry" in capsys.readouterr().err


# ---- F5: error output names no path ---------------------------------------------

def test_diff_errors_print_no_path(tmp_path, capsys):
    secret_dir = tmp_path / "SECRETUSERNAME"
    secret_dir.mkdir()
    missing = secret_dir / "nope.json"
    st = _write(secret_dir / "state.json", _state({}))
    assert g232.main(["diff", str(missing), "--state", str(st)]) == 2
    err = capsys.readouterr().err
    assert "SECRETUSERNAME" not in err and "BEFORE" in err
    before = _write(secret_dir / "before.json", {"widgetLayout": {}})
    assert g232.main(["diff", str(before), "--state", str(secret_dir / "gone.json")]) == 2
    err = capsys.readouterr().err
    assert "SECRETUSERNAME" not in err and "state" in err


# ---- F7: --width / --height are a positive pair ---------------------------------

@pytest.mark.parametrize("extra", [["--width", "1920"], ["--height", "1080"],
                                   ["--width", "0", "--height", "1080"],
                                   ["--width", "1920", "--height", "-5"]])
def test_bad_dims_exit_bad_input(tmp_path, extra, capsys):
    before = _write(tmp_path / "before.json", {"widgetLayout": {}})
    st = _write(tmp_path / "state.json", _state({}))
    with pytest.raises(SystemExit) as ei:
        g232.main(["diff", str(before), "--state", str(st), *extra])
    assert ei.value.code == 2
    capsys.readouterr()


# ---- F8: deep nesting is unreadable input, not a traceback ----------------------

def test_deeply_nested_json_exits_bad_input(tmp_path, capsys):
    deep = _write_text(tmp_path / "deep.json", "[" * 200000 + "]" * 200000)
    assert g232.main(["snap", "--state", str(deep)]) == 2
    st = _write(tmp_path / "state.json", _state({}))
    assert g232.main(["diff", str(deep), "--state", str(st)]) == 2
    capsys.readouterr()


# ---- F10: an explicit empty --state is refused, not silently defaulted ----------

def test_empty_state_arg_is_refused(tmp_path, monkeypatch, capsys):
    appdata = tmp_path / "appdata"
    real = appdata / g232.FALLBACK_PRODUCT / g232.STATE_NAME
    real.parent.mkdir(parents=True)
    _write(real, _state({"w-build": {"x": 5, "y": 6}}))
    monkeypatch.setenv("APPDATA", str(appdata))
    monkeypatch.setattr(g232, "SHELL_PKG", tmp_path / "absent.json")
    assert g232.main(["snap", "--state", ""]) == 2
    capsys.readouterr()


# ---- F11: a non-string BEFORE stamp is not echoed (NaN would break strict JSON) --

def test_before_stamp_echoed_only_when_string(tmp_path, capsys):
    st = _write(tmp_path / "state.json", _state({}))
    before = _write_text(tmp_path / "before.json",
                         '{"widgetLayout": {}, "state_mtime": NaN}')
    assert g232.main(["diff", str(before), "--state", str(st), "--json"]) == 4
    out = json.loads(capsys.readouterr().out,
                     parse_constant=lambda c: pytest.fail(f"non-strict {c}"))
    assert out["before_state_mtime"] is None
    before2 = _write(tmp_path / "b2.json", {"widgetLayout": {}, "state_mtime": "t0"})
    g232.main(["diff", str(before2), "--state", str(st), "--json"])
    assert json.loads(capsys.readouterr().out)["before_state_mtime"] == "t0"
