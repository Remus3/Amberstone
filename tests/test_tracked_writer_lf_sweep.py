r"""RM-441 sibling sweep: regenerators of TRACKED files write LF bytes.

tests/test_tracked_writer_lf_bytes.py drives the originally filed writers end
to end. This module covers the wider sweep without a test per tool:

1. A parametrized positive control proving the ``force_crlf`` harness turns
   both text-mode write shapes (``Path.write_text`` and ``open(..., "w")``)
   into CRLF on ANY OS. CI is Linux, where neither translates natively, so
   without the harness an LF assertion there is vacuous.
2. The LF helpers the sweep routes through - ``core.polled_json
   .atomic_write_text`` and ``scripts.data_pipeline._atomic_write_text`` -
   stay LF under that harness (they write bytes).
3. A static AST guard over the swept regenerators: no ``.write_text(`` call
   without an explicit ``newline=`` (RM-481 closing sweep, s144: a
   ``write_text(..., newline="\n")`` is LF-safe), and no text-mode ``open`` / ``os.fdopen`` in write mode without an explicit
   ``newline=``. Append-mode log sinks are out of scope (never tracked).
4. RM-481 residual (s144): ``csv.writer`` / ``csv.DictWriter`` without an
   explicit ``lineterminator=``. The csv module's default terminator is
   ``"\r\n"`` on EVERY OS, and the ``newline=""`` its docs prescribe for
   the file only stops a second translation, so rule 3 passed a writer that
   emitted CRLF (scripts/audit_api_surface.py into the tracked
   data/api_surface.csv). S144-P-1127: the terminator's VALUE is read, so a
   literal holding ``"\r"`` or ``os.linesep`` is a violation too, and rule 3
   reads ``newline=os.linesep`` (``"\r\n"`` on Windows) as translating.
"""
from __future__ import annotations

import ast
import json
import pathlib

import pytest

import scripts.data_pipeline as dp
from core import polled_json
from tests._crlf_text_layer import install_crlf_text_layer

_ROOT = pathlib.Path(__file__).resolve().parent.parent

SWEPT_WRITERS = (
    "tools/aram_item_interaction_precompute.py",
    "tools/build_cohort_baseline.py",
    "tools/build_rank_baselines.py",
    "tools/champion_loadout_autogen.py",
    "tools/hz_mismatch_diagnose.py",
    "tools/mine_event_patterns.py",
    "tools/unresolved_token_scan.py",
    "tools/upstream_drift_check.py",
    "tools/vision_atlas_validate.py",
    # RM-481 residual sweep (2026-10-04): every remaining text-mode writer
    # whose DEFAULT output is a tracked file.
    "ops/audit/ds_perm_swarm/build_kit_axis_item_credit.py",
    "ops/audit/ds_perm_swarm/build_survivability_item_credit.py",
    "ops/audit/ds_perm_swarm/build_survivability_item_credit_enchanter.py",
    "ops/audit/ds_perm_swarm/build_survivability_item_credit_tank.py",
    "ops/audit/ds_perm_swarm/dsp10_pass2_verify.py",
    "ops/audit/ds_perm_swarm/live_flip_eyeball.py",
    "ops/audit/ds_perm_swarm/rf4_verify.py",
    "ops/audit/ds_perm_swarm/run_consolidate.py",
    "ops/audit/ds_perm_swarm/run_harness.py",
    "ops/audit/lolmath_ds_sweep/g7_comp_harness.py",
    "ops/audit/p2w5_partition.py",
    "ops/audit/p2w5h2_partition.py",
    "scripts/discover_champion_codes.py",
    "scripts/extract_champion_profiles.py",
    "scripts/fetch_cdragon_pbe.py",
    "scripts/probe_missing_codes.py",
    "tools/champion_loadout_cleanup_pollution_item213.py",
    "tools/champion_loadout_collapse_to_paths.py",
    "tools/champion_loadout_sweep_item_s8.py",
    "tools/champion_loadout_validate_meta.py",
    "tools/hotfix_kaisa_aram_ashe_sr_item263.py",
    "tools/hotfix_sibling_pollution_item269.py",
    "tools/hotfix_thin_aram_adc_item275.py",
    "tools/hotfix_thin_aram_pollution_item276.py",
    "tools/hotfix_zaahen_loadout_item277.py",
    "tools/regen_ranged_marksman_builds_item213.py",
    # RM-481 residual (s144): the align patch slice defaults to
    # data/champion_loadouts_align_patch_<slice>.json, which is neither
    # tracked nor gitignored, so it would be committed as written.
    "tools/champion_loadout_align.py",
    # RM-441 filed it, RM-481 residual (s144): the raw TFT meta fetch lands
    # in data/meta/ beside tracked files; it is gitignored now (RM-846
    # residual), and its writer goes through core.polled_json either way.
    "scripts/fetch_external_tft_meta.py",
    # RM-481 residual (s144): --csv regenerates the tracked
    # data/api_surface.csv (csv default terminator CRLF), and --md writes the
    # report with Path.write_text.
    "scripts/audit_api_surface.py",
)

