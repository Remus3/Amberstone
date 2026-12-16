"""True-audit regressions for tools/ocr_shadow_report.py (s144 lane 8).

Each test names the finding it pins:

- S144-T-1236: a row with no Sonnet value (sonnet_val None) has nothing to
  compare OCR against, yet it was counted as a sample and an OCR mismatch.
  The live log carried 12464 such rows of 19360 (Sonnet outages logged before
  core/vision_routing.py stopped writing them), which pinned every field
  below the flip gate. Such rows are now reported as ``no_sonnet`` and never
  enter samples, matches or the gate.
- S144-T-2325: one non-UTF-8 byte anywhere in the log made read_text raise
  UnicodeDecodeError and the "fail-soft" report died with a traceback.
- S144-T-2326: a deeply nested line raised RecursionError out of json.loads,
  and one huge line was read whole into memory; both are now skipped.
- S144-T-2327: --gate nan crashed the report (round(nan)), --gate inf raised
  OverflowError, a negative gate made every sampled field ELIGIBLE and
  --min-samples 0 let a field with zero samples clear the gate.
- S144-T-2328: the gate compared the rate AFTER rounding to 4 places, so
  22499 / 25000 (0.89996) read as 0.9 and cleared a 0.90 gate; the reason
  text could also read "below gate (90% < 90%)".
- S144-T-2329: a field name from the log was printed raw, so an ESC sequence
  reached the terminal and a non-ASCII name could crash a cp1252 console.
- S144-T-2330: summarize_fields re-scanned every record once per field, so a
  log with many distinct junk field names cost fields x rows.
"""
from __future__ import annotations

import json
import math

import pytest

from tools import ocr_shadow_report as rep


def _row(field, ocr_val, sonnet_val, match=None):
    if match is None:
        match = ocr_val is not None and ocr_val == sonnet_val
    return {"ts": 1.0, "field": field, "ocr_val": ocr_val,
            "sonnet_val": sonnet_val, "match": match}


def _write(path, records):
    path.write_bytes(("\n".join(json.dumps(r) for r in records) + "\n").encode("ascii"))


# ---- S144-T-1236: no Sonnet value -> not a sample ----


def test_rows_without_a_sonnet_value_are_not_samples():
    rows = [_row("gold", 100 + i, 100 + i) for i in range(10)]
    rows += [_row("gold", 100 + i, None) for i in range(30)]
    g = rep.summarize_fields(rows, gate=0.90, min_samples=10)["gold"]
    assert g["samples"] == 10
    assert g["rows"] == 40
    assert g["no_sonnet"] == 30
    assert g["matches"] == 10
    assert g["match_rate"] == 1.0
    assert g["ocr_present"] == 10
    assert g["present_rate"] == 1.0
    assert g["flip_eligible"] is True


def test_a_logged_match_without_a_sonnet_value_is_not_counted():
    # A hand-edited / legacy row that claims match True with no Sonnet value.
    rows = [_row("level", 5, None, match=True)]
    lv = rep.summarize_fields(rows, gate=0.5, min_samples=1)["level"]
    assert lv["samples"] == 0
    assert lv["matches"] == 0
    assert lv["no_sonnet"] == 1
    assert lv["flip_eligible"] is False


def test_a_logged_match_with_no_ocr_value_is_not_a_match():
    # matches never exceed ocr_present, whatever a hand-edited flag claims.
    g = rep.summarize_fields([_row("cs", None, 40, match=True)], gate=0.5, min_samples=1)["cs"]
    assert g["samples"] == 1
    assert g["ocr_present"] == 0
    assert g["matches"] == 0
    assert g["flip_eligible"] is False


def test_hint_names_a_log_with_no_comparable_rows(tmp_path):
    p = tmp_path / "s.jsonl"
    _write(p, [_row("gold", 1, None), _row("cs", 2, None)])
    r = rep.build_report(p, gate=0.9, min_samples=1)
    assert r["total"] == 2
    assert r["comparable"] == 0
    hint = r["flip_ready_hint"].lower()
    assert "no sonnet value" in hint
    assert "not a flip authorization" in hint


def test_schema_is_bumped_for_the_new_sample_meaning(tmp_path):
    r = rep.build_report(tmp_path / "none.jsonl")
    assert r["schema"] == "ocr_shadow_report/v2"


