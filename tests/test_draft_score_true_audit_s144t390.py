"""s144 true-audit cycle 390: core/draft_score.py junk-input hardening.

core.draft_score backs GET /api/draft-score (dashboard/routes_draft_score.py).
Its module docstring promises "Never raises - a bad/empty db, a garbage conn,
or a throwing resolver all degrade to a well-formed neutral payload", and
the route json.dumps the result with Python's default allow_nan=True. Each
test below pins one finding:

  S144-T-1308  a non-finite or out-of-[0, 1] sub_score CONTRIBUTED: one NaN
               layer turned the score into the band maximum (58.0) and put a
               bare NaN token into the JSON body (not valid JSON).
  S144-T-1309  fuse_layers raised on junk input (a non-mapping entry, a
               non-numeric / non-finite n or weight, a None input) despite
               its "Never raises" docstring.
  S144-T-1310  a scaling resolver returning a non-number raised out of
               _scaling_layer, so the assemble guard blanked EVERY layer
               (corpus layers included) and answered a fake neutral 50 with
               ok=True; a NaN or bool timing was read as a real timing.
  S144-T-1311  a duo-synergy lookup returning NaN / inf / a percentage (56.5)
               was blended into the synergy rate unchecked.
  S144-T-1312  compute_draft_score raised TypeError on a non-iterable
               enemy_ids / queue_ids, iterated a str id list char by char,
               and accepted an enemy comp of any length.
"""
from __future__ import annotations

import json
import math

import pytest

from core import draft_elo_db, draft_score
from core.draft_score import BAND_HI, BAND_LO, WEIGHTS, compute_draft_score, fuse_layers
from tests.test_draft_score import build_fixture_db_in_memory
from tests._tracked_db import tracked_db

_ALLY = [64, 22, 1, 2, 3]
_ENEMY = [5, 6, 7, 8, 9]


def _conn():
    conn = tracked_db()
    build_fixture_db_in_memory(conn)
    return conn


def _layer(name, sub, n, weight=None):
    return {"name": name, "weight": WEIGHTS[name] if weight is None else weight,
            "sub_score": sub, "n": n}


def _by_name(out):
    return {ly["name"]: ly for ly in out["layers"]}


def _strict_json(payload):
    return json.dumps(payload, allow_nan=False)


# ---- S144-T-1308: a non-finite / out-of-range sub_score never contributes ----

@pytest.mark.parametrize("junk", [float("nan"), float("inf"), float("-inf"),
                                  1.5, -0.1, 56.5, True, "0.6"])
def test_junk_sub_score_does_not_contribute(junk):
    layers = [_layer("matchup", junk, 5000), _layer("base_wr", 0.5, 5000)]
    out = fuse_layers(layers)
    mu = _by_name(out)["matchup"]
    assert mu["contributed"] is False
    assert mu["sub_score"] is None
    assert mu["trust"] == 0.0
    assert out["contributing"] == 1
    assert out["score"] == 50.0
    _strict_json(out)


def test_nan_sub_score_no_longer_maxes_the_band():
    out = fuse_layers([_layer(n, 0.5, 5000) for n in WEIGHTS if n != "synergy"]
                      + [_layer("synergy", float("nan"), 5000)])
    assert out["score"] == 50.0
    assert math.isfinite(out["blended_delta"])
    _strict_json(out)


@pytest.mark.parametrize("edge", [0.0, 1.0])
def test_closed_unit_interval_edges_still_contribute(edge):
    out = fuse_layers([_layer("matchup", edge, 5000)])
    assert _by_name(out)["matchup"]["contributed"] is True
    assert out["score"] in (BAND_LO, BAND_HI)


# ---- S144-T-1309: fuse_layers never raises on junk input ----

@pytest.mark.parametrize("junk_n", ["abc", float("inf"), float("nan"), [5], True])
def test_junk_n_is_zero_games_not_a_raise(junk_n):
    out = fuse_layers([_layer("matchup", 0.6, junk_n), _layer("base_wr", 0.5, 50)])
    mu = _by_name(out)["matchup"]
    assert mu["contributed"] is False
    assert mu["n"] == 0
    _strict_json(out)


