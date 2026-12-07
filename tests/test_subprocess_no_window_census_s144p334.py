"""S144-P-334 - every production subprocess spawn names creationflags (no console flash).

CLAUDE.md "Windows": background daemons run under ``pythonw.exe`` and "every console-subsystem
child of a windowless parent needs ``creationflags=CREATE_NO_WINDOW``". The only guard so far,
tests/test_no_console_flash_scheduled_tools.py, pins a HAND-ENUMERATED list of unattended
spawners, so a new spawner in a runtime module is invisible to it by construction (its own
docstring records the list growing after exactly that miss). This census inverts it, the way the
RM-258 atomic-write guard does: EVERY tracked non-test ``.py`` is scanned.

Two zones:

- RUNTIME (everything except the operator-CLI trees below): zero tolerance. A ``subprocess``
  spawn here must pass ``creationflags=`` (any expression but a literal ``0`` / ``None``) or
  splat ``**kwargs`` (the guard cannot see inside, so it does not guess). Measured 2026-11-07
  over the git index (alias-aware AST): every unflagged spawn sat in the operator-CLI trees
  (counted per file in ``_BASELINE``, below); the runtime zone is clean. A ``**kwargs`` splat is trusted
  (the guard cannot see inside a parameter) EXCEPT when it names a module-level dict literal,
  or is one inline, whose keys are all string constants and none is ``creationflags``
  (S144-P-335: tools/ci_impact_selector.py splatted ``_PATH_TEXT``, text / encoding / errors
  only, and was trusted as flagged until that rule; its three spawns now pass the flag). The
  one trusted splat left is tools/console_flash_control.py run(), a real parameter dict.
- OPERATOR CLI (``tools/``, ``scripts/``, ``ops/audit/``, ``ops/migrate/``): a developer runs
  these from a console, where a child inherits that console and nothing flashes. They are held
  in ``_BASELINE`` (file -> unflagged-spawn count), which only shrinks: a new file, or a file
  whose count rises, fails; an entry that stops offending fails until it is dropped. A tool that
  gains an unattended caller (a scheduled task, a watcher) belongs in
  tests/test_no_console_flash_scheduled_tools.py and converts here.

Stated limits: only ``subprocess.<fn>`` through the module or an import alias (``import
subprocess as sp``, ``from subprocess import run``) is seen; ``os.system``, ``os.popen`` and
``asyncio.create_subprocess_*`` are not covered (none exists in non-test code today, probed
2026-11-07), and a positional ``Popen`` creationflags (the 9th argument) is not read.
``ops/fleet_kit/`` is the vendored kit (byte-pinned, never edited here) and is not scanned.
"""
from __future__ import annotations

import ast

from tests._census_doc_counts import beyond_kept, local_counts, running_counts, stale_counts
from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

_FUNCS = frozenset({"run", "check_output", "check_call", "call", "Popen"})
_OUT_OF_SCOPE = ("tests/", "ops/fleet_kit/", "agents/agent3_testing/suite/", "docs/_archive/")
_CLI_TREES = ("tools/", "scripts/", "ops/audit/", "ops/migrate/")

# file -> number of spawns with no creationflags. Only shrinks.
_BASELINE = {
    # desktop E2E deliberately launches a VISIBLE GUI app it then drives (UIA), so
    # CREATE_NO_WINDOW would defeat the harness; tools venv, operator-gated (ADR-019).
    "tools/desktop_e2e/backend.py": 1,
    "ops/audit/p0_inventory.py": 1,
    "ops/audit/p3c23_token_equiv.py": 2,
    "ops/audit/p3c24_token_equiv.py": 1,
    "scripts/install_hooks.py": 2,
    "scripts/precommit_pycompile.py": 1,
    "tools/ascii_escape_py.py": 1,
    "tools/build_installer.py": 1,
    "tools/build_python_embed.py": 1,
    "tools/bootstrap_env_check.py": 2,
    "tools/build_rank_baselines.py": 1,
    "tools/citation_audit.py": 1,
    "tools/dev_cli.py": 2,
    "tools/drift_guard.py": 2,
    "tools/ds_feed_index.py": 1,
    "tools/freeze_witness.py": 1,
    "tools/md_guard_selector.py": 1,
    "tools/p3_ascii_census.py": 1,
    "tools/package_portable.py": 1,
    "tools/repair_mojibake.py": 1,
    "tools/repo_insights.py": 1,
    "tools/rewrite_sha_citations.py": 1,
    "tools/run_packaged_smoke.py": 3,
    "tools/scheduled_boot_verify.py": 1,
    "tools/sibling_sweep_ci.py": 1,
    "tools/strip_em_dashes.py": 1,
    "tools/strip_smart_quotes.py": 1,
    "tools/timeline_ingest.py": 1,
    "tools/truth_gate.py": 4,
}


