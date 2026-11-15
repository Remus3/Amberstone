"""s144 true-audit of ``core/ops_panels.py`` - the data layer behind the four ops cards.

The route (``dashboard/routes_ops_panels.py``) turns ANY exception out of a compute into
"panel computation failed" for the WHOLE card, so the module's own promise - "a missing
file yields ``ok: False`` with a reason, never an exception into the request path" - is
what keeps one bad source from blanking every pill or row beside it. Findings, each
pinned red-first against the pre-audit module:

- S144-T-1786 (closes S144-T-525): ``_ro_conn`` built its sqlite URI with
  ``Path.as_uri()``. For a UNC path (or a mapped drive that ``resolve()`` turns into
  one) that yields ``file://host/share/...``, which sqlite reads as a URI AUTHORITY:
  "unable to open database file", so the ingest card's lag row read "unknown" on a
  tree reached over a share. It now builds the four-slash, percent-encoded form.
- S144-T-1787: the drift strip read ``current.txt`` strictly as UTF-8 with no guard. A
  UTF-16 file (PowerShell 5.1 ``>`` redirect) raised UnicodeDecodeError and blanked
  the whole strip; a UTF-8 BOM (``Set-Content -Encoding UTF8``) or any non-patch text
  read as an ``ok`` DS-patch pill with an invisible BOM in it; a directory at the path
  raised. The ``patch data`` pill also read ``ok`` when one side was missing - nothing
  had been compared.
- S144-T-1788: ``_engine_version`` took the FIRST regex match anywhere in
  ``__init__.py`` - a commented-out older line won - and missed an annotated
  assignment. It now reads the module's real top-level assignment with ``ast``.
- S144-T-1789: the seam map and the gated queue checked ``exists()`` and then read
  unguarded, so a directory at the path (or any OSError) escaped the compute.
- S144-T-1790: an UNREADABLE game-end pin or catchup state file (permission or
  sharing violation, a directory, corrupt or absurdly nested JSON) read exactly like
  an ABSENT one - "no game end recorded yet" / "never ran on this tree" - and a deeply
  nested file raised RecursionError out of the card. A UTF-8 BOM made a valid file
  unreadable.
- S144-T-1791: a receipt ``attempts`` of ``true`` rendered as "True attempt(s)" and a
  negative count was shown as-is.
- S144-T-1792: ``_mode_for`` matched substrings, so a gate heading with "PARAMETERS"
  in it read as ARAM.
- S144-T-1793: the docstrings said "three" computations (there are four) and that an
  "unchecked box" is open work (the rows are not checkboxes; the parser says so).
"""
from __future__ import annotations

import ast
import json
import sqlite3
from pathlib import Path, PureWindowsPath

import pytest

from core import ops_panels

ROOT = Path(__file__).resolve().parent.parent
TARGET_GAME = "4200000001"  # synthetic id (RM-906)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _make_rewind_db(path: Path, *match_ids: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    try:
        conn.execute("CREATE TABLE matches (match_id TEXT PRIMARY KEY, "
                     "game_end_ts INTEGER, game_creation_ts INTEGER)")
        conn.executemany("INSERT INTO matches (match_id, game_end_ts) VALUES (?, ?)",
                         [(m, 1_999_999_500) for m in match_ids])
        conn.commit()
    finally:
        conn.close()


def _paths(tmp_path: Path) -> dict:
    return {
        "receipt_path": tmp_path / "receipts.jsonl",
        "state_path": tmp_path / "rewind_catchup.state.json",
        "db_path": tmp_path / "rewind_history.db",
        "pin_path": tmp_path / "last_game_end.json",
    }


def _write_pin(path: Path, **over) -> None:
    payload = {"game_id": TARGET_GAME, "queue_id": 420, "game_mode": "CLASSIC",
               "game_name": "", "tag_line": "", "written_at": 1_999_999_000.0}
    payload.update(over)
    path.write_text(json.dumps(payload), encoding="utf-8")


def _rows(out: dict) -> dict:
    return {r["key"]: r for r in out["rows"]}


@pytest.fixture
def plat(monkeypatch):
    monkeypatch.setenv("RC_RIOT_PLATFORM", "NA1")


