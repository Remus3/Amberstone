"""S144-P-1311: a PowerShell 5.1 redirect is readable evidence.

The drain recipes save a tool's stdout with ``>`` or ``>>``. Windows PowerShell
5.1 writes such a file as UTF-16 LE with a BOM, and four graders that read it
back took UTF-8 only: the evidence of a whole game was refused (G2-38, the DS
flag rows, G2-32) or ended in a traceback (G3-13).

Contract: a BOM-marked UTF-16 file grades exactly as its UTF-8 twin, and a file
that does not decode is still refused, never half read.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tools import (
    gated_ds_flag_eyeball as eb,
    gated_g232_layout_diff as g232,
    gated_g238_top_pick_flip as g238,
    gated_g313_mayhem_aug as g313,
)

REPO = Path(__file__).resolve().parent.parent
PD, KRAKEN = "3046", "6672"


def _jsonl(*rows: dict) -> str:
    # CRLF, as the redirect writes it.
    return "".join(json.dumps(r) + "\r\n" for r in rows)


def _glance(minute: int, level: int) -> dict:
    ranked = [{"item_id": KRAKEN, "delta": 101.0}, {"item_id": PD, "delta": 100.0}]
    return {"ts": f"2026-10-31T10:0{minute}:00-05:00", "level": level,
            "rendered_top": PD, "ranked": ranked, "rows_match": True,
            "since_levelup_s": 35.0}


def _pair() -> dict:
    off, on = eb.build_bodies("G2-44", {"champion": "Jhin", "level": 11, "items": ["s1"]})
    rows = {"ranked": [{"item_id": "a"}, {"item_id": "b"}]}
    return {"row": "G2-44", "champion": "Jhin", "game_time_s": 600.0,
            "items_source": "owned_item_ids", "body_off": off, "body_on": on,
            "off": rows, "on": rows}


def _sample(t: float, *, open_panel: bool) -> dict:
    return {"t": t, "mode_key": "aram", "liveclient": True, "game_mode": "KIWI",
            "game_time_s": t, "augment_select": open_panel,
            "augment_choices": ["Goliath", "Typhoon"] if open_panel else [],
            "aug_reco": ["x"] if open_panel else [], "aug_reco_mode": "mayhem",
            "aug_reco_top": "Goliath", "aug_reco_stage": 1, "frame_ts": t}


# Per case: the grader, the argv before and after the evidence path, the text.
CASES = {
    "g238-grade": (g238.main, ["grade"], ["--json"], _jsonl(_glance(0, 12), _glance(1, 13))),
    "g238-band": (g238.main, ["band"], ["--json"],
                  _jsonl({"ranked": [{"item_id": PD, "delta": 1.0}]})),
    "ds-flag": (eb.main, ["grade"], ["--row", "G2-44", "--json"], _jsonl(_pair())),
    "g313": (g313.main, ["--grade"], ["--json"],
             _jsonl(_sample(100.0, open_panel=True), _sample(104.0, open_panel=False))),
}


def _run(case: str, tmp_path: Path, capsys, body: bytes) -> tuple[int, str, str]:
    main, before, after, _text = CASES[case]
    path = tmp_path / "evidence"
    path.write_bytes(body)
    code = main([*before, str(path), *after])
    out = capsys.readouterr()
    return code, out.out, out.err


@pytest.mark.parametrize(("bom", "codec"), [(b"\xff\xfe", "utf-16-le"), (b"\xfe\xff", "utf-16-be")],
                         ids=["le", "be"])
@pytest.mark.parametrize("case", sorted(CASES))
def test_a_utf16_file_grades_as_its_utf8_twin(case, bom, codec, tmp_path, capsys):
    text = CASES[case][3]
    twin = _run(case, tmp_path, capsys, text.encode("utf-8"))
    assert twin[0] == 0, "the UTF-8 twin must be a success, or equality proves nothing"
    assert _run(case, tmp_path, capsys, bom + text.encode(codec)) == twin


@pytest.mark.parametrize(("case", "code"), [
    ("g238-grade", 2), ("g238-band", 2), ("ds-flag", 2), ("g313", 1),
])
@pytest.mark.parametrize("damage", ["utf8-bad-byte", "utf16-cut-mid-unit"])
def test_a_file_that_does_not_decode_is_refused(case, code, damage, tmp_path, capsys):
    text = CASES[case][3]
    body = (text.encode("utf-8") + b"\xff\n" if damage == "utf8-bad-byte"
            else b"\xff\xfe" + text.encode("utf-16-le")[:-1])
    got, out, err = _run(case, tmp_path, capsys, body)
    assert (got, out) == (code, "")
    assert "read" in err


def test_g313_skips_a_too_deep_line_and_reads_a_utf8_bom(tmp_path, capsys):
    text = CASES["g313"][3].encode("utf-8")
    twin = _run("g313", tmp_path, capsys, text)
    body = b"\xef\xbb\xbf" + text + b"[" * 200_000 + b"\n"
    assert _run("g313", tmp_path, capsys, body) == twin


@pytest.mark.parametrize("case", ["g238-grade", "ds-flag", "g313"])
def test_a_lone_cr_still_ends_a_line(case, tmp_path, capsys):
    text = CASES[case][3].encode("utf-8")
    twin = _run(case, tmp_path, capsys, text)
    assert _run(case, tmp_path, capsys, text.replace(b"\r\n", b"\r")) == twin


def test_g313_keeps_a_row_that_holds_a_raw_line_separator(tmp_path):
    path = tmp_path / "samples.jsonl"
    path.write_bytes('{"t": 1, "s": "a\u2028b"}\n'.encode())
    assert g313.load_samples(path) == [{"t": 1, "s": "a\u2028b"}]


def test_g232_diff_reads_a_redirected_snap(tmp_path, capsys):
    state = tmp_path / "state.json"
    state.write_text(json.dumps({"overlay": {"widgetLayout": {"w-call": {"x": 10, "y": 10}}}}),
                     encoding="utf-8")
    assert g232.main(["snap", "--state", str(state)]) == 0
    snap = capsys.readouterr().out
    state.write_text(json.dumps({"overlay": {"widgetLayout": {"w-call": {"x": 90, "y": 10}}}}),
                     encoding="utf-8")
    before = tmp_path / "before.json"
    results = []
    for body in (snap.encode("utf-8"), b"\xff\xfe" + snap.encode("utf-16-le")):
        before.write_bytes(body)
        results.append((g232.main(["diff", str(before), "--state", str(state), "--json"]),
                        capsys.readouterr().out))
    assert results[0][0] == 0
    assert results[1] == results[0]


@pytest.mark.parametrize("tool", [
    "gated_ds_flag_eyeball", "gated_g232_layout_diff", "gated_g238_top_pick_flip",
    "gated_g313_mayhem_aug",
])
def test_each_tool_still_starts_as_a_script(tool, tmp_path):
    # The recipes run ``python tools/<name>.py``; tmp_path as cwd keeps the repo
    # root off sys.path, so the shared reader must import from there too.
    res = subprocess.run([sys.executable, str(REPO / "tools" / f"{tool}.py"), "--help"],
                         cwd=tmp_path, capture_output=True, text=True, timeout=60, check=False,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert res.returncode == 0, res.stderr
