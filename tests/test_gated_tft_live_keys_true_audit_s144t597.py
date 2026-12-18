"""tools/gated_tft_live_keys.py - true-audit hardening (s144 lane true-audit cycle 597).

One test group per finding (S144-T-2428..2435). Every fixture is synthetic:
placeholder unit names, no Riot id, tmp_path only, the live data file is never
read.
"""
from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

from tests._module_view import bind_subprocess
from tools import gated_tft_live_keys as g

T0 = 1_800_000_000.0
CLEAN = {"readers": [], "hits": [], "sequence": [], "writer_hits": 0, "files_scanned": 1}
HEAD = set(g.KEYS) | {"degraded"}


def _live(path: Path, mtime: float, **over) -> Path:
    data = {"mode": "tft_live", "stage_round": "3-2", "bench_units": ["UnitB"],
            "shop_units": ["UnitC"], "unit_swap": "swap x", "augment_select": False,
            "degraded": False, "degraded_message": ""}
    data.update(over)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    os.utime(path, (mtime, mtime))
    return path


def _clean_census(monkeypatch):
    monkeypatch.setattr(g, "census", lambda root, files=None: dict(CLEAN))


# -- S144-T-2428: --need below 1 was a PASS on no evidence at all -------------------

@pytest.mark.parametrize("need", [0, -1])
def test_verdict_refuses_a_need_below_one(need):
    # 0 rounds >= 0 needed read PASS with no live write, no file at all.
    with pytest.raises(ValueError, match="need"):
        g.verdict([{"kind": "absent"}], CLEAN, need, None)


@pytest.mark.parametrize("need", ["0", "-3"])
def test_main_refuses_a_need_below_one_with_exit_3(tmp_path, monkeypatch, capsys, need):
    _clean_census(monkeypatch)
    assert g.main(["--data-root", str(tmp_path), "--need", need]) == 3
    cap = capsys.readouterr()
    assert "PASS" not in cap.out and "--need" in cap.err


# -- S144-T-2429: a bad --interval raised after the first sample ------------------

@pytest.mark.parametrize("interval", ["-1", "nan", "inf", "1e300", "601"])
def test_main_refuses_a_bad_interval_before_sampling(tmp_path, monkeypatch, capsys, interval):
    _clean_census(monkeypatch)
    # collect's sleep default is bound at import, so patch collect itself: an
    # inf interval slept forever on the old code and -1 / nan raised after the
    # first read.
    monkeypatch.setattr(g, "collect", lambda *a, **k: pytest.fail("sampled"))
    assert g.main(["--data-root", str(tmp_path), "--samples", "3",
                   "--interval", interval]) == 3
    assert "--interval" in capsys.readouterr().err


def test_main_keeps_a_sane_interval(tmp_path, monkeypatch):
    _clean_census(monkeypatch)
    seen = []

    def spy(path, head, samples, interval, sleep=None):
        seen.append(interval)
        return []

    monkeypatch.setattr(g, "collect", spy)
    assert g.main(["--data-root", str(tmp_path), "--samples", "2", "--interval", "600"]) == 1
    assert g.main(["--data-root", str(tmp_path), "--samples", "2", "--interval", "0"]) == 1
    assert seen == [600.0, 0.0]


# -- S144-T-2430: a bad --since tracebacked; usage errors read as FAIL (2) ---------

@pytest.mark.parametrize("since", ["yesterday", "2026-13-40", "0001-01-01T00:00",
                                   "9999-12-31T23:59", "9999-12-31T23:59+00:00"])
def test_main_refuses_an_unusable_since_with_exit_3(tmp_path, monkeypatch, capsys, since):
    _clean_census(monkeypatch)
    assert g.main(["--data-root", str(tmp_path), "--since", since]) == 3
    assert "--since" in capsys.readouterr().err


class _LenientDatetime(datetime):
    """A datetime whose epoch conversions never raise, as on a 64-bit time_t."""

    def timestamp(self):
        epoch = datetime(1970, 1, 1, tzinfo=self.tzinfo)
        return (self - epoch).total_seconds()

    @classmethod
    def fromtimestamp(cls, _ts, _tz=None):
        return cls(2000, 1, 1)


