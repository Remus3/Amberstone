"""S144-P-951 - the claims in ``docs/RESPONDER_RUNNER_SPEC.md`` are pinned against the tree.

The page is a build spec (2026-09-07) whose Status opened "Nothing here exists yet; nothing here is production code".
Read against the tree (2026-11-14) the whole runner is built: seven ``tools/inbox_responder*`` modules, the eight test
files the module map counts, ``ops/install_RC_InboxResponder.ps1`` and the OPERATIONS row. About forty ``file:line``
cites had moved, the module map named a ``write_metrics_row`` the code never had (the ledger writer is
``_append_metrics_row``), and the Open risks section still called ``--max-turns`` 12 "a guess" although the code
measured it and carries 30.

``tests/test_responder_spec_grammar_drift.py`` already binds the note-name grammar; this file binds the rest of what the
page states about the tree. Pinned here, every value read from the code and never from the page:
  * the page carries no ``file:NNN`` line cite and no bare ``:NNN`` line reference;
  * the Status section exists, names this id and this file, and says the runner is BUILT;
  * every backticked repo path resolves, apart from the gitignored / runtime / ellipsis-shorthand names;
  * the module map's symbols are real top-level names of the module each bullet names, and the eight test files exist;
  * every ``NAME = N`` constant the page recites equals the runner's value, and the 2 MB ledger rotation, the
    ``max_concurrent_lanes`` figure and the ``--max-turns`` figure match the code and the config;
  * the functions the page says it calls in ``tools/inbox_responder.py`` and ``tools/rc_facts.py`` still exist.
"""
from __future__ import annotations

import ast
import json
import re

import pytest

from tests._repo_walk import REPO_ROOT
from tools import inbox_responder_procs as procs
from tools import inbox_responder_runner as runner

_DOC = "docs/RESPONDER_RUNNER_SPEC.md"
_TEXT = (REPO_ROOT / _DOC).read_text(encoding="utf-8")
_SELF = "tests/test_responder_runner_spec_claims_s144p951.py"
# Gitignored per-host files, runtime state written by the runner, and the `tests/..._x.py` shorthand the module map
# uses for the eight test files (resolved by test_the_eight_test_files_exist, not here).
_NOT_TRACKED = {
    "config/operator_identity.json",
    "ops/moon_sync_repos.json",
    "ops/runtime/inbox_responder_agreement.json",
    "ops/runtime/inbox_responder_attempts.json",
    "ops/runtime/inbox_responder_bounces.json",
}
_MODULES = {
    "tools/inbox_responder_procs.py": (
        "CREATION_FLAGS", "popen_capture", "ProcResult", "kill_tree", "KillBudget", "KILL_CMD_TIMEOUT_S",
        "KILL_WAIT_S", "KILL_ALLOWANCE_PER_CYCLE"),
    "tools/inbox_responder_runner.py": (
        "run_once", "_finish", "prelude_row", "main", "_default_spawner", "_enter_dry_world", "ROOT", "CycleResult",
        "Spawner", "new_cycle_id", "load_agreement", "agreement_id_of", "window_open", "within_budget",
        "budget_consumed", "delivered_count", "pick_note", "attempts_of", "note_shape_ok", "safe_name",
        "classify_exhausted", "kind_of", "reply_filename", "deliver_link", "metrics_row_ok", "fallback_row",
        "trial_rows", "log_start", "log_end", "_trim", "_append_metrics_row", "_rotate_metrics", "note_sha12",
        "RunnerConfig", "NOTE_NAME_RE", "LABEL_A5_TEMPLATE", "LABEL_LATENCY_ONLY", "LABEL_NOT_ESTABLISHED", "MODEL",
        "MAX_TURNS", "SLOT_TIMEOUT_S", "SPAWN_TIMEOUT_S", "EXPORT_TIMEOUT_S", "EXPORT_MAX_BYTES",
        "MEASURE_TIMEOUT_S", "PRECHECK_TIMEOUT_S", "PRECHECK_CALLS_PER_MEASURE", "MAX_MEASURES",
        "MAX_SPAWN_ATTEMPTS", "SLACK_S", "TASK_ETL_S", "POLL_INTERVAL_S"),
    "tools/inbox_responder_spawn.py": (
        "CLAUDE_ARGV_TAIL", "resolve_claude_exe", "child_env", "build_request", "SpawnRequest", "SpawnResult",
        "Spawner", "real_spawner", "RealSpawnDisabled", "spawn_ok", "parse_result", "STDOUT_CAP_BYTES"),
    "tools/inbox_responder_export.py": ("ensure_export", "export_is_clean", "ExportFailed"),
    "tools/inbox_responder_prompt.py": ("SYSTEM_PROMPT", "PROPOSAL_SCHEMA", "build_envelope", "find_fences"),
    "tools/inbox_responder_exec.py": (
        "harden_measure_argv", "HELD_VERBS", "precheck_measure", "default_measure_runner", "scrub_output",
        "scrub_text", "assemble_body", "filter_body", "MEASURE_ENV_EXTRA"),
}
_CALLED = {
    "tools/inbox_responder.py": (
        "responder_state_path", "is_stopped", "_sender_code", "record_responded", "pending_notes", "Decision",
        "Cycle", "validate_proposal", "_safe_rel"),
    "tools/rc_facts.py": ("_append_atomic", "_inbox_entries"),
}


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _top_level_names(rel: str) -> set[str]:
    names: set[str] = set()
    for node in ast.parse(_read(rel)).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, ast.ImportFrom):  # the page says the runner IMPORTS `Spawner`
            names.update(a.asname or a.name for a in node.names)
    return names