# RM-481 closing sweep (s144): the remaining one-file report / manifest / state
# writers outside the lists above. None of them regenerates a TRACKED file
# (measured 2026-11-01: their outputs sit on the Desktop, under ops/runtime,
# or in gitignored report directories), but each rewrites a whole file that a
# diff, a reader or a sibling writer compares byte-for-byte, so they emit LF on
# Windows too. ops/rc_incident_log.py is not in this list: its append sink and
# trim rewrite are pinned together by test_incident_log_append_and_trim_emit_lf
# (converting only one of them would leave a mixed-EOL jsonl).
SWEPT_REPORT_WRITERS = (
    # RM-481 residual (s144 cycle 168): a tree-wide AST measurement found 23
    # more files with a bare write_text / text-mode open outside every list
    # here. These five emit multi-line content that is read back or diffed:
    # the ffmpeg concat list, the per-machine deploy key, the per-task
    # supervisor log and the two blinded calibration reports. The rest were
    # newline-free payloads (a lock pid, "x", "paused"), frozen or excluded
    # files, or test fixtures, so they stay out of this list.
    "agents/_supervisor_ephemeral.py",
    "core/highlight_reel.py",
    "docs/_rsc_score/calibrate.py",
    "docs/_rsc_score/calibrate_rep.py",
    "ops/rc_transactional_deploy.py",
    "ops/audit/lolmath_ds_sweep/gen_md.py",
    "scripts/repair_tft_match_rows.py",
    "scripts/rewind_scraper.py",
    "tools/claude_quota_watch.py",
    "tools/lcu_push_watcher.py",
    "tools/live_flip_watcher.py",
    "tools/logger_leak_census.py",
    "tools/overlay_legibility_preview.py",
    "tools/scheduled_boot_verify.py",
    "tools/truth_gate.py",
)

_PAYLOAD = json.dumps({"a": 1, "b": [1, 2], "c": {"d": None}}, indent=2) + "\n"


@pytest.fixture
def force_crlf(monkeypatch):
    """Reproduce the Windows LF -> CRLF text-mode translation on every OS.

    The shared tests/_crlf_text_layer.py (s154 C1b). ``Path.write_text`` calls
    ``Path.open``, which calls ``io.open`` with ``newline`` positional, so the
    one ``io.open`` patch covers both shapes the control drives; the private
    copy patched ``Path.write_text`` and ``builtins.open`` and so never saw a
    ``Path.open`` writer."""
    return install_crlf_text_layer(monkeypatch)


def _crlf_count(path: pathlib.Path) -> int:
    raw = path.read_bytes()
    assert raw.count(b"\n") > 1, f"{path.name} has no line structure to check"
    return raw.count(b"\r\n")


def _via_write_text(p: pathlib.Path) -> None:
    p.write_text(_PAYLOAD, encoding="utf-8")


def _via_open_w(p: pathlib.Path) -> None:
    with open(p, "w", encoding="utf-8") as f:
        f.write(_PAYLOAD)


@pytest.mark.parametrize("writer", [_via_write_text, _via_open_w],
                         ids=["path_write_text", "open_w"])
def test_positive_control_text_mode_writes_produce_crlf(tmp_path, force_crlf, writer):
    target = tmp_path / "control.json"
    writer(target)
    assert force_crlf.forced_for(target), f"harness missed {writer.__name__}"
    assert _crlf_count(target) > 0, "harness failed to force CRLF - LF checks would be vacuous"


