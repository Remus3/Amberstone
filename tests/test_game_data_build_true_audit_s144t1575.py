"""s144 true-audit of lib/game_data/build.py (S144-T-1575..1577).

- S144-T-1575: a Fetched whose roster source (ddragon) is absent - excluded,
  refused, left out of ``sources=`` - or whose roster table is empty (a valid
  ``{"data": {}}`` champion.json parses to that) used to reconcile to an EMPTY
  build whose verify report had zero unexplained disagreements, so the CLI
  exited 0 and replaced the patch's outputs with empty files. reconcile now
  raises BuildError and the CLI writes nothing and exits 2.
- S144-T-1576: verify walked only the BUILT rows, so a roster entity missing
  from the build (or a built entity outside the roster) passed the
  acceptance bar silently. It now walks the roster as well.
- S144-T-1577: diff_builds trusted its inputs - a missing or malformed build
  file escaped as a raw FileNotFoundError / TypeError, and a torn build
  directory (champions.json and items.json from different builds, which
  write_build's four separate replaces can leave behind after a mid-set
  failure) was diffed silently as one build. It now raises BuildFileError
  naming the file, and the CLI turns that into exit 2.

All data is synthetic.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from lib.game_data import build as gd_build
from lib.game_data.fetch import Fetched

V = "16.19.1"


def _fetched(parsed: dict, excluded: dict | None = None) -> Fetched:
    return Fetched(version=V, latest=V, parsed=parsed, excluded=dict(excluded or {}))


def _good() -> Fetched:
    return _fetched({
        "ddragon": {
            "champions": {"Alpha": {"hp": 600, "ad_per_level": 0}, "Beta": {"hp": 550}},
            "items": {"1001": {"gold_total": 300}},
        },
        "wiki": {"champions": {"Alpha": {"hp": 601, "ad_per_level": 3.5}}},
    })


# ------------------------------------------------- S144-T-1575 vacuous roster


@pytest.mark.parametrize("parsed, excluded", [
    ({"wiki": {"champions": {"Alpha": {"hp": 600}}}}, {"ddragon": "refused"}),
    ({"wiki": {"champions": {"Alpha": {"hp": 600}}}}, {}),
    ({"ddragon": {"champions": {}, "items": {"1001": {"gold_total": 300}}}}, {}),
    ({"ddragon": {"champions": {"Alpha": {"hp": 600}}, "items": {}}}, {}),
    ({"ddragon": {"champions": {"Alpha": {"hp": 600}}}}, {}),
    ({"ddragon": {"champions": [], "items": {"1001": {}}}}, {}),
])
def test_a_missing_or_empty_roster_is_refused_not_built_empty(parsed, excluded):
    with pytest.raises(gd_build.BuildError) as ei:
        gd_build.reconcile(_fetched(parsed, excluded))
    assert "ddragon" in str(ei.value)


def test_the_refusal_names_why_the_roster_source_was_excluded():
    f = _fetched({"wiki": {"champions": {"Alpha": {"hp": 600}}}}, {"ddragon": "consent refused"})
    with pytest.raises(gd_build.BuildError, match="consent refused"):
        gd_build.reconcile(f)


def test_cli_build_with_an_empty_roster_writes_nothing_and_exits_2(tmp_path, monkeypatch, capsys):
    from tools import game_data_pipeline as cli

    empty = _fetched({"ddragon": {"champions": {}, "items": {}}})
    monkeypatch.setattr(cli.gd_fetch, "fetch", lambda *_a, **_k: empty)
    rc = cli.main(["--data-root", str(tmp_path / "gd"), "build"])
    err = capsys.readouterr().err
    assert rc == 2 and "FAILED" in err and "ddragon" in err
    assert not (tmp_path / "gd" / V).exists()


def test_a_good_roster_still_builds():
    b = gd_build.reconcile(_good())
    assert sorted(b.champions) == ["Alpha", "Beta"] and sorted(b.items) == ["1001"]
    assert b.report["unexplained"] == []


# --------------------------------------------- S144-T-1576 roster coverage


def test_verify_flags_a_roster_entity_missing_from_the_build():
    f = _good()
    b = gd_build.reconcile(f)
    del b.champions["Beta"]
    rows = gd_build.verify(b, f)["unexplained"]
    assert [r for r in rows if r["entity"] == "champion:Beta" and "missing from the build" in r["problem"]]


def test_verify_flags_a_built_entity_outside_the_roster():
    f = _good()
    b = gd_build.reconcile(f)
    b.items["9999"] = {"gold_total": 1, "_provenance": {"gold_total": "ddragon"}}
    rows = gd_build.verify(b, f)["unexplained"]
    assert [r for r in rows if r["entity"] == "item:9999" and "not in the official roster" in r["problem"]]


def test_verify_still_flags_an_unexplained_disagreement_of_a_dropped_entity():
    f = _good()
    b = gd_build.reconcile(f)
    del b.champions["Alpha"]
    b.caveats = [c for c in b.caveats if c["entity"] != "champion:Alpha"]
    rows = gd_build.verify(b, f)["unexplained"]
    assert {r["entity"] for r in rows} == {"champion:Alpha"}
    assert any(r.get("field") == "hp" for r in rows)


# ------------------------------------------ S144-T-1577 diff input checking


def _two_builds(tmp_path: Path) -> tuple[Path, Path]:
    a, b = tmp_path / "a", tmp_path / "b"
    gd_build.write_build(gd_build.reconcile(_good()), a)
    gd_build.write_build(gd_build.reconcile(_good()), b)
    return a, b


def test_diff_of_two_good_builds_still_works(tmp_path):
    a, b = _two_builds(tmp_path)
    d = gd_build.diff_builds(a, b)
    assert d["from"] == V and d["to"] == V and d["same_sources"] is True
    assert d["champions"] == {"added": [], "removed": [], "changed": []}


def test_diff_refuses_a_torn_build_directory(tmp_path):
    a, b = _two_builds(tmp_path)
    other = {"_meta": {"patch": "16.18.1", "sources": ["ddragon"], "excluded": {}}, "items": {}}
    (b / "items.json").write_text(json.dumps(other), encoding="ascii")
    with pytest.raises(gd_build.BuildFileError, match="torn"):
        gd_build.diff_builds(a, b)


def test_diff_names_a_missing_build_file(tmp_path):
    a, _b = _two_builds(tmp_path)
    with pytest.raises(gd_build.BuildFileError, match=r"champions\.json"):
        gd_build.diff_builds(a, tmp_path / "absent")


@pytest.mark.parametrize("name, body", [
    ("champions.json", b"[]"),
    ("champions.json", b"{not json"),
    ("champions.json", b'{"champions": {}}'),
    ("champions.json", b'{"_meta": [], "champions": {}}'),
    ("items.json", b"\xff\xfe"),
])
def test_diff_names_a_malformed_build_file(tmp_path, name, body):
    a, b = _two_builds(tmp_path)
    (b / name).write_bytes(body)
    with pytest.raises(gd_build.BuildFileError, match=name.replace(".", r"\.")):
        gd_build.diff_builds(a, b)


# Each case keeps the file's _meta otherwise identical to its sibling's, so
# the shape check itself must fire - the torn-directory check cannot mask it.
@pytest.mark.parametrize("name, key, mutate", [
    ("champions.json", "champions", lambda d: d["_meta"].update(patch=1)),
    ("champions.json", "champions", lambda d: d["_meta"].update(sources="ddragon")),
    ("champions.json", "champions", lambda d: d.update(champions=[])),
    ("champions.json", "champions", lambda d: d["champions"].update(Alpha=3)),
    ("items.json", "items", lambda d: d.pop("items")),
    ("items.json", "items", lambda d: d["items"].update({"1001": None})),
])
def test_diff_shape_check_fires_on_its_own(tmp_path, name, key, mutate):
    a, b = _two_builds(tmp_path)
    doc = json.loads((b / name).read_text(encoding="ascii"))
    mutate(doc)
    (b / name).write_text(json.dumps(doc), encoding="ascii")
    with pytest.raises(gd_build.BuildFileError) as ei:
        gd_build.diff_builds(a, b)
    msg = str(ei.value)
    assert name in msg and "torn" not in msg


def test_cli_diff_of_a_missing_build_exits_2_without_a_traceback(tmp_path, capsys):
    from tools import game_data_pipeline as cli

    a, _b = _two_builds(tmp_path)
    rc = cli.main(["--data-root", str(tmp_path), "diff", "--from", "a", "--to", "absent"])
    err = capsys.readouterr().err
    assert rc == 2 and "FAILED" in err and "champions.json" in err
