"""True-audit regressions for tools/gated_g237_lband_shadow.py (S144-T-2481..2486).

Every input is hand-built (RM-906: no real game, match or player id). Each test
names the weakness it pins; each was red on the pre-audit file.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from tools import gated_g237_lband_shadow as g237

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools" / "gated_g237_lband_shadow.py"
SINCE = "2026-01-02T18:00:00+00:00"
_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _band(cp="10", metric="cs_at_10", band="p25-p50", value=70.0):
    return {"checkpoint": cp, "metric": metric, "value": value, "band": band,
            "source_tag": "live-bench"}


def _row(**kw):
    rec = {"ts": "2026-01-02T18:20:00+00:00", "mode": "sr", "champion": "Caitlyn",
           "game_time_s": 600, "cs": 70, "level": 9, "bands": [_band()],
           "native_action": None}
    rec.update(kw)
    return rec


def _file(tmp_path, items, *, ensure_ascii=True, prefix=b""):
    p = tmp_path / "lband.jsonl"
    text = "\n".join(x if isinstance(x, str) else json.dumps(x, ensure_ascii=ensure_ascii)
                     for x in items) + "\n"
    p.write_bytes(prefix + text.encode("utf-8"))
    return p


def _grade(path, champion=None):
    return g237.grade(g237.read_lines(path), g237.parse_since(SINCE), champion)


def _run(*args, env=None, opt=()):
    return subprocess.run([sys.executable, *opt, str(TOOL), *args], cwd=ROOT,
                          capture_output=True, env=env, check=False,
                          creationflags=_FLAGS, timeout=120)


# S144-T-2481: a junk number in a row raised out of grade() (OverflowError on
# an int past float range, TypeError / ValueError from float() on a non-number
# cs / level, TypeError iterating a truthy non-list bands or hashing a list /
# dict mode or band for a frozenset test), killing the whole run.
@pytest.mark.parametrize(("row", "needle"), [
    (_row(game_time_s=10 ** 400), "outside the 10:00 window"),
    (_row(bands=[_band(value=10 ** 400)]), "not a finite number"),
    (_row(cs=10 ** 400, bands=[_band(value=70.0)]), "cs <int> out of vocabulary"),
    (_row(cs=[1]), "cs <list> out of vocabulary"),
    (_row(cs="abc"), "cs 'abc' out of vocabulary"),
    (_row(level={"a": 1}, bands=[_band(metric="level_at_10", value=9.0)]),
     "level <dict> out of vocabulary"),
    (_row(level=10 ** 400, bands=[_band(metric="level_at_10", value=9.0)]),
     "level <int> out of vocabulary"),
    (_row(bands=5), "no bands"),
    (_row(bands=True), "no bands"),
    (_row(mode=[1]), "mode <list> is not SR-family"),
    (_row(bands=[_band(band={"a": 1})]), "band <dict> out of vocabulary"),
])
def test_junk_number_fails_the_row_never_raises(tmp_path, row, needle):
    out = _grade(_file(tmp_path, [row]))
    assert out["verdict"] == "FAIL"
    assert any(needle in r for r in out["reasons"]), out["reasons"]


def test_band_value_still_checked_against_a_valid_cs(tmp_path):
    out = _grade(_file(tmp_path, [_row(cs=70, bands=[_band(value=10 ** 400)])]))
    assert any("not a finite number" in r for r in out["reasons"]), out["reasons"]
    out = _grade(_file(tmp_path, [_row(cs=70, bands=[_band(value=71)])]))
    assert any("is not the row's 70" in r for r in out["reasons"]), out["reasons"]


# S144-T-2482: a line nested past the recursion limit raised RecursionError out
# of read_lines (the run died, exit 1); it is one unparseable line.
def test_deeply_nested_line_is_one_torn_line(tmp_path):
    deep = "[" * 100000 + "]" * 100000
    lines = g237.read_lines(_file(tmp_path, [_row(), deep]))
    assert lines[1] == (None, False)
    out = g237.grade(lines, g237.parse_since(SINCE))
    assert out["verdict"] == "FAIL"
    assert any("unparseable" in r for r in out["reasons"]), out["reasons"]


# S144-T-2483: a UTF-8 BOM (a PowerShell 5.1 copy of the file) made the first
# row unparseable; and str.splitlines() split one record at a raw U+2028 /
# U+0085 inside a string, so one valid line read as two torn ones. JSONL
# records end at "\n" only.
def test_bom_prefixed_file_reads_its_first_row(tmp_path):
    out = _grade(_file(tmp_path, [_row()], prefix=b"\xef\xbb\xbf"))
    assert out["verdict"] == "PASS", out


@pytest.mark.parametrize("sep", ["\u2028", "\u2029", "\u0085"])
def test_only_newline_ends_a_record(tmp_path, sep):
    p = _file(tmp_path, [_row(native_action=f"a{sep}b")], ensure_ascii=False)
    lines = g237.read_lines(p)
    assert len(lines) == 1 and lines[0] == (_row(native_action=f"a{sep}b"), True)
    assert _grade(p)["verdict"] == "PASS"


def test_crlf_lines_still_parse(tmp_path):
    p = tmp_path / "lband.jsonl"
    p.write_bytes((json.dumps(_row()) + "\r\n").encode("ascii"))
    assert _grade(p)["verdict"] == "PASS"


# S144-T-2484: reasons and counts echoed raw row values by repr - a value of
# any size (a 100 KB reason line), any text (a Riot-ID-shaped string, RM-906
# path) and any script (a cp1252 console then raised UnicodeEncodeError, exit
# 1). Now only a short ASCII token or a number prints; anything else prints as
# its JSON type tag, and only known checkpoint labels are counted.
@pytest.mark.parametrize("mode", ["Some Name#EUW", "x" * 100000, "\u4e2d\u6587",
                                  "a\nb", "<script>"])
def test_reason_never_echoes_an_unsafe_value(tmp_path, mode):
    out = _grade(_file(tmp_path, [_row(mode=mode)]))
    assert out["verdict"] == "FAIL"
    blob = json.dumps(out)
    assert "#EUW" not in blob and "xxxxxxxxxx" not in blob and "<script>" not in blob
    assert all(r.isascii() and len(r) < 200 and "\n" not in r for r in out["reasons"])
    assert any("mode <str> is not SR-family" in r for r in out["reasons"]), out["reasons"]


def test_known_values_still_print(tmp_path):
    out = _grade(_file(tmp_path, [_row(mode="aram", cs=-1)]))
    assert any("mode 'aram' is not SR-family" in r for r in out["reasons"])
    assert any("cs -1 out of vocabulary" in r for r in out["reasons"])
    assert out["champions"] == {"Caitlyn": 1}


def test_unknown_checkpoint_label_is_not_a_count_key(tmp_path):
    out = _grade(_file(tmp_path, [_row(bands=[_band(cp="Some Name#EUW"), _band()])]))
    assert out["checkpoints"] == {"10": 1}
    assert "#EUW" not in json.dumps(out)


def test_unsafe_champion_is_counted_under_a_type_tag(tmp_path):
    out = _grade(_file(tmp_path, [_row(champion="Some Name#EUW")]), champion="Caitlyn")
    assert out["champions"] == {"<str>": 1}
    assert "#EUW" not in json.dumps(out)


def test_text_report_is_ascii_on_a_cp1252_console(tmp_path):
    p = _file(tmp_path, [_row(mode="\u4e2d\u6587")], ensure_ascii=False)
    env = {**os.environ, "PYTHONIOENCODING": "cp1252"}
    res = _run("shadow", str(p), "--since", SINCE, "--champion", "\u00c9lise", env=env)
    assert res.returncode == 3, res.stderr
    assert res.stdout.isascii() and b"Traceback" not in res.stderr


# S144-T-2485: the parser read __doc__.splitlines() (AttributeError under
# python -OO), and an argparse usage error (a bad --since, a missing argument)
# exited 2 - this tool's "file missing or unreadable" code. A usage error is now
# exit 4 (REFUSED); --help stays 0.
def test_parser_builds_under_optimize(tmp_path):
    p = _file(tmp_path, [_row()])
    assert _run("shadow", str(p), "--since", SINCE, opt=("-OO",)).returncode == 0


@pytest.mark.parametrize("argv", [
    ["shadow", "x.jsonl", "--since", "garbage"],
    ["shadow", "x.jsonl", "--since", "2026-01-02T18:00:00"],
    ["shadow", "x.jsonl"],
    [],
    ["nope"],
])
def test_usage_error_is_refused_not_unreadable(argv, capsys):
    assert g237.main(argv) == g237.EXIT_REFUSED == 4
    capsys.readouterr()


def test_help_still_exits_zero(capsys):
    assert g237.main(["--help"]) == 0
    assert g237.main(["shadow", "--help"]) == 0
    capsys.readouterr()


# S144-T-2486: grade() took any since - a naive datetime returned NO_RESULT on
# an empty window and raised TypeError on the first row with a ts, so the
# library answer depended on the file. It refuses a non-aware since up front.
@pytest.mark.parametrize("since", [datetime(2026, 1, 2, 18), SINCE, None])  # noqa: DTZ001
def test_grade_refuses_a_since_that_is_not_an_aware_datetime(since):
    with pytest.raises(ValueError, match="since"):
        g237.grade([], since)
    with pytest.raises(ValueError, match="since"):
        g237.grade([(_row(), True)], since)


def test_unreadable_non_ascii_path_reports_on_a_cp1252_console(tmp_path):
    env = {**os.environ, "PYTHONIOENCODING": "cp1252"}
    res = _run("shadow", str(tmp_path / "\u4e2d\u6587.jsonl"), "--since", SINCE, env=env)
    assert res.returncode == g237.EXIT_UNREADABLE == 2, res.stderr
    assert res.stdout.startswith(b"UNREADABLE") and b"Traceback" not in res.stderr
