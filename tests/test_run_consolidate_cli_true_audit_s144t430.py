"""True-audit (s144 cycle 430) of ops/audit/ds_perm_swarm/run_consolidate.py.

The DSP10 CLI reads a rewind sqlite db plus a dir of per-champion cross-eval
JSON and publishes report/dsp10_consolidated.{json,md}. Every bad input used to
end in a traceback, and three of them did worse:

- S144-T-1525: a negative --worst-n / --top-k reached consolidate() and raised
  ValueError with a traceback; a negative --min-item-n was accepted silently.
- S144-T-1526: the db was opened through the raw string f"file:{db}?mode=ro",
  so a '#' in the path cut the URI (the rest, mode=ro included, became a
  fragment) and sqlite opened - and CREATED - a different file read-write; a
  '%xx' in the path was percent-decoded to another name.
- S144-T-1527: a db path that is a directory, a non-sqlite file or a db without
  the rewind tables raised sqlite3 errors with a traceback.
- S144-T-1528: a cross-eval path that is a file or an empty dir loaded zero
  champions and OVERWROTE the committed report with an empty one; a db with no
  ARAM / SR rows did the same.
- S144-T-1529: one malformed cross-eval file (bad JSON, wrong shape) raised
  with a traceback.
- S144-T-1530: the report was serialized with allow_nan on (a bare NaN token
  could reach the tracked JSON), and the JSON was written before the Markdown
  was rendered, so a render failure left a half-published pair; an unwritable
  out dir raised with a traceback.

Hermetic: every test builds its own sqlite db and cross-eval dir in tmp_path.
"""
from __future__ import annotations

import json
import math
import sqlite3
from pathlib import Path

import pytest

from ops.audit.ds_perm_swarm import run_consolidate as rc


def _make_db(path: Path, *, rows: bool = True) -> Path:
    conn = sqlite3.connect(str(path))
    try:
        conn.execute("CREATE TABLE matches (match_id TEXT PRIMARY KEY, map_id INTEGER)")
        conn.execute(
            "CREATE TABLE participants (match_id TEXT, champion_name TEXT, win INTEGER, "
            "item0 INTEGER, item1 INTEGER, item2 INTEGER, item3 INTEGER, item4 INTEGER, "
            "item5 INTEGER, item6 INTEGER)"
        )
        if rows:
            for i in range(12):
                mid = f"SYN_{i}"
                conn.execute("INSERT INTO matches VALUES (?, ?)", (mid, 12))
                win = 1 if i % 3 else 0
                items = (3003, 4444, 0, 0, 0, 0, 0) if i % 2 else (3003, 0, 0, 0, 0, 0, 0)
                conn.execute(
                    "INSERT INTO participants VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (mid, "Ahri", win, *items),
                )
        conn.commit()
    finally:
        conn.close()
    return path


def _ce_body(champion: str = "Ahri") -> dict:
    return {
        "champion": champion,
        "archetype": {"primary": "burst"},
        "scorer": "burst",
        "anchor_mode": "ARAM",
        "comp_grid": {
            "ad_squishy": [
                {"rank": 1, "id": "3003", "name": "Tome", "score": 1.0},
                {"rank": 2, "id": "7777", "name": "Other", "score": 0.5},
            ]
        },
        "empirical": {
            "ARAM": {
                "all": {
                    "n": 12,
                    "wr": 66.0,
                    "items": [
                        {"id": "3003", "name": "Tome", "n": 12, "wr": 66.0},
                        {"id": "4444", "name": "Buried", "n": 6, "wr": 90.0},
                    ],
                }
            }
        },
    }


def _make_ce_dir(path: Path, bodies: dict[str, object] | None = None) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    for stem, body in (bodies or {"Ahri": _ce_body()}).items():
        data = body if isinstance(body, str) else json.dumps(body)
        (path / f"{stem}.json").write_bytes(data.encode("utf-8"))
    return path


def _run(capsys, db: Path, ce: Path, out: Path, *extra: str) -> tuple[int, list[str], str]:
    code = rc.main(["--db", str(db), "--cross-eval-dir", str(ce), "--out-dir", str(out), *extra])
    cap = capsys.readouterr()
    lines = [ln for ln in cap.out.splitlines() if ln.strip()]
    return code, lines, cap.err


def _assert_refused(code, lines, err, want_code):
    assert code == want_code
    assert len(lines) == 1 and lines[0].startswith("[dsp10] "), lines
    assert "Traceback" not in err


def _seed_report(out: Path) -> dict[str, bytes]:
    out.mkdir(parents=True, exist_ok=True)
    seeded = {"dsp10_consolidated.json": b'{"keep": 1}\n', "dsp10_consolidated.md": b"# keep\n"}
    for name, data in seeded.items():
        (out / name).write_bytes(data)
    return seeded