def _status() -> str:
    m = re.search(r"^## 0\. Status \(.*?\)\n(.*?)^## 1\. ", _TEXT, re.S | re.M)
    assert m, "the page has lost its Status section"
    return " ".join(m.group(1).split())


def test_the_page_carries_no_line_cite():
    hits = re.findall(r"[\w/.-]+\.(?:py|md|js|css|mjs|json|html|ps1|yml|bat):\d+", _TEXT)
    assert not hits, f"the page cites file:line (cite by symbol): {hits}"
    bare = re.findall(r"[`( ]:\d{2,4}(?:-\d+)?\b", _TEXT)
    assert not bare, f"a bare line reference is back: {bare}"
    assert not re.findall(r"(?<!\w)[A-Za-z_]\w*:\d{2,4}\b", _TEXT), "a symbol:line cite is back"


def test_the_status_section_names_this_id_and_its_pin():
    heading = re.search(r"^## 0\. Status \(.*?\)$", _TEXT, re.M)
    assert heading and "S144-P-951" in heading.group(0)
    status = _status()
    assert _SELF in status
    assert (REPO_ROOT / _SELF).is_file()
    assert "BUILT" in status
    assert "Nothing here exists yet" not in _TEXT, "the design-time sentence must be past tense"
    for rel in _MODULES:
        assert rel in status, f"the Status does not name {rel}"


def test_every_backticked_repo_path_resolves():
    paths = set(re.findall(
        r"`((?:core|tools|docs|tests|data|config|ops|web|scripts|\.github)/[\w./*-]+\.(?:py|md|json|js|ps1|yml|html))`",
        _TEXT))
    assert len(paths) >= 30, f"path extraction went vacuous: {sorted(paths)}"
    missing = sorted(p for p in paths
                     if not (REPO_ROOT / p).is_file() and p not in _NOT_TRACKED and "..." not in p)
    assert not missing, f"the page names paths that do not exist: {missing}"