@pytest.mark.parametrize("since", ["0001-01-01T00:00", "1969-12-31T00:00",
                                   "9999-12-31T23:59", "9999-12-31T23:59+00:00"])
def test_since_range_is_checked_not_left_to_the_os(tmp_path, monkeypatch, capsys, since):
    # RM-2211: Windows raised OSError for these, Linux converted them (exit 1).
    _clean_census(monkeypatch)
    monkeypatch.setattr(g, "datetime", _LenientDatetime)
    assert g.main(["--data-root", str(tmp_path), "--since", since]) == 3
    assert "--since" in capsys.readouterr().err


@pytest.mark.parametrize("since", ["1970-01-02T00:00", "2026-10-27T18:00",
                                   "2999-12-31T00:00+00:00"])
def test_since_range_keeps_a_plausible_value(since, monkeypatch):
    monkeypatch.setattr(g, "datetime", _LenientDatetime)
    assert g._SINCE_MIN_S <= g._parse_since(since) < g._SINCE_MAX_S


def test_argparse_errors_exit_3_not_the_fail_code(tmp_path, monkeypatch, capsys):
    # Exit 2 is FAIL ("RM-292 (c) refuted: do not delete"); argparse's own exit
    # 2 on a typo read as a refutation.
    _clean_census(monkeypatch)
    for argv in (["--samples", "x"], ["--need", "1.5"], ["--bogus"]):
        with pytest.raises(SystemExit) as exc:
            g.main(["--data-root", str(tmp_path), *argv])
        assert exc.value.code == 3
    capsys.readouterr()


def test_since_still_parses_a_good_value(tmp_path, monkeypatch):
    _clean_census(monkeypatch)
    assert g.main(["--data-root", str(tmp_path), "--since", "2026-10-27T18:00"]) == 1


# -- S144-T-2431: a deeply nested live file raised RecursionError ------------------

def test_snapshot_reads_a_deeply_nested_file_as_unreadable(tmp_path):
    p = tmp_path / "deep.json"
    p.write_text("[" * 200_000 + "]" * 200_000, encoding="utf-8")
    snap = g.snapshot(p, HEAD)
    assert snap["kind"] == "unreadable" and "mtime" in snap


# -- S144-T-2432: a key inside a larger string literal was invisible --------------

def test_census_counts_a_key_embedded_in_a_string_as_a_reader(tmp_path):
    files = {
        "a/inline_js.py": "JS = 'const s = data.shop_units.length;'\n",
        "a/jpath.py": "def f(q):\n    return q('$.bench_units[0]')\n",
        "a/fstr.py": "def f(d):\n    return f'{d}.unit_swap'\n",
        "a/doc.py": "def f():\n    '''Reads bench_units.'''\n    return 1\n",
        "tft/tft_vision_reader.py": "P = '{\"bench_units\": []}'\n",
    }
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")
    cen = g.census(tmp_path, list(files))
    readers = {(h["file"], h["key"], h["role"]) for h in cen["readers"]}
    assert readers == {("a/inline_js.py", "shop_units", "embedded"),
                       ("a/jpath.py", "bench_units", "embedded"),
                       ("a/fstr.py", "unit_swap", "embedded")}
    # listed but never counted: upstream prompt text, a docstring never listed
    assert any(h["file"] == "tft/tft_vision_reader.py" and h["role"] == "embedded"
               for h in cen["hits"])
    assert not any(h["file"] == "a/doc.py" for h in cen["hits"])
    v, why = g.verdict([], cen, 1, None)
    assert v == "FAIL" and "embedded" in why


def test_census_embedded_hit_reports_the_line_of_the_key(tmp_path):
    rel = "a/multi.py"
    (tmp_path / "a").mkdir()
    (tmp_path / rel).write_text('X = 1\nT = """line one\nshows shop_units here\n"""\n',
                                encoding="utf-8")
    cen = g.census(tmp_path, [rel])
    assert [(h["line"], h["key"]) for h in cen["readers"]] == [(3, "shop_units")]