@pytest.fixture
def ds_tree(tmp_path, monkeypatch):
    """A fake repo root for the drift strip: current.txt, __init__.py, patch dirs."""
    root = tmp_path / "root"
    data = root / "data" / "daemon_slayer"
    data.mkdir(parents=True)
    (data / "16.22.1").mkdir()
    (data / "16.21.1").mkdir()
    init = root / "agents" / "daemon_slayer" / "__init__.py"
    init.parent.mkdir(parents=True)
    init.write_text('"""doc."""\nENGINE_VERSION = "1.291.0"\n', encoding="utf-8")
    patch = data / "current.txt"
    patch.write_bytes(b"16.22.1\n")
    monkeypatch.setattr(ops_panels, "ROOT", root)
    monkeypatch.setattr(ops_panels, "DS_PATCH_FILE", patch)
    monkeypatch.setattr(ops_panels, "DS_INIT", init)
    return {"root": root, "data": data, "init": init, "patch": patch}


def _pills(payload: dict) -> dict:
    return {p["key"]: p for p in payload["pills"]}


# ---------------------------------------------------------------------------
# S144-T-1786: the rewind DB opens over a UNC path
# ---------------------------------------------------------------------------

def test_t1786_ro_uri_uses_the_four_slash_form_for_a_unc_path():
    uri = ops_panels._ro_uri(PureWindowsPath(r"\\host\share\a b\rewind.db"))
    assert uri == "file:////host/share/a%20b/rewind.db?mode=ro"


def test_t1786_ro_uri_drive_path_and_reserved_characters_are_encoded():
    uri = ops_panels._ro_uri(PureWindowsPath(r"C:\r#1\x%41?y.db"))
    assert uri == "file:///C:/r%231/x%2541%3Fy.db?mode=ro"


def _unc_of(p: Path) -> Path | None:
    s = str(p.resolve())
    if len(s) < 3 or s[1:3] != ":\\":
        return None
    unc = Path("\\\\localhost\\" + s[0] + "$" + s[2:])
    try:
        return unc if unc.is_file() else None
    except OSError:
        return None


def test_t1786_ro_conn_opens_and_reads_a_db_reached_over_unc(tmp_path):
    db = tmp_path / "rewind_history.db"
    _make_rewind_db(db, "NA1_1")
    unc = _unc_of(db)
    if unc is None:
        pytest.skip("the administrative share is not reachable on this host")
    conn = ops_panels._ro_conn(unc)
    try:
        assert conn.execute("SELECT match_id FROM matches").fetchall() == [("NA1_1",)]
    finally:
        conn.close()


def test_t1786_ro_conn_is_read_only(tmp_path):
    db = tmp_path / "rewind_history.db"
    _make_rewind_db(db, "NA1_1")
    conn = ops_panels._ro_conn(db)
    try:
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("INSERT INTO matches (match_id) VALUES ('NA1_2')")
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# S144-T-1787: current.txt in any encoding or shape never blanks the strip
# ---------------------------------------------------------------------------

def test_t1787_characterize_a_clean_tree_is_all_ok(ds_tree):
    pills = _pills(ops_panels.compute_drift_strip())
    assert pills["ds_patch"]["value"] == "16.22.1"
    assert [p["state"] for p in pills.values()] == ["ok", "ok", "ok"]


def test_t1787_utf16_current_txt_degrades_one_pill_not_the_strip(ds_tree):
    ds_tree["patch"].write_bytes("16.22.1\r\n".encode("utf-16"))
    payload = ops_panels.compute_drift_strip()
    pills = _pills(payload)
    assert pills["ds_patch"]["state"] == "amber"
    assert "current.txt" in pills["ds_patch"]["reason"]
    assert pills["engine"]["state"] == "ok"
    assert pills["patch_data"]["state"] == "unknown"
    json.dumps(payload, allow_nan=False).encode("ascii")


def test_t1787_bom_or_junk_in_current_txt_is_not_an_ok_patch(ds_tree):
    for raw in (b"\xef\xbb\xbf16.22.1\n", b"latest\n", b"16.22.1\n16.21.1\n",
                b"16.22.1 # pinned\n"):
        ds_tree["patch"].write_bytes(raw)
        pills = _pills(ops_panels.compute_drift_strip())
        assert pills["ds_patch"]["state"] == "amber", raw
        assert pills["ds_patch"]["value"].isascii(), raw
        assert pills["ds_patch"]["reason"].isascii(), raw
        assert pills["patch_data"]["state"] != "ok", raw


