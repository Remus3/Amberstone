"""RM-2215: gated tools check an explicit epoch window, not the OS's time_t.

Windows raises OSError for a local time before 1970 or past about year 3000;
Linux (64-bit time_t) converts it. A tool that leaned on that error answered
differently per platform. Every test here swaps in conversions that accept
anything, so it proves the tool's own check on either platform. The CLI tests
marked "native" run without the stub: there Windows used to end in a traceback.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from tools import gated_g312_aram_debounce_lag as g312
from tools import gated_g419_cache_freeze as g419
from tools import gated_g505_mode_mods as g505
from tools import gated_g506_debounce_lag as g506
from tools import gated_lx01_draft_check as lx01
from tools import gated_tft15_planner as tft15
from tools import gated_y01_chain_report as y01

YEAR_3000 = 32_503_680_000.0  # 3000-01-01T00:00:00Z
OUT = [-1e10, -1.0, YEAR_3000, 1e11, 1e300]
IN = [0.0, 1_793_000_000.0, YEAR_3000 - 1]
OUT_ISO = ["0001-01-02T00:00:00", "1969-12-30T00:00:00", "3000-01-01T00:00:00",
           "9999-12-30T00:00:00"]
IN_ISO = ["1970-01-01T00:00:00", "2026-10-27T18:00:00", "2999-12-31T23:59:59"]


class _Lenient(datetime):
    """A datetime whose epoch and zone conversions never raise; local is UTC."""

    @classmethod
    def fromtimestamp(cls, _ts, tz=None):
        return cls(2000, 1, 1, tzinfo=tz)

    def timestamp(self):
        zone = self.tzinfo or timezone.utc
        aware = datetime.combine(self.date(), self.time(), zone)
        return (aware - datetime(1970, 1, 1, tzinfo=timezone.utc)).total_seconds()

    def astimezone(self, tz=None):
        return self if self.tzinfo else self.replace(tzinfo=timezone.utc)


@pytest.fixture
def lenient(monkeypatch):
    for mod in (g312, g419, g505, g506, lx01, tft15, y01):
        monkeypatch.setattr(mod, "datetime", _Lenient)


CONVERTERS = {
    "g312": g312._from_ts,
    "g506": g506._from_ts,
    "y01": y01._iso,
    "g505": lambda ts: g505.row_time({"ts": ts}),
}


@pytest.mark.parametrize("ts", OUT)
@pytest.mark.parametrize("tool", sorted(CONVERTERS))
def test_an_epoch_outside_the_window_is_refused(lenient, tool, ts):
    assert CONVERTERS[tool](ts) is None


@pytest.mark.parametrize("ts", IN)
@pytest.mark.parametrize("tool", sorted(CONVERTERS))
def test_an_epoch_inside_the_window_is_kept(lenient, tool, ts):
    assert CONVERTERS[tool](ts) is not None


def _raises_to_none(fn):
    def call(text):
        try:
            return fn(text)
        except ValueError:
            return None
    return call


PARSERS = {
    "g419": _raises_to_none(g419.parse_started_at),
    "lx01": lx01.parse_when,
    "tft15": _raises_to_none(tft15._since),
    "y01": _raises_to_none(y01._parse_since),
}


@pytest.mark.parametrize("zone", ["", "+00:00"])
@pytest.mark.parametrize("text", OUT_ISO)
@pytest.mark.parametrize("tool", sorted(PARSERS))
def test_an_iso_time_outside_the_window_is_refused(lenient, tool, text, zone):
    assert PARSERS[tool](text + zone) is None


@pytest.mark.parametrize("zone", ["", "+00:00"])
@pytest.mark.parametrize("text", IN_ISO)
@pytest.mark.parametrize("tool", sorted(PARSERS))
def test_an_iso_time_inside_the_window_is_kept(lenient, tool, text, zone):
    assert PARSERS[tool](text + zone) is not None


@pytest.mark.parametrize("text", OUT_ISO)
def test_g506_aware_wall_outside_the_window_is_unknown(lenient, text):
    assert g506._wall({"wall": text + "+00:00"}) is None


@pytest.mark.parametrize("text", IN_ISO)
def test_g506_aware_wall_inside_the_window_is_kept(lenient, text):
    assert g506._wall({"wall": text + "+00:00"}) == datetime.fromisoformat(text)


@pytest.mark.parametrize("ts", [-1e10, 1e11])
@pytest.mark.parametrize(("tool", "mode"), [(g312, "aram"), (g506, "arena")])
def test_a_slow_row_outside_the_window_makes_the_trace_unusable(
        lenient, tmp_path, tool, mode, ts):
    row = {"ts": ts, "mode": mode, "phase": "coach", "dur_ms": 25000}
    path = tmp_path / "trace.jsonl"
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")
    rows, usable = tool._load_trace(path)
    assert rows == [row]
    assert usable is False
    assert tool.slow_calls(rows) == []


@pytest.mark.parametrize("ts", [*OUT, float("nan"), float("inf")])
def test_y01_epoch_since_outside_the_window_is_refused(ts):
    with pytest.raises(ValueError, match="1970"):
        y01._parse_since(repr(ts))


@pytest.mark.parametrize("ts", IN)
def test_y01_epoch_since_inside_the_window_is_kept(ts):
    assert y01._parse_since(repr(ts)) == ts


@pytest.mark.parametrize(("epoch", "kept"), [(-1e9, 0), (1_793_000_000.0, 1), (1e11, 0)])
def test_y01_log_line_outside_the_window_is_dropped(tmp_path, monkeypatch, epoch, kept):
    line = f"10:00:00.000 INFO     rc.app.lifecycle {y01.GAME_ENDED}\n"
    path = tmp_path / "2026-11-02.log"
    path.write_text(line, encoding="utf-8")
    assert y01._LINE.match(line.rstrip("\n")), "the fixture line must parse"
    monkeypatch.setattr(y01, "time", SimpleNamespace(mktime=lambda _t: epoch, time=time.time))
    assert len(y01._events(tmp_path, None)) == kept


@pytest.mark.parametrize("stub", [False, True], ids=["native", "lenient"])
@pytest.mark.parametrize(("day", "kept"), [
    ("1960.01.01", 0), ("1969.12.31", 0), ("1970.01.01", 1), ("2026.01.02", 1),
    ("2999.12.31", 1), ("3000.01.01", 0), ("9999.12.31", 0)])
def test_tft15_log_line_outside_the_window_is_dropped(request, day, kept, stub):
    if stub:
        request.getfixturevalue("lenient")
    line = (f"[{day}-00.00.00:000][123]TFT: [Client] TFTPlannerSubsystem_1: "
            "Player TeamPlanner data saved.")
    assert len(tft15.scan_log_lines([line])) == kept


# -- the command lines -----------------------------------------------------------

@pytest.mark.parametrize("stub", [False, True], ids=["native", "lenient"])
@pytest.mark.parametrize("since", ["1960-01-01T00:00", "9999-12-31T23:59"])
def test_every_cli_refuses_an_out_of_window_time(
        tmp_path, monkeypatch, capsys, request, since, stub):
    if stub:
        request.getfixturevalue("lenient")

    def no_lcu(*_a, **_k):
        raise AssertionError("the refusal comes before any LCU read")

    monkeypatch.setattr(tft15, "snapshot", no_lcu)
    for mod, argv in (
            (y01, ["--root", str(tmp_path), "--no-db", "--since", since]),
            (tft15, ["snapshot", "--since", since])):
        with pytest.raises(SystemExit) as exc:
            mod.main(argv)
        assert exc.value.code == 2
        assert "--since" in capsys.readouterr().err
    assert lx01.main(["grade", "--db", str(tmp_path / "x.db"), "--since", since]) == 2
    assert "--since: not an ISO time" in capsys.readouterr().err
    assert g419.main(["respawns", "--started-at", since, "--root", str(tmp_path)]) == 2
    assert "outside the representable local range" in capsys.readouterr().err
