"""scripts/fetch_tft_icons.py CLI contract hardening (S144-T-1989..1994).

The script's exit codes are 0 ok / partial / dry run, 1 bad arguments,
2 offline, 3 the cache could not be written. Measured before the fix (lane 8
cycle 516, probe under _scratch/):

- S144-T-1989: an argparse error (`--set abc`, `--source x`, an unknown flag)
  exited 2, the OFFLINE code, so a caller read a typo as "no source answered".
- S144-T-1990: a repeated category (`--categories champion,champion`) ran the
  category twice and printed "champion 6/3; fetched 6 (lcu 3)" for 3 icons.
- S144-T-1991: `--rate-limit nan` and `-1` silently disabled pacing (0.0) and
  `inf` (or any value past time.sleep's range) died with an OverflowError on
  the second GET to a source.
- S144-T-1992: a write failure under the cache (a file where a directory must
  be, a full disk, a denied path) escaped main as a raw traceback.
- S144-T-1993: a `--root` that does not exist was created, data/tft/icon_cache
  tree and all, at the typo'd path.
- S144-T-1994: `--categories ,` printed "unknown categories ()".

NO NETWORK: every source is the fake from tests/test_tft_icon_cache.py, and
main() always gets sources= so it never lowers this process's priority.
"""
from __future__ import annotations

import json

import pytest

import scripts.fetch_tft_icons as fti
from tests.test_tft_icon_cache import EXTRACT, lcu
from tft.assets import icon_cache as ic


def _root(tmp_path):
    meta = tmp_path / "data" / "meta"
    meta.mkdir(parents=True)
    (meta / "tft_set18_cdragon.json").write_text(json.dumps(EXTRACT), encoding="ascii")
    return tmp_path