def test_t1787_crlf_current_txt_still_reads_clean(ds_tree):
    ds_tree["patch"].write_bytes(b"16.22.1\r\n")
    pills = _pills(ops_panels.compute_drift_strip())
    assert pills["ds_patch"] == {"key": "ds_patch", "label": "DS patch",
                                 "value": "16.22.1", "state": "ok", "reason": ""}


def test_t1787_unreadable_current_txt_is_unknown_not_a_raise(ds_tree):
    ds_tree["patch"].unlink()
    ds_tree["patch"].mkdir()
    pills = _pills(ops_panels.compute_drift_strip())
    assert pills["ds_patch"]["state"] == "unknown"
    assert "unreadable" in pills["ds_patch"]["reason"]


def test_t1787_patch_data_is_unknown_when_a_side_is_missing(ds_tree):
    ds_tree["patch"].unlink()
    pills = _pills(ops_panels.compute_drift_strip())
    assert pills["ds_patch"]["state"] == "unknown"
    assert pills["patch_data"]["state"] == "unknown"
    assert pills["patch_data"]["reason"]


def test_t1787_patch_data_still_ambers_on_a_real_disagreement(ds_tree):
    ds_tree["patch"].write_bytes(b"16.21.1\n")
    pills = _pills(ops_panels.compute_drift_strip())
    assert pills["ds_patch"]["state"] == "ok"
    assert pills["patch_data"]["state"] == "amber"


def test_t1787_unlistable_data_dir_is_unknown_not_a_raise(ds_tree, monkeypatch):
    def boom(self):
        raise PermissionError("denied")
    monkeypatch.setattr(type(ds_tree["data"]), "iterdir", boom)
    pills = _pills(ops_panels.compute_drift_strip())
    assert pills["patch_data"]["state"] == "unknown"
    assert "unreadable" in pills["patch_data"]["reason"]


# ---------------------------------------------------------------------------
# S144-T-1788: ENGINE_VERSION is the module's real assignment
# ---------------------------------------------------------------------------

def test_t1788_a_commented_out_older_line_does_not_win(ds_tree):
    ds_tree["init"].write_text(
        '"""Bumped from ENGINE_VERSION = "0.0.1"."""\n'
        '# ENGINE_VERSION = "1.290.0"  (previous)\n'
        'ENGINE_VERSION = "1.291.0"\n', encoding="utf-8")
    assert ops_panels._engine_version(ds_tree["init"]) == "1.291.0"


def test_t1788_annotated_and_single_quoted_assignments_are_read(ds_tree):
    ds_tree["init"].write_text("ENGINE_VERSION: str = '2.0.0'\n", encoding="utf-8")
    assert ops_panels._engine_version(ds_tree["init"]) == "2.0.0"


def test_t1788_the_last_top_level_assignment_wins_like_python(ds_tree):
    ds_tree["init"].write_text('ENGINE_VERSION = "1.0.0"\nENGINE_VERSION = "1.0.1"\n'
                               'def f():\n    ENGINE_VERSION = "9.9.9"\n',
                               encoding="utf-8")
    assert ops_panels._engine_version(ds_tree["init"]) == "1.0.1"


@pytest.mark.parametrize("src", [
    "ENGINE_VERSION = 3\n",
    'ENGINE_VERSION = "1.0.0"\nENGINE_VERSION = 3\n',
    "ENGINE_VERSION = compute()\n",
    "def broken(:\n",
    "x = 1\x00\n",
    "",
])
def test_t1788_no_string_assignment_is_empty(ds_tree, src):
    ds_tree["init"].write_text(src, encoding="utf-8")
    assert ops_panels._engine_version(ds_tree["init"]) == ""


def test_t1788_unreadable_init_is_empty_not_a_raise(tmp_path):
    assert ops_panels._engine_version(tmp_path) == ""
    assert ops_panels._engine_version(tmp_path / "absent.py") == ""


def test_t1788_live_engine_matches_the_imported_attribute():
    from agents.daemon_slayer import ENGINE_VERSION
    assert ops_panels._engine_version(ops_panels.DS_INIT) == ENGINE_VERSION


# ---------------------------------------------------------------------------
# S144-T-1789: a read that fails is a reason, never an exception
# ---------------------------------------------------------------------------

