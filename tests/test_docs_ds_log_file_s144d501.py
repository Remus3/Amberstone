"""Guard: docs/OPERATIONS.md says where the Daemon Slayer logs are.

S144-D-501..503. RM-2092 gave the DS engine (:8860) a log file:
``serve_forever`` in ``agents/daemon_slayer/server.py`` calls
``install_file_log()``, which writes ``logs/daemon_slayer.log`` under the repo
root (or the file a non-empty ``RC_DS_LOG_FILE`` names) through the
size-capped ``core.log_rotation`` handler. RC starts DS with stdout and stderr
on DEVNULL, so the engine's records reach no console. The launcher RC starts,
``tools/start_daemon_slayer.py``, keeps its own ``logs/daemon_slayer_startup.log``
(port preflight, exit code, an unhandled traceback). No doc named either file:
the "Useful file locations" table listed the RC daily log and the two
self-rotating tool logs only, and the DS restart paragraph told a reader to
check ``/health`` with nowhere to look when DS does not come back.

Every value the doc states is re-derived from the code here, never kept in a
hand list:

  * the engine row's first cell is ``server._LOG_FILE`` relative to the repo
    root; the launcher row's is the launcher's ``_LOG_FILE`` (read from its AST:
    importing the launcher chdirs the process);
  * the engine row names the override variable ``server.LOG_FILE_ENV``, the
    writer ``install_file_log`` and its module, the size cap, backup count and
    backup names of the handler ``install_file_log`` really builds (read from
    its AST, then from ``core.log_rotation``), and the reaper's cap
    (``core.log_retention._DEFAULT_MAX_TOTAL_MB``);
  * the reaper claim holds: the file is not a dated daily log, so the cap's
    size pass reaches it before any dated log;
  * the launcher row names ``_log_startup()``, the events the launcher really
    logs, its ProgramData fallback, and "unrotated" only while the launcher
    does not use ``core.log_rotation``;
  * the "Quick health check" block tails both files and curls DS ``/health``
    on ``server.DEFAULT_HOST`` / ``server.DEFAULT_PORT``; the snippet compiles;
  * the DS restart paragraph names both files;
  * no row or paragraph calls one file DS's "only" log (verifier round 1).

ASCII only.
"""
from __future__ import annotations

import ast
import inspect
import textwrap
from pathlib import Path

from agents.daemon_slayer import server
from core import log_retention, log_rotation

_ROOT = Path(__file__).resolve().parent.parent
_DOC = _ROOT / "docs" / "OPERATIONS.md"
_SERVER_REL = "agents/daemon_slayer/server.py"
_LAUNCHER_REL = "tools/start_daemon_slayer.py"
_LAUNCHER = _ROOT / _LAUNCHER_REL
_TABLE_HEAD = "## Useful file locations"
_HEALTH_HEAD = "## Quick health check"
_RESTART_HEAD = "The other servers that import the shared gates restart their own way"


def _doc() -> str:
    return _DOC.read_text(encoding="utf-8")


def _default_rel() -> str:
    # The module-level default, independent of any RC_DS_LOG_FILE the suite sets.
    default = server._LOG_FILE
    return default.relative_to(Path(server.__file__).resolve().parents[2]).as_posix()


def _table_rows() -> list[str]:
    text = _doc()
    start = text.index(_TABLE_HEAD)
    end = text.find("\n## ", start + len(_TABLE_HEAD))
    section = text[start:end if end != -1 else len(text)]
    return [ln for ln in section.splitlines() if ln.startswith("| `")]


def _ds_row() -> str:
    rel = _default_rel()
    rows = [r for r in _table_rows() if r.startswith(f"| `{rel}` |")]
    assert len(rows) == 1, f"want exactly one Useful-file-locations row for `{rel}`, got {len(rows)}"
    return rows[0]


