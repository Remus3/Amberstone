"""s144 true-audit of dashboard/routes_ds_matchup.py (S144-T-2127..2132).

GET /api/ds-matchup is the 1v1 trade card the champ-select view and the
active-match panel poll per pairing. Findings, each red on the base:

  * S144-T-2127 (the S144-R-37 (a) matchup slice): every reply was dumped
    with ``json.dumps``' default ``allow_nan=True``, so a non-finite engine
    number (a NaN removed fraction, an infinite damage) reached the browser
    under a 200 as a bare ``NaN`` / ``Infinity`` token that ``JSON.parse``
    rejects - and the payload was cached BEFORE it was serialised, so the
    bad reply replayed for the whole TTL. Now: strict dump first, the
    route's fixed 500, nothing cached; a finite reply is byte-identical.
  * S144-T-2128 (the S144-Q-236 matchup site): ``_load_id_to_slug`` kept
    its first answer for the process lifetime - a failed or absent mirror
    read was memoised as ``{}`` (numeric keys never resolved again until a
    restart) and a mirror refresh adding a champion was never seen. Now it
    re-reads when the file's (mtime_ns, size) changes and keeps a loaded
    map through a failed re-read (the routes_ds_profile pattern).
  * S144-T-2129: a cache hit wrote its reply while holding ``_CACHE_LOCK``,
    so one slow client socket stalled every other ds-matchup request.
  * S144-T-2130: ``_resolve_champion`` called ``int()`` on any
    ``str.isdigit()`` token - a superscript digit (``isdigit`` but not
    ``int``-parsable) or a 5000-digit token (past CPython's int-string
    limit) raised ValueError and the route answered 500.
  * S144-T-2131: a champion token was used verbatim - control characters
    (a forged line in the "DS engine unavailable (%s vs %s)" warning),
    non-ASCII and arbitrarily long strings went to the engine, the cache
    key and the reply. Now a token outside DDragon's id alphabet or past
    40 characters is a fixed 400 that never echoes it.
  * S144-T-2132: the engine shape was coerced loosely - a ``notes`` string
    became one note per CHARACTER, a ``"false"`` combo flag read True, a
    verdict outside the four the engine defines was served as ok=true, and
    a present-but-non-numeric number (None) was a 503 "DS engine compute
    failed" although the engine answered. Now: notes keep their text
    items, combo flags are True only for True, and an unknown verdict or a
    non-numeric number is the documented ok=false no_matchup.

The engine is stubbed at ``core.daemon_slayer_client.matchup`` (looked up at
call time by ``_compute``); the clock at the module's own ``time``.
"""
from __future__ import annotations

import ast
import json
import os
import pathlib
import types

import pytest

from core import daemon_slayer_client
from dashboard import routes_ds_matchup as rt

_MODULE = pathlib.Path(rt.__file__)
_FIXED_500 = {"ok": False, "error": "ds-matchup failed - see logs"}
_INVALID_400 = {"ok": False, "error": "invalid champ_a or champ_b"}
_PATH = "/api/ds-matchup?champ_a=Vayne&champ_b=Lux"


def _canned(**over) -> dict:
    base = {
        "verdict": "trade",
        "net_swing": 0.2,
        "pct_a_removed": 0.35,
        "pct_b_removed": 0.55,
        "dmg_a_to_b": 412.7,
        "dmg_b_to_a": 268.3,
        "a_can_full_combo": True,
        "b_can_full_combo": False,
        "notes": ["mana-gated"],
    }
    base.update(over)
    return base


def _strict_loads(body: bytes) -> dict:
    def _refuse(token: str) -> None:
        raise ValueError(f"non-finite token {token}")

    return json.loads(body.decode("utf-8"), parse_constant=_refuse)


