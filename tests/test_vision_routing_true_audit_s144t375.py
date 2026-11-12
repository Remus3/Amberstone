"""True-audit s144t375: core/vision_routing.py hardening (S144-T-1228..1234).

read_or_escalate sits on the live tiered vision path of every mode coach
(modes/shared_vision.GameVisionReader.read_tiered). Each test below pins one
weakness the audit found; each was red on the pre-audit file.

- S144-T-1228: a FAILED escalation (escalate_fn raised, returned None, a
  non-dict or an empty dict) wrote one data/ocr_shadow.jsonl row per shadow
  field with sonnet_val None and match False, so tools/ocr_shadow_report.py
  counted a Sonnet outage (budget cap, relay down, parse failure) as OCR
  mismatches and the flip gate could never clear. No row is written now.
- S144-T-1229: a non-dict escalation answer (the direct reader path returns
  json.loads(raw), which can be a list, str or number) raised AttributeError
  out of read_or_escalate and lost the OCR fields read that tick; a non-dict
  OCR result did the same. Both now read as "no answer".
- S144-T-1230: a validator that raised propagated out of read_or_escalate;
  the field is now a miss (escalated), never a crash.
- S144-T-1231: fields / shadow_fields given as a bare str were read one
  character at a time, non-str and duplicate entries reached the OCR pass and
  escalate_fn, and a shadow field outside fields logged rows for a field
  nobody requested. Both are normalised.
- S144-T-1232: escalate_fn received the live `missing` list, so a callee that
  mutated it changed the merge scope; an answer key that is not a str raised
  TypeError out of the sorted() calls on the drop path. A copy is passed and
  non-str keys are dropped.
- S144-T-1233: one value json.dumps cannot encode lost EVERY shadow row of
  that call, and a NaN / inf value was written as non-strict JSON (NaN /
  Infinity); a raising == lost the rows too. Values now fall back to str.
- S144-T-1234: the default int validators (gold, level, hp, mana, round)
  accepted a bool (True is an int); they no longer do.
"""
from __future__ import annotations

import json
import math
import sys
import types

import pytest

from core import vision_routing


def _install_fake_tesseract(monkeypatch, ocr_result):
    """Inject a core.vision_tesseract stub; read_or_escalate imports it
    inside the function, so the sys.modules entry is used at call time."""
    mod = types.ModuleType("core.vision_tesseract")
    seen = {}

    def read_fast_fields(img_b64, fields=None, parallel=False):
        seen["fields"] = list(fields) if fields is not None else None
        if isinstance(ocr_result, dict):
            return dict(ocr_result)
        return ocr_result

    mod.read_fast_fields = read_fast_fields
    monkeypatch.setitem(sys.modules, "core.vision_tesseract", mod)
    return seen


def _redirect_logs(monkeypatch, tmp_path):
    ocr = tmp_path / "ocr_shadow.jsonl"
    merge = tmp_path / "vision_merge_shadow.jsonl"
    monkeypatch.setenv("RC_OCR_SHADOW_PATH", str(ocr))
    monkeypatch.setenv("RC_VISION_MERGE_SHADOW_PATH", str(merge))
    monkeypatch.delenv("RC_VISION_MERGE_STRICT", raising=False)
    return ocr, merge


def _rows(path):
    if not path.exists():
        return []
    return [json.loads(ln) for ln in path.read_bytes().decode("ascii").split("\n")
            if ln.strip()]


def _strict_rows(path):
    """Parse every row with a strict JSON reader (NaN / Infinity refused)."""
    def _refuse(token):
        raise ValueError("non-strict JSON token " + token)
    return [json.loads(ln, parse_constant=_refuse)
            for ln in path.read_bytes().decode("ascii").split("\n")
            if ln.strip()]


# -- S144-T-1228: a failed escalation is not an OCR-vs-Sonnet observation ---

def _boom(img_b64, missing):
    raise RuntimeError("relay down")


