"""S144-T-1361..1367 - tools/ds_waveclear_build.py treats the fan-out JSON as untrusted input.

The builder splices ``add(...)`` calls into a tracked engine module from a workflow
JSON that an LLM fan-out produced, so every field it formats into Python source is a
trust boundary. Measured 2026-11-13 against the shipped builder:

* S144-T-1361. ``champion`` was never validated: a name carrying ``"`` / ``\\`` / a
  newline was formatted raw into ``add("<champion>", ...)`` (a quote closes the string
  literal and the rest of the name becomes Python), an empty or non-str name landed as
  a row. Every shipped name matches ``[A-Za-z][A-Za-z0-9]*``; anything else is a
  problem row now.
* S144-T-1362. ``magnitude`` True read as 1.0 (bool is an int), a JSON integer past
  the float range raised OverflowError, a non-number was
  reported as ``0.0`` (the raw value hidden), and 0.00001 passed the (0, 1] check
  then rounded to ``magnitude=0.0`` in the emitted line. Bool and non-finite values
  are problems, the check runs on the rounded value, and the problem line shows the
  raw value.
* S144-T-1363. ``conditional`` was ``bool(v)``, so the string "false" emitted
  ``cond=True``. Only a real bool (or absent / null = False) is accepted.
* S144-T-1364. A non-dict entry, an unhashable ``kind`` or ``range_band`` and a
  non-str ``source_quote`` raised a traceback instead of a problem line.
* S144-T-1365. A second row for the same (champion, source) was dropped silently
  even when it disagreed with the first; a conflicting duplicate is a problem now
  (an identical one is still de-duplicated).
* S144-T-1366. A workflow with zero clean entries consumed the marker with an
  empty block, and a marker present twice was replaced twice (the block twice).
  Both refuse before any write.
* S144-T-1367. The module and the sidecar were written in place (a crash mid-write
  left a truncated engine module); both go through core.polled_json.atomic_write_bytes.
  An unreadable or non-JSON workflow file exits with a message, not a traceback.

The same defect set was fixed in the scaling builder (S144-T-1352..1358,
tests/test_ds_scaling_build_hardening_s144t401.py); this file mirrors that one for
the wave-clear builder, plus the range_band field it alone carries.

All runs write only under tmp_path (MODULE / NOTES monkeypatched).
"""

from __future__ import annotations

import contextlib
import importlib
import io
import json
import sys
from pathlib import Path
from typing import Any, Optional

import pytest

ROOT = Path(__file__).resolve().parents[1]
MARKER = "    # <ENTRIES>"
SEEDED = "HEAD = 1\n" + MARKER + "\nTAIL = 2\n"
SIDECAR = ROOT / "agents" / "daemon_slayer" / "waveclear_registry_notes.json"


def _builder():
    return importlib.import_module("tools.ds_waveclear_build")


def _good(**over: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "champion": "Aatrox",
        "source": "R",
        "kind": "MULTI_HIT",
        "range_band": "MELEE",
        "magnitude": 0.7,
        "conditional": False,
        "source_quote": "q",
    }
    row.update(over)
    return row


def _run(
    payload: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    module_text: str = SEEDED,
    raw: Optional[bytes] = None,
) -> tuple[Optional[object], str, str, str]:
    builder = _builder()
    mod = tmp_path / "waveclear.py"
    notes = tmp_path / "waveclear_registry_notes.json"
    workflow = tmp_path / "workflow.json"
    mod.write_bytes(module_text.encode("utf-8"))
    notes.write_bytes(b"SENTINEL\n")
    if raw is not None:
        workflow.write_bytes(raw)
    elif payload is not None:
        workflow.write_bytes(json.dumps(payload).encode("utf-8"))
    monkeypatch.setattr(builder, "MODULE", mod)
    monkeypatch.setattr(builder, "NOTES", notes)
    monkeypatch.setattr(sys, "argv", ["builder", str(workflow)])
    out = io.StringIO()
    code: Optional[object] = None
    with contextlib.redirect_stdout(out):
        try:
            builder.main()
        except SystemExit as exc:
            code = exc.code if exc.code is not None else 0
    return code, out.getvalue(), mod.read_bytes().decode("utf-8"), notes.read_bytes().decode("utf-8")


def _assert_refused(result: tuple[Optional[object], str, str, str], code: object = 2) -> str:
    got, out, mod_after, notes_after = result
    assert got == code, out
    assert mod_after == SEEDED
    assert notes_after == "SENTINEL\n"
    return out


# --- positive control: a clean row still splices -------------------------