@pytest.mark.parametrize("helper", [polled_json.atomic_write_text, dp._atomic_write_text],
                         ids=["polled_json.atomic_write_text", "data_pipeline._atomic_write_text"])
def test_lf_helpers_write_lf_bytes_under_forced_crlf(tmp_path, force_crlf, helper):
    target = tmp_path / "out.json"
    helper(target, _PAYLOAD)
    assert _crlf_count(target) == 0
    assert target.read_bytes() == _PAYLOAD.encode("utf-8")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["out.json"]


def _write_mode(call: ast.Call, mode_index: int) -> str | None:
    mode = None
    if len(call.args) > mode_index and isinstance(call.args[mode_index], ast.Constant):
        mode = call.args[mode_index].value
    for kw in call.keywords:
        if kw.arg == "mode" and isinstance(kw.value, ast.Constant):
            mode = kw.value.value
    return mode if isinstance(mode, str) else None


# tempfile constructors that open text (not bytes) when given a literal mode
# without "b"; the default mode is "w+b", so a bare call is binary and fine.
_TEMPFILE_MODE_INDEX = {
    "NamedTemporaryFile": 0,
    "TemporaryFile": 0,
    "SpooledTemporaryFile": 1,
}


# Compression modules whose open() takes (filename, mode) and, for a "t" mode,
# wraps the stream in a TextIOWrapper that translates LF on Windows.
_COMPRESSED_OPENERS = frozenset({"gzip", "bz2", "lzma"})


def _computed_mode(call: ast.Call, fn: ast.expr, name: str) -> bool:
    """True for the builtin ``open`` / ``io.open`` / ``os.fdopen`` called with a
    mode that is not a string literal (a name, a conditional, a call).
    ``Path.open`` / ``opener.open`` / ``Image.open`` / ``os.open`` are not
    judged: their first argument is not a mode."""
    if name == "open":
        owner = getattr(fn, "value", None) if isinstance(fn, ast.Attribute) else None
        if isinstance(fn, ast.Attribute) and getattr(owner, "id", None) != "io":
            return False
    mode = None
    if len(call.args) > 1:
        mode = call.args[1]
    for kw in call.keywords:
        if kw.arg == "mode":
            mode = kw.value
    return mode is not None and not (
        isinstance(mode, ast.Constant) and isinstance(mode.value, str))


def _newline_stops_translation(call: ast.Call) -> bool:
    r"""True when ``call`` passes a ``newline=`` that stops LF -> CRLF on write.

    ``newline=None`` (universal translation) and a literal ``"\r"`` /
    ``"\r\n"`` still translate, so a bare keyword is not enough (RM-1725).
    ``os.linesep`` is ``"\r\n"`` on Windows, so it translates there too
    (S144-P-1127). ``""``, ``"\n"`` and another value the AST cannot read
    (``chr(10)``, a name) pass.
    """
    for kw in call.keywords:
        if kw.arg != "newline":
            continue
        value = kw.value
        if _is_os_linesep(value):
            return False
        if isinstance(value, ast.Constant):
            return value.value in ("", "\n")
        return True
    return False


def _is_os_linesep(node: ast.AST) -> bool:
    return (isinstance(node, ast.Attribute) and node.attr == "linesep"
            and getattr(node.value, "id", None) == "os")


def _csv_terminator_is_crlf(call: ast.Call) -> bool:
    r"""True when a csv writer ends rows with a carriage return.

    No ``lineterminator=`` is the csv default ``"\r\n"``; a literal holding
    ``"\r"`` or ``os.linesep`` writes it too (S144-P-1127). A value the AST
    cannot read passes, as for ``newline=``.
    """
    for kw in call.keywords:
        if kw.arg != "lineterminator":
            continue
        value = kw.value
        if _is_os_linesep(value):
            return True
        return (isinstance(value, ast.Constant) and isinstance(value.value, str)
                and "\r" in value.value)
    return True