def test_t1789_seam_map_with_an_unreadable_server_fails_soft(tmp_path, monkeypatch):
    monkeypatch.setattr(ops_panels, "DS_SERVER", tmp_path)
    payload = ops_panels.compute_seam_map()
    assert payload["ok"] is False
    assert "unreadable" in payload["reason"]
    assert payload["seams"] == [] and payload["inert_count"] == 0


def test_t1789_seam_map_with_an_unreadable_ledger_fails_soft(tmp_path, monkeypatch):
    monkeypatch.setattr(ops_panels, "DS_LEDGER", tmp_path)
    payload = ops_panels.compute_seam_map()
    assert payload["ok"] is False
    assert "unreadable" in payload["reason"]


def test_t1789_seam_map_with_an_absent_ledger_still_serves(tmp_path, monkeypatch):
    monkeypatch.setattr(ops_panels, "DS_LEDGER", tmp_path / "absent.py")
    payload = ops_panels.compute_seam_map()
    assert payload["ok"] is True
    assert all(r["reason"] == "" for r in payload["seams"])


def test_t1789_gated_queue_on_a_directory_fails_soft(tmp_path):
    payload = ops_panels.compute_gated_queue(path=tmp_path)
    assert payload["ok"] is False
    assert "unreadable" in payload["reason"]
    assert payload["buckets"] == [] and payload["total_open"] == 0


# ---------------------------------------------------------------------------
# S144-T-1790: unreadable is not absent
# ---------------------------------------------------------------------------

def test_t1790_characterize_an_absent_pin_is_no_pin(tmp_path, plat):
    out = ops_panels.compute_ingest_freshness(now=2_000_000_000.0, **_paths(tmp_path))
    assert out["lag"]["state"] == "no_pin"
    assert _rows(out)["lag"]["value"] == "no game end recorded yet"


@pytest.mark.parametrize("kind", ["dir", "junk", "nested", "list", "no_gid"])
def test_t1790_an_unreadable_pin_is_unknown_not_no_game(tmp_path, plat, kind):
    paths = _paths(tmp_path)
    pin = paths["pin_path"]
    if kind == "dir":
        pin.mkdir()
    elif kind == "junk":
        pin.write_text("{not json", encoding="utf-8")
    elif kind == "nested":
        pin.write_text("[" * 200_000, encoding="utf-8")
    elif kind == "list":
        pin.write_text("[1, 2]", encoding="utf-8")
    else:
        _write_pin(pin, game_id="not-a-number")
    out = ops_panels.compute_ingest_freshness(now=2_000_000_000.0, **paths)
    assert out["lag"]["state"] == "unknown"
    row = _rows(out)["lag"]
    assert row["state"] == "unknown"
    assert "pin" in row["value"]
    assert "no game end recorded yet" not in row["value"]


def test_t1790_a_bom_pin_is_read(tmp_path, plat):
    paths = _paths(tmp_path)
    _write_pin(paths["pin_path"])
    paths["pin_path"].write_bytes(b"\xef\xbb\xbf" + paths["pin_path"].read_bytes())
    _make_rewind_db(paths["db_path"], f"NA1_{TARGET_GAME}")
    out = ops_panels.compute_ingest_freshness(now=2_000_000_000.0, **paths)
    assert out["lag"]["state"] == "caught_up"


def test_t1790_characterize_an_absent_state_file_never_ran(tmp_path, plat):
    out = ops_panels.compute_ingest_freshness(now=2_000_000_000.0, **_paths(tmp_path))
    assert out["catchup"]["state"] == "missing"
    assert _rows(out)["catchup"]["value"] == "never ran on this tree"


@pytest.mark.parametrize("kind", ["dir", "nested"])
def test_t1790_an_unreadable_state_file_is_not_never_ran(tmp_path, plat, kind):
    paths = _paths(tmp_path)
    if kind == "dir":
        paths["state_path"].mkdir()
    else:
        paths["state_path"].write_text("[" * 200_000, encoding="utf-8")
    out = ops_panels.compute_ingest_freshness(now=2_000_000_000.0, **paths)
    assert out["catchup"]["state"] == "unreadable"
    assert _rows(out)["catchup"]["value"] == "state file unreadable"