@pytest.mark.parametrize(
    "escalate_fn",
    [
        _boom,
        lambda img, missing: None,
        lambda img, missing: {},
        lambda img, missing: ["gold", 1],
    ],
    ids=["raised", "none", "empty-dict", "list"],
)
def test_failed_escalation_writes_no_shadow_rows(monkeypatch, tmp_path, escalate_fn):
    ocr_log, _ = _redirect_logs(monkeypatch, tmp_path)
    _install_fake_tesseract(monkeypatch, {"gold": 100, "level": 5})

    out = vision_routing.read_or_escalate(
        "b64", fields=["gold", "level"], escalate_fn=escalate_fn,
        shadow_fields=["gold", "level"],
    )

    assert _rows(ocr_log) == []
    # Shadow fields stay non-consuming: no Sonnet value, no field.
    assert out is None


def test_answered_escalation_still_logs_a_row_per_shadow_field(monkeypatch, tmp_path):
    """Characterization: a real answer that lacks one shadow field still
    writes that field's row (sonnet_val None) - only a FAILED call is
    skipped."""
    ocr_log, _ = _redirect_logs(monkeypatch, tmp_path)
    _install_fake_tesseract(monkeypatch, {"gold": 100, "level": 5})

    vision_routing.read_or_escalate(
        "b64", fields=["gold", "level"],
        escalate_fn=lambda img, missing: {"gold": 100},
        shadow_fields=["gold", "level"],
    )

    rows = {r["field"]: r for r in _rows(ocr_log)}
    assert set(rows) == {"gold", "level"}
    assert rows["gold"]["match"] is True
    assert rows["level"]["sonnet_val"] is None
    assert rows["level"]["match"] is False


# -- S144-T-1229: a non-dict answer or OCR result never raises --------------

@pytest.mark.parametrize("answer", [["gold", 200], "gold", 7, 2.5, True],
                         ids=["list", "str", "int", "float", "bool"])
def test_non_dict_escalation_answer_keeps_the_ocr_fields(monkeypatch, tmp_path, answer):
    _redirect_logs(monkeypatch, tmp_path)
    _install_fake_tesseract(monkeypatch, {"level": 5})

    out = vision_routing.read_or_escalate(
        "b64", fields=["level", "gold"],
        escalate_fn=lambda img, missing: answer,
    )

    assert out == {"level": 5}


@pytest.mark.parametrize("ocr_result", [["gold"], "gold", 3],
                         ids=["list", "str", "int"])
def test_non_dict_ocr_result_reads_as_no_ocr(monkeypatch, tmp_path, ocr_result):
    _redirect_logs(monkeypatch, tmp_path)
    _install_fake_tesseract(monkeypatch, ocr_result)
    asked = {}

    def esc(img, missing):
        asked["missing"] = list(missing)
        return {"gold": 200}

    out = vision_routing.read_or_escalate("b64", fields=["gold"], escalate_fn=esc)

    assert asked["missing"] == ["gold"]
    assert out == {"gold": 200}


# -- S144-T-1230: a raising validator is a miss, never a crash ---------------

def test_raising_validator_escalates_the_field(monkeypatch, tmp_path):
    _redirect_logs(monkeypatch, tmp_path)
    _install_fake_tesseract(monkeypatch, {"tower": "full", "level": 5})
    asked = {}

    def esc(img, missing):
        asked["missing"] = list(missing)
        return {"tower": 80}

    validators = dict(vision_routing.DEFAULT_VALIDATORS)
    validators["tower"] = lambda v: 0 <= v <= 100  # TypeError on a str

    out = vision_routing.read_or_escalate(
        "b64", fields=["tower", "level"], escalate_fn=esc, validators=validators,
    )

    assert asked["missing"] == ["tower"]
    assert out == {"tower": 80, "level": 5}


def test_validator_with_raising_truthiness_is_a_miss(monkeypatch, tmp_path):
    _redirect_logs(monkeypatch, tmp_path)
    _install_fake_tesseract(monkeypatch, {"gold": 100})

    class Ambiguous:
        def __bool__(self):
            raise ValueError("ambiguous truth value")

    out = vision_routing.read_or_escalate(
        "b64", fields=["gold"], escalate_fn=None,
        validators={"gold": lambda v: Ambiguous()},
    )

    assert out is None


# -- S144-T-1231: fields / shadow_fields are normalised ----------------------

