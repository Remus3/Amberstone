"""True-audit pass on dashboard/_phase3_local.py (S144-T-2692).

The module's contract (its docstring and the handler that calls it,
``dashboard/_handler.py`` ``_proxy_to_supervisor``): ``local_answer(path)``
always returns ``(status, json_object)`` - 200 with a real answer, 503
``phase3_not_in_profile`` for a path it does not answer, or a fixed 500
``internal_error`` when a helper fails, never the exception text. The
handler then sends ``json.dumps(obj)`` OUTSIDE that guard, so anything the
module hands back must already be a strict JSON object.

Findings this file pins (each red on the module before the fix):
- an unparsable path (``urlsplit`` raises ValueError "Invalid IPv6 URL")
  and a non-str path escaped as an exception instead of a status;
- a helper answer that is not strict JSON (NaN / inf, an object
  ``json.dumps`` cannot encode, or a non-dict) came back as a 200, so the
  handler either raised in ``json.dumps`` or sent ``NaN``, which a browser
  ``JSON.parse`` rejects.
"""
from __future__ import annotations

import json
import logging

import pytest

from coaches import adaptation_hint
from dashboard import _phase3_local as p3


def _strict(obj) -> str:
    return json.dumps(obj, allow_nan=False)


# -- characterization (green before and after) --------------------------------

# s201 landing merge: /api/locked-champion answers the champion_fallback
# payload (RM-2176, tests/test_packaged_champion_pill_rm2176.py) and
# /api/queue is a local route now (lane queue), so the static set is these.
@pytest.mark.parametrize("path", ["/api/activity?limit=6", "/api/advisories",
                                  "/api/env", "/api/queue"])
def test_static_routes_answer_200_with_phase3_false(path):
    status, obj = p3.local_answer(path)
    assert status == 200
    assert obj["phase3"] is False
    _strict(obj)


@pytest.mark.parametrize(("raw", "want"), [("0", 1), ("99", 10), ("x", 3),
                                             ("5", 5), ("-4", 1)])
def test_trending_n_clamps_like_8890(raw, want, monkeypatch):
    seen = []
    monkeypatch.setattr(adaptation_hint, "kda_trends",
                        lambda m, n: seen.append(n) or {"mode": m, "hot": [], "cold": []})
    status, _ = p3.local_answer(f"/api/trending?mode=aram&n={raw}")
    assert status == 200
    assert seen == [want]


def test_trending_without_mode_maps_every_supported_mode(monkeypatch):
    monkeypatch.setattr(adaptation_hint, "kda_trends",
                        lambda m, n: {"mode": m, "hot": [], "cold": []})
    status, obj = p3.local_answer("/api/trending?mode=%20&n=3")
    assert status == 200
    assert set(obj["by_mode"]) == set(adaptation_hint.SUPPORTED_MODES)


def test_error_answers_are_fresh_copies():
    status, obj = p3.local_answer("/api/no-such-route")
    assert status == 503
    obj["error"] = "mutated"
    assert p3.local_answer("/api/no-such-route")[1] == {"error": "phase3_not_in_profile"}


@pytest.mark.parametrize(("value", "want"), [("off", True), (" OFF ", True),
                                               ("on", False), ("", False)])
def test_phase3_absent_reads_only_off(value, want):
    assert p3.phase3_absent({p3.PHASE3_SERVICE_ENV: value}) is want
    assert p3.phase3_absent({}) is False


# -- finding 1: the status contract is total over the path --------------------

@pytest.mark.parametrize("path", ["//[x/api/activity", "//[::1/api/env?x=1"])
def test_an_unparsable_path_is_a_503_not_an_exception(path):
    assert p3.local_answer(path) == (503, {"error": "phase3_not_in_profile"})


@pytest.mark.parametrize("path", [None, 5, b"/api/env", ["/api/env"]])
def test_a_non_str_path_is_a_503_not_an_exception(path):
    assert p3.local_answer(path) == (503, {"error": "phase3_not_in_profile"})


# -- finding 2: a 200 is always a strict JSON object ---------------------------

@pytest.mark.parametrize("bad", [
    {"mode": "aram", "hot": [{"delta": float("nan")}], "cold": []},
    {"mode": "aram", "hot": [{"delta": float("inf")}], "cold": []},
    {"mode": "aram", "hot": [object()], "cold": []},
    ["not", "a", "dict"],
    None,
])
def test_a_non_strict_json_helper_answer_is_the_fixed_500(bad, monkeypatch, caplog):
    monkeypatch.setattr(adaptation_hint, "kda_trends", lambda m, n: bad)
    with caplog.at_level(logging.WARNING, logger=p3.log.name):
        status, obj = p3.local_answer("/api/trending?mode=aram&n=3")
    assert (status, obj) == (500, {"error": "internal_error"})
    assert any("phase3-local" in r.getMessage() for r in caplog.records)


def test_a_non_strict_answer_in_the_all_modes_map_is_the_fixed_500(monkeypatch):
    monkeypatch.setattr(adaptation_hint, "kda_trends",
                        lambda m, n: {"mode": m, "hot": [], "cold": [],
                                      "x": float("nan") if m == "aram" else 0})
    assert p3.local_answer("/api/trending") == (500, {"error": "internal_error"})


def test_a_helper_exception_text_never_reaches_the_answer(monkeypatch):
    def boom(m, n):
        raise RuntimeError("secret-ish detail <repo>/API-Key-Claude.txt")
    monkeypatch.setattr(adaptation_hint, "kda_trends", boom)
    status, obj = p3.local_answer("/api/trending?mode=aram")
    assert (status, obj) == (500, {"error": "internal_error"})
    assert "secret" not in _strict(obj)
