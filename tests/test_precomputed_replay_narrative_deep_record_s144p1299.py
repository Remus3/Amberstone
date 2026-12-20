"""The replay narrative reads a too-deep JSON event field as unreadable (S144-P-1299).

core/precomputed_replay_narrative.py parses two per-event JSON fields in a
try that caught ValueError / TypeError but not RecursionError:

- _special_kill: a CHAMPION_SPECIAL_KILL row's raw_json. Any other bad value
  already reads as ("", 0), an unrecognised special kill.
- _moment_impact: a CHAMPION_KILL row's assisting_ids_json. Any other bad
  value already reads as no assists.

build_narrative wraps its whole body in a catch-all, so the RecursionError
did not escape - it threw away the entire narrative instead (ok False, no
summary, no moments) for one bad row. The fix adds RecursionError, and only
RecursionError, to both caught sets, so the one row degrades the way every
other bad value already does and the rest of the match still narrates.
Measured on CPython 3.14: json.loads("[" * 200000 + "]" * 200000) raises
RecursionError.
"""
from __future__ import annotations

import json

import pytest

from core import precomputed_replay_narrative as prn
from tests.test_precomputed_replay_narrative import (
    _only_special,
    _special_kill_blob,
    _synthetic_blob,
)

DEEP = "[" * 200000 + "]" * 200000


def test_premise_deep_document_raises_recursion_error():
    with pytest.raises(RecursionError):
        json.loads(DEEP)


# ---- _special_kill ----------------------------------------------------------

def test_special_kill_reads_a_too_deep_raw_json_as_unrecognised():
    assert prn._special_kill({"raw_json": DEEP}) == ("", 0)


def test_narrative_survives_a_too_deep_special_kill_row():
    result = prn.build_narrative(_special_kill_blob(DEEP, killer_id=2))
    assert result["ok"] is True
    assert result["summary"]
    # The bad row still renders as a moment, like every other malformed
    # raw_json, and the rest of the timeline is intact.
    moments = _only_special(result)
    assert len(moments) == 1
    assert moments[0]["text"]
    assert "None" not in moments[0]["text"]
    types = {m["event_type"] for m in result["key_moments"]}
    assert "ELITE_MONSTER_KILL" in types


def test_special_kill_plain_runtime_error_still_surfaces(monkeypatch):
    # Only RecursionError joins the caught set; a programming error is not
    # swallowed as an unrecognised kill.
    def boom(_s):
        raise RuntimeError("not a parse failure")

    monkeypatch.setattr(prn.json, "loads", boom)
    with pytest.raises(RuntimeError, match="not a parse failure"):
        prn._special_kill({"raw_json": "{}"})


# ---- _moment_impact assists -------------------------------------------------

def _assist_kill(assists):
    return {
        "event_type": "CHAMPION_KILL",
        "timestamp_ms": 900000,
        "killer_id": 2,
        "victim_id": 7,
        "assisting_ids_json": assists,
    }


def test_moment_impact_reads_too_deep_assists_as_no_assists():
    base = prn._moment_impact(_assist_kill(None), 1)
    assert prn._moment_impact(_assist_kill(DEEP), 1) == base


def test_moment_impact_still_credits_a_real_assist():
    # Positive control: the operator in a well-formed list is still boosted.
    base = prn._moment_impact(_assist_kill(None), 1)
    assert prn._moment_impact(_assist_kill("[1, 3]"), 1) == base + 10.0


def test_narrative_survives_a_too_deep_assists_row():
    blob = _synthetic_blob()
    blob["events"].append(_assist_kill(DEEP))
    result = prn.build_narrative(blob)
    assert result["ok"] is True
    assert result["summary"]
    assert any(m["event_type"] == "CHAMPION_KILL" and m["clock"] == "15:00"
               for m in result["key_moments"])


def test_moment_impact_plain_runtime_error_still_surfaces(monkeypatch):
    def boom(_s):
        raise RuntimeError("not a parse failure")

    monkeypatch.setattr(prn.json, "loads", boom)
    with pytest.raises(RuntimeError, match="not a parse failure"):
        prn._moment_impact(_assist_kill("[1]"), 1)