@pytest.mark.parametrize("rel, names", sorted(_MODULES.items()))
def test_the_module_map_symbols_are_real(rel, names):
    assert (REPO_ROOT / rel).is_file()
    have = _top_level_names(rel)
    assert len(have) >= 5, f"{rel} read as {sorted(have)}; the guard would be vacuous"
    assert not [n for n in names if n not in have], f"{rel} lost: {[n for n in names if n not in have]}"
    bullet = [ln for ln in _TEXT.splitlines() if ln.startswith(f"- `{rel}`")]
    assert len(bullet) == 1, f"expected one module-map bullet for {rel}"
    assert not [n for n in names if n not in bullet[0]], f"the {rel} bullet does not name {names}"


def test_a_name_the_code_never_had_is_gone():
    # The Status names it once, as the thing that never existed; the design body must not use it.
    assert _status().count("write_metrics_row") == 1
    assert "write_metrics_row" not in _TEXT.split("\n## 1. ", 1)[1]
    assert "write_metrics_row" not in _read("tools/inbox_responder_runner.py")
    assert "`_append_metrics_row`" in _TEXT


def test_the_eight_test_files_exist():
    for stem in ("runner", "spawn", "prompt", "exec", "export", "procs", "mutants", "task"):
        assert (REPO_ROOT / "tests" / f"test_inbox_responder_{stem}.py").is_file(), stem
    assert "EIGHT new test files" in _TEXT


def test_the_install_script_and_the_wiring_the_page_names_exist():
    assert (REPO_ROOT / "ops/install_RC_InboxResponder.ps1").is_file()
    assert '"tools/inbox_responder_procs.py"' in _read("tests/test_no_console_flash_scheduled_tools.py")
    example = json.loads(_read("ops/moon_sync_repos.example.json"))
    assert "participants" in example
    ops = _read("docs/OPERATIONS.md")
    assert "RC-InboxResponder" in ops and "Install-on-demand, NOT registered by default" in ops


def test_every_constant_the_page_recites_equals_the_runner():
    recited = re.findall(r"`([A-Z][A-Z_]+) = (\d+)`", _TEXT)
    seen = {}
    for name, value in recited:
        seen.setdefault(name, set()).add(int(value))
        owner = runner if hasattr(runner, name) else procs
        assert hasattr(owner, name), f"the page recites {name}, neither the runner nor procs has it"
        assert getattr(owner, name) == int(value), f"{name}: page {value}, code {getattr(owner, name)}"
    for name in ("SPAWN_TIMEOUT_S", "SLOT_TIMEOUT_S", "EXPORT_TIMEOUT_S", "MAX_MEASURES", "MAX_SPAWN_ATTEMPTS"):
        assert name in seen, f"the page stopped reciting {name}; the parse went vacuous"


def test_the_ledger_rotation_and_lane_figures_match_the_code():
    m = re.search(r"`METRICS_ROTATE_BYTES` is (\d+)", _TEXT)
    assert m and int(m.group(1)) == runner.METRICS_ROTATE_BYTES
    m = re.search(r"`max_concurrent_lanes` (\d+)", _TEXT)
    assert m, "the page stopped naming max_concurrent_lanes"
    assert int(m.group(1)) == json.loads(_read("ops/loop/config.json"))["max_concurrent_lanes"]


def test_max_turns_is_measured_not_a_guess():
    assert "12 is a guess" not in _TEXT
    m = re.search(r"`MAX_TURNS` is (\d+)", _TEXT)
    assert m, "the Open risks section no longer states the measured MAX_TURNS"
    assert int(m.group(1)) == runner.MAX_TURNS


@pytest.mark.parametrize("rel, names", sorted(_CALLED.items()))
def test_the_functions_the_page_says_it_calls_exist(rel, names):
    have = _top_level_names(rel)
    assert len(have) >= 20, f"{rel} read as {len(have)} top-level names; the guard would be vacuous"
    assert not [n for n in names if n not in have]
    for n in names:
        assert f"`{n}" in _TEXT, f"the page stopped naming {n}"