# ---- S144-T-2325: a non-UTF-8 byte never kills the report ----


def test_non_utf8_line_is_skipped_not_raised(tmp_path):
    p = tmp_path / "s.jsonl"
    good = json.dumps(_row("gold", 1, 1)).encode("ascii")
    bad = b'{"field": "g\xffold", "ocr_val": 1, "sonnet_val": 1}'
    p.write_bytes(good + b"\n" + bad + b"\n\xfe\xff junk\n" + good + b"\n")
    out = rep.load_jsonl(p)
    assert [r["field"] for r in out] == ["gold", "gold"]


def test_a_bom_led_first_line_is_read(tmp_path):
    # A log saved by an editor that adds a UTF-8 BOM keeps its first row.
    p = tmp_path / "s.jsonl"
    p.write_bytes(b"\xef\xbb\xbf" + json.dumps(_row("gold", 1, 1)).encode("ascii") + b"\n")
    assert [r["field"] for r in rep.load_jsonl(p)] == ["gold"]


def test_main_survives_a_non_utf8_log(tmp_path, capsys):
    p = tmp_path / "s.jsonl"
    p.write_bytes(b"\xff\n" + json.dumps(_row("gold", 3, 3)).encode("ascii") + b"\n")
    assert rep.main(["--path", str(p), "--json", "--min-samples", "1"]) == 0
    assert json.loads(capsys.readouterr().out)["total"] == 1


# ---- S144-T-2326: nested and oversized lines ----


def test_deeply_nested_line_is_skipped(tmp_path):
    p = tmp_path / "s.jsonl"
    deep = b"[" * 20000 + b"]" * 20000  # under MAX_LINE_BYTES, so json.loads sees it
    assert len(deep) < rep.MAX_LINE_BYTES
    p.write_bytes(deep + b"\n" + json.dumps(_row("cs", 1, 1)).encode("ascii") + b"\n")
    assert [r["field"] for r in rep.load_jsonl(p)] == ["cs"]


def test_oversized_line_is_skipped_and_later_rows_kept(tmp_path):
    p = tmp_path / "s.jsonl"
    huge = dict(_row("gold", 1, 1), pad="x" * (rep.MAX_LINE_BYTES + 10))
    p.write_bytes(
        json.dumps(huge).encode("ascii") + b"\n"
        + json.dumps(_row("kda", "1/0/0", "1/0/0")).encode("ascii") + b"\n"
    )
    assert [r["field"] for r in rep.load_jsonl(p)] == ["kda"]


def test_oversized_line_tail_is_never_read_as_a_row(tmp_path):
    # The first MAX_LINE_BYTES + 1 bytes are junk; the rest of the SAME line
    # happens to be a row-shaped object. The whole line is one oversized line,
    # so no row may come out of it.
    p = tmp_path / "s.jsonl"
    tail = json.dumps(_row("gold", 1, 1)).encode("ascii")
    p.write_bytes(b"x" * (rep.MAX_LINE_BYTES + 1) + tail + b"\n")
    assert rep.load_jsonl(p) == []


def test_last_line_without_newline_is_read(tmp_path):
    p = tmp_path / "s.jsonl"
    p.write_bytes(json.dumps(_row("gold", 1, 1)).encode("ascii"))
    assert len(rep.load_jsonl(p)) == 1


def test_directory_path_is_fail_soft(tmp_path):
    assert rep.load_jsonl(tmp_path) == []


# ---- S144-T-2327: gate and min-samples are validated ----


@pytest.mark.parametrize("gate", ["nan", "inf", "-inf", "-0.5", "1.5", "x"])
def test_main_refuses_a_gate_outside_0_to_1(tmp_path, gate, capsys):
    with pytest.raises(SystemExit) as exc:
        rep.main(["--path", str(tmp_path / "n.jsonl"), "--gate", gate])
    assert exc.value.code == 2
    assert "--gate" in capsys.readouterr().err


@pytest.mark.parametrize("n", ["0", "-3", "1.5", "x"])
def test_main_refuses_min_samples_below_one(tmp_path, n, capsys):
    with pytest.raises(SystemExit) as exc:
        rep.main(["--path", str(tmp_path / "n.jsonl"), "--min-samples", n])
    assert exc.value.code == 2
    assert "--min-samples" in capsys.readouterr().err