class _StubHandler:
    def __init__(self, path: str) -> None:
        self.path = path
        self.sends: list[tuple[int, bytes, str]] = []
        self.lock_held: list[bool] = []

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.lock_held.append(rt._CACHE_LOCK.locked())
        self.sends.append((status, body, content_type))

    @property
    def status(self) -> int:
        assert len(self.sends) == 1, self.sends
        return self.sends[0][0]

    @property
    def body(self) -> bytes:
        assert len(self.sends) == 1, self.sends
        return self.sends[0][1]


@pytest.fixture
def engine(monkeypatch):
    rt._reset_caches()
    calls: list[tuple[str, str]] = []
    box = {"res": _canned()}

    def _matchup(champ_a, champ_b, **_kw):
        calls.append((champ_a, champ_b))
        return box["res"]

    monkeypatch.setattr(daemon_slayer_client, "matchup", _matchup)
    # A module-local clock, never a process-wide stdlib fake: elapsed_ms is 0.
    monkeypatch.setattr(rt, "time",
                        types.SimpleNamespace(monotonic=lambda: 1000.0))
    yield calls, box
    rt._reset_caches()


def _serve(path: str = _PATH) -> _StubHandler:
    h = _StubHandler(path)
    rt._serve_ds_matchup(h)
    return h


# --------------------------------------------------------------- S144-T-2127
@pytest.mark.parametrize(("field", "bad"), [
    ("pct_a_removed", float("nan")),
    ("pct_b_removed", float("inf")),
    ("dmg_a_to_b", float("inf")),
    ("dmg_b_to_a", float("-inf")),
])
def test_a_non_finite_engine_number_is_the_fixed_500(engine, field, bad):
    _calls, box = engine
    box["res"] = _canned(**{field: bad})
    h = _serve()
    assert h.status == 500
    assert _strict_loads(h.body) == _FIXED_500


def test_a_non_finite_reply_is_never_cached(engine):
    calls, box = engine
    box["res"] = _canned(pct_a_removed=float("nan"))
    assert _serve().status == 500
    assert _serve().status == 500
    assert len(calls) == 2, "a reply that failed to serialise was cached"


def test_a_finite_reply_is_byte_identical_on_miss_and_hit(engine):
    calls, _box = engine
    first = _serve()
    second = _serve()
    assert (first.status, second.status) == (200, 200)
    assert len(calls) == 1
    for h, cached in ((first, False), (second, True)):
        body = _strict_loads(h.body)
        assert body["cached"] is cached
        assert h.body == json.dumps(body).encode("utf-8")


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_a_non_finite_net_swing_stays_the_503_and_is_not_cached(engine, bad):
    # Measured on the base, unchanged: round() refuses a non-finite swing
    # inside _compute, which is the route's 503 "DS engine compute failed".
    calls, box = engine
    box["res"] = _canned(net_swing=bad)
    for _ in range(2):
        h = _serve()
        assert h.status == 503
        assert _strict_loads(h.body) == {
            "ok": False, "error": "DS engine compute failed"}
    assert len(calls) == 2


def test_every_json_dumps_in_the_module_is_strict():
    tree = ast.parse(_MODULE.read_text(encoding="utf-8"))
    dumps = [
        n for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
        and n.func.attr == "dumps"
        and isinstance(n.func.value, ast.Name) and n.func.value.id == "json"
    ]
    assert dumps, "no json.dumps call found - the scan is vacuous"
    for call in dumps:
        kws = {kw.arg: kw.value for kw in call.keywords}
        assert "allow_nan" in kws, f"line {call.lineno}: json.dumps without allow_nan"
        assert isinstance(kws["allow_nan"], ast.Constant)
        assert kws["allow_nan"].value is False, f"line {call.lineno}"


# --------------------------------------------------------------- S144-T-2128
def _write_champs(path: pathlib.Path, entries: dict[str, str], stamp_ns: int) -> None:
    data = {slug: {"key": key, "id": slug} for key, slug in entries.items()}
    path.write_bytes(json.dumps({"data": data}).encode("utf-8"))
    os.utime(path, ns=(stamp_ns, stamp_ns))


