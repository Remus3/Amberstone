"""s144 true-audit cycle 551 - modes/shared_vision.py (live vision base reader).

Each test drives the real module function with only its I/O edge replaced
(the :8889 urlopen, the Anthropic client, the liveclient cache snapshot).

- S144-T-2179: an Infinity currentGold / creepScore in the :2999 body raised
  OverflowError out of _liveclient_flat_fields, losing the whole fusion shadow
  record; a junk currentGold also dropped a good level (one shared try).
- S144-T-2180: a wrong-typed envelope piece (non-dict activePlayer, non-str
  summonerName, non-list allPlayers, non-dict scores) raised AttributeError,
  losing the record. Now the bad piece reads as absent.
- S144-T-2181: a bool level / creepScore was recorded as 1 and junk kills /
  deaths / assists (a dict, a 50-digit string) were written into "kda".
- S144-T-2182: an active player with no name matched the first allPlayers row
  with no name (and None championName matched None), so a stranger's cs/kda
  were compared against the CV read.
- S144-T-2183: a NaN CV read reached data/fusion_shadow.jsonl as a bare NaN
  token (not JSON), and a NaN snapshot age read as fresh.
- S144-T-2184: a frame stamped ts=NaN read as age 0 (perfectly fresh) and was
  served; max(0.0, nan) is 0.0.
- S144-T-2185: a non-str b64 (int, list) was served as a frame, and a non-dict
  payload was counted as a fetch failure instead of an empty payload.
- S144-T-2186: read() returned any JSON value the direct-Anthropic path
  parsed (a list, a number, NaN) as the reading and ran _postprocess on it.
  The gate is in read(), not _extract(): dashboard/_screen_read.py's override
  maps a non-object _extract result to {} (its empty_note), and keeps that.
"""
from __future__ import annotations

import io
import json
import math
import time
import urllib.request
from types import SimpleNamespace

import pytest

import core.liveclient_cache as lcc
import modes.shared_vision as sv
from tests._module_view import this_thread_only


def _ap(**kw):
    base = {"summonerName": "Synth#TST1", "currentGold": 1500.0, "level": 9}
    base.update(kw)
    return base


def _row(**scores):
    base = {"kills": 1, "deaths": 2, "assists": 3, "creepScore": 40}
    base.update(scores)
    return {"summonerName": "Synth#TST1", "championName": "Lux", "scores": base}


def _flat(ap, players):
    return sv._liveclient_flat_fields({"activePlayer": ap, "allPlayers": players})


# -- S144-T-2179 -----------------------------------------------------------


def test_infinite_gold_is_dropped_and_level_cs_kda_still_emit():
    out = _flat(_ap(currentGold=float("inf")), [_row()])
    assert "gold" not in out
    assert out == {"level": 9, "cs": 40, "kda": "1/2/3"}


def test_infinite_creep_score_is_dropped_not_raised():
    out = _flat(_ap(), [_row(creepScore=float("inf"))])
    assert "cs" not in out
    assert out["gold"] == 1500
    assert out["kda"] == "1/2/3"


def test_junk_gold_no_longer_drops_a_good_level():
    out = _flat(_ap(currentGold="lots"), [_row()])
    assert "gold" not in out
    assert out["level"] == 9


def test_nan_and_negative_numerics_are_dropped():
    out = _flat(_ap(currentGold=float("nan"), level=-3), [_row(creepScore=float("nan"))])
    assert "gold" not in out
    assert "level" not in out
    assert "cs" not in out


def test_float_gold_still_truncates_like_before():
    assert _flat(_ap(currentGold=3200.9), [])["gold"] == 3200


# -- S144-T-2180 -----------------------------------------------------------


@pytest.mark.parametrize(
    "data",
    [
        {"activePlayer": [1, 2], "allPlayers": []},
        {"activePlayer": "x", "allPlayers": [_row()]},
        {"activePlayer": {"summonerName": 5, "level": 4}, "allPlayers": [_row()]},
        {"activePlayer": _ap(), "allPlayers": [{"summonerName": 7, "scores": {}}]},
        {"activePlayer": _ap(), "allPlayers": {"a": 1}},
        {"activePlayer": _ap(), "allPlayers": "Synth"},
        {"activePlayer": _ap(), "allPlayers": [{"summonerName": "Synth#TST1", "scores": [1]}]},
    ],
)
def test_wrong_typed_envelope_pieces_never_raise(data):
    out = sv._liveclient_flat_fields(data)
    assert isinstance(out, dict)


def test_non_str_summoner_name_falls_back_to_riot_id_game_name():
    ap = _ap(summonerName=5, riotIdGameName="Synth")
    out = _flat(ap, [_row()])
    assert out["cs"] == 40


