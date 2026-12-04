"""Lane 8 true-audit (s144) of core/highlight_reel.py, the RM-639 death reel.

One test (or a small group) per finding, ids S144-T-2230..2239. Every fixture is
synthetic: no Riot IDs, no summoner names, no captured payloads. ffmpeg is the
FakeFF stand-in from tests/test_highlight_reel_rm639.py, never a real binary.
"""
from __future__ import annotations

import json
import logging
import subprocess
import sys
from pathlib import Path

import pytest

from core import highlight_reel as hr

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_highlight_reel_rm639 import FakeFF, _death, _sidecar, _tools, _write_side  # noqa: E402

HUGE = 10 ** 400  # a JSON int json.loads keeps exact, past float range


def _bm(t=300.0):
    return {"event_id": 1, "name": "ChampionKill", "game_time": t, "own_death": True}


# -- S144-T-2230: an int past float range never raises -------------------------------


def test_num_reads_an_int_past_float_range_as_no_number():
    assert hr._num(HUGE) is None
    assert hr._num(-HUGE) is None
    assert hr._num(7) == 7.0


def test_huge_int_game_time_bookmark_is_skipped_not_raised():
    side = {"bookmarks": [dict(_bm(), game_time=HUGE), _bm(300.0)]}
    (w,) = hr.build_windows(side)
    assert w.game_start_s == 280.0


def test_huge_int_anchor_and_fallback_offset_read_as_absent():
    side = {"bookmarks": [_bm(300.0)],
            "alignment": {"anchors": [{"game_time": HUGE, "offset_s": 1.0},
                                      {"game_time": 0.0, "offset_s": HUGE}]}}
    (w,) = hr.build_windows(side)
    assert w.start_s == 280.0
    side2 = {"bookmarks": [_bm(300.0)], "game_time_offset_s": HUGE}
    (w2,) = hr.build_windows(side2)
    assert w2.start_s == 280.0


def test_huge_int_pgr_t_ms_is_skipped():
    rep = {"lines": [{"t_ms": HUGE, "criterion": "a"}, {"t_ms": 290000, "criterion": "b"}]}
    hits = hr.annotations_for(rep, 280.0, 303.0)
    assert [h["criterion"] for h in hits] == ["b"]


def test_build_reel_survives_a_huge_int_in_the_sidecar(tmp_path):
    p = _write_side(tmp_path, _sidecar([_death(300), _death(600)], offset=0.0))
    doc = json.loads(p.read_text(encoding="ascii"))
    doc["bookmarks"][0]["game_time"] = HUGE
    p.write_text(json.dumps(doc), encoding="ascii")
    ff, fp = _tools(tmp_path)
    res = hr.build_reel(p, ffmpeg=ff, ffprobe=fp, runner=FakeFF())
    assert res.status == "ok"
    assert len(res.windows) == 1


# -- S144-T-2231: wrong-typed containers read as absent ------------------------------


@pytest.mark.parametrize("anchors", [5, 2.5, True])
def test_non_list_anchors_fall_back_to_the_flat_offset(anchors):
    side = {"bookmarks": [_bm(300.0)], "game_time_offset_s": 10.0,
            "alignment": {"anchors": anchors}}
    (w,) = hr.build_windows(side)
    assert w.start_s == 290.0


@pytest.mark.parametrize("lines", [5, 2.5, True])
def test_non_list_pgr_lines_read_as_no_annotation(lines):
    assert hr.annotations_for({"lines": lines}, 0.0, 999.0) == ()
    (w,) = hr.build_windows({"bookmarks": [_bm(300.0)]}, pgr_report={"lines": lines})
    assert w.annotations == ()


@pytest.mark.parametrize("side", [[], "x", None, 5])
def test_offset_and_video_time_take_a_non_dict_sidecar(side):
    assert hr.offset_for(side, 10.0) == 0.0
    assert hr.video_time_for(side, 10.0) == 10.0


@pytest.mark.parametrize("gt", [None, "junk", float("nan"), HUGE],
                         ids=["none", "junk", "nan", "huge"])
