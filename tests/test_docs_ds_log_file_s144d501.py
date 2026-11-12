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


# S144-D-504 (verifier round 2 nits on S144-D-501): the launcher row named
# only some preflight outcomes, called every event "one timestamped line" and
# the engine row's reaper sentence implied the size pass deletes the live file.

_CUTS = ("{}", " - ", " (", ":\n", "\n")


def _main_log_templates() -> list[str]:
    """Every message main() passes to log(), formatted values as ``{}``, in source order."""
    main = next(
        n for n in _launcher_tree().body
        if isinstance(n, ast.FunctionDef) and n.name == "main"
    )
    calls = [
        c for c in ast.walk(main)
        if isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == "log"
    ]
    calls.sort(key=lambda c: (c.lineno, c.col_offset))
    templates = []
    for call in calls:
        assert len(call.args) == 1, ast.dump(call)
        arg = call.args[0]
        if isinstance(arg, ast.JoinedStr):
            templates.append("".join(
                v.value if isinstance(v, ast.Constant) else "{}" for v in arg.values
            ))
        else:
            assert isinstance(arg, ast.Constant) and isinstance(arg.value, str), ast.dump(arg)
            templates.append(arg.value)
    assert templates, "main() logs nothing"
    return templates


def _event_phrase(template: str) -> str:
    """The words that name an event: past a leading ``port {}``, up to the first value or clause break."""
    text = template.removeprefix("port {} ")
    end = min((i for i in (text.find(c) for c in _CUTS) if i != -1), default=len(text))
    phrase = text[:end].strip()
    assert phrase, template
    return phrase


def test_event_phrases_read_the_launcher() -> None:
    # Anchor: the reader yields one phrase per log() call, the preflight four among them.
    phrases = [_event_phrase(t) for t in _main_log_templates()]
    assert len(phrases) == len(set(phrases)) == 7, phrases
    for want in ("already bound by a live DS engine", "still bound after",
                 "was bound; its holder released it after", "preflight failed",
                 "starting serve_forever()", "serve_forever() returned",
                 "UNHANDLED EXCEPTION"):
        assert want in phrases, (want, phrases)


def test_launcher_row_names_every_logged_event() -> None:
    row = _startup_row()
    for template in _main_log_templates():
        phrase = _event_phrase(template)
        assert phrase in row, f"the launcher row does not name {phrase!r}"


def test_launcher_row_says_a_free_port_logs_no_preflight_line() -> None:
    # The "was bound" line is guarded by a waited_s comparison, so a port free
    # at the first bind check (waited_s ~ 0) logs no preflight line at all.
    main = next(
        n for n in _launcher_tree().body
        if isinstance(n, ast.FunctionDef) and n.name == "main"
    )
    guards = [
        node for node in ast.walk(main)
        if isinstance(node, ast.If)
        and any("released it after" in s for s in _in_order_strings(node))
    ]
    assert len(guards) == 1
    test = guards[0].test
    assert isinstance(test, ast.Compare)
    assert isinstance(test.left, ast.Attribute) and test.left.attr == "waited_s"
    assert "port free at the first check logs no preflight line" in _startup_row()


def test_launcher_row_does_not_call_a_traceback_event_one_line() -> None:
    row = _startup_row()
    assert "one timestamped line per" not in row
    multi = [_event_phrase(t) for t in _main_log_templates() if "\n" in t]
    assert len(multi) == 2, multi
    named = " and ".join(f"`{p}`" for p in multi)
    assert f"except the two traceback events ({named})" in row
    assert "followed by the traceback's own lines" in row


def test_ds_log_handler_holds_the_file_open_from_construction(tmp_path: Path) -> None:
    # install_file_log passes no keyword (no delay=), and the factory opens the
    # stream when the handler is built, so a running DS holds the live file open.
    assert "delay" not in inspect.signature(log_rotation.rotating_file_handler).parameters
    handler = log_rotation.rotating_file_handler(tmp_path / "ds.log")
    try:
        assert handler.stream is not None
    finally:
        handler.close()