def _violations(source: str) -> list[str]:
    out: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
        if name == "write_text":
            # Path.write_text(newline=) is LF-safe (Python 3.10+; the repo
            # runs 3.14), so only the bare form is a violation.
            if not _newline_stops_translation(node):
                out.append(f"line {node.lineno}: write_text without newline=")
            continue
        if (name in ("writer", "DictWriter") and isinstance(fn, ast.Attribute)
                and getattr(fn.value, "id", None) == "csv"):
            if _csv_terminator_is_crlf(node):
                out.append(f"line {node.lineno}: csv.{name} without an LF lineterminator=")
            continue
        if name in _TEMPFILE_MODE_INDEX:
            # RM-1540: a text-mode temp file translates LF like open().
            mode = _write_mode(node, _TEMPFILE_MODE_INDEX[name])
            if (mode and "b" not in mode
                    and not _newline_stops_translation(node)):
                out.append(f"line {node.lineno}: {name}({mode!r}) without newline=")
            continue
        if (name == "open" and isinstance(fn, ast.Attribute)
                and getattr(fn.value, "id", None) in _COMPRESSED_OPENERS):
            # RM-481 residual: gzip / bz2 / lzma text modes ("wt", "xt") wrap
            # a TextIOWrapper; the file name, not the mode, is arg 0.
            mode = _write_mode(node, 1)
            if (mode and "t" in mode and ("w" in mode or "x" in mode)
                    and not _newline_stops_translation(node)):
                out.append(f"line {node.lineno}: {fn.value.id}.open({mode!r}) "
                           "without newline=")
            continue
        if name not in ("open", "fdopen"):
            continue
        if _computed_mode(node, fn, name) and not _newline_stops_translation(node):
            # RM-1540: a mode the AST cannot read is treated as a write.
            out.append(f"line {node.lineno}: {name}(<computed mode>) without newline=")
            continue
        # Path.open(mode) carries mode at 0; builtins/os.fdopen at 1.
        idx = 0 if (name == "open" and isinstance(fn, ast.Attribute)
                    and getattr(fn.value, "id", None) != "io") else 1
        mode = _write_mode(node, idx)
        # Write modes: truncate ("w"), exclusive create ("x") and read-write
        # ("r+"). Append stays out of scope (module docstring).
        if not mode or "b" in mode:
            continue
        if not ("w" in mode or "x" in mode or ("r" in mode and "+" in mode)):
            continue
        if not _newline_stops_translation(node):
            out.append(f"line {node.lineno}: {name}({mode!r}) without newline=")
    return out


def test_guard_detects_both_shapes():
    bad = (
        "from pathlib import Path\nimport os\n"
        "Path('x').write_text('a')\n"
        "open('x', 'w', encoding='utf-8')\n"
        "os.fdopen(3, 'w', encoding='utf-8')\n"
        "Path('x').open('w')\n"
    )
    assert len(_violations(bad)) == 4
    good = (
        "import os\nfrom pathlib import Path\n"
        "Path('x').write_bytes(b'a')\n"
        "Path('x').write_text('a', encoding='utf-8', newline='\\n')\n"
        "open('x', 'w', encoding='utf-8', newline='\\n')\n"
        "open('x', 'a', encoding='utf-8')\n"
        "open('x', 'rb')\n"
    )
    assert _violations(good) == []


def test_guard_detects_a_non_literal_mode_and_tempfile_text_modes():
    """RM-1540 (RM-481 residual): the detector read only LITERAL modes, so
    open(p, mode) with a computed mode and a text-mode NamedTemporaryFile /
    TemporaryFile / SpooledTemporaryFile passed it while still translating
    LF to CRLF on Windows."""
    bad = (
        "import tempfile\n"
        "open('x', mode)\n"
        "open('x', 'a' if append else 'w', encoding='utf-8')\n"
        "os.fdopen(3, mode=m)\n"
        "tempfile.NamedTemporaryFile('w', delete=False)\n"
        "tempfile.NamedTemporaryFile(mode='w+', delete=False)\n"
        "tempfile.TemporaryFile('w+')\n"
        "tempfile.SpooledTemporaryFile(mode='w+')\n"
    )
    assert len(_violations(bad)) == 7
    good = (
        "import tempfile\n"
        "open('x', mode, newline='\\n')\n"
        "open('x', 'a' if append else 'w', encoding='utf-8', newline='\\n')\n"
        "tempfile.NamedTemporaryFile('w', newline='\\n')\n"
        "tempfile.NamedTemporaryFile(delete=False)\n"
        "tempfile.NamedTemporaryFile('wb')\n"
        "tempfile.TemporaryFile()\n"
        "tempfile.SpooledTemporaryFile(mode='w+b')\n"
        "zf.open(info)\n"
        "opener.open(req, timeout=3)\n"
        "Image.open(src)\n"
        "RoundStore.open(path, readonly=True)\n"
        "os.open(p, os.O_WRONLY | os.O_CREAT, 420)\n"
    )
    assert _violations(good) == []


