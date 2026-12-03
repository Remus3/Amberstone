"""True-audit (s144 lane 8) tests for tools/gated_g426_pgr_edge.py.

The G4-26 grader replays a sampled /api/state stream through the Python mirror
of the page's view router. These pin four findings (S144-T-2082..2085):

- S144-T-2082: the sample must keep JavaScript truthiness. main.js reads
  ``const phase = lcu && lcu.phase`` and tests ``!phase``; a truthy non-string
  phase is NOT a null phase there, so it must not arm the in-game sticky here.
  ``live`` is ``!!(lc && Object.keys(lc).length)``: a non-empty array or string
  has keys, a number or boolean has none.
- S144-T-2083: on a window where the game did NOT end (NO_EVIDENCE), a trailing
  edge is not the game-end edge, so the end-edge fields (edge_phase,
  last_in_game_to_edge_s, fix_path_exercised, pre_fix_would_fire) stay empty;
  the edge is counted as unended_tail_edges.
- S144-T-2084: the sample clock is monotonic, so a wall-clock step inside the
  window cannot move the END_SPAN_S judgment.
- S144-T-2085: --interval is bounded (MAX_INTERVAL_S) and refused before any
  probe; main() maps only ValueError / OSError to REFUSED exit 2, so a
  programming error is not read as a usage refusal.

No game, no network: every probe and sleep is injected.
"""
from __future__ import annotations

import io
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from dashboard import view_router_state as v  # noqa: E402
from tools import gated_g426_pgr_edge as g  # noqa: E402

_LC = {"game_time_s": 600, "level": 11}
_UNSET = object()
_SENTINEL_TOKEN = "SENTINEL"


def _st(phase=None, mode="sr", live=True, lc=_UNSET):
    lcu = {"phase": phase} if phase is not None else {}
    if lc is _UNSET:
        lc = dict(_LC) if live else {}
    return {"lcu": lcu, "mode_key": mode, "liveclient": lc}


def _tail(phase=None):
    return [_st(phase, "client", False)] * (int(g.END_SPAN_S) + 2)


def _stream(states):
    return [g.sample_from_state(s, None, float(i)) for i, s in enumerate(states)]


def _grade(states):
    return g.grade_stream(_stream(states))


def _js_page_sticky(states):
    """The page's sticky after each state, straight from the mirror on the RAW
    phase and the JS live test, with no sampler in between (the oracle)."""
    sticky = None
    mode = None
    for s in states:
        if s["mode_key"] in v.IN_GAME_MODES:
            mode = s["mode_key"]
        lcu = s["lcu"] if isinstance(s["lcu"], dict) else {}
        sticky = v.derive_view(lcu.get("phase"), mode, sticky, live=True).game_started
    return sticky


# --- S144-T-2082: JavaScript truthiness of phase and live -------------------

@pytest.mark.parametrize("phase", [5, 1.5, True, [1], {"a": 1}, ["EndOfGame"]])
def test_truthy_non_string_phase_is_not_a_null_phase(phase):
    s = g.sample_from_state(_st(phase), None, 0.0)
    # Truthy in JS: never null, never equal to a phase literal.
    assert s["phase"] is not None
    assert isinstance(s["phase"], str)
    assert s["phase"] not in v._STICKY_CLEAR_PHASES
    assert s["phase"] not in ("ChampSelect", "GameStart", "InProgress")


@pytest.mark.parametrize("phase", [0, 0.0, False, "", float("nan")])
def test_falsy_phase_reads_as_null(phase):
    assert g.sample_from_state(_st(phase), None, 0.0)["phase"] is None


@pytest.mark.parametrize("phase", [5, True, [1], {"a": 1}])
def test_truthy_non_string_phase_game_never_arms_like_the_page(phase):
    states = [_st(phase)] * 4
    # The page (mirror on the raw value) never arms: phase is truthy.
    assert _js_page_sticky(states) is None
    res = _grade(states + _tail("EndOfGame"))
    assert res["verdict"] == "EDGE_MISSED"
    assert res["miss_cause"] == "not_armed_at_end"
    assert res["null_phase_live_samples"] == 0


def test_non_string_phase_output_is_strict_json():
    rc, out, raw = _run([_st({"a": 1}), _st([2])] + _tail("EndOfGame"))
    assert rc == 3
    json.loads(raw)
    assert all(isinstance(k, str) for k in out["phase_counts"])


@pytest.mark.parametrize("lc,live", [
    (["x"], True), ("abc", True), ({"k": 1}, True),
    ([], False), ("", False), ({}, False), (5, False), (True, False),
    (0, False), (None, False),
])
def test_live_follows_object_keys(lc, live):
    assert g.sample_from_state(_st(lc=lc), None, 0.0)["live"] is live


def test_string_phase_kept_verbatim():
    for phase in ("EndOfGame", "Reconnect", "None"):
        assert g.sample_from_state(_st(phase), None, 0.0)["phase"] == phase


# --- S144-T-2083: end-edge fields only on an ended window -------------------