def _aliases(tree: ast.AST) -> tuple[set[str], set[str]]:
    """(names bound to the subprocess module, bare names bound to a spawn function)."""
    mods: set[str] = set()
    funcs: set[str] = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            mods.update((a.asname or a.name) for a in n.names if a.name == "subprocess")
        elif isinstance(n, ast.ImportFrom) and n.module == "subprocess":
            funcs.update((a.asname or a.name) for a in n.names if a.name in _FUNCS)
    return mods, funcs


def _flagless_dicts(tree: ast.Module) -> set[str]:
    """Module-level ``NAME = {...}`` dict literals with string keys and no creationflags."""
    out: set[str] = set()
    for n in tree.body:
        if (isinstance(n, ast.Assign) and len(n.targets) == 1
                and isinstance(n.targets[0], ast.Name) and _flagless_literal(n.value)):
            out.add(n.targets[0].id)
    return out


def _flagless_literal(v: ast.AST) -> bool:
    """True for a dict literal whose keys are all string constants, none creationflags."""
    return (isinstance(v, ast.Dict) and all(
        isinstance(k, ast.Constant) and isinstance(k.value, str) for k in v.keys)
        and not any(k.value == "creationflags" for k in v.keys))


def _unflagged_spawns(source: str) -> int:
    """Count subprocess spawns with no usable creationflags in ``source``."""
    tree = ast.parse(source)
    mods, funcs = _aliases(tree)
    flagless = _flagless_dicts(tree)
    count = 0
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        f = n.func
        hit = (
            isinstance(f, ast.Attribute) and f.attr in _FUNCS
            and isinstance(f.value, ast.Name) and f.value.id in mods
        ) or (isinstance(f, ast.Name) and f.id in funcs)
        if not hit:
            continue
        flagged = False
        for kw in n.keywords:
            if kw.arg is None:  # **kwargs: trusted unless a visibly flagless dict
                v = kw.value
                if not (_flagless_literal(v) or (isinstance(v, ast.Name) and v.id in flagless)):
                    flagged = True
            elif kw.arg == "creationflags":
                v = kw.value
                flagged = not (isinstance(v, ast.Constant) and v.value in (0, None))
        if not flagged:
            count += 1
    return count


def _tree_counts() -> dict[str, int]:
    out: dict[str, int] = {}
    for p in repo_files(REPO_ROOT, ("*.py",)):
        rel = relative_posix(p)
        if rel.startswith(_OUT_OF_SCOPE) or "/tests/" in rel:
            continue
        try:
            n = _unflagged_spawns(p.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError, ValueError):
            continue
        if n:
            out[rel] = n
    return out


def test_walk_is_not_vacuous():
    files = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    assert "core/polled_json.py" in files
    assert "tools/truth_gate.py" in files
    assert "ops/loop/done_sentinel.py" in files


def test_runtime_zone_has_no_unflagged_spawn():
    bad = {f: n for f, n in _tree_counts().items() if not f.startswith(_CLI_TREES)}
    assert not bad, (
        "a runtime module spawns a child with no creationflags= (a console flashes under "
        f"pythonw); pass CREATE_NO_WINDOW (platform-guarded) or splat **kwargs: {bad}")


def test_operator_cli_trees_only_shrink():
    counts = _tree_counts()
    grown = {f: n for f, n in counts.items() if n > _BASELINE.get(f, 0)}
    assert not grown, (
        "a new or grown unflagged spawn in an operator-CLI tree: pass creationflags= "
        f"(preferred) or justify it in _BASELINE: {grown}")


def test_baseline_is_exact():
    counts = _tree_counts()
    stale = sorted(f for f in _BASELINE if f not in counts)
    assert not stale, f"no longer offend - drop from _BASELINE: {stale}"
    assert counts.keys() >= _BASELINE.keys()
    lowered = {f: (n, counts[f]) for f, n in _BASELINE.items() if counts[f] < n}
    assert not lowered, f"count fell - lower the _BASELINE entry: {lowered}"
    assert all(f.startswith(_CLI_TREES) for f in _BASELINE)
    assert [f for f in _BASELINE if not (REPO_ROOT / f).is_file()] == []