def test_non_list_all_players_keeps_the_active_player_numerics():
    out = sv._liveclient_flat_fields({"activePlayer": _ap(), "allPlayers": {"a": 1}})
    assert out == {"gold": 1500, "level": 9}


# -- S144-T-2181 -----------------------------------------------------------


def test_bool_level_and_creep_score_are_not_counted_as_one():
    out = _flat(_ap(level=True), [_row(creepScore=True)])
    assert "level" not in out
    assert "cs" not in out


def test_junk_kda_parts_drop_kda_instead_of_recording_them():
    out = _flat(_ap(), [_row(kills={"x": 1})])
    assert "kda" not in out
    out = _flat(_ap(), [_row(deaths="9" * 50)])
    assert "kda" not in out


def test_missing_kda_parts_still_default_to_zero():
    row = {"summonerName": "Synth#TST1", "scores": {"creepScore": 12, "kills": 4}}
    out = _flat(_ap(), [row])
    assert out["kda"] == "4/0/0"
    assert out["cs"] == 12


def test_float_kda_parts_read_as_ints():
    out = _flat(_ap(), [_row(kills=2.0, deaths=1.0, assists=0.0)])
    assert out["kda"] == "2/1/0"


# -- S144-T-2182 -----------------------------------------------------------


def test_nameless_active_player_never_matches_a_nameless_stranger():
    stranger = {"championName": "Ezreal", "scores": {"creepScore": 99, "kills": 9}}
    out = _flat({"level": 3}, [stranger])
    assert out == {"level": 3}


def test_missing_champion_names_never_match_each_other():
    stranger = {"summonerName": "Other#TST3", "scores": {"creepScore": 99}}
    out = _flat(_ap(), [stranger])
    assert "cs" not in out


def test_champion_name_fallback_still_matches_when_named():
    ap = _ap(summonerName="", championName="Lux")
    out = _flat(ap, [{"summonerName": "Other", "championName": "Lux",
                      "scores": {"creepScore": 5}}])
    assert out["cs"] == 5


def test_riot_id_tag_is_ignored_in_the_name_match():
    ap = _ap(summonerName="Synth#TST1")
    out = _flat(ap, [{"summonerName": "Synth#TST2", "scores": {"creepScore": 7}}])
    assert out["cs"] == 7


# -- S144-T-2183 -----------------------------------------------------------


def _snap(monkeypatch, data, age_s=0.0):
    snap = SimpleNamespace(data=data, age_s=age_s)
    monkeypatch.setattr(lcc, "_snapshot", snap)


def _records(path):
    text = path.read_text(encoding="utf-8")
    return [json.loads(line, parse_constant=_refuse_constant) for line in text.splitlines()]


def _refuse_constant(token):
    raise AssertionError(f"non-JSON constant {token!r} in the shadow log")


def test_nan_cv_read_is_written_as_strict_json(monkeypatch, tmp_path):
    path = tmp_path / "fusion.jsonl"
    monkeypatch.setenv("RC_FUSION_SHADOW_PATH", str(path))
    _snap(monkeypatch, {"activePlayer": _ap(), "allPlayers": [_row()]})
    sv._log_fusion_shadow({"gold": float("nan"), "hp": float("inf"),
                           "nested": {"x": [float("-inf"), 1]}})
    recs = _records(path)
    assert len(recs) == 1
    assert recs[0]["cv_reads"]["gold"] is None
    assert recs[0]["cv_reads"]["hp"] is None
    assert recs[0]["cv_reads"]["nested"] == {"x": [None, 1]}
    assert recs[0]["live_client"]["gold"] == 1500


def test_infinite_live_gold_still_writes_a_record(monkeypatch, tmp_path):
    path = tmp_path / "fusion.jsonl"
    monkeypatch.setenv("RC_FUSION_SHADOW_PATH", str(path))
    _snap(monkeypatch, {"activePlayer": _ap(currentGold=float("inf")),
                        "allPlayers": [_row()]})
    sv._log_fusion_shadow({"gold": 1500, "level": 9})
    recs = _records(path)
    assert len(recs) == 1
    assert "gold" not in recs[0]["live_client"]
    assert recs[0]["live_client"]["level"] == 9


def test_nan_snapshot_age_reads_as_stale(monkeypatch, tmp_path):
    path = tmp_path / "fusion.jsonl"
    monkeypatch.setenv("RC_FUSION_SHADOW_PATH", str(path))
    _snap(monkeypatch, {"activePlayer": _ap(), "allPlayers": [_row()]},
          age_s=float("nan"))
    sv._log_fusion_shadow({"gold": 1500})
    assert _records(path)[0]["live_stale"] is True


def test_fresh_snapshot_age_still_reads_fresh(monkeypatch, tmp_path):
    path = tmp_path / "fusion.jsonl"
    monkeypatch.setenv("RC_FUSION_SHADOW_PATH", str(path))
    _snap(monkeypatch, {"activePlayer": _ap(), "allPlayers": [_row()]}, age_s=1.0)
    sv._log_fusion_shadow({"gold": 1500})
    assert _records(path)[0]["live_stale"] is False