def test_guard_detects_a_compressed_text_mode_open():
    """RM-481 residual (RM-1717): gzip / bz2 / lzma ``open(path, "wt")``
    wrap the stream in a TextIOWrapper with no newline=, so each LF becomes
    CRLF on Windows. The detector read arg 0 (the file name) as the mode, so a
    positional "wt" slipped past and a file name containing "w" or "x" was a
    false hit."""
    bad = (
        "import gzip, bz2, lzma\n"
        "gzip.open('x.gz', 'wt')\n"
        "bz2.open('x.bz2', 'xt', encoding='utf-8')\n"
        "lzma.open('x.xz', mode='wt')\n"
        "gzip.open('x.gz', 'w+t')\n"
    )
    assert len(_violations(bad)) == 4
    good = (
        "import gzip, bz2, lzma\n"
        "gzip.open('x.gz', 'wt', newline='\\n')\n"
        "gzip.open('x.gz', 'wb')\n"
        "gzip.open('x.gz')\n"
        "gzip.open('x.gz', 'rt')\n"
        "bz2.open('w.bz2', 'rb')\n"
        "lzma.open('x.xz', 'at')\n"
    )
    assert _violations(good) == []


def test_guard_rejects_a_newline_value_that_still_translates():
    r"""RM-481 residual (RM-1725): the detector accepted ANY ``newline=``
    keyword, so ``newline=None`` (universal translation: LF becomes CRLF on
    Windows) and ``newline="\r"`` / ``"\r\n"`` passed as LF-safe. Only
    ``""`` and ``"\n"`` (a literal, ``chr(10)`` or a name the AST cannot read)
    stop the translation."""
    bad = (
        "from pathlib import Path\n"
        "open('x', 'w', newline=None)\n"
        "open('x', 'w', newline='\\r\\n')\n"
        "open('x', 'w', newline='\\r')\n"
        "Path('x').write_text('a', newline=None)\n"
        "Path('x').write_text('a', newline='\\r\\n')\n"
        "Path('x').open('w', newline=None)\n"
        "gzip.open('x.gz', 'wt', newline=None)\n"
        "tempfile.NamedTemporaryFile('w', newline='\\r\\n')\n"
    )
    assert len(_violations(bad)) == 8
    good = (
        "from pathlib import Path\n"
        "open('x', 'w', newline='')\n"
        "open('x', 'w', newline='\\n')\n"
        "open('x', 'w', newline=chr(10))\n"
        "open('x', 'w', newline=NL)\n"
        "Path('x').write_text('a', newline='\\n')\n"
        "gzip.open('x.gz', 'wt', newline='\\n')\n"
    )
    assert _violations(good) == []


def test_guard_detects_csv_default_lineterminator():
    bad = (
        "import csv\n"
        "csv.writer(f)\n"
        "csv.DictWriter(f, fieldnames=['a'])\n"
    )
    assert len(_violations(bad)) == 2
    good = (
        "import csv\n"
        "csv.writer(f, lineterminator='\\n')\n"
        "csv.DictWriter(f, fieldnames=['a'], lineterminator='\\n')\n"
        "writer(f)\n"
    )
    assert _violations(good) == []


def test_guard_rejects_os_linesep_and_a_crlf_csv_terminator():
    r"""S144-P-1127: ``newline=os.linesep`` is ``"\r\n"`` on Windows, so it
    still writes CRLF there, yet rule 3 passed it as an unreadable value. Rule
    4 read only whether ``lineterminator=`` was present, so a literal
    ``"\r\n"`` / ``"\r"`` or ``os.linesep`` passed too. An unreadable name
    stays accepted (the RM-1725 reading)."""
    bad = (
        "import csv, os\nfrom pathlib import Path\n"
        "open('x', 'w', newline=os.linesep)\n"
        "Path('x').write_text('a', newline=os.linesep)\n"
        "csv.writer(f, lineterminator='\\r\\n')\n"
        "csv.writer(f, lineterminator='\\r')\n"
        "csv.DictWriter(f, fieldnames=['a'], lineterminator=os.linesep)\n"
    )
    assert len(_violations(bad)) == 5
    good = (
        "import csv\n"
        "open('x', 'w', newline=linesep)\n"
        "csv.writer(f, lineterminator=TERM)\n"
        "csv.writer(f, lineterminator='\\n')\n"
    )
    assert _violations(good) == []


