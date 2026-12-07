# arch: contract test for the Comp Book ui_mock fixture | section=tests | frozen=no
"""The Comp Book overlay mock carries the route contract's key subset (s182 S4).

``web/data/ui_mock/tft_compbook.json`` stands in for ``GET /api/tft/engine/compbook``
(docs rulings 3.3, built by slice S3) so the overlay card (web/js/lib/overlay_tft_comps.js)
can be driven and audited with no live game and no backend. This pins the SHAPE the card
reads: if S3's payload and this mock drift apart, the overlay test passes against a lie.

A KEY SUBSET, never an exact set: the route may grow keys without this file being edited.
The mock is built from the operator's own boards, so it must hold no player identity of any
kind, and (like every ui_mock fixture) only 7-bit ASCII.
"""
from __future__ import annotations

import json
from pathlib import Path

from tft import engine as tft_engine

ROOT = Path(__file__).resolve().parent.parent
MOCK = ROOT / "web" / "data" / "ui_mock" / "tft_compbook.json"

SOURCE_LABELS = {"PINNED", "OWN-HISTORY", "CLUSTER", "UNTESTED"}
ORIGIN_TO_LABEL = {"operator": "PINNED", "own": "OWN-HISTORY", "lobby": "CLUSTER", "solver": "UNTESTED"}
TOP_KEYS = {"engine", "schema", "ok", "set_id", "live_set", "status", "live", "frozen",
            "suppressed", "set_complete", "last_match_fit", "book"}
BOOK_KEYS = {"engine", "schema", "compbook_schema", "set_id", "set_content_version", "set_complete",
             "built_at", "version", "selected_comp_id", "sources", "solver_status", "comps"}
COMP_KEYS = {"comp_id", "origin", "source_label", "label", "carry", "boards", "units",
             "trait_targets", "three_star", "sample", "merged", "notes"}
SAMPLE_KEYS = {"games", "top4_games", "avg_placement", "top4_rate", "insufficient"}
# A player's identity must never ride a fixture (the lobby rows are aggregate, R8).
IDENTITY_KEYS = {"puuid", "riot_id", "riotid", "game_name", "gamename", "tag_line", "tagline",
                 "summoner_id", "summoner_name", "summonername", "player", "players", "match_id",
                 "game_id", "account_id", "region"}


def _doc() -> dict:
    return json.loads(MOCK.read_text(encoding="utf-8"))