def test_detector_sees_each_spawn_shape():
    assert _unflagged_spawns("import subprocess\nsubprocess.run(['git'])\n") == 1
    assert _unflagged_spawns("import subprocess as sp\nsp.Popen(['git'])\n") == 1
    assert _unflagged_spawns("from subprocess import check_output as co\nco(['git'])\n") == 1
    assert _unflagged_spawns("import subprocess\nsubprocess.call(['git'], creationflags=0)\n") == 1
    assert _unflagged_spawns(
        "import subprocess\nsubprocess.run(['git'], creationflags=None)\n") == 1
    # a different module's run() is not a subprocess spawn
    assert _unflagged_spawns("import asyncio\nasyncio.run(main())\n") == 0
    assert _unflagged_spawns("def run(x):\n    return x\nrun(1)\n") == 0


def test_detector_sees_a_splat_of_a_flagless_dict_literal():
    """S144-P-335: ``**_TEXT`` where _TEXT is text / encoding only is not a creationflags."""
    assert _unflagged_spawns(
        "import subprocess\n_T = {'text': True, 'encoding': 'utf-8'}\n"
        "subprocess.run(['git'], **_T)\n") == 1
    assert _unflagged_spawns(
        "import subprocess\nsubprocess.run(['git'], **{'text': True})\n") == 1
    # an explicit creationflags= beside the splat still flags the call
    assert _unflagged_spawns(
        "import subprocess\n_T = {'text': True}\n"
        "subprocess.run(['git'], creationflags=8, **_T)\n") == 0


def test_detector_passes_the_flagged_shapes():
    assert _unflagged_spawns(
        "import subprocess\nsubprocess.run(['git'], creationflags=0x08000000)\n") == 0
    assert _unflagged_spawns(
        "import subprocess\nsubprocess.run(['git'], creationflags=NO_WINDOW)\n") == 0
    assert _unflagged_spawns(
        "import subprocess\nsubprocess.run(['git'], **kw)\n") == 0
    # a splatted name that is not a visible dict literal (a parameter, a call) stays trusted
    assert _unflagged_spawns(
        "import subprocess\nkw = make()\nsubprocess.run(['git'], **kw)\n") == 0
    # a splatted dict literal that DOES carry the flag passes
    assert _unflagged_spawns(
        "import subprocess\nK = {'creationflags': 1, 'text': True}\n"
        "subprocess.run(['git'], **K)\n") == 0
    assert _unflagged_spawns(
        "import subprocess\nsubprocess.run(['git'], **{'creationflags': 1})\n") == 0
    assert _unflagged_spawns(
        "from subprocess import Popen\nPopen(['git'], creationflags=_flags())\n") == 0


def test_the_docstring_restates_no_count_of_the_baseline() -> None:
    """S144-Q-187 slice 3: the docstring names ``_BASELINE`` and restates no count of it.

    The prose said "39 unflagged spawns in 29 non-test files": the sum and size of ``_BASELINE`` on 2026-11-07. Both
    went stale the same day, when S144-P-335 dropped the tools/ci_impact_selector.py entry and left 38 in 28 (the
    S144-Q-140 / S144-Q-180 shape). One count is KEPT on purpose: "three spawns" is the dated S144-P-335 conversion of
    that file's git spawns, which left ``_BASELINE`` rather than living in it. The shared detector reads "29 non-test
    files" only with the qualifier named here. The shared detector does not read spawns, so "<count> [unflagged]
    spawns" is read through the shared ``local_counts`` shape (S144-Q-196: the private copy passed "Two UNFLAGGED
    spawns" and "two ``_BASELINE`` spawns").
    """
    doc = __doc__ or ""
    assert "``_BASELINE``" in doc, "the docstring must point at the dict that holds the operator-CLI counts"
    stale = beyond_kept(stale_counts(doc, qualifiers=("non-test", "production", "unflagged")), ())
    assert not stale, f"the docstring restates a count _BASELINE already holds (drop it, name the dict): {stale}"
    running = running_counts(doc)
    assert not running, f"the docstring carries a running count parenthetical (drop it, name the dict): {running}"
    spawns = beyond_kept(local_counts(doc, ("spawns?",), ("non-test", "production", "unflagged")), ("three spawns",))
    assert not spawns, f"the docstring restates a spawn count _BASELINE already holds: {spawns}"