# S144-D-506 (verifier nits on S144-D-505): the reaper's two passes are read
# from prune's AST, never from its comments.


def _prune_tree(source: str | None = None) -> ast.Module:
    src = inspect.getsource(log_retention.prune) if source is None else source
    return ast.parse(textwrap.dedent(src))


def _ancestors(tree: ast.AST, node: ast.AST) -> list[ast.AST]:
    parents = {
        child: parent
        for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)
    }
    chain = []
    while node in parents:
        node = parents[node]
        chain.append(node)
    return chain


def _is_age_branch(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.If) and isinstance(node.test, ast.Compare)
        and len(node.test.ops) == 1 and isinstance(node.test.ops[0], ast.Lt)
        and isinstance(node.test.comparators[0], ast.Name)
        and node.test.comparators[0].id == "cutoff"
    )


def _is_size_loop(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.For) and isinstance(node.iter, ast.Name)
        and node.iter.id == "survivors"
    )


def _unlink_calls(tree: ast.Module) -> list[ast.Call]:
    calls = [
        n for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
        and n.func.attr == "unlink"
    ]
    return sorted(calls, key=lambda n: (n.lineno, n.col_offset))


def _unlink_pass(tree: ast.Module, call: ast.Call) -> str:
    chain = _ancestors(tree, call)
    age = any(_is_age_branch(n) for n in chain)
    size = any(_is_size_loop(n) for n in chain)
    if age == size:
        return "?"
    return "age" if age else "size"


def _prune_unlink_passes(tree: ast.Module) -> list[str]:
    """The reaper pass of every unlink() call in prune, in source order."""
    return [_unlink_pass(tree, call) for call in _unlink_calls(tree)]


def _prune_refused_unlink_handlers(tree: ast.Module) -> list[tuple[str, ast.ExceptHandler]]:
    """(pass, OSError handler) of the try that guards each unlink() call."""
    out = []
    for call in _unlink_calls(tree):
        chain = _ancestors(tree, call)
        tries = [n for n in chain if isinstance(n, ast.Try)]
        assert tries, "an unlink() in prune is not guarded by a try"
        handlers = [
            h for h in tries[0].handlers
            if isinstance(h.type, ast.Name) and h.type.id == "OSError"
        ]
        assert len(handlers) == 1, "the guarding try should catch OSError once"
        out.append((_unlink_pass(tree, call), handlers[0]))
    return out