@pytest.mark.parametrize("gate", [math.nan, math.inf, -0.1, 1.01, True, "0.9", None])
def test_library_refuses_a_bad_gate(gate):
    with pytest.raises(ValueError, match="gate must be a number"):
        rep.summarize_fields([], gate=gate, min_samples=1)


@pytest.mark.parametrize("n", [0, -1, 1.0, True, "5", None])
def test_library_refuses_bad_min_samples(n):
    with pytest.raises(ValueError, match="min_samples must be an integer"):
        rep.summarize_fields([], gate=0.9, min_samples=n)


def test_build_report_validates_before_reading(tmp_path):
    with pytest.raises(ValueError, match="gate must be a number"):
        rep.build_report(tmp_path / "n.jsonl", gate=math.nan)


def test_gate_bounds_are_inclusive():
    rows = [_row("gold", 1, 1), _row("gold", 1, 2)]
    out = rep.summarize_fields(rows, gate=0.0, min_samples=1)
    assert out["gold"]["flip_eligible"] is True
    # A seeded field with zero samples never clears even a zero gate.
    assert out["cs"]["flip_eligible"] is False
    out = rep.summarize_fields([_row("gold", 1, 1)], gate=1.0, min_samples=1)
    assert out["gold"]["flip_eligible"] is True


# ---- S144-T-2328: gate on the exact rate, honest reason text ----


def test_rate_just_below_the_gate_is_not_rounded_over_it():
    rows = [_row("gold", 1, 1)] * 22499 + [_row("gold", 1, 2)] * 2501
    g = rep.summarize_fields(rows, gate=0.90, min_samples=1)["gold"]
    assert g["flip_eligible"] is False
    assert "below gate" in g["reason"]
    assert "90% < 90%" not in g["reason"]
    assert g["match_rate"] == 0.9  # the displayed rate is still rounded


def test_rate_exactly_at_the_gate_clears_it():
    rows = [_row("gold", 1, 1)] * 9 + [_row("gold", 1, 2)]
    g = rep.summarize_fields(rows, gate=0.90, min_samples=1)["gold"]
    assert g["flip_eligible"] is True


# ---- S144-T-2329: field names are escaped in the human output ----


def test_human_output_escapes_field_names(tmp_path, capsys):
    p = tmp_path / "s.jsonl"
    _write(p, [_row("\x1b[2Jevil", 1, 1), _row("caf\u00e9", 1, 1)])
    assert rep.main(["--path", str(p), "--min-samples", "1"]) == 0
    out = capsys.readouterr().out
    assert "\x1b" not in out
    assert out.isascii()
    assert "evil" in out
    assert "caf" in out


def test_json_output_keeps_the_real_field_name(tmp_path, capsys):
    p = tmp_path / "s.jsonl"
    _write(p, [_row("caf\u00e9", 1, 1)])
    assert rep.main(["--path", str(p), "--json", "--min-samples", "1"]) == 0
    out = capsys.readouterr().out
    assert out.isascii()
    assert "caf\u00e9" in json.loads(out)["fields"]


# ---- S144-T-2330: one pass over the records ----


class _CountingRow(dict):
    field_reads = 0

    def get(self, key, default=None):
        if key == "field":
            type(self).field_reads += 1
        return super().get(key, default)


def test_summarize_fields_reads_each_row_field_a_bounded_number_of_times():
    _CountingRow.field_reads = 0
    rows = [_CountingRow(_row(f"junk_{i}", 1, 1)) for i in range(300)]
    out = rep.summarize_fields(rows, gate=0.9, min_samples=1)
    assert len(out) == 300 + len(rep.KNOWN_FIELDS)
    assert _CountingRow.field_reads <= 2 * len(rows)


def test_non_string_field_rows_are_counted_in_total_only(tmp_path):
    p = tmp_path / "s.jsonl"
    _write(p, [{"field": 7, "ocr_val": 1, "sonnet_val": 1}, _row("gold", 1, 1)])
    r = rep.build_report(p, gate=0.9, min_samples=1)
    assert r["total"] == 2
    assert r["comparable"] == 1
    assert set(r["fields"]) == set(rep.KNOWN_FIELDS)
