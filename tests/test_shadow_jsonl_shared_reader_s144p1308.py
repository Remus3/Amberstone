"""S144-P-1308: the shadow reports share one fail-soft JSONL reader.

Six report tools carried a copy of one ``load_jsonl`` that read the whole log
with ``read_text``. Each promised that a bad line is "skipped, never raised",
yet one non-UTF-8 byte raised UnicodeDecodeError, one too-deep line raised
RecursionError, a BOM dropped the first row and a raw U+2028 inside a JSON
string cut its row in two. ``tools/det_coach_shadow_report.py`` already held
the repaired reader (S144-T-543); it now lives in ``tools/shadow_jsonl.py``.

The objective and OCR reports keep their own readers: they count or bound
lines, and the true-audit lane owns them.
"""
from __future__ import annotations

import importlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

SHARED = (
    "aram_shadow_report",
    "arena_shadow_report",
    "champ_select_shadow_report",
    "det_coach_shadow_report",
    "hz_shadow_report",
    "live_benchmark_band_report",
    "macro_response_shadow_report",
)
OWN_READER = ("objective_playbook_shadow_report", "ocr_shadow_report")

FIRST = {"a": 1}
LAST = {"b": 2}
GOOD = [FIRST, LAST]
TOO_DEEP = b"[" * 200_000

DAMAGE = {
    "non-utf8": b"\xff\xfe broken",
    "too-deep": TOO_DEEP,
    "torn": b'{"a": ',
    "huge-int": b'{"n": ' + b"9" * 5000 + b"}",
    "non-object": b"[1, 2]",
    "blank": b"   ",
}


def _lines(*rows: bytes) -> bytes:
    return b"\n".join(rows) + b"\n"


def _dump(row: dict) -> bytes:
    return json.dumps(row).encode("ascii")


def _report(name: str):
    return importlib.import_module(f"tools.{name}")


@pytest.mark.parametrize("name", SHARED)
@pytest.mark.parametrize("damage", sorted(DAMAGE))
def test_one_damaged_line_costs_only_itself(tmp_path, name, damage):
    log = tmp_path / "log.jsonl"
    log.write_bytes(_lines(_dump(FIRST), DAMAGE[damage], _dump(LAST)))
    assert _report(name).load_jsonl(log) == GOOD


@pytest.mark.parametrize("name", SHARED)
def test_a_bom_does_not_cost_the_first_row(tmp_path, name):
    log = tmp_path / "log.jsonl"
    log.write_bytes(b"\xef\xbb\xbf" + _lines(_dump(FIRST), _dump(LAST)))
    assert _report(name).load_jsonl(log) == GOOD


@pytest.mark.parametrize("name", SHARED)
def test_a_raw_line_separator_inside_a_string_keeps_the_row(tmp_path, name):
    row = {"text": "x\u2028y\u0085z"}
    raw = json.dumps(row, ensure_ascii=False).encode("utf-8")
    log = tmp_path / "log.jsonl"
    log.write_bytes(_lines(raw, _dump(LAST)))
    assert _report(name).load_jsonl(log) == [row, LAST]


@pytest.mark.parametrize("name", SHARED)
def test_crlf_and_an_unterminated_last_row_still_read(tmp_path, name):
    log = tmp_path / "log.jsonl"
    log.write_bytes(_dump(FIRST) + b"\r\n" + _dump(LAST))
    assert _report(name).load_jsonl(log) == GOOD


@pytest.mark.parametrize("name", SHARED)
def test_a_missing_log_or_a_directory_reads_empty(tmp_path, name):
    report = _report(name)
    assert report.load_jsonl(tmp_path / "absent.jsonl") == []
    assert report.load_jsonl(tmp_path) == []


@pytest.mark.parametrize("name", SHARED)
def test_the_report_uses_the_shared_reader(name):
    shared = importlib.import_module("tools.shadow_jsonl")
    assert _report(name).load_jsonl is shared.load_jsonl


def test_every_shadow_report_is_on_one_of_the_two_rosters():
    found = {path.stem for path in TOOLS.glob("*_shadow_report.py")}
    listed = {name for name in SHARED + OWN_READER if name.endswith("_shadow_report")}
    assert found == listed


@pytest.mark.parametrize("name", SHARED)
def test_the_bare_cli_runs_over_a_damaged_log(tmp_path, name):
    """``python tools/<name>.py`` has only tools/ on sys.path, not the root."""
    log = tmp_path / "log.jsonl"
    log.write_bytes(_lines(_dump(FIRST), DAMAGE["non-utf8"], TOO_DEEP, _dump(LAST)))
    flags = ["--path", str(log)]
    if name == "hz_shadow_report":
        flags = ["--choice-path", str(log), "--build-path", str(log)]
    proc = subprocess.run(
        [sys.executable, str(TOOLS / f"{name}.py"), "--json", *flags],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        cwd=tmp_path, timeout=120, creationflags=NO_WINDOW, check=False,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    assert isinstance(json.loads(proc.stdout), dict)