def test_offset_for_takes_a_non_numeric_game_time(gt):
    side = {"alignment": {"anchors": [{"game_time": 0.0, "offset_s": 4.0},
                                      {"game_time": 100.0, "offset_s": 9.0}]}}
    assert hr.offset_for(side, gt) == 4.0


# -- S144-T-2232: an inverted or non-finite window never reaches ffmpeg ---------------


def test_inverted_window_is_dropped():
    s = hr.ReelSettings(death_before_s=-50.0)
    assert hr.build_windows({"bookmarks": [_bm(300.0)]}, s) == []


def test_non_finite_window_is_dropped():
    for s in (hr.ReelSettings(pad_after_s=float("inf")),
              hr.ReelSettings(pad_before_s=float("nan"))):
        assert hr.build_windows({"bookmarks": [_bm(300.0)]}, s) == []


def test_offset_overflow_to_infinity_is_dropped():
    side = {"bookmarks": [_bm(300.0)],
            "alignment": {"anchors": [{"game_time": 0.0, "offset_s": 1.7e308}]}}
    side["bookmarks"][0]["game_time"] = 1.7e308
    assert hr.build_windows(side) == []


def test_zero_length_window_is_dropped_but_a_real_one_kept():
    # end == clamped start (0) is dropped, as before; a normal window is kept.
    side = {"bookmarks": [_bm(10.0), _bm(300.0)],
            "alignment": {"anchors": [{"game_time": 0.0, "offset_s": -13.0}]}}
    ws = hr.build_windows(side)
    assert [round(w.start_s, 3) for w in ws] == [267.0]


# -- S144-T-2233: the reel never lands in the shared recordings dir -------------------


def _reid(p, match_id, stem=None):
    doc = json.loads(p.read_text(encoding="ascii"))
    doc["match_id"] = match_id
    q = p.with_name((stem or p.stem) + ".json")
    q.write_text(json.dumps(doc), encoding="ascii")
    if q != p:
        p.unlink()
    return q


def test_empty_sanitised_id_gets_its_own_folder(tmp_path):
    p = _write_side(tmp_path, _sidecar([_death(300)], offset=0.0))
    q = _reid(p, "!!!", stem="\u00e9\u00e8")
    ff, fp = _tools(tmp_path)
    res = hr.build_reel(q, ffmpeg=ff, ffprobe=fp, runner=FakeFF())
    assert res.status == "ok"
    reel = Path(res.path)
    assert reel.parent != q.parent
    assert reel.parent.parent == q.parent
    assert reel.parent.name


def test_two_unnameable_sidecars_never_share_a_folder(tmp_path):
    p = _write_side(tmp_path, _sidecar([_death(300)], offset=0.0))
    q1 = _reid(p, "", stem="\u00e9")
    p2 = _write_side(tmp_path, _sidecar([_death(300)], offset=0.0, match_id="X"))
    q2 = _reid(p2, "", stem="\u00e8")
    ff, fp = _tools(tmp_path)
    r1 = hr.build_reel(q1, ffmpeg=ff, ffprobe=fp, runner=FakeFF())
    r2 = hr.build_reel(q2, ffmpeg=ff, ffprobe=fp, runner=FakeFF())
    assert r1.status == r2.status == "ok"
    assert Path(r1.path).parent != Path(r2.path).parent
    assert Path(r1.path).is_file() and Path(r2.path).is_file()


@pytest.mark.parametrize("mid", [None, "!!!"])
def test_stem_fallback_is_capped_at_64(tmp_path, mid):
    p = _write_side(tmp_path, _sidecar([_death(300)], offset=0.0))
    q = _reid(p, mid, stem="A" * 100)
    ff, fp = _tools(tmp_path)
    res = hr.build_reel(q, ffmpeg=ff, ffprobe=fp, runner=FakeFF())
    assert res.status == "ok"
    assert Path(res.path).parent.name == "A" * 64


@pytest.mark.parametrize("name", ["NUL", "con", "Aux", "PRN", "com1", "LPT9"])
def test_windows_device_name_is_never_the_folder(name):
    assert hr._reel_dir_name(name, "stem").upper() != name.upper()