# -- S144-T-2433: a missing / unparsable / renamed writer ------------------------

def _writer_root(tmp_path: Path, text: str | None) -> Path:
    root = tmp_path / "tree"
    if text is not None:
        (root / g.WRITER_REL).parent.mkdir(parents=True, exist_ok=True)
        (root / g.WRITER_REL).write_text(text, encoding="utf-8")
    else:
        root.mkdir()
    return root


@pytest.mark.parametrize("text", [None, "def broken(:\n", "class T:\n    def _emit(self):\n        out = {'bench_units': []}\n"])
def test_report_never_passes_without_the_head_writer_keys(tmp_path, monkeypatch, text):
    # Before: a missing / unparsable writer raised, and a renamed _write gave an
    # empty HEAD set that silently dropped half the predicate - PASS on need 1.
    _clean_census(monkeypatch)
    root = _writer_root(tmp_path, text)
    _live(tmp_path / "data" / "tft_live_data.json", T0)
    rep = g.report(root, tmp_path, 1, 0.0, 1, None, sleep=lambda s: None)
    assert rep["verdict"] == "INCOMPLETE" and rep["head_writer_keys"] == []
    assert "_write" in rep["reason"]


def test_verdict_with_an_empty_head_set_is_incomplete(tmp_path):
    snaps = [g.snapshot(_live(tmp_path / "f.json", T0), HEAD)]
    assert g.verdict(snaps, CLEAN, 1, None)[0] == "PASS"
    assert g.verdict(snaps, CLEAN, 1, None, set())[0] == "INCOMPLETE"
    assert g.verdict(snaps, CLEAN, 1, None, HEAD)[0] == "PASS"


# -- S144-T-2434: git ls-files unbounded, and a failure tracebacked --------------

def test_tracked_sources_is_bounded(monkeypatch):
    seen = {}

    def fake_run(*a, **kw):
        seen.update(kw)
        return subprocess.CompletedProcess(a, 0, stdout=b"a.py\0", stderr=b"")

    bind_subprocess(monkeypatch, g, run=fake_run)
    assert g.tracked_sources(Path()) == ["a.py"]
    assert 0 < seen["timeout"] <= 300


@pytest.mark.parametrize("exc", [
    FileNotFoundError("git"), subprocess.TimeoutExpired("git", 1),
    subprocess.CalledProcessError(128, "git"),
])
def test_main_refuses_when_the_census_cannot_list_files(tmp_path, monkeypatch, capsys, exc):
    def boom(*a, **kw):
        raise exc

    bind_subprocess(monkeypatch, g, run=boom)
    assert g.main(["--data-root", str(tmp_path)]) == 3
    cap = capsys.readouterr()
    assert "census" in cap.err and "verdict" not in cap.out


# -- S144-T-2435: stat then read paired one file's mtime with another's bytes ------

def test_snapshot_pairs_the_mtime_with_the_bytes_it_read(tmp_path, monkeypatch):
    p = _live(tmp_path / "f.json", T0, stage_round="3-1")
    real_stat = Path.stat

    def racing_stat(self, *a, **kw):
        st = real_stat(self, *a, **kw)
        if self == p:  # the writer replaces the file right after the stat
            _live(p, T0 + 60, stage_round="3-2")
        return st

    monkeypatch.setattr(Path, "stat", racing_stat)
    snap = g.snapshot(p, HEAD)
    expect = {"3-1": T0, "3-2": T0 + 60}[snap["stage_round"]]
    assert snap["mtime"] == expect


def test_snapshot_absent_versus_unreadable_open(tmp_path):
    assert g.snapshot(tmp_path / "none.json", HEAD)["kind"] == "absent"
    assert g.snapshot(tmp_path / "missing_dir" / "x.json", HEAD)["kind"] == "absent"
    d = tmp_path / "adir.json"
    d.mkdir()
    assert g.snapshot(d, HEAD)["kind"] == "unreadable"