@pytest.fixture
def champs_file(tmp_path, monkeypatch):
    path = tmp_path / "ddragon_champions.json"
    monkeypatch.setattr(rt, "_DDRAGON_CHAMPIONS", path, raising=False)
    monkeypatch.setattr(rt, "_ID_TO_SLUG", None)
    return path


def test_id_map_path_is_the_ddragon_mirror():
    root = _MODULE.resolve().parent.parent
    assert root / "data" / "meta" / "ddragon_champions.json" == rt._DDRAGON_CHAMPIONS


def test_id_map_missing_file_is_retried_once_it_appears(champs_file):
    assert rt._resolve_champion("67") == "67"
    _write_champs(champs_file, {"67": "Vayne"}, 1_000_000_000)
    assert rt._resolve_champion("67") == "Vayne"


def test_id_map_reloads_when_the_mirror_changes(champs_file):
    _write_champs(champs_file, {"67": "Vayne"}, 1_000_000_000)
    assert rt._resolve_champion("950") == "950"
    _write_champs(champs_file, {"67": "Vayne", "950": "Newchamp"}, 2_000_000_000)
    assert rt._resolve_champion("950") == "Newchamp"


def test_id_map_torn_rewrite_keeps_the_loaded_map(champs_file):
    _write_champs(champs_file, {"67": "Vayne"}, 1_000_000_000)
    assert rt._resolve_champion("67") == "Vayne"
    champs_file.write_bytes(b'{"data": {"Vay')
    os.utime(champs_file, ns=(2_000_000_000, 2_000_000_000))
    assert rt._resolve_champion("67") == "Vayne"


def test_id_map_read_once_while_the_file_is_unchanged(champs_file, monkeypatch):
    _write_champs(champs_file, {"67": "Vayne"}, 1_000_000_000)
    reads: list[int] = []
    real = rt.json.loads

    def _counting(raw, *a, **k):
        reads.append(1)
        return real(raw, *a, **k)

    monkeypatch.setattr(rt, "json", types.SimpleNamespace(
        loads=_counting, dumps=json.dumps))
    for _ in range(3):
        assert rt._resolve_champion("67") == "Vayne"
    assert len(reads) == 1


# --------------------------------------------------------------- S144-T-2129
def test_a_cache_hit_replies_outside_the_cache_lock(engine):
    first = _serve()
    second = _serve()
    assert _strict_loads(second.body)["cached"] is True
    assert first.lock_held == [False]
    assert second.lock_held == [False], "the cache hit wrote under _CACHE_LOCK"


# --------------------------------------------------------------- S144-T-2130
@pytest.mark.parametrize("token", ["\u00b2", "\u0663", "9" * 5000])
def test_resolve_champion_never_raises_on_a_digit_token(token):
    assert rt._resolve_champion(token) == token


def test_an_over_long_numeric_token_is_not_a_500(engine):
    h = _serve("/api/ds-matchup?champ_a=" + "9" * 5000 + "&champ_b=Lux")
    assert h.status == 400


def test_a_superscript_digit_is_not_a_500(engine):
    h = _serve("/api/ds-matchup?champ_a=%C2%B2&champ_b=Lux")
    assert h.status == 400


# --------------------------------------------------------------- S144-T-2131
@pytest.mark.parametrize("raw", [
    "Vayne%0AFAKE%20LOG%20LINE",
    "Vayne%00",
    "%C3%A9lise",
    "A" * 41,
    "%3Cimg%20src%3Dx%3E",
])
def test_an_invalid_champion_token_is_a_fixed_400(engine, raw):
    calls, _box = engine
    for path in (f"/api/ds-matchup?champ_a={raw}&champ_b=Lux",
                 f"/api/ds-matchup?champ_a=Vayne&champ_b={raw}"):
        h = _serve(path)
        assert h.status == 400
        assert _strict_loads(h.body) == _INVALID_400
    assert calls == [], "an invalid token reached the engine"


@pytest.mark.parametrize("token", ["Vayne", "MonkeyKing", "KSante", "67",
                                   "Kai'Sa", "Nunu & Willump", "Dr. Mundo",
                                   "A" * 40])