def test_bare_str_fields_is_one_field(monkeypatch, tmp_path):
    _redirect_logs(monkeypatch, tmp_path)
    seen = _install_fake_tesseract(monkeypatch, {"gold": 100})

    out = vision_routing.read_or_escalate("b64", fields="gold")

    assert seen["fields"] == ["gold"]
    assert out == {"gold": 100}


def test_fields_drop_non_str_empty_and_duplicates_in_order(monkeypatch, tmp_path):
    _redirect_logs(monkeypatch, tmp_path)
    seen = _install_fake_tesseract(monkeypatch, {})
    asked = {}

    def esc(img, missing):
        asked["missing"] = list(missing)
        return {"level": 6, "gold": 300}

    out = vision_routing.read_or_escalate(
        "b64", fields=["level", None, 3, "", "gold", "level", b"gold"],
        escalate_fn=esc,
    )

    assert seen["fields"] == ["level", "gold"]
    assert asked["missing"] == ["level", "gold"]
    assert out == {"level": 6, "gold": 300}


def test_fields_with_no_usable_name_is_empty_without_ocr(monkeypatch, tmp_path):
    _redirect_logs(monkeypatch, tmp_path)
    seen = _install_fake_tesseract(monkeypatch, {"gold": 1})

    assert vision_routing.read_or_escalate("b64", fields=[None, 3, ""]) == {}
    assert "fields" not in seen


def test_bare_str_shadow_fields_is_one_field(monkeypatch, tmp_path):
    ocr_log, _ = _redirect_logs(monkeypatch, tmp_path)
    _install_fake_tesseract(monkeypatch, {"gold": 100, "level": 5})
    asked = {}

    def esc(img, missing):
        asked["missing"] = list(missing)
        return {"gold": 100}

    out = vision_routing.read_or_escalate(
        "b64", fields=["gold", "level"], escalate_fn=esc, shadow_fields="gold",
    )

    assert asked["missing"] == ["gold"]
    assert [r["field"] for r in _rows(ocr_log)] == ["gold"]
    assert out == {"gold": 100, "level": 5}


def test_shadow_field_outside_fields_is_ignored(monkeypatch, tmp_path):
    ocr_log, _ = _redirect_logs(monkeypatch, tmp_path)
    _install_fake_tesseract(monkeypatch, {"level": 5})
    asked = {}

    def esc(img, missing):
        asked["missing"] = list(missing)
        return {"gold": 300}

    vision_routing.read_or_escalate(
        "b64", fields=["level", "gold"], escalate_fn=esc,
        shadow_fields=["gold", "cs"],
    )

    assert asked["missing"] == ["gold"]
    assert [r["field"] for r in _rows(ocr_log)] == ["gold"]


# -- S144-T-1232: the merge scope is the requested list, keys are str --------

def test_escalate_fn_mutating_missing_cannot_widen_the_strict_scope(monkeypatch, tmp_path):
    _redirect_logs(monkeypatch, tmp_path)
    monkeypatch.setenv("RC_VISION_MERGE_STRICT", "1")
    _install_fake_tesseract(monkeypatch, {"level": 5})

    def esc(img, missing):
        missing.append("shop_units")
        return {"gold": 300, "shop_units": ["x"]}

    out = vision_routing.read_or_escalate("b64", fields=["level", "gold"], escalate_fn=esc)

    assert out == {"level": 5, "gold": 300}


def test_non_str_answer_key_never_raises_and_never_merges(monkeypatch, tmp_path):
    _, merge_log = _redirect_logs(monkeypatch, tmp_path)
    _install_fake_tesseract(monkeypatch, {"level": 5})

    out = vision_routing.read_or_escalate(
        "b64", fields=["level", "gold"],
        escalate_fn=lambda img, missing: {"gold": 300, 7: "x", "board": 1},
    )

    assert out == {"level": 5, "gold": 300, "board": 1}
    rows = _rows(merge_log)
    assert len(rows) == 1
    assert rows[0]["dropped"] == {"board": 1}


# -- S144-T-1233: one bad value never loses the other rows -------------------