@pytest.mark.parametrize("junk_w", ["x", float("nan"), float("inf"), -0.3, 0.0, True])
def test_junk_weight_does_not_contribute(junk_w):
    out = fuse_layers([_layer("matchup", 0.9, 5000, weight=junk_w),
                       _layer("base_wr", 0.5, 5000)])
    mu = _by_name(out)["matchup"]
    assert mu["contributed"] is False
    assert mu["weight"] == 0.0
    assert out["score"] == 50.0
    _strict_json(out)


@pytest.mark.parametrize("junk_entry", [None, 7, "matchup", ["matchup", 0.6, 50]])
def test_non_mapping_entry_is_skipped(junk_entry):
    out = fuse_layers([junk_entry, _layer("base_wr", 0.6, 5000)])
    assert [ly["name"] for ly in out["layers"]] == ["base_wr"]
    assert out["contributing"] == 1
    assert out["score"] > 50.0


@pytest.mark.parametrize("junk_inputs", [None, 5, 3.2])
def test_non_iterable_inputs_are_neutral(junk_inputs):
    out = fuse_layers(junk_inputs)
    assert out["score"] == 50.0
    assert out["confidence"] == "LOW"
    assert out["layers"] == []


def test_valid_input_output_unchanged():
    # Characterization: the hardening must not move a valid score.
    out = fuse_layers([_layer(n, 0.55, 5000) for n in WEIGHTS])
    assert out["score"] == 55.0
    assert out["confidence"] == "HIGH"
    assert out["contributing"] == 5


# ---- S144-T-1310: a junk scaling timing never blanks the other layers ----

@pytest.mark.parametrize("junk", ["late", [0.5], {"t": 1}, object()])
def test_non_numeric_timing_keeps_every_other_layer(junk):
    def resolver(cid):
        return junk if cid == 64 else 0.5
    out = compute_draft_score(_ALLY, conn=_conn(),
                              damage_class_resolver=lambda c: "physical" if c % 2 else "magical",
                              scaling_resolver=resolver)
    layers = _by_name(out)
    assert out["ok"] is True
    # the corpus-free damage layer survives (it was blanked by the guard)
    assert layers["damage_balance"]["contributed"] is True
    # the junk champ is skipped; the other four still form a coherent comp
    assert layers["scaling"]["contributed"] is True
    assert layers["scaling"]["n"] == 4 * draft_score.MIN_GAMES


@pytest.mark.parametrize("junk", [float("nan"), float("inf"), float("-inf"), True, False])
def test_non_finite_or_bool_timing_is_skipped(junk):
    def resolver(cid):
        return junk if cid in (64, 22) else 0.0
    out = compute_draft_score(_ALLY, conn=_conn(), scaling_resolver=resolver)
    sc = _by_name(out)["scaling"]
    # only the three real 0.0 timings count: perfectly coherent early comp
    assert sc["n"] == 3 * draft_score.MIN_GAMES
    assert sc["sub_score"] == pytest.approx(0.5 + 0.5 * 2 * draft_score._DMG_SWING)
    _strict_json(out)


def test_in_range_timing_still_clamped():
    out = compute_draft_score(_ALLY, conn=_conn(),
                              scaling_resolver=lambda c: 7.0 if c == 64 else 1.0)
    sc = _by_name(out)["scaling"]
    assert sc["n"] == 5 * draft_score.MIN_GAMES
    assert sc["sub_score"] == pytest.approx(0.5 + 0.5 * 2 * draft_score._DMG_SWING)


# ---- S144-T-1311: a junk duo-synergy rate is ignored, not blended ----

def _pair_stub(monkeypatch):
    monkeypatch.setattr(draft_elo_db, "pair_winrate",
                        lambda conn, a, b, qids, side="ally": (5, 10, 0.5))


@pytest.mark.parametrize("junk", [float("nan"), float("inf"), 56.5, -0.2, True, "0.9"])
def test_junk_duo_rate_is_ignored(monkeypatch, junk):
    _pair_stub(monkeypatch)
    out = compute_draft_score(_ALLY, conn=_conn(),
                              champ_name_resolver=lambda c: f"C{c}",
                              duo_synergy_lookup=lambda a, b: junk)
    syn = _by_name(out)["synergy"]
    assert syn["contributed"] is True
    assert syn["sub_score"] == pytest.approx(0.5)
    _strict_json(out)