def _assert_untouched(out: Path, seeded: dict[str, bytes]) -> None:
    assert sorted(p.name for p in out.iterdir()) == sorted(seeded)
    for name, data in seeded.items():
        assert (out / name).read_bytes() == data


# --- characterization: the happy path keeps working ---------------------------------


def test_happy_path_writes_strict_json_and_md(tmp_path, capsys):
    db = _make_db(tmp_path / "rewind.db")
    before = db.read_bytes()
    out = tmp_path / "out"
    code, lines, err = _run(capsys, db, _make_ce_dir(tmp_path / "ce"), out)
    assert code == 0, (lines, err)
    assert lines and lines[-1].startswith("[dsp10] consolidated 1 champ-modes")
    report = json.loads(
        (out / "dsp10_consolidated.json").read_text(encoding="utf-8"),
        parse_constant=lambda tok: pytest.fail(f"non-strict token {tok}"),
    )
    assert report["n_consolidated"] == 1
    assert report["worst"][0]["champion"] == "Ahri"
    md = (out / "dsp10_consolidated.md").read_text(encoding="utf-8")
    assert md.startswith("# DS Permutation Swarm")
    assert "## Ahri (ARAM)" in md
    assert db.read_bytes() == before  # opened read-only


# --- S144-T-1525: size arguments ---------------------------------------------------


@pytest.mark.parametrize("flag", ["--worst-n", "--top-k", "--min-item-n"])
def test_negative_size_is_refused_before_any_read(tmp_path, capsys, flag):
    out = tmp_path / "out"
    seeded = _seed_report(out)
    code, lines, err = _run(
        capsys, _make_db(tmp_path / "rewind.db"), _make_ce_dir(tmp_path / "ce"), out, flag, "-1"
    )
    _assert_refused(code, lines, err, 2)
    assert flag in lines[0]
    _assert_untouched(out, seeded)


def test_zero_sizes_stay_legal(tmp_path, capsys):
    out = tmp_path / "out"
    code, lines, err = _run(
        capsys, _make_db(tmp_path / "rewind.db"), _make_ce_dir(tmp_path / "ce"), out,
        "--worst-n", "0", "--top-k", "0", "--min-item-n", "0",
    )
    assert code == 0, (lines, err)
    assert json.loads((out / "dsp10_consolidated.json").read_text(encoding="utf-8"))["worst"] == []


# --- S144-T-1526: the db URI ---------------------------------------------------------


@pytest.mark.parametrize("dirname", ["a#b", "a%41b", "a b"])
def test_db_path_with_uri_special_chars_opens_that_file_read_only(tmp_path, capsys, dirname):
    parent = tmp_path / dirname
    parent.mkdir()
    db = _make_db(parent / "rewind.db")
    ce = _make_ce_dir(tmp_path / "ce")
    before = sorted(p.name for p in tmp_path.iterdir())
    out = tmp_path / "out"
    code, lines, err = _run(capsys, db, ce, out)
    assert code == 0, (lines, err)
    assert json.loads((out / "dsp10_consolidated.json").read_text(encoding="utf-8"))[
        "n_consolidated"
    ] == 1
    # no stray db created beside it (the '#' cut used to open + create tmp_path/"a")
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted([*before, "out"])
    assert sorted(p.name for p in parent.iterdir()) == ["rewind.db"]


def test_db_uri_is_read_only_and_names_the_resolved_file(tmp_path):
    db = _make_db(tmp_path / "x#y.db")
    uri = rc._ro_uri(db)
    assert uri.endswith("?mode=ro")
    assert "#" not in uri
    conn = sqlite3.connect(uri, uri=True)
    try:
        assert conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 12
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("INSERT INTO matches VALUES ('SYN_X', 12)")
    finally:
        conn.close()


# --- S144-T-1527: unreadable db ----------------------------------------------------


def test_db_path_that_is_a_directory_is_refused(tmp_path, capsys):
    out = tmp_path / "out"
    seeded = _seed_report(out)
    d = tmp_path / "dbdir"
    d.mkdir()
    code, lines, err = _run(capsys, d, _make_ce_dir(tmp_path / "ce"), out)
    _assert_refused(code, lines, err, 2)
    assert "rewind db is not a file" in lines[0]
    _assert_untouched(out, seeded)


def test_non_sqlite_db_file_is_refused(tmp_path, capsys):
    out = tmp_path / "out"
    seeded = _seed_report(out)
    db = tmp_path / "rewind.db"
    db.write_bytes(b"this is not a sqlite database at all, just text\n" * 40)
    code, lines, err = _run(capsys, db, _make_ce_dir(tmp_path / "ce"), out)
    _assert_refused(code, lines, err, 2)
    _assert_untouched(out, seeded)


def test_db_without_rewind_tables_is_refused(tmp_path, capsys):
    out = tmp_path / "out"
    seeded = _seed_report(out)
    db = tmp_path / "rewind.db"
    conn = sqlite3.connect(str(db))
    conn.execute("CREATE TABLE other (x INTEGER)")
    conn.commit()
    conn.close()
    code, lines, err = _run(capsys, db, _make_ce_dir(tmp_path / "ce"), out)
    _assert_refused(code, lines, err, 2)
    _assert_untouched(out, seeded)