def test_a_valid_champion_token_reaches_the_engine(engine, token):
    calls, _box = engine
    h = _serve("/api/ds-matchup?champ_a=Lux&champ_b="
               + token.replace("&", "%26").replace(" ", "%20"))
    assert h.status == 200
    assert calls and calls[-1][0] == "Lux"


def test_a_missing_champion_keeps_its_own_400(engine):
    h = _serve("/api/ds-matchup?champ_a=Vayne")
    assert h.status == 400
    assert _strict_loads(h.body) == {
        "ok": False, "error": "champ_a and champ_b params required"}


# --------------------------------------------------------------- S144-T-2132
def test_a_notes_string_is_one_note_not_one_per_character(engine):
    _calls, box = engine
    box["res"] = _canned(notes="mana-gated")
    assert _strict_loads(_serve().body)["notes"] == ["mana-gated"]


@pytest.mark.parametrize("notes", [{"a": 1}, 7, True])
def test_a_non_list_notes_value_is_no_notes(engine, notes):
    _calls, box = engine
    box["res"] = _canned(notes=notes)
    assert _strict_loads(_serve().body)["notes"] == []


def test_non_text_note_items_are_dropped(engine):
    _calls, box = engine
    box["res"] = _canned(notes=["mana-gated", None, {"x": 1}, 3, "ok"])
    assert _strict_loads(_serve().body)["notes"] == ["mana-gated", "ok"]


@pytest.mark.parametrize("flag", ["false", "true", 1, [0]])
def test_a_combo_flag_is_true_only_for_true(engine, flag):
    _calls, box = engine
    box["res"] = _canned(a_can_full_combo=flag, b_can_full_combo=flag)
    body = _strict_loads(_serve().body)
    assert body["a_can_full_combo"] is False
    assert body["b_can_full_combo"] is False


@pytest.mark.parametrize("verdict", ["WIN", None, 3, "", "Trade"])
def test_an_unknown_verdict_is_no_matchup(engine, verdict):
    _calls, box = engine
    box["res"] = _canned(verdict=verdict)
    h = _serve()
    assert h.status == 200
    body = _strict_loads(h.body)
    assert body["ok"] is False
    assert body["reason"] == "no_matchup"


@pytest.mark.parametrize("verdict", ["all_in", "trade", "back_off", "even"])
def test_each_engine_verdict_passes(engine, verdict):
    _calls, box = engine
    box["res"] = _canned(verdict=verdict)
    body = _strict_loads(_serve().body)
    assert body["ok"] is True
    assert body["verdict"] == verdict


@pytest.mark.parametrize("field", ["net_swing", "pct_a_removed",
                                   "pct_b_removed", "dmg_a_to_b", "dmg_b_to_a"])
@pytest.mark.parametrize("bad", [None, "0.5", True, [1]])
def test_a_non_numeric_engine_number_is_no_matchup(engine, field, bad):
    _calls, box = engine
    box["res"] = _canned(**{field: bad})
    h = _serve()
    assert h.status == 200
    body = _strict_loads(h.body)
    assert body["ok"] is False
    assert body["reason"] == "no_matchup"


def test_a_missing_number_still_defaults_to_zero(engine):
    _calls, box = engine
    res = _canned()
    del res["dmg_b_to_a"]
    box["res"] = res
    body = _strict_loads(_serve().body)
    assert body["ok"] is True
    assert body["dmg_b_to_a"] == 0.0


def test_an_int_engine_number_is_accepted(engine):
    _calls, box = engine
    box["res"] = _canned(dmg_a_to_b=400, net_swing=0)
    body = _strict_loads(_serve().body)
    assert body["ok"] is True
    assert body["dmg_a_to_b"] == 400.0
    assert body["favored"] == "even"


def test_module_is_ascii_and_lf():
    for path in (_MODULE, pathlib.Path(__file__)):
        raw = path.read_bytes()
        assert raw.decode("ascii")
        assert b"\r" not in raw