def test_reel_dir_name_keeps_a_normal_id():
    assert hr._reel_dir_name("NA1_1001", "x") == "NA1_1001"
    assert hr._reel_dir_name("..\\..\\evil", "x") == "evil"


# -- S144-T-2234: two builds of one match in one process never share a temp dir -------


def test_reentrant_build_of_the_same_match_does_not_delete_the_outer_segments(tmp_path):
    p = _write_side(tmp_path, _sidecar([_death(300), _death(600)], offset=0.0))
    ff, fp = _tools(tmp_path)
    inner = {}

    class Reentrant(FakeFF):
        def __call__(self, cmd, **kw):
            res = super().__call__(cmd, **kw)
            if not inner:
                inner["res"] = hr.build_reel(p, ffmpeg=ff, ffprobe=fp, runner=FakeFF())
            return res

    outer = hr.build_reel(p, ffmpeg=ff, ffprobe=fp, runner=Reentrant())
    assert inner["res"].status == "ok"
    assert outer.status == "ok", outer.detail
    left = [c.name for c in (p.parent / "NA1_1001").iterdir()]
    assert left == ["deaths.mp4"]


# -- S144-T-2235: the write-back keeps what another writer changed during the cut -----


def test_write_back_keeps_a_concurrent_sidecar_edit(tmp_path):
    p = _write_side(tmp_path, _sidecar([_death(300)], offset=0.0))
    ff, fp = _tools(tmp_path)

    class Pinning(FakeFF):
        def __call__(self, cmd, **kw):
            d = json.loads(p.read_text(encoding="ascii"))
            d["pinned"] = True
            p.write_text(json.dumps(d), encoding="ascii")
            return super().__call__(cmd, **kw)

    res = hr.build_reel(p, ffmpeg=ff, ffprobe=fp, runner=Pinning())
    assert res.status == "ok"
    doc = json.loads(p.read_text(encoding="ascii"))
    assert doc["pinned"] is True
    assert doc["death_reel"]["status"] == "ok"


def test_sidecar_deleted_during_the_cut_is_not_resurrected(tmp_path):
    p = _write_side(tmp_path, _sidecar([_death(300)], offset=0.0))
    ff, fp = _tools(tmp_path)

    class Deleting(FakeFF):
        def __call__(self, cmd, **kw):
            if p.exists():
                p.unlink()
            return super().__call__(cmd, **kw)

    res = hr.build_reel(p, ffmpeg=ff, ffprobe=fp, runner=Deleting())
    assert res.status == "error"
    assert not p.exists()
    assert not (p.parent / "NA1_1001" / "deaths.mp4").exists()


@pytest.mark.parametrize("body", ["[]", "\"x\"", "5", "null"])
def test_sidecar_turned_non_object_during_the_cut_is_an_error(tmp_path, body):
    p = _write_side(tmp_path, _sidecar([_death(300)], offset=0.0))
    ff, fp = _tools(tmp_path)

    class Clobbering(FakeFF):
        def __call__(self, cmd, **kw):
            p.write_text(body, encoding="ascii")
            return super().__call__(cmd, **kw)

    res = hr.build_reel(p, ffmpeg=ff, ffprobe=fp, runner=Clobbering())
    assert res.status == "error"
    assert p.read_text(encoding="ascii") == body
    assert not (p.parent / "NA1_1001" / "deaths.mp4").exists()


# -- S144-T-2236: a failed record write never leaves an untracked reel ----------------


def test_failed_sidecar_write_removes_the_untracked_reel(tmp_path, monkeypatch):
    p = _write_side(tmp_path, _sidecar([_death(300)], offset=0.0))
    before = p.read_bytes()
    ff, fp = _tools(tmp_path)

    def boom(path, data):
        raise PermissionError(5, "denied")

    monkeypatch.setattr(hr, "_atomic_write_json", boom)
    prog = []
    res = hr.build_reel(p, ffmpeg=ff, ffprobe=fp, runner=FakeFF(), progress=prog.append)
    assert res.status == "error"
    assert prog[-1] == -1
    assert not (p.parent / "NA1_1001" / "deaths.mp4").exists()
    assert not (p.parent / "NA1_1001").exists()
    assert p.read_bytes() == before