def test_clean_row_splices_and_compiles(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seeded = "def _seed(add):\n" + MARKER + "\n"
    code, out, mod_after, notes_after = _run(
        {"entries": [_good(conditional=True)]}, tmp_path, monkeypatch, module_text=seeded
    )
    assert code in (None, 0), out
    assert '    add("Aatrox", "R", "MULTI_HIT", band="MELEE", magnitude=0.7, cond=True)' in mod_after
    compile(mod_after, "waveclear.py", "exec")
    assert json.loads(notes_after)["count"] == 1


def test_shipped_sidecar_rows_all_pass_the_validator() -> None:
    """Backfill check: the already-shipped registry carries no row the new rules reject."""
    entries = json.loads(SIDECAR.read_text(encoding="utf-8"))["entries"]
    clean, problems = _builder()._validate(entries)
    assert problems == []
    assert len(clean) == len(entries) > 0


def test_shipped_module_carries_every_sidecar_row_as_emitted() -> None:
    """Backfill check: the spliced engine module matches its provenance sidecar line for line."""
    builder = _builder()
    entries = json.loads(SIDECAR.read_text(encoding="utf-8"))["entries"]
    clean, _problems = builder._validate(entries)
    module_lines = set((ROOT / "agents" / "daemon_slayer" / "waveclear.py").read_text(encoding="utf-8").splitlines())
    missing = [builder._emit(r) for r in clean if builder._emit(r) not in module_lines]
    assert missing == []
    assert len(clean) > 0


# --- range_band (the wave-clear builder's own field) -----------------------


@pytest.mark.parametrize("band", ["melee", "CLOSE", "", None, 1, ["MELEE"], {"MELEE": 1}, 'MELEE", magnitude=1)  #'])
def test_bad_range_band_is_a_problem(band: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out = _assert_refused(_run({"entries": [_good(champion="Ahri"), _good(range_band=band)]}, tmp_path, monkeypatch))
    assert "PROBLEMS=1" in out
    assert "bad range_band Aatrox R" in out


@pytest.mark.parametrize("band", ["GLOBAL", "RANGED", "MELEE"])
def test_every_known_range_band_splices(band: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code, out, mod_after, _notes = _run({"entries": [_good(range_band=band)]}, tmp_path, monkeypatch)
    assert code in (None, 0), out
    assert f'band="{band}"' in mod_after
    assert f"bands={band}:1" in out


# --- S144-T-1361: champion is validated before it is formatted into source


@pytest.mark.parametrize(
    "champ",
    ['Aatrox", "Q", "X"); import os  #', "Aa\\trox", "Aa\ntrox", "", 7, None, ["Aatrox"], "Zz_Not", "1Aatrox"],
)
def test_bad_champion_is_a_problem_not_source(
    champ: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = _assert_refused(_run({"entries": [_good(), _good(champion=champ)]}, tmp_path, monkeypatch))
    assert "PROBLEMS=1" in out
    assert "bad champion" in out


# --- S144-T-1362: magnitude ----------------------------------------------


@pytest.mark.parametrize("mag", [True, False, "0.5", None, float("nan"), float("inf"), 0.00001, 1.0002, 0, -0.5, 1.5, 10**400, -(10**400)])
def test_bad_magnitude_is_a_problem(mag: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out = _assert_refused(_run({"entries": [_good(), _good(champion="Ahri", magnitude=mag)]}, tmp_path, monkeypatch))
    assert "PROBLEMS=1" in out
    assert "bad magnitude Ahri" in out


def test_bad_magnitude_line_shows_the_raw_value(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out = _assert_refused(_run({"entries": [_good(magnitude="0.5")]}, tmp_path, monkeypatch))
    assert "'0.5'" in out


def test_magnitude_that_rounds_into_range_is_kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code, out, mod_after, _notes = _run({"entries": [_good(magnitude=1.00004)]}, tmp_path, monkeypatch)
    assert code in (None, 0), out
    assert "magnitude=1.0)" in mod_after


# --- S144-T-1363: conditional must be a real bool -------------------------


@pytest.mark.parametrize("cond", ["false", "true", 1, 0, [], "no"])
def test_non_bool_conditional_is_a_problem(cond: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out = _assert_refused(_run({"entries": [_good(conditional=cond)]}, tmp_path, monkeypatch))
    assert "bad conditional Aatrox" in out


@pytest.mark.parametrize("cond", [None, "absent"])
def test_absent_or_null_conditional_is_false(cond: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    row = _good()
    if cond == "absent":
        del row["conditional"]
    else:
        row["conditional"] = None
    code, out, mod_after, _notes = _run({"entries": [row]}, tmp_path, monkeypatch)
    assert code in (None, 0), out
    assert "cond=True" not in mod_after


# --- S144-T-1364: junk shapes are problems, not tracebacks ----------------


@pytest.mark.parametrize(
    "row",
    [
        "Aatrox",
        7,
        None,
        ["Aatrox", "R"],
        _good(kind=["MULTI_HIT"]),
        _good(kind={"a": 1}),
        _good(source=["R"]),
        _good(range_band={"MELEE": 1}),
        _good(source_quote=5),
        _good(source_quote=["q"]),
    ],
)
def test_junk_row_is_a_problem_line(row: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out = _assert_refused(_run({"entries": [_good(champion="Ahri"), row]}, tmp_path, monkeypatch))
    assert "PROBLEMS=1" in out


# --- S144-T-1365: duplicates ---------------------------------------------


def test_conflicting_duplicate_is_a_problem(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out = _assert_refused(_run({"entries": [_good(), _good(magnitude=0.4)]}, tmp_path, monkeypatch))
    assert "conflicting duplicate Aatrox R" in out


def test_identical_duplicate_is_deduplicated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code, out, mod_after, notes_after = _run(
        {"entries": [_good(), _good(source_quote="other wording")]}, tmp_path, monkeypatch
    )
    assert code in (None, 0), out
    assert mod_after.count('add("Aatrox"') == 1
    notes = json.loads(notes_after)
    assert notes["count"] == 1
    assert notes["entries"][0]["source_quote"] == "q"


# --- S144-T-1366: empty result and a doubled marker refuse ----------------


def test_zero_clean_entries_refuses(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code, _out, mod_after, notes_after = _run({"entries": []}, tmp_path, monkeypatch)
    assert isinstance(code, str) and "no clean entries" in code
    assert mod_after == SEEDED
    assert notes_after == "SENTINEL\n"


def test_doubled_marker_refuses(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    doubled = SEEDED + MARKER + "\n"
    code, _out, mod_after, notes_after = _run({"entries": [_good()]}, tmp_path, monkeypatch, module_text=doubled)
    assert isinstance(code, str) and "2 times" in code
    assert mod_after == doubled
    assert notes_after == "SENTINEL\n"


# --- S144-T-1367: atomic writes; unreadable workflow ----------------------


def test_failed_rename_leaves_module_and_sidecar_intact(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import core.polled_json as pj

    def _boom(src: Any, dst: Any) -> None:
        raise OSError("injected rename failure")

    monkeypatch.setattr(pj, "_replace_with_retry", _boom)
    with pytest.raises(OSError, match="injected"):
        _run({"entries": [_good()]}, tmp_path, monkeypatch)
    assert (tmp_path / "waveclear.py").read_bytes().decode("utf-8") == SEEDED
    assert (tmp_path / "waveclear_registry_notes.json").read_bytes() == b"SENTINEL\n"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["waveclear.py", "waveclear_registry_notes.json", "workflow.json"]


def test_failed_sidecar_write_raises_after_the_module_landed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The documented order: module first, then sidecar; a sidecar failure surfaces."""
    builder = _builder()
    real = builder.atomic_write_bytes

    def _second_fails(path: Any, data: bytes) -> None:
        if Path(path).name == "waveclear_registry_notes.json":
            raise OSError("injected sidecar failure")
        real(path, data)

    monkeypatch.setattr(builder, "atomic_write_bytes", _second_fails)
    with pytest.raises(OSError, match="injected sidecar"):
        _run({"entries": [_good()]}, tmp_path, monkeypatch)
    assert 'add("Aatrox"' in (tmp_path / "waveclear.py").read_bytes().decode("utf-8")
    assert (tmp_path / "waveclear_registry_notes.json").read_bytes() == b"SENTINEL\n"


def test_every_write_goes_through_the_atomic_helper(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    builder = _builder()
    seen: list[str] = []
    real = builder.atomic_write_bytes

    def _spy(path: Any, data: bytes) -> None:
        seen.append(Path(path).name)
        real(path, data)

    monkeypatch.setattr(builder, "atomic_write_bytes", _spy)
    code, out, mod_after, notes_after = _run({"entries": [_good()]}, tmp_path, monkeypatch)
    assert code in (None, 0), out
    assert seen == ["waveclear.py", "waveclear_registry_notes.json"]
    assert 'add("Aatrox"' in mod_after
    assert json.loads(notes_after)["count"] == 1


def test_written_files_are_lf_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _run({"entries": [_good()]}, tmp_path, monkeypatch, module_text=SEEDED.replace("\n", "\r\n"))
    assert b"\r" not in (tmp_path / "waveclear.py").read_bytes()
    assert b"\r" not in (tmp_path / "waveclear_registry_notes.json").read_bytes()


@pytest.mark.parametrize("raw", [b"{not json", b"\xff\xfe\x00", b"[]", b'{"result": null}', b"[" * 200000 + b"]" * 200000])
def test_unreadable_workflow_exits_with_a_message(raw: bytes, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code, _out, mod_after, notes_after = _run(None, tmp_path, monkeypatch, raw=raw)
    assert isinstance(code, str) and code
    assert mod_after == SEEDED
    assert notes_after == "SENTINEL\n"


def test_missing_workflow_exits_with_a_message(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code, _out, mod_after, _notes = _run(None, tmp_path, monkeypatch)
    assert isinstance(code, str) and "cannot read" in code
    assert mod_after == SEEDED