def test_circular_cv_read_still_writes_a_record(monkeypatch, tmp_path):
    path = tmp_path / "fusion.jsonl"
    monkeypatch.setenv("RC_FUSION_SHADOW_PATH", str(path))
    _snap(monkeypatch, {"activePlayer": _ap(), "allPlayers": [_row()]})
    loop = {"a": 1}
    loop["self"] = loop
    sv._log_fusion_shadow({"gold": 1500, "loop": loop})
    assert len(_records(path)) == 1


def test_caller_dict_is_not_modified(monkeypatch, tmp_path):
    monkeypatch.setenv("RC_FUSION_SHADOW_PATH", str(tmp_path / "f.jsonl"))
    _snap(monkeypatch, {"activePlayer": _ap(), "allPlayers": [_row()]})
    cv = {"gold": float("nan"), "items": [1, 2]}
    sv._log_fusion_shadow(cv)
    assert math.isnan(cv["gold"])
    assert cv["items"] == [1, 2]


# -- S144-T-2184 / S144-T-2185 ---------------------------------------------


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


def _serve(monkeypatch, body):
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()

    def _open(_req, timeout=None):
        assert timeout == sv._FRAME_TIMEOUT
        return _Resp(raw)

    monkeypatch.setattr(urllib.request, "urlopen",
                        this_thread_only(_open, urllib.request.urlopen))
    monkeypatch.setattr(sv, "_fail_streak", 0)


def test_nan_timestamp_frame_is_skipped_not_served(monkeypatch):
    _serve(monkeypatch, b'{"b64": "AAAA", "ts": NaN}')
    assert sv._capture_screen() is None


def test_nan_string_timestamp_frame_is_skipped(monkeypatch):
    _serve(monkeypatch, {"b64": "AAAA", "ts": "nan"})
    assert sv._capture_screen() is None


def test_fresh_frame_is_still_served(monkeypatch):
    _serve(monkeypatch, {"b64": "AAAA", "ts": time.time()})
    assert sv._capture_screen() == "AAAA"


@pytest.mark.parametrize("b64", [12345, ["x"], {"a": 1}, True])
def test_non_str_frame_payload_is_not_served(monkeypatch, b64):
    _serve(monkeypatch, {"b64": b64, "ts": time.time()})
    assert sv._capture_screen() is None


@pytest.mark.parametrize("body", [[1, 2], "frame", 5, None])
def test_non_dict_payload_is_an_empty_payload_not_a_fetch_failure(monkeypatch, body):
    _serve(monkeypatch, body)
    assert sv._capture_screen() is None
    assert sv._fail_streak == 0


# -- S144-T-2186 -----------------------------------------------------------


def _direct_reader(reply_text):
    reader = sv.GameVisionReader.__new__(sv.GameVisionReader)
    reader.USE_RELAY = False
    reader._model = sv.SONNET_MODEL
    reader.PROMPT = "p"
    resp = SimpleNamespace(content=[SimpleNamespace(text=reply_text)], usage=None)
    reader._client = SimpleNamespace(
        messages=SimpleNamespace(create=lambda **_kw: resp),
    )
    return reader


@pytest.fixture
def open_budget(monkeypatch):
    from core import cost_tracker

    monkeypatch.setattr(
        cost_tracker, "get_tracker",
        lambda: SimpleNamespace(allow_call=lambda: True, record_call=lambda **_k: None),
    )


def _ready(monkeypatch, reply_text):
    monkeypatch.setattr(sv, "_capture_screen", lambda: "AAAA")
    reader = _direct_reader(reply_text)
    reader._last = {"prev": 1}
    reader._last_state_summary = None
    reader._last_result = None
    return reader


@pytest.mark.parametrize("reply", ["[1, 2]", "NaN", "42", '"text"', "```json\n[{}]\n```"])
def test_read_of_a_non_object_direct_reply_is_none(monkeypatch, open_budget, reply):
    reader = _ready(monkeypatch, reply)
    assert reader.read(state_summary="s1") is None
    assert reader.last() == {"prev": 1}
    assert reader._last_result is None


def test_read_of_an_object_direct_reply_is_still_served(monkeypatch, open_budget):
    reader = _ready(monkeypatch, '```json\n{"gold": 10, "is_augment_select": true}\n```')
    out = reader.read(state_summary="s1")
    assert out == {"gold": 10, "is_augment_select": True, "augment_select": True}
    assert reader.last() is out


def test_extract_still_hands_a_non_object_to_an_override(open_budget):
    assert _direct_reader("[1, 2]")._extract("AAAA") == [1, 2]