# -- S144-T-2237: the ffmpeg error text reaches the log, ASCII and capped -------------


def test_cut_failure_logs_ffmpeg_stderr(tmp_path, caplog):
    p = _write_side(tmp_path, _sidecar([_death(300)], offset=0.0))
    ff, fp = _tools(tmp_path)
    with caplog.at_level(logging.WARNING, logger="core.highlight_reel"):
        res = hr.build_reel(p, ffmpeg=ff, ffprobe=fp, runner=FakeFF(fail_on="cut"))
    assert res.status == "error"
    assert res.detail == "cut 0 failed rc=1"
    assert "boom" in caplog.text


def test_stderr_tail_is_ascii_single_line_and_capped():
    noisy = b"\xff\xfe line1\r\nline2\x1b[31m" + b"x" * 5000 + b" END"
    res = subprocess.CompletedProcess(["ff"], 1, b"", noisy)
    tail = hr._stderr_tail(res)
    assert tail.isascii()
    assert "\n" not in tail and "\r" not in tail and "\x1b" not in tail
    assert len(tail) <= 300
    assert tail.endswith("END")
    short = hr._stderr_tail(subprocess.CompletedProcess(["ff"], 1, b"", b"\xff bad\x1b[0m\x07 end\x00"))
    assert short.isascii()
    assert all(" " <= c <= "~" for c in short), repr(short)
    assert short.endswith("end")
    assert hr._stderr_tail(subprocess.CompletedProcess(["ff"], 1, None, None)) == ""
    assert hr._stderr_tail(subprocess.CompletedProcess(["ff"], 1, "", "txt err")) == "txt err"


# -- S144-T-2238: a BOM-prefixed sidecar is read, not refused -------------------------


def test_bom_sidecar_builds(tmp_path):
    p = _write_side(tmp_path, _sidecar([_death(300)], offset=0.0))
    p.write_bytes(b"\xef\xbb\xbf" + p.read_bytes())
    ff, fp = _tools(tmp_path)
    res = hr.build_reel(p, ffmpeg=ff, ffprobe=fp, runner=FakeFF())
    assert res.status == "ok", res.detail
    assert not p.read_bytes().startswith(b"\xef\xbb\xbf")


def test_bom_sidecar_previews(tmp_path, capsys, monkeypatch):
    p = _write_side(tmp_path, _sidecar([_death(300)], offset=0.0))
    p.write_bytes(b"\xef\xbb\xbf" + p.read_bytes())
    monkeypatch.setattr(hr, "locate_ffmpeg", lambda *a, **k: None)
    assert hr.main([str(p)]) == 0
    assert "1 window(s)" in capsys.readouterr().out


# -- S144-T-2239: a non-str ffmpeg_path is not read as a cwd-relative file ------------


@pytest.mark.parametrize("val", [123, 1.5, ["ffmpeg"], True])
def test_non_str_config_ffmpeg_path_is_ignored(tmp_path, monkeypatch, val):
    monkeypatch.chdir(tmp_path)
    for name in ("123", "1.5", "['ffmpeg']", "True"):
        (tmp_path / name).write_bytes(b"")
    cfg = tmp_path / "coach_settings.json"
    cfg.write_text(json.dumps({"obs": {"record": {"ffmpeg_path": val}}}), encoding="ascii")
    assert hr.locate_ffmpeg(cfg, which=lambda n: "/path/" + n) == "/path/ffmpeg"


def test_str_config_ffmpeg_path_still_wins(tmp_path):
    exe = tmp_path / "ffmpeg.exe"
    exe.write_bytes(b"")
    cfg = tmp_path / "coach_settings.json"
    cfg.write_text(json.dumps({"obs": {"record": {"ffmpeg_path": str(exe)}}}), encoding="ascii")
    assert hr.locate_ffmpeg(cfg, which=lambda n: None) == str(exe)