def test_t1790_a_bom_state_file_is_read(tmp_path, plat):
    paths = _paths(tmp_path)
    paths["state_path"].write_bytes(b"\xef\xbb\xbf" + json.dumps(
        {"last_run_at": "2026-11-01T00:00:00Z", "last_run_outcome": "hydrated",
         "last_run_rc": 0}).encode("utf-8"))
    out = ops_panels.compute_ingest_freshness(now=2_000_000_000.0, **paths)
    assert out["catchup"]["state"] == "known"
    assert _rows(out)["catchup"]["state"] == "ok"


# ---------------------------------------------------------------------------
# S144-T-1791: attempts is a non-negative int or nothing
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("attempts", [True, False, -1, 2.5, "3"])
def test_t1791_a_junk_attempts_count_is_not_rendered(tmp_path, plat, attempts):
    paths = _paths(tmp_path)
    paths["receipt_path"].write_text(json.dumps(
        {"v": 1, "status": "ingested", "target": f"NA1_{TARGET_GAME}",
         "attempts": attempts, "ts": 1_999_999_900.0}) + "\n", encoding="utf-8")
    out = ops_panels.compute_ingest_freshness(now=2_000_000_000.0, **paths)
    assert out["last_receipt"]["attempts"] is None
    assert "attempt" not in _rows(out)["last_receipt"]["value"]


def test_t1791_a_real_attempts_count_is_rendered(tmp_path, plat):
    paths = _paths(tmp_path)
    paths["receipt_path"].write_text(json.dumps(
        {"v": 1, "status": "ingested", "target": f"NA1_{TARGET_GAME}",
         "attempts": 0, "ts": 1_999_999_900.0}) + "\n", encoding="utf-8")
    out = ops_panels.compute_ingest_freshness(now=2_000_000_000.0, **paths)
    assert out["last_receipt"]["attempts"] == 0
    assert "0 attempt(s)" in _rows(out)["last_receipt"]["value"]


# ---------------------------------------------------------------------------
# S144-T-1792: gate mode tokens match whole words
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(("label", "mode"), [
    ("OPERATOR PARAMETERS (any game)", "ANY"),
    ("CARAMEL ARENAS", "ANY"),
    ("USRS ONLY", "ANY"),
    ("ARAM MAYHEM (queue 2400)", "ARAM"),
    ("ARENA / CHERRY (queue 1750)", "ARENA"),
    ("PRACTICE TOOL SR (custom lobby)", "PRACTICE"),
    ("ANY LOBBY / CHAMP-SELECT (no game ever starts)", "CHAMP-SEL"),
    ("REAL MATCHMADE SR (draft)", "SR"),
    ("Real matchmade sr", "SR"),
])
def test_t1792_mode_for_matches_whole_words(label, mode):
    assert ops_panels._mode_for(label) == mode


def test_t1792_live_gate_modes_are_unchanged():
    payload = ops_panels.compute_gated_queue()
    assert payload["ok"] is True
    old = {b["gate"]: b["mode"] for b in payload["buckets"]}
    for b in payload["buckets"]:
        up = b["label"].upper()
        legacy = ("ARAM" if "ARAM" in up else "ARENA" if "ARENA" in up
                  else "PRACTICE" if "PRACTICE" in up
                  else "CHAMP-SEL" if ("CHAMP-SELECT" in up or "LOBBY" in up)
                  else "SR" if "SR" in up else "ANY")
        assert old[b["gate"]] == legacy, b["label"]


# ---------------------------------------------------------------------------
# S144-T-1793: the docstrings say what the code does
# ---------------------------------------------------------------------------

def _doc(name: str | None = None) -> str:
    tree = ast.parse((ROOT / "core" / "ops_panels.py").read_text(encoding="utf-8"))
    if name is None:
        return ast.get_docstring(tree) or ""
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return ast.get_docstring(node) or ""
    raise AssertionError(name)


def test_t1793_gated_queue_docstring_does_not_promise_checkboxes():
    assert "unchecked box" not in _doc("compute_gated_queue")
    assert "**G" in _doc("compute_gated_queue")


def test_t1793_module_docstring_counts_four_computations():
    doc = _doc()
    assert "Three read-only computations" not in doc
    assert "Four read-only computations" in doc
    for fn in ("compute_seam_map", "compute_drift_strip", "compute_gated_queue",
               "compute_ingest_freshness"):
        assert fn in doc
