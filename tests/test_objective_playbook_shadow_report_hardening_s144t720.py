"""True-audit hardening of tools/objective_playbook_shadow_report.py (S144-T-2909..2914).

Every test builds its log in tmp_path (the live log is gitignored). Each one is
red on the pre-audit file and names the row it pins.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import tools.objective_playbook_shadow_report as rpt

_TOOL = Path(rpt.__file__)


def _rec(line="Late drake: group five, take it", native="Take drake now", **kw):
    rec = {
        "mode": "sr",
        "my_champion": "Caitlyn",
        "game_time_s": 1200.0,
        "phase": "late",
        "lead_state": "ahead",
        "playbook_line": line,
        "native_objective": native,
        "engine_version": "1.149.0",
    }
    rec.update(kw)
    return rec


def _line(rec) -> bytes:
    return (json.dumps(rec) + "\n").encode("ascii")


def _write_bytes(tmp_path: Path, data: bytes) -> Path:
    p = tmp_path / "objective_playbook_shadow.jsonl"
    p.write_bytes(data)
    return p


def _write(tmp_path: Path, records) -> Path:
    return _write_bytes(tmp_path, b"".join(_line(r) for r in records))


# S144-T-2909: one bad line never aborts the whole read -----------------------
def test_non_utf8_line_is_skipped_not_raised(tmp_path):
    p = _write_bytes(tmp_path, _line(_rec()) + b'{"x": "\xff"}\n' + _line(_rec()))
    assert len(rpt.load_jsonl(p)) == 2
    report = rpt.build_report(p)
    assert report["coverage"]["total"] == 2
    assert report["coverage"]["skipped_lines"] == 1


def test_deeply_nested_line_is_skipped_not_raised(tmp_path):
    deep = b"[" * 200000 + b"\n"
    p = _write_bytes(tmp_path, _line(_rec()) + deep + _line(_rec()))
    assert len(rpt.load_jsonl(p)) == 2
    assert rpt.build_report(p)["coverage"]["skipped_lines"] == 1


def test_unicode_line_separator_inside_a_string_does_not_split_the_row(tmp_path):
    rec = _rec(native="Take drake" + chr(0x2028) + "now")
    data = (json.dumps(rec, ensure_ascii=False) + "\n").encode("utf-8")
    p = _write_bytes(tmp_path, data)
    rows = rpt.load_jsonl(p)
    assert len(rows) == 1
    assert rows[0]["native_objective"] == rec["native_objective"]


def test_bom_and_crlf_lines_are_read(tmp_path):
    data = b"\xef\xbb\xbf" + json.dumps(_rec()).encode() + b"\r\n" + _line(_rec())
    p = _write_bytes(tmp_path, data)
    assert len(rpt.load_jsonl(p)) == 2
    assert rpt.build_report(p)["coverage"]["skipped_lines"] == 0


def test_non_dict_and_malformed_lines_are_counted_as_skipped(tmp_path):
    data = _line(_rec()) + b"[1, 2]\n" + b"{ not json\n" + b"\n" + b"   \n"
    report = rpt.build_report(_write_bytes(tmp_path, data))
    assert report["coverage"]["total"] == 1
    # Blank lines are not damage; the list and the broken object are.
    assert report["coverage"]["skipped_lines"] == 2


def test_directory_path_is_fail_soft(tmp_path):
    report = rpt.build_report(tmp_path)
    assert report["coverage"]["total"] == 0
    assert report["coverage"]["skipped_lines"] == 0


# S144-T-2910: a constant predictor never reads REVIEW --------------------------
def _pair(det_word: str, nat_word: str):
    return _rec(line=f"Take {det_word} now", native=f"Play {nat_word} next")


def test_constant_det_predictor_is_held_against_the_native_majority(tmp_path):
    # det always says dragon; native says dragon 45 times, herald 5 times. The
    # alignment (0.90) clears the 0.70 floor, but always naming dragon scores the
    # same 0.90 - there is no lift, so the gate must HOLD.
    records = [_pair("drake", "drake")] * 45 + [_pair("drake", "herald")] * 5
    report = rpt.build_report(_write(tmp_path, records))
    al = report["alignment"]
    assert al["alignment_rate"] == 0.9
    assert al["native_majority_category"] == "dragon"
    assert al["native_majority_share"] == 0.9
    assert al["lift_over_native_majority"] == 0.0
    assert al["det_distinct"] == 1
    assert al["native_distinct"] == 2
    hint = report["flip_ready_hint"]
    assert hint.startswith("HOLD")
    assert "majority" in hint


def test_all_aligned_single_category_is_held(tmp_path):
    records = [_pair("drake", "drake")] * rpt._MIN_SAMPLE
    hint = rpt.build_report(_write(tmp_path, records))["flip_ready_hint"]
    assert hint.startswith("HOLD")
    assert "majority" in hint


def test_review_needs_alignment_above_the_native_majority(tmp_path):
    records = [_pair("drake", "drake")] * 30 + [_pair("herald", "herald")] * 20
    report = rpt.build_report(_write(tmp_path, records))
    al = report["alignment"]
    assert al["alignment_rate"] == 1.0
    assert al["native_majority_share"] == 0.6
    assert al["lift_over_native_majority"] == 0.4
    assert report["flip_ready_hint"].startswith("REVIEW")


def test_majority_ignores_unclassified_native_rows(tmp_path):
    # 20 native rows name no objective; the majority is the best CLASSIFIED
    # category, because a constant predictor can only ever name a category.
    records = (
        [_pair("drake", "drake")] * 15
        + [_pair("herald", "herald")] * 15
        + [_rec(native="hold position")] * 20
    )
    al = rpt.build_report(_write(tmp_path, records))["alignment"]
    assert al["native_majority_share"] == 0.3
    assert al["native_majority_category"] in ("dragon", "herald")


def test_majority_fields_are_zeroed_on_an_empty_log(tmp_path):
    al = rpt.build_report(tmp_path / "missing.jsonl")["alignment"]
    assert al["native_majority_category"] is None
    assert al["native_majority_share"] == 0.0
    assert al["lift_over_native_majority"] == 0.0
    assert al["det_distinct"] == 0
    assert al["native_distinct"] == 0


# S144-T-2911: the floor is compared on the exact rate, not the rounded one -----
def test_floor_uses_the_unrounded_rate():
    # 69997 / 100000 rounds to 0.7 at 4 places but is below the floor.
    coverage = {"both_present": 100000}
    alignment = {
        "both_present": 100000,
        "aligned": 69997,
        "alignment_rate": round(69997 / 100000, 4),
        "native_majority_n": 10000,
    }
    assert alignment["alignment_rate"] == 0.7
    assert rpt._flip_hint(coverage, alignment).startswith("HOLD")


# S144-T-2912: only a real string surface is a comparable row --------------------
def test_non_string_or_blank_surfaces_are_not_both_present(tmp_path):
    records = [
        _rec(),
        _rec(native=["drake"]),
        _rec(line={"tag": "dragon"}),
        _rec(native=7),
        _rec(native="   "),
        _rec(line=True),
    ]
    report = rpt.build_report(_write(tmp_path, records))
    assert report["coverage"]["both_present"] == 1
    assert report["alignment"]["both_present"] == 1
    assert report["alignment"]["aligned"] == 1
    assert sum(p["n"] for p in report["confusion"]["pairs"]) == 1


# S144-T-2913: the human dump is ASCII, one line per field, on any stdout -------
def test_human_output_escapes_non_ascii_and_control_chars(tmp_path, capsys):
    snowman = chr(0x2603)
    rec = _rec(
        mode="sr" + snowman,
        my_champion="Champ" + snowman,
        phase="late\n[alignment] 99/99 aligned",
        lead_state="ahead\r",
        engine_version="1.0" + chr(0x1B) + "[2J",
    )
    p = _write(tmp_path, [rec])
    assert rpt.main(["--path", str(p)]) == 0
    out = capsys.readouterr().out
    out.encode("ascii")
    starts = [ln for ln in out.splitlines() if ln.startswith("[alignment]")]
    assert len(starts) == 1
    assert "\r" not in out
    assert chr(0x1B) not in out
    assert "\\u2603" in out


def test_cli_human_output_survives_a_cp1252_stdout(tmp_path):
    p = _write(tmp_path, [_rec(mode="sr" + chr(0x2603))])
    env = dict(os.environ, PYTHONIOENCODING="cp1252")
    proc = subprocess.run(
        [sys.executable, str(_TOOL), "--path", str(p)],
        capture_output=True,
        env=env,
        timeout=60,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert proc.returncode == 0, proc.stderr[-400:]
    assert b"[coverage]" in proc.stdout


# S144-T-2914: skipped lines are surfaced in the human dump too -----------------
def test_human_output_reports_skipped_lines(tmp_path, capsys):
    p = _write_bytes(tmp_path, _line(_rec()) + b"{ broken\n")
    assert rpt.main(["--path", str(p)]) == 0
    assert "skipped_lines=1" in capsys.readouterr().out
