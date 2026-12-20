"""True-audit pins for tft/engine/compbook.py (S144-T-2928..2932).

The operator comp file is hand-edited JSON. One wrong-shaped value in one comp
must cost that comp only: it used to raise out of validate_curated, and the
route then served no Comp Book at all (history, lobby and solver rows too).
"""
from __future__ import annotations

import copy
import json

import pytest

from dashboard import routes_tft
from tests.test_tft_engine_compbook_s182 import EXAMPLE, _ex_sd
from tft.engine import compbook

JUNK = [None, True, 0, -1, 1.5, float("nan"), float("inf"), "", [], {}, ["x"], [{}], [[]], [None],
        {"a": 1}, "x" * 50, 10 ** 5000, "\ud800"]
UNHASHABLE = [[], {}, ["DA_19_Ahri"], {"api": "DA_19_Ahri"}]


def _doc(*comp_ids):
    doc = copy.deepcopy(EXAMPLE)
    base = doc["comps"][0]
    doc["comps"] = [dict(copy.deepcopy(base), comp_id=c) for c in comp_ids or ("op-first",)]
    return doc


def _book(rows):
    return compbook.build_compbook(_ex_sd(), set_id=19, content_version=None, set_complete=True,
                                   catalogue=None, lobby_catalogue=None, curated=rows)


# ------------------------------------------------ S144-T-2928 unhashable values

@pytest.mark.parametrize("bad", UNHASHABLE)
def test_an_unhashable_carry_drops_that_comp_only(bad):
    doc = _doc("op-bad", "op-good")
    doc["comps"][0]["carry"]["unit_api"] = bad
    rows, problems = compbook.validate_curated(doc, _ex_sd())
    assert [r["comp_id"] for r in rows] == ["op-good"]
    assert problems == ["comps[0]: unknown_carry"]


@pytest.mark.parametrize("bad", UNHASHABLE)
def test_an_unhashable_three_star_entry_drops_that_comp_only(bad):
    doc = _doc("op-bad", "op-good")
    doc["comps"][0]["three_star"] = ["DA_Lillia19", bad]
    rows, problems = compbook.validate_curated(doc, _ex_sd())
    assert [r["comp_id"] for r in rows] == ["op-good"]
    assert problems == ["comps[0]: bad_three_star"]


def _paths(node, path=()):
    if path:
        yield path
    items = node.items() if isinstance(node, dict) else enumerate(node) if isinstance(node, list) else ()
    for key, val in items:
        yield from _paths(val, (*path, key))


def test_no_junk_value_anywhere_in_the_file_raises():
    paths = list(_paths(EXAMPLE))
    assert len(paths) > 30  # the walk really reached the boards and the items
    for path in paths:
        for junk in JUNK:
            doc = copy.deepcopy(EXAMPLE)
            node = doc
            for key in path[:-1]:
                node = node[key]
            node[path[-1]] = copy.deepcopy(junk)
            rows, problems = compbook.validate_curated(doc, _ex_sd())
            assert all(isinstance(p, str) and p.isascii() for p in problems), path
            json.dumps(_book(rows))


def test_the_route_still_builds_a_book_around_one_bad_comp(monkeypatch):
    doc = _doc("op-bad", "op-good")
    doc["comps"][0]["carry"]["unit_api"] = ["DA_19_Ahri"]
    monkeypatch.setattr(routes_tft.compbook_files, "load_curated", lambda _n, _root=None: doc)
    monkeypatch.setattr(routes_tft, "_set_rm616_records", lambda _n: [])
    monkeypatch.setattr(routes_tft, "_set_status", lambda _n, _sd: (None, True))
    book = routes_tft._safe_compbook(19, _ex_sd(), {}, [])
    assert book is not None
    assert book["comps"][0]["comp_id"] == "op-good"


# ------------------------------------------------ S144-T-2929 pinned comps stay

def test_two_similar_operator_comps_are_both_kept():
    rows, problems = compbook.validate_curated(_doc("op-one", "op-two"), _ex_sd())
    assert problems == []
    book = _book(rows)
    pinned = [c for c in book["comps"] if c["origin"] == "operator"]
    assert [c["comp_id"] for c in pinned] == ["op-one", "op-two"]
    assert all("operator" not in c["merged"] for c in pinned)
    assert book["sources"]["operator"] == 2


# ------------------------------------------------ S144-T-2930 problem strings

def test_problem_text_is_one_bounded_printable_ascii_line():
    doc = _doc()
    doc["comps"][0]["boards"]["late"] = ["x\nFAKE LOG LINE \x1b[31m" + chr(0xE9) + "y" * 5000]
    doc["comps"][0]["carry"]["items"] = ["i\r\n" * 5000, 7]
    _rows, problems = compbook.validate_curated(doc, _ex_sd())
    assert len(problems) == 3
    for text in problems:
        assert text.isascii() and text.isprintable() and len(text) < 120, text[:200]


def test_problem_text_names_an_ordinary_bad_id_verbatim():
    doc = _doc()
    doc["comps"][0]["boards"]["late"] = ["DA_Nobody19"]
    assert compbook.validate_curated(doc, _ex_sd())[1] == ["comps[0]: unknown_unit:DA_Nobody19"]


# ------------------------------------------------ S144-T-2931 set id

@pytest.mark.parametrize("sid", [19.9, 19.0001, float("nan"), True, None, [19]])
def test_a_set_id_that_is_not_the_set_is_refused(sid):
    doc = _doc()
    doc["set_id"] = sid
    assert compbook.validate_curated(doc, _ex_sd()) == ([], ["set_id_mismatch"])


@pytest.mark.parametrize("sid", [19, 19.0, "19"])
def test_a_set_id_that_names_the_set_still_loads(sid):
    doc = _doc()
    doc["set_id"] = sid
    rows, problems = compbook.validate_curated(doc, _ex_sd())
    assert problems == [] and len(rows) == 1


# ------------------------------------------------ S144-T-2932 repeated targets

def test_a_repeated_three_star_target_is_listed_once_in_file_order():
    doc = _doc()
    doc["comps"][0]["three_star"] = ["DA_Neeko19", "DA_Lillia19", "DA_Neeko19"]
    rows, problems = compbook.validate_curated(doc, _ex_sd())
    assert problems == []
    assert rows[0]["three_star"] == ["DA_Neeko19", "DA_Lillia19"]
