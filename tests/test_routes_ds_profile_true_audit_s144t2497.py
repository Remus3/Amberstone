"""GET /api/ds-profile never dies on, resolves, echoes or caches a junk query
(s144 true-audit cycle 608, S144-T-2497..2501).

Defects measured at lane/true-audit f2a90b5412 with the route's own
``_serve_ds_profile`` and a stub handler:

  * S144-T-2497 - ``_resolve_champion`` used ``str.isdigit()``, which is True
    for any Unicode digit: ``champion=\\u00b2`` (superscript two) reached
    ``int()`` and raised ValueError, and a 5000-digit ASCII key raised
    ValueError past ``int``'s 4300-digit limit - both a 500 "see logs" for
    a malformed query. ``champion=\\u0666\\u0667`` (Arabic-Indic 67) was
    read as LCU key 67 and answered Vayne's profile.
  * S144-T-2498 - a non-numeric champion was taken verbatim at any length
    and in any script: a 60000-char value was echoed whole in the
    no_profile reply and kept as a response-cache key (up to 256 such keys
    resident), and a control character or a non-ASCII name was echoed.
  * S144-T-2499 - ``mode`` was upper-cased before the supported-set test,
    so the non-ASCII ``\\u017fr`` (long s) folded to "SR" and was accepted.
  * S144-T-2500 - the DDragon id map admitted a bool ``key`` (True -> 1), a
    float key (67.9 -> 67) and a non-string or non-slug ``id`` (a dict's
    repr became a champion slug and entered the axis-maxima universe).
  * S144-T-2501 - one infinite headline for ANY champion became that
    axis's leaguewide maximum, so every champion's pct on the axis read 0
    for the process lifetime; and ``_pct`` returned a negative pct for a
    negative score and raised ValueError for a NaN max, outside its
    documented 0-100.

ASCII only - use " - " for a clause break (repo hard rule).
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from urllib.parse import quote

import pytest

from dashboard import routes_ds_profile as rt


class _StubHandler:
    def __init__(self, path: str) -> None:
        self.path = path
        self.status: int | None = None
        self.body: bytes = b""

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.status = status
        self.body = body

    def parsed(self) -> dict:
        return json.loads(self.body.decode("utf-8"))


def _get(champion: str, mode: str = "SR") -> _StubHandler:
    h = _StubHandler("/api/ds-profile?champion=" + quote(champion)
                     + "&mode=" + quote(mode))
    rt._serve_ds_profile(h)
    return h


@pytest.fixture
def fresh(monkeypatch):
    rt._reset_caches()
    yield
    rt._reset_caches()


@pytest.fixture
def champs_file(tmp_path, monkeypatch):
    path = tmp_path / "ddragon_champions.json"
    monkeypatch.setattr(rt, "_DDRAGON_CHAMPIONS", path)
    monkeypatch.setattr(rt, "_ID_TO_SLUG", None)
    monkeypatch.setattr(rt, "_ID_TO_SLUG_SIG", None)
    monkeypatch.setattr(rt, "_AXIS_MAX", None)
    monkeypatch.setattr(rt, "_AXIS_MAX_SLUGS", None)
    rt._reset_caches()
    yield path
    rt._reset_caches()


def _write_doc(path: Path, doc: dict) -> None:
    path.write_bytes(json.dumps(doc).encode("utf-8"))
    os.utime(path, ns=(1_700_000_000_000_000_000,) * 2)


# --- S144-T-2497: only an ASCII digit string is an LCU key -----------------


@pytest.mark.parametrize("junk", ["\u00b2", "\u0666\u0667", "\uff16\uff17",
                                  "9" * 5000])
def test_junk_numeric_champion_is_a_400_not_a_500_or_a_profile(fresh, junk):
    h = _get(junk)
    assert h.status == 400
    body = h.parsed()
    assert body == {"ok": False, "error": "invalid champion param"}
    assert rt._CACHE == {}


def test_resolve_champion_never_reads_a_unicode_digit_as_a_key():
    # The resolver alone: a non-ASCII digit token is not a numeric key.
    assert rt._resolve_champion("\u0666\u0667") == "\u0666\u0667"
    assert rt._resolve_champion("\u00b2") == "\u00b2"


def test_ascii_numeric_key_still_resolves(fresh):
    h = _get("67")
    assert h.status == 200
    assert h.parsed()["champion"] == "Vayne"


def test_long_ascii_digit_key_is_bounded_not_raised():
    # 64 ASCII digits is inside the accepted length and must not raise.
    assert rt._resolve_champion("9" * 64) == "9" * 64
    # The resolver alone, past int()'s 4300-digit limit: never converted.
    assert rt._resolve_champion("9" * 5000) == "9" * 5000


# --- S144-T-2498: the champion token is bounded printable ASCII ------------


@pytest.mark.parametrize("junk", ["x" * 65, "x" * 60000, "Vay\x00ne",
                                  "Vay\nne", "\u0161ion", "Vay\x7fne"])
def test_junk_champion_token_is_refused_never_echoed_or_cached(fresh, junk):
    h = _get(junk)
    assert h.status == 400
    assert h.parsed() == {"ok": False, "error": "invalid champion param"}
    assert rt._CACHE == {}


def test_bounded_unknown_champion_still_no_profile(fresh):
    name = "Q" * 64
    h = _get(name)
    assert h.status == 200
    body = h.parsed()
    assert body["ok"] is False
    assert body["reason"] == "no_profile"
    assert body["champion"] == name


def test_display_name_shape_still_no_profile(fresh):
    # Printable ASCII with a space / apostrophe / period is not junk; it
    # simply has no registry row.
    h = _get("Dr. Mundo's")
    assert h.status == 200
    assert h.parsed()["reason"] == "no_profile"


# --- S144-T-2499: the mode is ASCII before it is folded ---------------------


@pytest.mark.parametrize("junk_mode", ["\u017fr", "ar\u0430m"])
def test_non_ascii_mode_is_unsupported(fresh, junk_mode):
    h = _get("Vayne", junk_mode)
    assert h.status == 400
    body = h.parsed()
    assert body["error"] == "unsupported mode"
    assert rt._CACHE == {}


def test_ascii_lowercase_mode_still_folds(fresh):
    h = _get("Vayne", "aram")
    assert h.status == 200
    assert h.parsed()["mode"] == "ARAM"


# --- S144-T-2500: the id map takes DDragon's shape only ---------------------


def test_id_map_skips_junk_keys_and_ids(champs_file):
    _write_doc(champs_file, {"data": {
        "A": {"key": True, "id": "Garen"},
        "B": {"key": 17.9, "id": "Teemo"},
        "C": {"key": "86", "id": {"x": 1}},
        "D": {"key": "12", "id": "Bad Slug\u00e9"},
        "E": {"key": "\u0661\u0662", "id": "Annie"},
        "F": {"key": "9" * 5000, "id": "Ahri"},
        "G": {"key": "-5", "id": "Ashe"},
        "H": {"key": "67", "id": "Vayne"},
        "I": {"key": 86, "id": "Garen"},
    }})
    assert rt._load_id_to_slug() == {67: "Vayne", 86: "Garen"}


def test_id_map_real_mirror_shape_unchanged(champs_file):
    _write_doc(champs_file, {"data": {
        "Vayne": {"key": "67", "id": "Vayne"},
        "MonkeyKing": {"key": "62", "id": "MonkeyKing"},
        "KSante": {"key": "897", "id": "KSante"},
    }})
    assert rt._load_id_to_slug() == {67: "Vayne", 62: "MonkeyKing",
                                     897: "KSante"}


# --- S144-T-2501: pct stays 0..100 and a non-finite headline is no max -----


@pytest.mark.parametrize(("score", "axis_max", "expected"), [
    (-5.0, 10.0, 0),
    (5.0, 10.0, 50),
    (20.0, 10.0, 100),
    (-1e308, 10.0, 0),
    (5.0, float("nan"), 0),
    (5.0, float("inf"), 0),
    (5.0, 0.0, 0),
    (5.0, -1.0, 0),
    (float("inf"), 10.0, 100),
])
def test_pct_is_an_int_in_0_100(score, axis_max, expected):
    got = rt._pct(score, axis_max)
    assert isinstance(got, int)
    assert got == expected


@pytest.mark.parametrize("score", [float("nan"), float("-inf")])
def test_pct_of_a_nan_or_negative_infinite_score_still_raises(score):
    # Kept on purpose: _compute raising is the route's fixed 503 for an
    # engine fault (pinned by test_routes_ds_profile_strict_json_s144q223).
    with pytest.raises((ValueError, OverflowError)):
        rt._pct(score, 10.0)


def test_infinite_headline_is_not_an_axis_max(monkeypatch):
    table = {
        "A": {k: 1.0 for k, _ in rt._AXIS_ORDER},
        "B": {k: 2.0 for k, _ in rt._AXIS_ORDER},
    }
    table["A"]["mobility"] = float("inf")
    table["A"]["sustain"] = float("nan")
    table["B"]["scaling"] = float("-inf")
    monkeypatch.setattr(rt, "_AXIS_MAX", None)
    monkeypatch.setattr(rt, "_AXIS_MAX_SLUGS", None)
    monkeypatch.setattr(rt, "_all_slugs", lambda: ["A", "B"])
    monkeypatch.setattr(rt, "_compute_results", lambda slug, mode: slug)
    monkeypatch.setattr(rt, "_headlines", lambda slug: table[slug])
    maxima = rt._axis_maxima()
    assert all(math.isfinite(v) for v in maxima.values())
    assert maxima["mobility"] == 2.0
    assert maxima["sustain"] == 2.0
    assert maxima["scaling"] == 1.0
    assert maxima["waveclear"] == 2.0


def test_module_and_this_file_are_ascii_lf():
    for path in (Path(rt.__file__), Path(__file__)):
        data = path.read_bytes()
        assert data.isascii(), path
        assert b"\r" not in data, path