def test_stale_lobby_at_window_end_reports_no_end_edge():
    res = _grade([_st(None, "aram")] * 20 + [_st("Lobby", "aram")])
    assert res["verdict"] == "NO_EVIDENCE"
    assert res["edge_phase"] is None
    assert res["last_in_game_to_edge_s"] is None
    assert res["fix_path_exercised"] is False
    assert res["pre_fix_would_fire"] is False
    assert res["unended_tail_edges"] == 1
    assert res["mid_game_edges"] == 0


def test_short_non_live_tail_edge_is_unconfirmed():
    res = _grade([_st(), _st("EndOfGame", "sr", False)])
    assert res["verdict"] == "NO_EVIDENCE"
    assert res["edge_phase"] is None
    assert res["fix_path_exercised"] is False
    assert res["unended_tail_edges"] == 1


def test_explicit_in_progress_short_tail_pre_fix_not_reported():
    res = _grade([_st("InProgress"), _st("EndOfGame", "sr", False)])
    assert res["verdict"] == "NO_EVIDENCE"
    assert res["pre_fix_would_fire"] is False


def test_ended_window_keeps_the_end_edge_fields():
    res = _grade([_st(), _st(), _st()] + _tail("EndOfGame"))
    assert res["verdict"] == "EDGE_DELIVERED"
    assert res["edge_phase"] == "EndOfGame"
    assert res["fix_path_exercised"] is True
    assert res["last_in_game_to_edge_s"] == 1.0
    assert res["unended_tail_edges"] == 0
    res = _grade([_st("InProgress")] * 2 + _tail("WaitingForStats"))
    assert res["pre_fix_would_fire"] is True
    assert res["unended_tail_edges"] == 0


def test_mid_game_edge_count_unchanged_on_unended_window():
    res = _grade([_st(), _st("Lobby"), _st(), _st()])
    assert res["mid_game_edges"] == 1
    assert res["unended_tail_edges"] == 0


# --- S144-T-2084: monotonic sample clock -------------------------------------

def test_probe_once_stamps_the_monotonic_clock(monkeypatch):
    import tools.gated_live_probe as glp
    monkeypatch.setattr(glp, "_get_json", lambda url, token=None: ({}, None))
    wall = iter([1.0e9, 1.0e9 - 3600.0])
    mono = iter([50.0, 51.0])
    fake = SimpleNamespace(time=lambda: next(wall), monotonic=lambda: next(mono),
                           sleep=lambda _s: None)
    monkeypatch.setattr(g, "time", fake)
    assert g._probe_once()["t"] == 50.0
    assert g._probe_once()["t"] == 51.0


def test_probe_once_passes_no_relay_token(monkeypatch):
    import tools.gated_live_probe as glp
    seen = {}

    def _fake(url, token=_SENTINEL_TOKEN):
        seen["url"], seen["token"] = url, token
        return None, "URLError: down"
    monkeypatch.setattr(glp, "_get_json", _fake)
    s = g._probe_once()
    assert s["dash_down"] is True
    assert seen["token"] is None
    assert seen["url"].endswith("/api/state")


# --- S144-T-2085: bounded interval, narrow REFUSED mapping -------------------

def _args(*extra):
    return g.build_parser().parse_args(["sample", *extra])


def _boom(*_a, **_k):
    raise AssertionError("probe or sleep reached before validation")


@pytest.mark.parametrize("interval", ["1e10", "86400", "60.5", "1e300"])
def test_interval_over_cap_refused_before_any_probe(interval):
    with pytest.raises(ValueError):
        g.run(_args("--samples", "2", "--interval", interval), probe=_boom, sleep=_boom)


def test_interval_at_cap_accepted():
    assert g.MAX_INTERVAL_S == 60.0
    slept = []
    feed = iter(_stream([_st(None, "client", False)] * 2))
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = g.run(_args("--samples", "2", "--interval", "60"),
                   probe=lambda: next(feed), sleep=slept.append)
    assert rc == 4
    assert slept == [60.0]


@pytest.mark.parametrize("exc", [KeyError("k"), TypeError("t"), AttributeError("a")])
def test_main_does_not_mask_a_programming_error(monkeypatch, exc):
    def _raise(_args):
        raise exc
    monkeypatch.setattr(g, "run", _raise)
    with pytest.raises(type(exc)):
        g.main(["sample", "--samples", "1"])


@pytest.mark.parametrize("exc", [ValueError("bad"), OSError("pipe")])
def test_main_refuses_value_and_os_errors(monkeypatch, capsys, exc):
    def _raise(_args):
        raise exc
    monkeypatch.setattr(g, "run", _raise)
    assert g.main(["sample", "--samples", "1"]) == 2
    err = capsys.readouterr().err
    assert err.startswith("REFUSED: ")
    err.encode("ascii")


# --- characterization: output stays ASCII strict JSON ------------------------

def _run(states):
    feed = iter(_stream(states))
    args = _args("--samples", str(len(states)), "--interval", "0", "--json")
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = g.run(args, probe=lambda: next(feed), sleep=lambda _s: None)
    raw = buf.getvalue()
    return rc, json.loads(raw), raw


def test_non_ascii_phase_prints_ascii():
    rc, out, raw = _run([_st("Fin\u00e9"), _st()] + _tail("EndOfGame"))
    raw.encode("ascii")
    assert out["verdict"] == "EDGE_DELIVERED"