def _handler_call_args() -> list[str]:
    """Names passed to the rotating-handler call inside install_file_log."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(server.install_file_log)))
    calls = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_rotating_file_handler"
    ]
    assert len(calls) == 1, "install_file_log should build exactly one rotating handler"
    names = [a.id for a in calls[0].args if isinstance(a, ast.Name)]
    assert not calls[0].keywords, "the guard reads positional size / backup arguments only"
    return names


def test_default_target_is_under_logs() -> None:
    # The anchor every other check uses: the default sits in the repo logs dir.
    assert _default_rel() == "logs/daemon_slayer.log"


def test_table_has_one_ds_log_row() -> None:
    _ds_row()


def test_row_names_the_writer_and_override() -> None:
    row = _ds_row()
    assert f"`{_SERVER_REL}`" in row
    assert "`install_file_log()`" in row
    assert callable(server.install_file_log)
    assert f"`{server.LOG_FILE_ENV}`" in row
    assert "`serve_forever`" in row


def test_row_states_the_cap_install_file_log_really_uses() -> None:
    args = _handler_call_args()
    assert args[1:] == ["_LOG_MAX_BYTES", "_LOG_BACKUP_COUNT"], args
    max_bytes = server._LOG_MAX_BYTES
    backups = server._LOG_BACKUP_COUNT
    assert max_bytes == log_rotation.DEFAULT_MAX_BYTES
    assert backups == log_rotation.DEFAULT_BACKUP_COUNT
    assert max_bytes % (1024 * 1024) == 0
    row = _ds_row()
    assert f"{max_bytes // (1024 * 1024)} MiB with {backups} backups" in row
    names = ", ".join(f"`.{i}`" for i in range(1, backups + 1))
    assert f"({names})" in row
    assert "`core/log_rotation.py`" in row


def test_row_states_the_reaper_cap_and_tier() -> None:
    row = _ds_row()
    assert "`core/log_retention.py`" in row
    assert f"{log_retention._DEFAULT_MAX_TOTAL_MB} MB cap" in row
    # The size pass deletes non-dated *.log* before any dated daily log.
    name = Path(_default_rel()).name
    assert not log_retention._is_daily_log(Path(name))
    assert "before any dated daily log" in row


def _launcher_tree() -> ast.Module:
    # Parsed, never imported: importing the launcher chdirs the process.
    return ast.parse(_LAUNCHER.read_text(encoding="utf-8"))


def _in_order_strings(node: ast.AST) -> list[str]:
    """String constants of ``node`` in source order (ast.walk is breadth-first)."""
    found = [
        n for n in ast.walk(node)
        if isinstance(n, ast.Constant) and isinstance(n.value, str)
    ]
    found.sort(key=lambda n: (n.lineno, n.col_offset))
    return [n.value for n in found]


def _path_parts(target: str) -> list[str]:
    """String literals of the ``/``-joined Path the launcher assigns to ``target``."""
    for node in _launcher_tree().body:
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == target
        ):
            return _in_order_strings(node.value)
    raise AssertionError(f"{_LAUNCHER_REL} assigns no {target}")


def _startup_rel() -> str:
    parts = _path_parts("_LOG_FILE")
    assert parts[-2:] == ["logs", "daemon_slayer_startup.log"], parts
    return "/".join(parts[-2:])


def _startup_row() -> str:
    rel = _startup_rel()
    rows = [r for r in _table_rows() if r.startswith(f"| `{rel}` |")]
    assert len(rows) == 1, f"want exactly one Useful-file-locations row for `{rel}`, got {len(rows)}"
    return rows[0]


def _launcher_messages() -> str:
    """Every literal text fragment the launcher can log, joined."""
    return "\n".join(
        n.value for n in ast.walk(_launcher_tree())
        if isinstance(n, ast.Constant) and isinstance(n.value, str)
    )


def test_table_has_one_launcher_log_row() -> None:
    _startup_row()


def test_launcher_row_names_its_writer_and_events() -> None:
    row = _startup_row()
    assert f"`{_LAUNCHER_REL}`" in row
    names = {n.name for n in _launcher_tree().body if isinstance(n, ast.FunctionDef)}
    assert "_log_startup" in names
    assert "`_log_startup()`" in row
    logged = _launcher_messages()
    for event in ("starting serve_forever()", "serve_forever() returned", "UNHANDLED EXCEPTION"):
        assert event in logged, f"the launcher no longer logs {event!r}"
        assert event in row, f"the launcher row does not name {event!r}"


def test_launcher_row_names_the_fallback_file() -> None:
    parts = _path_parts("_FALLBACK_LOG_FILE")
    assert "PROGRAMDATA" in parts, parts
    tail = "\\".join(parts[-2:])
    assert f"`%PROGRAMDATA%\\{tail}`" in _startup_row()


def test_launcher_log_has_no_rotation() -> None:
    # The row says "unrotated, no size cap": the launcher must not use core.log_rotation.
    source = _LAUNCHER.read_text(encoding="utf-8")
    assert "log_rotation" not in source
    assert "unrotated" in _startup_row()


def test_engine_row_points_at_the_launcher_row() -> None:
    assert f"`{_startup_rel()}`" in _ds_row()


def test_no_ds_log_is_called_the_only_one() -> None:
    # S144-D-501 verifier round 1: the engine log was called DS's "only log"
    # while the launcher log holds the preflight, exit code and traceback lines.
    texts = [_ds_row(), _startup_row(), _health_check_section(), _restart_paragraph()]
    for text in texts:
        low = text.lower()
        assert "only log" not in low
        assert "only record" not in low


def _health_check_section() -> str:
    text = _doc()
    start = text.index(_HEALTH_HEAD)
    end = text.index("\n## ", start + len(_HEALTH_HEAD))
    return text[start:end]


def _ds_tail_snippet() -> str:
    lines = [
        ln for ln in _health_check_section().splitlines()
        if ln.startswith("python -c ") and f"'{_default_rel()}'" in ln
    ]
    assert len(lines) == 1, f"want one DS log tail line in Quick health check, got {len(lines)}"
    return lines[0]


def test_health_check_tails_both_ds_logs() -> None:
    line = _ds_tail_snippet()
    assert f"'{_startup_rel()}'" in line
    assert f"'{_default_rel()}'" in line
    # A file not written yet is skipped rather than raising.
    assert "if p.exists()" in line


def test_health_check_tail_snippet_compiles() -> None:
    line = _ds_tail_snippet()
    code = line[len("python -c "):]
    assert code[0] == code[-1] == '"', code
    compile(code[1:-1], "<OPERATIONS.md DS tail>", "exec")


def test_health_check_curls_ds_health_on_its_real_bind() -> None:
    section = _health_check_section()
    assert f"curl http://{server.DEFAULT_HOST}:{server.DEFAULT_PORT}/health" in section


def _restart_paragraph() -> str:
    text = _doc()
    start = text.index(_RESTART_HEAD)
    end = text.index("\n\n", start)
    return text[start:end]


def test_restart_paragraph_points_at_both_ds_logs() -> None:
    paragraph = _restart_paragraph()
    assert f"`{_default_rel()}`" in paragraph
    assert f"`{_startup_rel()}`" in paragraph