def _fill_must_not_run(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("fill_cache ran past a usage error")
    monkeypatch.setattr(ic, "fill_cache", boom)


# -- S144-T-1989: an argparse error is EXIT_USAGE, never the offline code ----------

@pytest.mark.parametrize("argv", [
    ["--set", "abc"],
    ["--source", "bogus"],
    ["--branch", "nightly"],
    ["--limit", "x"],
    ["--no-such-flag"],
])
def test_argparse_error_exits_usage_not_offline(argv, monkeypatch, capsys):
    _fill_must_not_run(monkeypatch)
    with pytest.raises(SystemExit) as info:
        fti.main(argv, sources=[])
    assert info.value.code == fti.EXIT_USAGE == 1
    assert info.value.code != fti.EXIT_OFFLINE
    assert "error:" in capsys.readouterr().err


def test_help_still_exits_zero(capsys):
    with pytest.raises(SystemExit) as info:
        fti.parse_args(["--help"])
    assert info.value.code == 0
    assert "--rate-limit" in capsys.readouterr().out


# -- S144-T-1990: a repeated category runs once -------------------------------------

def test_duplicate_categories_run_once(tmp_path, capsys):
    root = _root(tmp_path)
    rc = fti.main(["--set", "18", "--root", str(root), "--rate-limit", "0",
                   "--categories", "champion,champion, champion"], sources=[lcu()])
    assert rc == fti.EXIT_OK
    out = capsys.readouterr().out
    assert "champion 3/3" in out, out
    assert "fetched 3 (" in out, out
    assert "6/3" not in out and "fetched 6" not in out


def test_duplicate_categories_keep_first_seen_order(tmp_path, capsys, monkeypatch):
    seen = {}

    def fake_fill(n, sources, **kw):
        seen["cats"] = kw["categories"]
        raise ValueError("stop here")
    monkeypatch.setattr(ic, "fill_cache", fake_fill)
    rc = fti.main(["--set", "18", "--root", str(tmp_path),
                   "--categories", "trait,champion,trait,item,champion"], sources=[])
    assert rc == fti.EXIT_USAGE
    assert seen["cats"] == ("trait", "champion", "item")


# -- S144-T-1991: --rate-limit must be a finite, bounded, non-negative number -------

@pytest.mark.parametrize("value", ["nan", "inf", "-inf", "-1", "-0.01", "1e12", "61", "abc"])
def test_rate_limit_rejects_bad_values(value, monkeypatch, capsys):
    _fill_must_not_run(monkeypatch)
    with pytest.raises(SystemExit) as info:
        fti.main(["--set", "18", "--rate-limit", value], sources=[])
    assert info.value.code == fti.EXIT_USAGE
    assert "--rate-limit" in capsys.readouterr().err


@pytest.mark.parametrize("value, want", [("0", 0.0), ("0.5", 0.5), ("60", 60.0)])
def test_rate_limit_accepts_the_bounded_range(value, want, monkeypatch):
    monkeypatch.setattr(ic.LcuSource, "discover", classmethod(lambda cls, **k: None))
    args = fti.parse_args(["--source", "cdragon", "--rate-limit", value])
    assert args.rate_limit == want
    assert fti.build_sources(args)[0].min_interval_s == want


def test_rate_limit_cap_is_bounded():
    # time.sleep(1e12) raises OverflowError on this platform; the cap keeps
    # every accepted interval far inside its range.
    assert 0 < fti.MAX_RATE_LIMIT_S <= 3600


# -- S144-T-1992: a write failure is one error line and exit 3 -----------------------

def test_write_failure_is_one_error_line_not_a_traceback(tmp_path, capsys):
    root = _root(tmp_path)
    (root / "data" / "tft").write_text("not a directory", encoding="ascii")
    rc = fti.main(["--set", "18", "--root", str(root), "--rate-limit", "0"], sources=[lcu()])
    assert rc == fti.EXIT_WRITE == 3
    err = capsys.readouterr().err
    assert err.startswith("fetch_tft_icons: cannot write the icon cache")
    assert "Traceback" not in err and len(err.strip().splitlines()) == 1


def test_disk_full_is_exit_3(tmp_path, capsys, monkeypatch):
    def full(*a, **k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(ic, "fill_cache", full)
    rc = fti.main(["--set", "18", "--root", str(tmp_path)], sources=[])
    assert rc == fti.EXIT_WRITE
    assert "No space left" in capsys.readouterr().err


def test_non_oserror_still_raises(tmp_path, monkeypatch):
    def bug(*a, **k):
        raise KeyError("a real bug must stay loud")
    monkeypatch.setattr(ic, "fill_cache", bug)
    with pytest.raises(KeyError):
        fti.main(["--set", "18", "--root", str(tmp_path)], sources=[])


# -- S144-T-1993: --root must be an existing directory -------------------------------

def test_missing_root_is_usage_and_creates_nothing(tmp_path, monkeypatch, capsys):
    _fill_must_not_run(monkeypatch)
    typo = tmp_path / "typo" / "dir"
    rc = fti.main(["--set", "18", "--root", str(typo)], sources=[lcu()])
    assert rc == fti.EXIT_USAGE
    assert not (tmp_path / "typo").exists()
    assert "--root" in capsys.readouterr().err


def test_root_that_is_a_file_is_usage(tmp_path, monkeypatch):
    _fill_must_not_run(monkeypatch)
    f = tmp_path / "afile"
    f.write_text("x", encoding="ascii")
    assert fti.main(["--set", "18", "--root", str(f)], sources=[]) == fti.EXIT_USAGE


# -- S144-T-1994: an empty category list says so -------------------------------------

@pytest.mark.parametrize("value", [",", "", " , "])
def test_empty_categories_message(value, monkeypatch, capsys):
    _fill_must_not_run(monkeypatch)
    assert fti.main(["--categories", value], sources=[]) == fti.EXIT_USAGE
    err = capsys.readouterr().err
    assert "no categories given" in err
    assert "()" not in err


def test_unknown_category_still_named(monkeypatch, capsys):
    _fill_must_not_run(monkeypatch)
    assert fti.main(["--categories", "champion,bogus"], sources=[]) == fti.EXIT_USAGE
    assert "'bogus'" in capsys.readouterr().err