def test_unencodable_value_keeps_every_other_shadow_row(monkeypatch, tmp_path):
    ocr_log, _ = _redirect_logs(monkeypatch, tmp_path)
    _install_fake_tesseract(monkeypatch, {"gold": 100, "level": 5})

    vision_routing.read_or_escalate(
        "b64", fields=["gold", "level"],
        escalate_fn=lambda img, missing: {"gold": {1, 2}, "level": 5},
        shadow_fields=["gold", "level"],
    )

    rows = {r["field"]: r for r in _strict_rows(ocr_log)}
    assert set(rows) == {"gold", "level"}
    assert rows["level"]["match"] is True
    assert rows["gold"]["sonnet_val"] == str({1, 2})
    assert rows["gold"]["match"] is False


def test_non_finite_values_are_strict_json(monkeypatch, tmp_path):
    ocr_log, merge_log = _redirect_logs(monkeypatch, tmp_path)
    _install_fake_tesseract(monkeypatch, {"gold": 100})

    vision_routing.read_or_escalate(
        "b64", fields=["gold"],
        escalate_fn=lambda img, missing: {"gold": math.nan, "x": math.inf},
        shadow_fields=["gold"],
    )

    shadow = _strict_rows(ocr_log)
    assert [r["sonnet_val"] for r in shadow] == ["nan"]
    assert shadow[0]["match"] is False
    merge = _strict_rows(merge_log)
    assert merge[0]["dropped"] == {"x": "inf"}


def test_raising_equality_is_a_mismatch_and_keeps_the_rows(monkeypatch, tmp_path):
    ocr_log, _ = _redirect_logs(monkeypatch, tmp_path)

    class NoEq:
        def __eq__(self, other):
            raise ValueError("ambiguous")

        __hash__ = object.__hash__

        def __str__(self):
            return "noeq"

    _install_fake_tesseract(monkeypatch, {"gold": NoEq(), "level": 5})

    vision_routing.read_or_escalate(
        "b64", fields=["gold", "level"],
        escalate_fn=lambda img, missing: {"gold": 100, "level": 5},
        shadow_fields=["gold", "level"],
    )

    rows = {r["field"]: r for r in _strict_rows(ocr_log)}
    assert rows["gold"]["ocr_val"] == "noeq"
    assert rows["gold"]["match"] is False
    assert rows["level"]["match"] is True


def test_shadow_rows_keep_the_report_schema(monkeypatch, tmp_path):
    """tools/ocr_shadow_report.py reads exactly these five keys."""
    ocr_log, _ = _redirect_logs(monkeypatch, tmp_path)
    _install_fake_tesseract(monkeypatch, {"gold": 100})

    vision_routing.read_or_escalate(
        "b64", fields=["gold"], escalate_fn=lambda img, missing: {"gold": 100},
        shadow_fields=["gold"],
    )

    (row,) = _strict_rows(ocr_log)
    assert list(row) == ["ts", "field", "ocr_val", "sonnet_val", "match"]
    assert ocr_log.read_bytes().endswith(b"}\n")
    assert b"\r" not in ocr_log.read_bytes()


# -- S144-T-1234: a bool is not a count --------------------------------------

@pytest.mark.parametrize("field", ["gold", "level", "hp", "mana", "round"])
def test_default_int_validators_refuse_bool(field):
    check = vision_routing.DEFAULT_VALIDATORS[field]
    assert check(True) is False
    assert check(False) is False


@pytest.mark.parametrize(
    "field, good, bad",
    [("gold", 0, 100000), ("level", 18, 19), ("hp", 99999, -1),
     ("mana", 0, 100000), ("round", 7, 8)],
)
def test_default_int_validators_keep_their_ranges(field, good, bad):
    check = vision_routing.DEFAULT_VALIDATORS[field]
    assert check(good) is True
    assert check(bad) is False
    assert check(float(good)) is False


def test_ocr_bool_level_is_escalated(monkeypatch, tmp_path):
    _redirect_logs(monkeypatch, tmp_path)
    _install_fake_tesseract(monkeypatch, {"level": True})

    out = vision_routing.read_or_escalate(
        "b64", fields=["level"], escalate_fn=lambda img, missing: {"level": 6},
    )

    assert out == {"level": 6}