def _walk_keys(node):
    if isinstance(node, dict):
        for k, v in node.items():
            yield k
            yield from _walk_keys(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk_keys(v)


def test_mock_is_present_and_ascii_lf():
    raw = MOCK.read_bytes()
    assert len(raw) > 2000, "mock is empty or truncated"
    assert raw.isascii(), "non-ASCII byte in the mock"
    assert b"\r" not in raw, "CRLF in the mock"


def test_top_level_carries_the_route_key_subset():
    doc = _doc()
    assert TOP_KEYS <= set(doc), TOP_KEYS - set(doc)
    assert doc["ok"] is True and doc["status"] == "ready"
    assert doc["live"] is False and doc["frozen"] is False
    assert isinstance(doc["set_id"], int) and doc["set_id"] == doc["book"]["set_id"]
    assert BOOK_KEYS <= set(doc["book"]), BOOK_KEYS - set(doc["book"])


def test_engine_field_is_the_engines_own_and_only_there():
    doc = _doc()
    assert doc["engine"] == tft_engine.ENGINE_NAME == doc["book"]["engine"]
    # the card never paints the name: no comp field may carry it either
    blob = json.dumps(doc["book"]["comps"]).lower()
    assert tft_engine.ENGINE_NAME.lower() not in blob


def test_version_is_ten_hex_and_selection_resolves():
    book = _doc()["book"]
    ver = book["version"]
    assert len(ver) == 10 and all(c in "0123456789abcdef" for c in ver), ver
    ids = [c["comp_id"] for c in book["comps"]]
    assert len(ids) == len(set(ids)), "duplicate comp_id"
    assert book["selected_comp_id"] in ids


def test_every_comp_carries_the_card_fields():
    comps = _doc()["book"]["comps"]
    assert len(comps) >= 6, "mock too thin to exercise the list"
    for c in comps:
        assert COMP_KEYS <= set(c), (c.get("comp_id"), COMP_KEYS - set(c))
        assert isinstance(c["label"], str) and c["label"].strip(), c["comp_id"]
        assert c["source_label"] in SOURCE_LABELS, c["comp_id"]
        assert c["source_label"] == ORIGIN_TO_LABEL[c["origin"]], c["comp_id"]
        carry = c["carry"]
        assert isinstance(carry["name"], str) and carry["name"].strip()
        assert isinstance(carry["cost"], int) and 1 <= carry["cost"] <= 5
        assert isinstance(carry["items"], list) and len(carry["items"]) <= 3
        assert isinstance(carry["item_names"], list) and len(carry["item_names"]) <= 3
        assert len(carry["item_names"]) == len(carry["items"]), c["comp_id"]
        assert set(c["boards"]) >= {"early", "mid", "late"}
        for stage in ("early", "mid", "late"):
            assert isinstance(c["boards"][stage], list) and c["boards"][stage], (c["comp_id"], stage)
        assert isinstance(c["trait_targets"], list)
        for t in c["trait_targets"]:
            assert {"trait", "count", "breakpoint"} <= set(t)


def test_every_board_unit_has_a_name_and_cost_in_units():
    for c in _doc()["book"]["comps"]:
        apis = {a for s in ("early", "mid", "late") for a in c["boards"][s]}
        apis.add(c["carry"]["unit_api"])
        assert apis <= set(c["units"]), (c["comp_id"], apis - set(c["units"]))
        for a in apis:
            assert c["units"][a]["name"].strip() and 1 <= c["units"][a]["cost"] <= 5


def test_the_four_labels_are_all_exercised_and_untested_never_carries_a_sample():
    comps = _doc()["book"]["comps"]
    assert {c["source_label"] for c in comps} == SOURCE_LABELS
    for c in comps:
        if c["source_label"] == "UNTESTED":
            assert c["sample"] is None, c["comp_id"]
        else:
            assert c["sample"] is not None and SAMPLE_KEYS <= set(c["sample"]), c["comp_id"]
    # one measured row under the MIN_GAMES floor, so "insufficient" is exercised
    assert any(c["sample"] and c["sample"]["insufficient"] for c in comps)


def test_sources_counts_match_the_comps():
    book = _doc()["book"]
    counted = {o: sum(1 for c in book["comps"] if c["origin"] == o) for o in ORIGIN_TO_LABEL}
    assert book["sources"] == counted


def test_no_player_identity_key_anywhere():
    keys = {str(k).lower() for k in _walk_keys(_doc())}
    assert keys, "walked no keys"
    assert not (keys & IDENTITY_KEYS), keys & IDENTITY_KEYS


# s182 C4c: per-item sources and the INFERRED flag (additive keys).
ITEM_SOURCES = {"observed", "borrowed-recipe", "operator", "computed"}


def test_mock_carries_item_sources_and_the_inferred_flag():
    book = _doc()["book"]
    assert isinstance(book["data_basis"], list)
    comps = book["comps"]
    assert comps, "an empty mock would pass the loop below"
    for c in comps:
        carry = c["carry"]
        assert len(carry["item_sources"]) == len(carry["items"]), c["comp_id"]
        assert set(carry["item_sources"]) <= ITEM_SOURCES
        assert carry["items_basis"] in (None, "unit", "trait", "cost", "global")
        assert (carry["items_source"] == "computed") == (carry["items_basis"] is not None)
        assert isinstance(c["inferred"], bool) and c["inferred"] == bool(c["data_basis"])
    # the card states the mock must exercise: an inferred comp, a plain one, a computed carry
    assert any(c["inferred"] for c in comps) and not all(c["inferred"] for c in comps)
    assert any(c["carry"]["items_source"] == "computed" for c in comps)