def test_engine_row_says_the_reaper_passes_reach_only_the_backups_while_ds_runs() -> None:
    # On Windows the open live file refuses the unlink; core/log_retention says
    # so itself, and its code keeps a refused file in the total (S144-D-506).
    assert "Windows refuses to unlink an open file" in inspect.getsource(log_retention)
    tree = _prune_tree()
    refused = _prune_refused_unlink_handlers(tree)
    assert [kind for kind, _ in refused] == ["age", "size"]
    age_handler, size_handler = (h for _, h in refused)
    # Age pass: a refused file goes back into the survivors the cap counts.
    assert any(
        isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
        and n.func.attr == "append" and isinstance(n.func.value, ast.Name)
        and n.func.value.id == "survivors"
        for n in ast.walk(age_handler)
    )
    # Size pass: a refused file is never subtracted from the running total.
    # The handler never names total, and the loop's only store to total is an
    # -= in the guarding try's body after the unlink (verifier rounds 1-2).
    assert not any(
        isinstance(n, ast.Name) and n.id == "total" for n in ast.walk(size_handler)
    )
    size_call = _unlink_calls(tree)[1]
    size_try = next(n for n in _ancestors(tree, size_call) if isinstance(n, ast.Try))
    size_loop = next(n for n in _ancestors(tree, size_call) if _is_size_loop(n))
    # Every store to total in prune, whatever its form (assign, walrus, tuple,
    # annotated, loop target): exactly two (verifier round 2).
    stores = [
        n for n in ast.walk(tree)
        if isinstance(n, ast.Name) and n.id == "total" and isinstance(n.ctx, ast.Store)
    ]
    assert len(stores) == 2, f"prune should store total twice, got {len(stores)}"
    loop_names = set(ast.walk(size_loop))
    inside = [n for n in stores if n in loop_names]
    outside = [n for n in stores if n not in loop_names]
    assert len(inside) == 1 and len(outside) == 1
    # The one store before the loop sums the pass-1 survivors into the total.
    init = next((
        n for n in ast.walk(tree)
        if isinstance(n, ast.Assign) and outside[0] in n.targets
    ), None)
    assert init is not None, "total is first stored by something other than a plain assign"
    assert any(
        isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == "sum"
        and any(isinstance(a, ast.Name) and a.id == "survivors" for a in ast.walk(c))
        for c in ast.walk(init.value)
    ), "the cap total does not count the pass-1 survivors"
    # The one store in the loop is an -= in the guarding try's body after the unlink.
    write = next((
        n for n in size_try.body
        if isinstance(n, ast.AugAssign) and n.target is inside[0]
    ), None)
    assert write is not None, "total is not decremented in the guarding try's body"
    assert isinstance(write.op, ast.Sub)
    body_stmts = size_try.body
    unlink_stmt = next(st for st in body_stmts if size_call in ast.walk(st))
    assert body_stmts.index(write) > body_stmts.index(unlink_stmt)
    row = _ds_row()
    backups = server._LOG_BACKUP_COUNT
    names = ", ".join(f"`.{i}`" for i in range(1, backups + 1))
    assert "holds it open while it runs" in row
    assert "Windows refuses to unlink an open file" in row
    assert f"remove only the closed backups ({names})" in row
    assert "live file only once DS has stopped" in row


def test_launcher_row_says_the_reaper_can_delete_it_while_ds_runs() -> None:
    # _write_log_line opens the file in a with-block per append, so the launcher
    # never holds it open between events (unlike the engine's handler).
    func = next(
        n for n in _launcher_tree().body
        if isinstance(n, ast.FunctionDef) and n.name == "_write_log_line"
    )
    withs = [n for n in ast.walk(func) if isinstance(n, ast.With)]
    assert len(withs) == 1
    opened = withs[0].items[0].context_expr
    assert isinstance(opened, ast.Call) and isinstance(opened.func, ast.Attribute)
    assert opened.func.attr == "open"
    opens = [
        n for n in ast.walk(_launcher_tree())
        if isinstance(n, ast.Call) and isinstance(n.func, (ast.Attribute, ast.Name))
        and getattr(n.func, "attr", getattr(n.func, "id", "")) == "open"
    ]
    # Two parses: compare positions, not node identity.
    assert [(n.lineno, n.col_offset) for n in opens] == [(opened.lineno, opened.col_offset)], (
        "the launcher opens a file outside _write_log_line's with-block"
    )
    assert "opens it only for each append, the reaper can delete it even while DS runs" in _startup_row()


# S144-D-505 (verifier nits on S144-D-504): a traceback entry also ends with a
# blank line; the "was bound" line has a guard the row did not name; and the
# engine row credited the size pass alone, while the age pass can also remove
# an old backup while DS runs.


