"""S144-P-1310: the G2-38 / G2-39 / DS-flag graders read a BOM file and never die on depth.

Three hand-run graders read evidence a person saved or edited. A UTF-8 BOM (a
PowerShell 5.1 or Notepad save) made a good glance log grade FAIL ("malformed
glance at line(s) [0]"), dropped the first shadow row, or refused the file. A
record nested past the recursion limit ended the tool in a traceback.

The contract differs per file and is kept. The glance and pair logs are small
and hand-captured, so a bad line is reported, never skipped. The shadow log is
large and machine-written, so a bad line is skipped alone.
"""
from __future__ import annotations

import json

import pytest

from tools import (
    gated_ds_flag_eyeball as eb,
    gated_g238_top_pick_flip as g238,
    gated_g239_wave_clock as g239,
)

BOM = b"\xef\xbb\xbf"
TOO_DEEP = b"[" * 200_000
PD, KRAKEN = "3046", "6672"
SINCE = "2026-01-02T00:00:00+00:00"


def _line(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False).encode("utf-8") + b"\n"


def _glance(minute: int, level: int, **extra) -> bytes:
    ranked = [{"item_id": KRAKEN, "delta": 101.0}, {"item_id": PD, "delta": 100.0}]
    return _line({"ts": f"2026-10-31T10:0{minute}:00-05:00", "level": level,
                  "rendered_top": PD, "ranked": ranked, "rows_match": True,
                  "since_levelup_s": 35.0, **extra})


def _pair() -> bytes:
    off, on = eb.build_bodies("G2-44", {"champion": "Jhin", "level": 11, "items": ["s1"]})
    rows = {"ranked": [{"item_id": "a"}, {"item_id": "b"}]}
    return _line({"row": "G2-44", "champion": "Jhin", "game_time_s": 600.0,
                  "items_source": "owned_item_ids", "body_off": off, "body_on": on,
                  "off": rows, "on": rows})


def _wave(game_time_s=100.0) -> bytes:
    return _line({"ts": SINCE, "mode": "sr", "game_time_s": game_time_s,
                  "callouts": [{"kind": "wave", "eta_s": 25.0}]})


def _file(tmp_path, body: bytes) -> str:
    path = tmp_path / "evidence"
    path.write_bytes(body)
    return str(path)


# -- G2-38 glance log and rank file -------------------------------------------

@pytest.mark.parametrize("body", [
    pytest.param(BOM + _glance(0, 12) + _glance(1, 13), id="bom"),
    pytest.param(_glance(0, 12, note="a\u2028b") + _glance(1, 13), id="raw-u2028"),
    pytest.param((_glance(0, 12) + _glance(1, 13)).replace(b"\n", b"\r\n"), id="crlf"),
])
def test_g238_grades_a_good_glance_log_however_it_was_saved(tmp_path, capsys, body):
    assert g238.main(["grade", _file(tmp_path, body), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["verdict"] == "PASS"


@pytest.mark.parametrize("bad", [b'{"ts": ', TOO_DEEP], ids=["torn", "too-deep"])
def test_g238_names_a_bad_glance_line_and_never_skips_it(tmp_path, capsys, bad):
    body = _glance(0, 12) + bad + b"\n" + _glance(1, 13)
    assert g238.main(["grade", _file(tmp_path, body), "--json"]) == 3
    out = json.loads(capsys.readouterr().out)
    assert (out["verdict"], out["reasons"]) == ("FAIL", ["malformed glance at line(s) [1]"])


def test_g238_band_reads_a_bom_file_and_refuses_a_too_deep_one(tmp_path, capsys):
    rank = _line({"ranked": [{"item_id": PD, "delta": 1.0}]})
    assert g238.main(["band", _file(tmp_path, BOM + rank), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["greedy_top"] == PD
    assert g238.main(["band", _file(tmp_path, TOO_DEEP)]) == 2
    assert "unreadable input" in capsys.readouterr().err


# -- G2-39 shadow log and saved state -----------------------------------------

@pytest.mark.parametrize("body", [
    pytest.param(BOM + _wave(), id="bom"),
    pytest.param(b'{"wave": ' + TOO_DEEP + b"\n" + _wave(), id="too-deep"),
    pytest.param(_wave(10 ** 400) + _wave(), id="int-past-float"),
])
def test_g239_shadow_keeps_the_good_row_beside_a_bad_one(tmp_path, capsys, body):
    argv = ["shadow", _file(tmp_path, body), "--since", SINCE, "--observed", "2:05", "--json"]
    assert g239.main(argv) == 0
    out = json.loads(capsys.readouterr().out)
    assert (out["verdict"], out["implied"]) == ("MATCH", [125.0])


def test_g239_state_reads_a_bom_file_and_refuses_a_too_deep_one(tmp_path, capsys):
    state = _line({"liveclient": {"game_time_s": 120, "minion_events": [{"at_s": 65.0}]}})
    assert g239.main(["state", _file(tmp_path, BOM + state)]) == 0
    assert "ANCHOR_OK" in capsys.readouterr().out
    assert g239.main(["state", _file(tmp_path, TOO_DEEP)]) == 2
    assert "unreadable input" in capsys.readouterr().err


# -- G2-43 / 44 / 46 / 47 pair log --------------------------------------------

def test_flag_eyeball_reads_a_bom_pair_log(tmp_path, capsys):
    assert eb.main(["grade", _file(tmp_path, BOM + _pair()), "--row", "G2-44"]) == 0
    assert "NEEDS_EYEBALL" in capsys.readouterr().out


@pytest.mark.parametrize("bad", [b'{"row": ', TOO_DEEP], ids=["torn", "too-deep"])
def test_flag_eyeball_refuses_a_log_with_a_bad_line(tmp_path, capsys, bad):
    body = _pair() + bad + b"\n"
    assert eb.main(["grade", _file(tmp_path, body), "--row", "G2-44"]) == 2
    assert "cannot read" in capsys.readouterr().err