def test_positive_control_csv_default_terminator_is_crlf_on_any_os(tmp_path):
    # No harness: the csv module itself writes "\r\n", so rule 4 is not an
    # artefact of force_crlf and holds on the Linux CI runner too.
    import csv
    target = tmp_path / "control.csv"
    with target.open("w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([["a", "b"], ["c", "d"]])
    assert _crlf_count(target) == 2


def test_audit_api_surface_writers_emit_lf(tmp_path, force_crlf, monkeypatch):
    import sys

    import scripts.audit_api_surface as aas
    row = {"surface": "lcu", "endpoint": "/lol-x/v1", "file": "core/a.py",
           "line": 1, "snippet": "s"}
    csv_out = tmp_path / "api_surface.csv"
    aas.write_csv([row, dict(row, line=2)], csv_out)
    assert _crlf_count(csv_out) == 0

    # One clean file: an empty walk is an error, not an empty report.
    src = tmp_path / "a.py"
    src.write_bytes(b"x = 1\n")
    monkeypatch.setattr(aas, "iter_source_files", lambda: [src])
    monkeypatch.setattr(aas, "render_markdown", lambda grouped: "# t\n\nbody\n")
    md_out = tmp_path / "API_SURFACE_AUDIT.md"
    monkeypatch.setattr(sys, "argv", ["audit_api_surface.py", "--md", str(md_out)])
    assert aas.main() == 0
    assert _crlf_count(md_out) == 0


@pytest.mark.parametrize("rel", SWEPT_WRITERS + SWEPT_REPORT_WRITERS)
def test_swept_regenerator_has_no_text_mode_write(rel):
    path = _ROOT / rel
    assert path.is_file(), f"{rel} missing - update SWEPT_WRITERS"
    assert _violations(path.read_text(encoding="utf-8")) == []


def test_incident_log_append_and_trim_emit_lf(tmp_path, force_crlf):
    """RM-481 residual (s144): ops/rc_incident_log.py appends one JSON line per
    incident and trims by rewriting the file. Both used text mode, so on
    Windows the jsonl was CRLF, and a trim over an LF-appended file would have
    mixed endings. Both paths now pass newline=LF; force_crlf reproduces the
    Windows translation on any OS, so this fails on the unconverted code."""
    from datetime import datetime, timedelta, timezone

    from ops.rc_incident_log import IncidentLog

    log = IncidentLog(runtime_dir=tmp_path, retention_days=7)
    old = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    log.log_file.write_bytes(
        (json.dumps({"ts": old, "trigger": "stale"}) + "\n").encode("utf-8"))
    log.record("INFO", "app", "first")
    log.record("INFO", "app", "second")
    raw = log.log_file.read_bytes()
    assert raw.count(b"\n") == 3
    assert b"\r" not in raw, "append emitted CRLF"

    assert log.purge_old() == 1
    raw = log.log_file.read_bytes()
    assert raw.count(b"\n") == 2
    assert b"\r" not in raw, "trim rewrite emitted CRLF"


def test_deploy_key_is_written_with_lf(tmp_path, force_crlf):
    """RM-481 residual (s144 cycle 168): ensure_key wrote the key file in text
    mode, so on Windows it ended in CRLF while ops/launcher/first_run.py
    writes the same file with LF. _read_key strips either, but the two
    producers of one file now agree byte for byte."""
    from ops.rc_transactional_deploy import _read_key, ensure_key

    key_path = ensure_key(tmp_path / "deploy_request.key")
    raw = key_path.read_bytes()
    assert raw.endswith(b"\n") and b"\r" not in raw
    assert len(raw.strip()) == 64
    assert _read_key(key_path) == raw.strip()
