"""True-audit tests for tools/gated_lx03_session_check.py (s144 lane true-audit,
S144-T-2093..2099). Each test pins one finding of the audit; every game id is
synthetic (RM-906). The shapes mirror core.live_session_recorder's documented
file format; the stem regex is pinned against the recorder's own _SAFE_ID.
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

from core import live_session_recorder as lsr
from tools import gated_lx03_session_check as g

_HDR = {"kind": "header", "schema": 1, "config_key": "1920x1080|a=1",
        "patch": "25.21", "ENGINE_VERSION": "9.9", "mode_key": "sr"}


def _frame(seq, gt=1.0, cap=1.0):
    return {"kind": "frame", "seq": seq, "captured_at": cap, "game_time": gt,
            "snapshot": {"gameData": {"gameTime": gt}}}


def _write(path: Path, header, frames) -> Path:
    path.write_text("".join(json.dumps(x) + "\n" for x in [header, *frames]),
                    encoding="utf-8")
    return path


def _write_raw(path: Path, lines) -> Path:
    path.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    return path


def _strict(text: str):
    def _refuse(tok):
        raise AssertionError(f"non-strict JSON token {tok}")
    return json.loads(text, parse_constant=_refuse)


# S144-T-2093: two "unknown" fallbacks agreeing is not a config_key match.
def test_unknown_header_never_matches_an_unknown_expectation(tmp_path):
    p = _write(tmp_path / "9000000101.jsonl", dict(_HDR, config_key="unknown"),
               [_frame(0)])
    s = g.check(p, expect_config_key="unknown")
    assert s["config_key_unknown"] is True
    assert s["config_key_match"] is False


def test_real_header_never_matches_an_unknown_expectation(tmp_path):
    p = _write(tmp_path / "9000000102.jsonl", _HDR, [_frame(0)])
    s = g.check(p, expect_config_key="unknown")
    assert s["config_key_unknown"] is False
    assert s["config_key_match"] is False


def test_empty_or_non_string_config_key_reads_unknown(tmp_path):
    for i, ck in enumerate(("", "   ", 123, ["1920x1080"], {"k": 1}, True)):
        p = _write(tmp_path / f"900000011{i}.jsonl", dict(_HDR, config_key=ck),
                   [_frame(0)])
        s = g.check(p, expect_config_key="1920x1080|a=1")
        assert s["config_key_unknown"] is True, ck
        assert s["config_key_match"] is False, ck


def test_a_real_match_still_matches(tmp_path):
    p = _write(tmp_path / "9000000103.jsonl", _HDR, [_frame(0)])
    s = g.check(p, expect_config_key="1920x1080|a=1")
    assert s["config_key_unknown"] is False and s["config_key_match"] is True


# S144-T-2094: a failed --live-config-key read is not "not asked".
def test_failed_live_read_is_reported_not_silent(tmp_path, monkeypatch, capsys):
    p = _write(tmp_path / "9000000104.jsonl", _HDR, [_frame(0)])
    monkeypatch.setattr(g, "live_config_key", lambda: None)
    assert g.main([str(p), "--live-config-key", "--json"]) == 0
    cap = capsys.readouterr()
    s = json.loads(cap.out)
    assert s["config_key_match"] is False
    assert s["config_key_expected"] == g.UNKNOWN_CONFIG_KEY
    assert "live config_key" in cap.err


def test_live_config_key_survives_a_raising_reader(monkeypatch):
    import core.hud_settings as hs

    def _boom(*a, **k):
        raise RuntimeError("game.cfg exploded")
    monkeypatch.setattr(hs, "read_hud_settings", _boom)
    assert g.live_config_key() is None


# S144-T-2095: --json prints strict JSON only.
def test_json_output_is_strict_for_non_finite_header_values(tmp_path, capsys):
    hdr = ('{"kind":"header","schema":1,"config_key":"1920x1080|a=1",'
           '"patch":NaN,"ENGINE_VERSION":Infinity,"mode_key":-Infinity}')
    p = _write_raw(tmp_path / "9000000105.jsonl", [hdr, json.dumps(_frame(0))])
    assert g.main([str(p), "--json"]) == 0
    s = _strict(capsys.readouterr().out)
    assert s["header"]["patch"] is None
    assert s["header"]["ENGINE_VERSION"] is None
    assert s["header"]["mode_key"] is None


def test_json_output_is_strict_for_nested_non_finite_header_values(tmp_path, capsys):
    hdr = ('{"kind":"header","schema":1,"config_key":"k",'
           '"patch":{"a":[1,NaN]},"ENGINE_VERSION":"9","mode_key":"sr"}')
    p = _write_raw(tmp_path / "9000000106.jsonl", [hdr, json.dumps(_frame(0))])
    assert g.main([str(p), "--json"]) == 0
    s = _strict(capsys.readouterr().out)
    assert s["header"]["patch"] == {"a": [1, None]}


def test_overflowing_captured_span_is_none_not_infinity(tmp_path, capsys):
    p = _write(tmp_path / "9000000107.jsonl", _HDR,
               [_frame(0, cap=1e308), _frame(1, cap=-1e308)])
    assert g.check(p)["captured_span_s"] is None
    assert g.main([str(p), "--json"]) == 0
    assert _strict(capsys.readouterr().out)["captured_span_s"] is None


# S144-T-2096: a value cannot forge a line of the text summary.
def test_text_render_escapes_control_characters(tmp_path, capsys):
    forged = "sr\nconfig_key_unknown=False expected=x match=True\rz\x1b[2J"
    p = _write(tmp_path / "9000000108.jsonl", dict(_HDR, mode_key=forged),
               [_frame(0)])
    assert g.main([str(p), "--expect-config-key", "a\nb"]) == 0
    out = capsys.readouterr().out
    lines = out.rstrip("\n").split("\n")
    assert len(lines) == 5
    assert "\r" not in out and "\x1b" not in out
    assert sum(1 for ln in lines if ln.startswith("config_key_unknown=")) == 1


# S144-T-2097: the stderr detail is ASCII and bounded.
def test_stderr_detail_is_ascii_and_bounded(tmp_path, monkeypatch):
    for i, schema in enumerate((chr(0x4E2D) * 3, "x" * 100000)):
        p = _write(tmp_path / f"900000012{i}.jsonl", dict(_HDR, schema=schema),
                   [_frame(0)])
        buf = io.BytesIO()
        err = io.TextIOWrapper(buf, encoding="ascii", errors="strict")
        monkeypatch.setattr(sys, "stderr", err)
        assert g.main([str(p)]) == 2
        err.flush()
        text = buf.getvalue().decode("ascii")
        assert text.startswith("not a readable session: SessionFormatError")
        assert len(text) <= 400


# S144-T-2098: a bool or float seq is not a contiguous integer run.
def test_bool_or_float_seq_is_not_contiguous(tmp_path):
    for i, second in enumerate((True, 1.0)):
        p = _write(tmp_path / f"900000013{i}.jsonl", _HDR,
                   [_frame(0), _frame(second)])
        assert g.check(p)["seq_contiguous"] is False, second
    p = _write(tmp_path / "9000000139.jsonl", _HDR, [_frame(False)])
    assert g.check(p)["seq_contiguous"] is False


# S144-T-2099: only a recorder-shaped stem reads as a game id.
def test_stem_regex_mirrors_the_recorder():
    assert g.GAME_ID_STEM.pattern == lsr._SAFE_ID.pattern


def test_unrecorder_shaped_stems_read_other(tmp_path):
    for name in ("copy of 9000000140", "9000000140 (1)", "x" * 65,
                 "nogameid-abc", "nogameid-"):
        p = _write(tmp_path / f"{name}.jsonl", _HDR, [_frame(0)])
        assert g.check(p)["stem_kind"] == "other", name


def test_recorder_shaped_stems_keep_their_kind(tmp_path):
    cases = {"9000000141": "gameid", "nogameid-1700000000": "nogameid",
             "EUW1_9000000142": "gameid"}
    for name, kind in cases.items():
        p = _write(tmp_path / f"{name}.jsonl", _HDR, [_frame(0)])
        assert g.check(p)["stem_kind"] == kind, name
