"""dashboard/routes_tft_scouting.py first true-audit pass (S144-T-2734..2736).

GET /api/tft/scouting serves data/tft_scouting.json (tft/tft_scouting.py).
- S144-T-2734: the digest is read bounded; a file past the cap reads as
  unavailable and is never loaded whole.
- S144-T-2735 (the route half of S144-R-106 (d)): the reply carries the
  digest's own game_id beside `available`, so a consumer can refuse a digest
  written for another game.
- S144-T-2736: a digest stamped in the future (wall clock stepped back) has
  no known age; it no longer reads as age 0, i.e. fresh.
Plus characterization of the holds the research lane recorded (cycle 383).
"""
from __future__ import annotations

import json

import pytest

from dashboard import routes_tft_scouting as mod
from tft import tft_scouting

NOW = 1_000_000.0
UNAVAILABLE = {"ok": True, "available": False, "age_s": None,
               "game_id": None, "scouting": None}


@pytest.fixture
def digest(tmp_path, monkeypatch):
    path = tmp_path / "tft_scouting.json"
    monkeypatch.setattr(tft_scouting, "ARTIFACT_PATH", path)
    return path


def _doc(**kw):
    doc = {"schema": tft_scouting.SCHEMA, "status": "done", "game_id": "777",
           "updated_at": NOW - 30.0, "opponents": []}
    doc.update(kw)
    return doc


def _write(path, doc):
    path.write_bytes(json.dumps(doc).encode("ascii"))


# ---- holds (characterization) ----

def test_missing_file_is_unavailable(digest):
    assert mod.build_scouting(now=NOW) == UNAVAILABLE


@pytest.mark.parametrize("raw", [b"{", b"\xff\xfe", b"[1, 2]", b'"x"',
                                 b'{"schema": "other"}'])
def test_unreadable_or_foreign_doc_is_unavailable(digest, raw):
    digest.write_bytes(raw)
    assert mod.build_scouting(now=NOW) == UNAVAILABLE


def test_directory_in_place_of_file_is_unavailable(digest):
    digest.mkdir()
    assert mod.build_scouting(now=NOW) == UNAVAILABLE


def test_valid_digest_served_as_is_with_age(digest):
    doc = _doc()
    _write(digest, doc)
    out = mod.build_scouting(now=NOW)
    assert out["ok"] is True and out["available"] is True
    assert out["age_s"] == 30.0
    assert out["scouting"] == doc


@pytest.mark.parametrize("stamp", [None, True, "5", float("nan")])
def test_unusable_stamp_has_no_age(digest, stamp):
    doc = _doc(updated_at=stamp)
    digest.write_text(json.dumps(doc), encoding="ascii")
    out = mod.build_scouting(now=NOW)
    assert out["available"] is True and out["age_s"] is None


# ---- S144-T-2734: bounded read ----

def test_oversize_digest_is_unavailable_and_not_parsed(digest, monkeypatch):
    doc = _doc(pad="x" * (mod.DIGEST_MAX_BYTES + 10))
    _write(digest, doc)
    calls = []
    real = mod.json.loads
    monkeypatch.setattr(mod.json, "loads", lambda *a, **k: calls.append(1) or real(*a, **k))
    assert mod.build_scouting(now=NOW) == UNAVAILABLE
    assert calls == []


def test_digest_at_cap_is_read(digest):
    doc = _doc(pad="")
    base = len(json.dumps(doc).encode("ascii"))
    doc["pad"] = "x" * (mod.DIGEST_MAX_BYTES - base)
    _write(digest, doc)
    assert digest.stat().st_size == mod.DIGEST_MAX_BYTES
    assert mod.build_scouting(now=NOW)["available"] is True


def test_cap_holds_a_real_digest_with_room():
    # the live digest measured 11.8 KB (indent=1, 2026-10-25); the cap is far above
    assert mod.DIGEST_MAX_BYTES >= 256 * 1024


# ---- S144-T-2735: game_id beside available ----

def test_game_id_is_lifted_beside_available(digest):
    _write(digest, _doc(game_id="777"))
    out = mod.build_scouting(now=NOW)
    assert out["game_id"] == "777"
    assert out["scouting"]["game_id"] == "777"


@pytest.mark.parametrize("gid", [None, "", 777, True, ["777"], "  "])
def test_non_string_or_blank_game_id_reads_none(digest, gid):
    _write(digest, _doc(game_id=gid))
    out = mod.build_scouting(now=NOW)
    assert out["available"] is True and out["game_id"] is None


def test_every_reply_carries_the_game_id_key(digest):
    assert "game_id" in mod.build_scouting(now=NOW)
    _write(digest, _doc())
    assert "game_id" in mod.build_scouting(now=NOW)


# ---- S144-T-2736: a future stamp has no known age ----

def test_future_stamp_past_tolerance_has_no_age(digest):
    _write(digest, _doc(updated_at=NOW + mod.FUTURE_STAMP_TOLERANCE_S + 1.0))
    out = mod.build_scouting(now=NOW)
    assert out["available"] is True and out["age_s"] is None


def test_future_stamp_within_tolerance_reads_age_zero(digest):
    _write(digest, _doc(updated_at=NOW + 0.5))
    assert mod.build_scouting(now=NOW)["age_s"] == 0.0


# ---- the route entry ----

def test_route_serves_build_scouting(digest):
    _write(digest, _doc())
    sent = []

    def guard(label, fn):
        assert label == "api/tft/scouting"
        return fn

    entries = mod.routes(guard, lambda h, code, obj: sent.append((code, obj)))
    assert len(entries) == 1
    match, handler = entries[0]
    assert match("/api/tft/scouting") and not match("/api/tft/scouting/x")
    handler(object())
    assert sent[0][0] == 200 and sent[0][1]["available"] is True
    assert sent[0][1]["game_id"] == "777"


def test_read_asks_for_at_most_cap_plus_one_bytes():
    asked = []

    class _Fh:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, n=-1):
            asked.append(n)
            return b"{}"

    class _Path:
        def open(self, mode):
            assert mode == "rb"
            return _Fh()

    assert mod._read_bounded(_Path()) == b"{}"
    assert asked == [mod.DIGEST_MAX_BYTES + 1]