# --- S144-T-1528: empty inputs never overwrite the report ---------------------------


def test_cross_eval_path_that_is_a_file_is_refused(tmp_path, capsys):
    out = tmp_path / "out"
    seeded = _seed_report(out)
    f = tmp_path / "ce.json"
    f.write_bytes(json.dumps(_ce_body()).encode("utf-8"))
    code, lines, err = _run(capsys, _make_db(tmp_path / "rewind.db"), f, out)
    _assert_refused(code, lines, err, 2)
    assert "cross-eval dir is not a directory" in lines[0]
    _assert_untouched(out, seeded)


def test_empty_cross_eval_dir_is_refused(tmp_path, capsys):
    out = tmp_path / "out"
    seeded = _seed_report(out)
    ce = tmp_path / "ce"
    ce.mkdir()
    code, lines, err = _run(capsys, _make_db(tmp_path / "rewind.db"), ce, out)
    _assert_refused(code, lines, err, 2)
    _assert_untouched(out, seeded)


def test_db_without_aram_or_sr_rows_is_refused(tmp_path, capsys):
    out = tmp_path / "out"
    seeded = _seed_report(out)
    db = _make_db(tmp_path / "rewind.db", rows=False)
    code, lines, err = _run(capsys, db, _make_ce_dir(tmp_path / "ce"), out)
    _assert_refused(code, lines, err, 2)
    _assert_untouched(out, seeded)


# --- S144-T-1529: one malformed cross-eval file ------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        "{not json",
        "[1, 2, 3]",
        {"champion": "Ahri", "comp_grid": {"b": [{"id": "1"}]}},  # row without rank
        {"champion": "Ahri", "comp_grid": {"b": [{"rank": "x", "id": "1"}]}},
        {"champion": "Ahri", "comp_grid": ["not", "a", "dict"]},
    ],
    ids=["bad-json", "list-body", "no-rank", "bad-rank", "grid-list"],
)
def test_malformed_cross_eval_file_is_refused(tmp_path, capsys, body):
    out = tmp_path / "out"
    seeded = _seed_report(out)
    ce = _make_ce_dir(tmp_path / "ce", {"Ahri": _ce_body(), "Zed": body})
    code, lines, err = _run(capsys, _make_db(tmp_path / "rewind.db"), ce, out)
    _assert_refused(code, lines, err, 2)
    _assert_untouched(out, seeded)


def test_undecodable_cross_eval_file_is_refused(tmp_path, capsys):
    out = tmp_path / "out"
    seeded = _seed_report(out)
    ce = _make_ce_dir(tmp_path / "ce")
    (ce / "Zed.json").write_bytes(b'{"champion": "\xff\xfe"}')
    code, lines, err = _run(capsys, _make_db(tmp_path / "rewind.db"), ce, out)
    _assert_refused(code, lines, err, 2)
    _assert_untouched(out, seeded)


# --- S144-T-1530: publishing --------------------------------------------------------


def test_non_finite_report_writes_nothing(tmp_path, capsys, monkeypatch):
    out = tmp_path / "out"
    seeded = _seed_report(out)
    real = rc.consolidate

    def poisoned(*a, **kw):
        report = real(*a, **kw)
        report["worst"][0]["mean_lift"] = math.nan
        return report

    monkeypatch.setattr(rc, "consolidate", poisoned)
    code, lines, err = _run(
        capsys, _make_db(tmp_path / "rewind.db"), _make_ce_dir(tmp_path / "ce"), out
    )
    _assert_refused(code, lines, err, 1)
    _assert_untouched(out, seeded)


def test_render_failure_writes_neither_file(tmp_path, monkeypatch):
    # A render bug is a programming error: it still raises, but only after
    # both bodies are built, so the pair is never half-published.
    out = tmp_path / "out"
    seeded = _seed_report(out)

    def broken(_report):
        raise KeyError("champion")

    monkeypatch.setattr(rc, "_render_md", broken)
    with pytest.raises(KeyError):
        rc.main([
            "--db", str(_make_db(tmp_path / "rewind.db")),
            "--cross-eval-dir", str(_make_ce_dir(tmp_path / "ce")),
            "--out-dir", str(out),
        ])
    _assert_untouched(out, seeded)


def test_out_dir_that_is_a_file_is_refused(tmp_path, capsys):
    out = tmp_path / "out"
    out.write_bytes(b"a file, not a dir\n")
    code, lines, err = _run(
        capsys, _make_db(tmp_path / "rewind.db"), _make_ce_dir(tmp_path / "ce"), out
    )
    _assert_refused(code, lines, err, 1)
    assert out.read_bytes() == b"a file, not a dir\n"