def test_valid_duo_rate_still_nudges(monkeypatch):
    _pair_stub(monkeypatch)
    out = compute_draft_score(_ALLY, conn=_conn(),
                              champ_name_resolver=lambda c: f"C{c}",
                              duo_synergy_lookup=lambda a, b: 0.9)
    syn = _by_name(out)["synergy"]
    assert syn["sub_score"] == pytest.approx(0.7 * 0.5 + 0.3 * 0.9)


# ---- S144-T-1312: junk enemy_ids / queue_ids are an error payload, not a raise ----

@pytest.mark.parametrize("enemy", [5, 3.5, object(), "56789", b"56789",
                                   [1, 2], [1, 2, 3, 4, 5, 6], {1, 2, 3, 4, 5}])
def test_junk_enemy_ids_error_payload(enemy):
    out = compute_draft_score(_ALLY, enemy_ids=enemy, conn=_conn())
    assert out["ok"] is False
    assert "enemy_ids" in out["error"]
    assert out["score"] == 50.0
    _strict_json(out)


@pytest.mark.parametrize("queue", [420, 4.2, object(), "420", b"420"])
def test_junk_queue_ids_error_payload(queue):
    out = compute_draft_score(_ALLY, queue_ids=queue, conn=_conn())
    assert out["ok"] is False
    assert "queue_ids" in out["error"]
    _strict_json(out)


@pytest.mark.parametrize("enemy", [None, [], ()])
def test_absent_enemy_still_optional(enemy):
    out = compute_draft_score(_ALLY, enemy_ids=enemy, conn=_conn())
    assert out["ok"] is True
    assert out["enemy"] is None
    assert _by_name(out)["matchup"]["contributed"] is False


def test_tuple_enemy_and_queue_set_accepted():
    out = compute_draft_score(_ALLY, enemy_ids=tuple(_ENEMY), queue_ids={420},
                              conn=_conn())
    assert out["ok"] is True
    assert out["enemy"] == _ENEMY
    assert out["queue_ids"] == [420]


@pytest.mark.parametrize("kw", ["enemy_ids", "queue_ids"])
def test_error_payload_never_echoes_input(kw):
    # A 6-long list was accepted and echoed back before the fix; now it is an
    # error payload that names the argument but never repeats the value.
    marker = "SECRET-TOKEN-xyz"
    arg = [marker] * 6 if kw == "enemy_ids" else marker
    out = compute_draft_score(_ALLY, conn=_conn(), **{kw: arg})
    assert out["ok"] is False
    assert marker not in json.dumps(out)


def test_overflowing_weights_are_neutral_not_nan():
    layers = [_layer(n, 1.0, 5000, weight=1.5e308)
              for n in ("matchup", "synergy", "base_wr")]
    out = fuse_layers(layers)
    assert out["blended_delta"] == 0.0
    assert out["score"] == 50.0
    assert out["confidence"] == "LOW"
    _strict_json(out)


def _raising_gen(exc):
    yield 420
    raise exc


@pytest.mark.parametrize("exc", [ValueError("bad"), TypeError("bad")])
def test_raising_queue_generator_is_error_payload(exc):
    out = compute_draft_score(_ALLY, queue_ids=_raising_gen(exc), conn=_conn())
    assert out["ok"] is False
    assert "queue_ids" in out["error"]


@pytest.mark.parametrize("exc", [ValueError("bad"), TypeError("bad")])
def test_raising_layer_generator_is_neutral(exc):
    def gen():
        yield _layer("matchup", 0.9, 5000)
        raise exc
    out = fuse_layers(gen())
    assert out["score"] == 50.0
    assert out["layers"] == []


def test_numpy_style_real_is_a_number():
    np = pytest.importorskip("numpy")
    out = fuse_layers([_layer("matchup", np.float32(0.6), np.int64(5000))])
    mu = _by_name(out)["matchup"]
    assert mu["contributed"] is True
    assert mu["n"] == 5000
    out = fuse_layers([_layer("matchup", np.bool_(True), 5000)])
    assert _by_name(out)["matchup"]["contributed"] is False
    _strict_json(out)