def test_launcher_row_says_a_traceback_entry_ends_with_a_blank_line() -> None:
    # Each traceback event ends its message with the format_exc() text ...
    main = next(
        n for n in _launcher_tree().body
        if isinstance(n, ast.FunctionDef) and n.name == "main"
    )
    tb_names = {
        t.id
        for node in ast.walk(main) if isinstance(node, ast.Assign)
        and isinstance(node.value, ast.Call)
        and isinstance(node.value.func, ast.Attribute)
        and node.value.func.attr == "format_exc"
        for t in node.targets if isinstance(t, ast.Name)
    }
    assert tb_names == {"tb"}, tb_names
    tails = [
        call.args[0].values[-1]
        for call in ast.walk(main)
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
        and call.func.id == "log" and isinstance(call.args[0], ast.JoinedStr)
        and any(isinstance(v, ast.Constant) and v.value.endswith(":\n")
                for v in call.args[0].values)
    ]
    assert len(tails) == 2
    for tail in tails:
        assert isinstance(tail, ast.FormattedValue)
        assert isinstance(tail.value, ast.Name) and tail.value.id == "tb"
    # ... which itself ends in a newline ...
    import traceback
    try:
        raise ValueError("probe")
    except ValueError:
        assert traceback.format_exc().endswith("\n")
    # ... and _log_startup adds one more, so the entry ends with a blank line.
    func = next(
        n for n in _launcher_tree().body
        if isinstance(n, ast.FunctionDef) and n.name == "_log_startup"
    )
    lines = [
        node.value for node in ast.walk(func)
        if isinstance(node, ast.Assign) and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name) and node.targets[0].id == "line"
    ]
    assert len(lines) == 1 and isinstance(lines[0], ast.JoinedStr)
    last = lines[0].values[-1]
    assert isinstance(last, ast.Constant) and last.value == "\n"
    assert "followed by the traceback's own lines and a blank line" in _startup_row()


def test_launcher_row_names_the_was_bound_guard() -> None:
    from core import port_handoff

    main = next(
        n for n in _launcher_tree().body
        if isinstance(n, ast.FunctionDef) and n.name == "main"
    )
    defaults = dict(zip(
        [a.arg for a in main.args.kwonlyargs], main.args.kw_defaults
    ))
    poll_default = defaults["poll_s"]
    assert isinstance(poll_default, ast.Name) and poll_default.id == "POLL_S"
    guards = [
        node.test for node in ast.walk(main)
        if isinstance(node, ast.If)
        and any("released it after" in s for s in _in_order_strings(node))
    ]
    assert len(guards) == 1
    test = guards[0]
    assert isinstance(test, ast.Compare) and len(test.ops) == 1
    assert isinstance(test.ops[0], ast.GtE)
    assert isinstance(test.comparators[0], ast.Name)
    assert test.comparators[0].id == "poll_s"
    row = _startup_row()
    assert "only when the wait reached one poll interval (`waited_s >= poll_s`" in row
    assert f"`POLL_S` = {port_handoff.POLL_S:g} s by default" in row


def test_engine_row_credits_both_reaper_passes_while_ds_runs() -> None:
    # Pass 1 (age) and pass 2 (size) both unlink candidates that are not
    # protected; the DS engine's handler lives in another process, so both can
    # reach the closed backups while DS runs.
    # Read from the code, not its "# Pass" comments (S144-D-506): prune holds
    # exactly two unlink() calls, one under the mtime < cutoff branch, one in
    # the over-cap loop over the pass-1 survivors.
    assert _prune_unlink_passes(_prune_tree()) == ["age", "size"]
    row = _ds_row()
    days = log_retention._DEFAULT_MAX_AGE_DAYS
    assert f"the {days}-day age pass" in row
    assert "either pass reaches the live file only once DS has stopped" in row
    assert "that pass removes the closed backups" not in row


def test_prune_pass_reader_tells_the_passes_apart() -> None:
    # Positive control: the reader names a lone pass of either kind, and an
    # unlink outside both passes reads as neither.
    age_only = """
        def prune():
            for f in files:
                if st.st_mtime < cutoff:
                    f.unlink()
    """
    size_only = """
        def prune():
            for f, _mt, sz in survivors:
                f.unlink()
    """
    stray = """
        def prune():
            f.unlink()
    """
    assert _prune_unlink_passes(_prune_tree(age_only)) == ["age"]
    assert _prune_unlink_passes(_prune_tree(size_only)) == ["size"]
    assert _prune_unlink_passes(_prune_tree(stray)) == ["?"]
