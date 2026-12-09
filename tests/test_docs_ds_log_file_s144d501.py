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
  * no row or paragraph calls one file DS's "only" log (verifier round 1);
  * the reaper's cap total sums the survivors' sizes after pass 1 and is
    decremented by a deleted file's size (S144-D-507); its protected set is
    this process's logging handlers only, and neither DS process imports it
    (S144-D-508); main.py starts it once, on logs/, with every policy knob
    at the default the row states (S144-D-509), and both sweep loops, run
    for real, hand prune that policy and wait the hourly interval
    (S144-D-510);
  * the reaper protects a DS-named file a handler on a NON-root logger holds
    (it protects no fewer than its handlers hold), the handler snapshot both
    sides of that equality read is taken once under logging's module lock,
    and importing the reaper opens no handler on the DS log or its backups
    (S144-D-511).

ASCII only.
"""
from __future__ import annotations

import ast
import inspect
import textwrap
from pathlib import Path

from agents.daemon_slayer import server
from core import log_retention, log_rotation, runtime_paths
from tests._timing_budget import fleet_test_guard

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
    # WA9 (s185 C47): it sits under the runtime-state root (core/runtime_paths.py),
    # the checkout in dev and the conftest RC_STATE_ROOT pin in this suite.
    default = server._LOG_FILE
    return default.relative_to(runtime_paths.state_root()).as_posix()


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
    assert len(phrases) == len(set(phrases)) == 8, phrases
    for want in ("server module import failed", "already bound by a live DS engine",
                 "still bound after",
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
    assert len(multi) == 3, multi
    named = ", ".join(f"`{p}`" for p in multi[:-1]) + f" and `{multi[-1]}`"
    assert f"except the three traceback events ({named})" in row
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


def _survivor_size_slot(tree: ast.Module) -> int:
    """Index of ``st.st_size`` in every tuple prune appends to survivors (S144-D-507)."""
    appends = [
        n for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
        and n.func.attr == "append" and isinstance(n.func.value, ast.Name)
        and n.func.value.id == "survivors"
    ]
    assert len(appends) == 2, f"want the refused-age and kept appends, got {len(appends)}"
    slots = set()
    for call in appends:
        assert len(call.args) == 1 and not call.keywords, ast.dump(call)
        item = call.args[0]
        assert isinstance(item, ast.Tuple), ast.dump(item)
        hits = [
            i for i, e in enumerate(item.elts)
            if isinstance(e, ast.Attribute) and e.attr == "st_size"
            and isinstance(e.value, ast.Name) and e.value.id == "st"
        ]
        assert len(hits) == 1, f"a survivor tuple does not carry st.st_size once: {ast.dump(item)}"
        slots.add(hits[0])
    assert len(slots) == 1, f"survivor tuples put the size in different slots: {slots}"
    return slots.pop()


def _summed_slot(call: ast.Call) -> int | None:
    """The tuple slot ``sum(x for ..., x, ... in survivors)`` adds up, else None."""
    if len(call.args) != 1 or call.keywords:
        return None
    gen = call.args[0]
    if not isinstance(gen, ast.GeneratorExp) or len(gen.generators) != 1:
        return None
    comp = gen.generators[0]
    if comp.ifs or not isinstance(comp.iter, ast.Name) or comp.iter.id != "survivors":
        return None
    if not isinstance(gen.elt, ast.Name) or not isinstance(comp.target, ast.Tuple):
        return None
    hits = [
        i for i, e in enumerate(comp.target.elts)
        if isinstance(e, ast.Name) and e.id == gen.elt.id
    ]
    return hits[0] if len(hits) == 1 else None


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
    # S144-D-507 verifier round 1: the init is exactly pinned_bytes + one sum,
    # so no factor, extra term or second sum can change what it counts.
    value = init.value
    assert isinstance(value, ast.BinOp) and isinstance(value.op, ast.Add), ast.dump(value)
    operands = [value.left, value.right]
    pinned = [o for o in operands if isinstance(o, ast.Name) and o.id == "pinned_bytes"]
    sums = [
        o for o in operands
        if isinstance(o, ast.Call) and isinstance(o.func, ast.Name) and o.func.id == "sum"
    ]
    assert len(pinned) == 1 and len(sums) == 1, "the cap total is not pinned_bytes + sum(...)"
    # S144-D-507 (1): "before the loop" means after pass 1 has filled survivors.
    age_call = _unlink_calls(tree)[0]
    age_loop = next(n for n in _ancestors(tree, age_call) if isinstance(n, ast.For))
    assert init.lineno > age_loop.end_lineno, "total is summed before pass 1 ends"
    # survivors is bound once, before pass 1, and only appended to and sorted:
    # nothing between pass 1 and the sum can empty or replace it.
    bound = [
        n for n in ast.walk(tree)
        if isinstance(n, ast.Name) and n.id == "survivors" and isinstance(n.ctx, ast.Store)
    ]
    assert len(bound) == 1 and bound[0].lineno < age_loop.lineno, "survivors is rebound"
    methods = {
        n.func.attr for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
        and isinstance(n.func.value, ast.Name) and n.func.value.id == "survivors"
    }
    assert methods == {"append", "sort"}, methods
    # S144-D-507 (2): every survivor carries its size, and the sum reads that slot.
    slot = _survivor_size_slot(tree)
    assert _summed_slot(sums[0]) == slot, "the cap total does not sum the survivors' sizes"
    # Every other read of survivors is that sum or the size loop: a `del
    # survivors[:]` or a slice store is no method call (S144-D-510 a).
    for ref in ast.walk(tree):
        if not (isinstance(ref, ast.Name) and ref.id == "survivors"):
            continue
        if isinstance(ref.ctx, ast.Store):
            continue
        parent = _ancestors(tree, ref)[0]
        method = (
            isinstance(parent, ast.Attribute) and parent.attr in {"append", "sort"}
            and isinstance(_ancestors(tree, parent)[0], ast.Call)
            and _ancestors(tree, parent)[0].func is parent
        )
        summed = isinstance(parent, ast.comprehension) and parent is sums[0].args[0].generators[0]
        looped = parent is size_loop
        assert method or summed or looped, f"survivors is read at line {ref.lineno}: {ast.dump(parent)}"
    # A pinned file still counts toward the cap: pinned_bytes starts at 0 and
    # only ever adds a protected file's size, inside pass 1 (S144-D-510 a).
    pin_stores = [
        n for n in ast.walk(tree)
        if isinstance(n, ast.Name) and n.id == "pinned_bytes" and isinstance(n.ctx, ast.Store)
    ]
    assert len(pin_stores) == 2, f"prune should store pinned_bytes twice, got {len(pin_stores)}"
    pin_init, pin_add = (_ancestors(tree, n)[0] for n in sorted(pin_stores, key=lambda n: n.lineno))
    assert isinstance(pin_init, ast.Assign) and ast.unparse(pin_init.value) == "0"
    assert pin_init.lineno < age_loop.lineno
    assert isinstance(pin_add, ast.AugAssign) and isinstance(pin_add.op, ast.Add)
    assert ast.unparse(pin_add.value) == "st.st_size"
    pin_if = _ancestors(tree, pin_add)[0]
    assert isinstance(pin_if, ast.If) and pin_add in pin_if.body
    assert ast.unparse(pin_if.test) == "_resolve(f) in protected"
    assert age_loop in _ancestors(tree, pin_if)
    # The one store in the loop is an -= in the guarding try's body after the unlink.
    write = next((
        n for n in size_try.body
        if isinstance(n, ast.AugAssign) and n.target is inside[0]
    ), None)
    assert write is not None, "total is not decremented in the guarding try's body"
    assert isinstance(write.op, ast.Sub)
    # ... by the deleted file's size: the size loop's target slot, not a count.
    target = size_loop.target
    assert isinstance(target, ast.Tuple) and len(target.elts) > slot
    size_name = target.elts[slot]
    assert isinstance(size_name, ast.Name) and isinstance(write.value, ast.Name)
    assert write.value.id == size_name.id, "total is not decremented by the file's size"
    # ... and nothing in the loop rebinds that name (verifier round 1: sz = 1).
    rebinds = [
        n for n in ast.walk(size_loop)
        if isinstance(n, ast.Name) and n.id == size_name.id
        and isinstance(n.ctx, ast.Store) and n is not size_name
    ]
    assert not rebinds, "the size loop rebinds the file's size"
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
    assert len(tails) == 3
    # The import-failure event logs the format_exc() text the module stored at import.
    module_tb = {
        t.id
        for node in _launcher_tree().body if isinstance(node, ast.Try)
        for h in node.handlers for a in h.body if isinstance(a, ast.Assign)
        and isinstance(a.value, ast.Call) and isinstance(a.value.func, ast.Attribute)
        and a.value.func.attr == "format_exc"
        for t in a.targets if isinstance(t, ast.Name)
    }
    assert module_tb == {"_SERVER_IMPORT_ERROR"}, module_tb
    for tail in tails:
        assert isinstance(tail, ast.FormattedValue)
        assert isinstance(tail.value, ast.Name) and tail.value.id in ({"tb"} | module_tb)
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


# S144-D-508: the engine row says RC's reaper "protects only the handlers open
# in RC's own process, not this one". Hold that from the code: the protected
# set is read from this process's logging handlers alone, an open file that is
# not one of them stays a candidate, and neither DS process runs a reaper.


def _module_imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module)
            names.update(f"{node.module}.{a.name}" for a in node.names)
    return names


def _handler_files() -> set[Path]:
    """Files this process's logging handlers hold, read with the reaper's tolerance.

    S144-D-511 (c): mirrors _protected_paths' AttributeError / RuntimeError
    guard on the logger dict and its OSError guard on resolve, so the equality
    below compares like with like instead of erroring where the reaper skips.
    """
    import logging

    held: set[Path] = set()
    loggers: list = [logging.getLogger()]
    try:
        loggers.extend(logging.Logger.manager.loggerDict.values())
    except (AttributeError, RuntimeError):
        pass
    for lg in loggers:
        for h in list(getattr(lg, "handlers", ()) or ()):
            base = getattr(h, "baseFilename", None)
            if not base:
                continue
            try:
                held.add(Path(base).resolve())
            except OSError:
                continue
    return held


def test_reaper_protects_only_its_own_process_handlers(tmp_path: Path) -> None:
    import logging
    import threading

    logs = tmp_path / "logs"
    logs.mkdir()
    ds_name = Path(_default_rel()).name
    ds_log = logs / ds_name
    own_log = logs / "rc_own.log"
    # S144-D-511 (a): a DS-NAMED file a handler on a NON-root logger holds, in
    # a directory of its own so the plain-open stand-in below stays unheld. A
    # reaper that skipped DS-named files, or read the root logger only, would
    # protect fewer files than its handlers hold and still pass the equality
    # whenever no such handler happened to exist in the process.
    rc_side = tmp_path / "rc_side"
    rc_side.mkdir()
    ds_named = [rc_side / ds_name, rc_side / f"{ds_name}.1"]
    named_handlers = [logging.FileHandler(p, encoding="utf-8") for p in ds_named]
    # The real DS path and a backup too: a reaper that skips exactly
    # server._LOG_FILE fails here, and the real-path line below then compares
    # two True values, not two False ones (verifier round 1 of cycle 1048).
    # tests/conftest.py moves every FileHandler built under logs/ into tmp, so
    # baseFilename (the one attribute the reaper reads, and the one
    # log_setup's daily handler rewrites in place) is set after construction;
    # delay=True means no stream is ever opened and nothing is created.
    real_named = [server._LOG_FILE, server._LOG_FILE.with_name(f"{ds_name}.1")]
    for p in real_named:
        h = logging.FileHandler(rc_side / "unused.log", encoding="utf-8", delay=True)
        h.baseFilename = str(p)
        named_handlers.append(h)
    ds_named += real_named
    child = logging.getLogger("s144d511.rc_side.child")
    # A plain open() handle stands in for the DS process's handler: RC's
    # process holds the file, but no logging handler of RC's names it.
    held = ds_log.open("a", encoding="utf-8")
    handler = logging.FileHandler(own_log, encoding="utf-8")
    logging.getLogger().addHandler(handler)
    for h in named_handlers:
        child.addHandler(h)
    try:
        # S144-D-511 (c): one snapshot under logging's module lock feeds both
        # sides; addHandler / removeHandler take the same lock, so no other
        # thread can change the handler set between the two reads.
        assert isinstance(logging._lock, type(threading.RLock()))
        with logging._lock:
            protected = log_retention._protected_paths()
            held_by_handlers = _handler_files()
        candidates = {p.resolve() for p in log_retention._candidates(logs)}
        assert own_log.resolve() in protected, "positive control: own handler not protected"
        for p in ds_named:
            assert p.resolve() in held_by_handlers, f"control: {p.name} handler not seen"
            assert p.resolve() in protected, f"{p.name} on a non-root handler is not protected"
        assert ds_log.resolve() not in protected
        assert ds_log.resolve() in candidates
        # The set is exactly what this process's handlers hold, nothing named
        # by hand: an added DS path (the real logs/daemon_slayer.log, or a
        # glob of its backups) is protected only while a handler here holds
        # it (S144-D-510 b, verifier round 1 of cycle 1047).
        assert protected == held_by_handlers, protected ^ held_by_handlers
        real_ds_log = server._LOG_FILE.resolve()
        assert (real_ds_log in protected) == (real_ds_log in held_by_handlers)
    finally:
        for h in named_handlers:
            child.removeHandler(h)
            h.close()
        logging.getLogger().removeHandler(handler)
        handler.close()
        held.close()
    # The equality above cannot see a path that does not exist in this
    # checkout (a glob of logs/ in a worktree with no DS log), so hold the
    # code too: the set grows only from a handler's baseFilename, is returned
    # unchanged, and prune binds it once and reads it once.
    pp_tree = ast.parse(textwrap.dedent(inspect.getsource(log_retention._protected_paths)))
    refs = [n for n in ast.walk(pp_tree) if isinstance(n, ast.Name) and n.id == "protected"]
    stores = [n for n in refs if isinstance(n.ctx, ast.Store)]
    assert len(stores) == 1, f"_protected_paths stores protected {len(stores)} times"
    assert ast.unparse(_ancestors(pp_tree, stores[0])[0]) == "protected: set[Path] = set()"
    grows = [
        ast.unparse(n) for n in ast.walk(pp_tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
        and isinstance(n.func.value, ast.Name) and n.func.value.id == "protected"
    ]
    assert grows == ["protected.add(Path(base).resolve())"], grows
    returns = [ast.unparse(n) for n in ast.walk(pp_tree) if isinstance(n, ast.Return)]
    assert returns == ["return protected"], returns
    assert len(refs) == 3, f"protected is named {len(refs)} times in _protected_paths"
    base_stores = [
        n for n in ast.walk(pp_tree)
        if isinstance(n, ast.Name) and n.id == "base" and isinstance(n.ctx, ast.Store)
    ]
    assert len(base_stores) == 1
    assert (
        ast.unparse(_ancestors(pp_tree, base_stores[0])[0])
        == "base = getattr(handler, 'baseFilename', None)"
    )
    prune_tree = _prune_tree()
    prune_refs = [
        n for n in ast.walk(prune_tree)
        if isinstance(n, ast.Name) and n.id == "protected"
    ]
    assert len(prune_refs) == 2, f"prune names protected {len(prune_refs)} times"
    prune_store = [n for n in prune_refs if isinstance(n.ctx, ast.Store)]
    assert len(prune_store) == 1
    bind = _ancestors(prune_tree, prune_store[0])[0]
    assert ast.unparse(bind) == "protected = _protected_paths()", ast.unparse(bind)
    # Neither DS process imports the reaper, so none protects the DS log.
    for path in (_ROOT / _SERVER_REL, _LAUNCHER):
        imported = _module_imports(path)
        assert "core.log_retention" not in imported, path
        assert not any(n.startswith("core.log_retention.") for n in imported), path
        assert "log_retention" not in path.read_text(encoding="utf-8"), path
        # Verifier round 1: no dynamic import can name it by a built string.
        dynamic = [
            n for n in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if (isinstance(n, ast.Name) and n.id in {"importlib", "__import__", "import_module"})
            or (isinstance(n, ast.Attribute) and n.attr in {"import_module", "__import__"})
        ]
        assert not dynamic, f"{path.name} imports dynamically"
        assert "importlib" not in imported, path
    # Nor transitively: a fresh process that loads both never loads the reaper.
    assert _ds_processes_load_the_reaper() is False
    assert "protects only the handlers open in RC's own process, not this one" in _ds_row()


def _aged(path: Path, size: int, age_s: float) -> Path:
    import os
    import time

    path.write_bytes(b"x" * size)
    stamp = time.time() - age_s
    os.utime(path, (stamp, stamp))
    return path


def test_reaper_deletes_closed_ds_logs_like_any_other(tmp_path: Path) -> None:
    # Verifier round 2 (S144-D-508): pin the row by running prune itself, so a
    # name-based DS exemption in either pass cannot keep the claims true on
    # paper. The files are closed here, as they are once DS has stopped.
    name = Path(_default_rel()).name
    days = log_retention._DEFAULT_MAX_AGE_DAYS
    day = 86400.0
    # Age pass: a closed DS log and backup past the cutoff go; a fresh dated log stays.
    old_live = _aged(tmp_path / name, 1000, (days + 1) * day)
    old_backup = _aged(tmp_path / f"{name}.1", 1000, (days + 2) * day)
    fresh_daily = _aged(tmp_path / "2026-01-02.log", 1000, day)
    deleted, _ = log_retention.prune(tmp_path, days, log_retention._DEFAULT_MAX_TOTAL_MB)
    assert deleted == 2
    assert not old_live.exists() and not old_backup.exists()
    assert fresh_daily.exists()
    # Size pass: over a 1 MiB cap, the DS backups go oldest first, before an
    # OLDER dated daily log, and the sweep stops once under the cap.
    size = 400_000
    daily = _aged(tmp_path / "2026-01-01.log", size, 5 * day)
    backup_2 = _aged(tmp_path / f"{name}.2", size, 3 * day)
    backup_1 = _aged(tmp_path / f"{name}.1", size, 2 * day)
    live = _aged(tmp_path / name, size, 3600)
    fresh_daily.unlink()
    deleted, _ = log_retention.prune(tmp_path, days, 1)
    assert deleted == 2
    assert not backup_2.exists() and not backup_1.exists()
    assert live.exists() and daily.exists()
    row = _ds_row()
    assert f"the {days}-day age pass a backup older than that" in row
    assert "the size pass the oldest non-dated file first while over the cap" in row


_LOAD_PROBE = (
    "import sys, importlib.util\n"
    "import agents.daemon_slayer.server\n"
    "spec = importlib.util.spec_from_file_location('_ds_launcher_probe', sys.argv[1])\n"
    "mod = importlib.util.module_from_spec(spec)\n"
    "spec.loader.exec_module(mod)\n"
    "print('LOADED=%s' % ('core.log_retention' in sys.modules))\n"
)


def _ds_processes_load_the_reaper() -> bool:
    import subprocess
    import sys

    proc = subprocess.run(
        [sys.executable, "-c", _LOAD_PROBE, str(_LAUNCHER)],
        cwd=_ROOT, capture_output=True, text=True, timeout=120, check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("LOADED=")]
    assert proc.returncode == 0 and len(lines) == 1, (proc.returncode, proc.stderr[-2000:])
    return lines[0] == "LOADED=True"


# S144-D-511 (b): the "protects only the handlers open in RC's own process"
# claim also needs RC's side to open none on the DS log. A module-level
# FileHandler in core/log_retention.py (attached to a logger or merely kept
# alive) would hold logs/daemon_slayer.log in RC and pin it. A fresh process
# imports the reaper alone and lists every live logging.Handler object, so an
# unattached handler is seen too, not only those on a logger.
_IMPORT_PROBE = (
    "import gc, json, logging\n"
    "import core.log_retention as lr\n"
    "hs = [o for o in gc.get_objects() if isinstance(o, logging.Handler)]\n"
    "print('PROBE=' + json.dumps({\n"
    "    'handlers': len(hs),\n"
    "    'files': [str(o.baseFilename) for o in hs if getattr(o, 'baseFilename', None)],\n"
    "    'protected': [str(p) for p in lr._protected_paths()],\n"
    "}))\n"
)


def _reaper_import_probe() -> dict:
    import json
    import os
    import subprocess
    import sys

    # The suite's guard points server.LOG_FILE_ENV at a temp file; RC runs
    # without it, so the probe does too. Inherited, it would steer an
    # import-time install_file_log() into tmp and hide the pin (verifier
    # round 1 of cycle 1048).
    env = {k: v for k, v in os.environ.items() if k.upper() != server.LOG_FILE_ENV.upper()}
    proc = subprocess.run(
        [sys.executable, "-c", _IMPORT_PROBE],
        cwd=_ROOT, capture_output=True, text=True, timeout=120, env=env, check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("PROBE=")]
    assert proc.returncode == 0 and len(lines) == 1, (proc.returncode, proc.stderr[-2000:])
    return json.loads(lines[0][len("PROBE="):])


def _is_ds_log_or_backup(path: Path) -> bool:
    ds = server._LOG_FILE.resolve()
    p = path.resolve()
    return p == ds or (p.parent == ds.parent and p.name.startswith(ds.name + "."))


def test_importing_the_reaper_opens_no_handler_on_the_ds_log() -> None:
    ds = server._LOG_FILE
    assert _is_ds_log_or_backup(ds) and _is_ds_log_or_backup(ds.with_name(ds.name + ".3"))
    assert not _is_ds_log_or_backup(ds.with_name("daemon_slayer_startup.log"))
    probe = _reaper_import_probe()
    # Positive control: the scan sees handler objects (logging.lastResort at
    # least), so an empty answer cannot pass for a clean one.
    assert probe["handlers"] >= 1, probe
    opened = [f for f in probe["files"] if _is_ds_log_or_backup(Path(f))]
    assert not opened, f"importing core.log_retention opens {opened}"
    pinned = [f for f in probe["protected"] if _is_ds_log_or_backup(Path(f))]
    assert not pinned, f"a fresh reaper protects {pinned}"


# S144-D-509: the engine row's "hourly", "14-day" and "100 MB cap" are the
# reaper's module defaults; they describe what RC runs only while main.py
# starts it with no policy override, and the DS log counts toward that cap only
# while it sits in the one top-level directory the reaper sweeps.


def _main_tree() -> ast.Module:
    return ast.parse((_ROOT / "main.py").read_text(encoding="utf-8"))


def _main_reaper_start(tree: ast.Module) -> ast.Call:
    """The one live call main.py makes to core.log_retention.start."""
    # Exactly one import names the reaper, and it binds start alone.
    imports = [
        node for node in ast.walk(tree)
        if (isinstance(node, ast.ImportFrom) and (
            "log_retention" in (node.module or "")
            or any("log_retention" in a.name for a in node.names)))
        or (isinstance(node, ast.Import)
            and any("log_retention" in a.name for a in node.names))
    ]
    assert len(imports) == 1, f"main.py should import the reaper once, got {len(imports)}"
    imp = imports[0]
    assert isinstance(imp, ast.ImportFrom) and imp.module == "core.log_retention", ast.dump(imp)
    assert [a.name for a in imp.names] == ["start"], ast.dump(imp)
    alias = imp.names[0].asname or "start"
    # No dynamic import can reach it by a built or literal name.
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and (
            (isinstance(node.func, ast.Name) and node.func.id in {"__import__", "import_module"})
            or (isinstance(node.func, ast.Attribute) and node.func.attr in {"__import__", "import_module"})
        ):
            first = node.args[0] if node.args else None
            assert isinstance(first, ast.Constant) and isinstance(first.value, str), ast.dump(node)
            assert "log_retention" not in first.value, ast.dump(node)
    # The alias is used exactly once, as the function of a call: never rebound
    # (a partial, a wrapper), never passed on.
    uses = [n for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id == alias]
    assert len(uses) == 1 and isinstance(uses[0].ctx, ast.Load), f"{alias} is used {len(uses)} times"
    calls = [
        n for n in ast.walk(tree)
        if isinstance(n, ast.Call) and n.func is uses[0]
    ]
    assert len(calls) == 1, f"{alias} is referenced but not called"
    call = calls[0]
    # The call runs at import: its statement sits in module-level try bodies
    # only, never under an if, a loop, a with, a def or an except handler.
    chain = [call] + _ancestors(tree, call)
    stmt = next(n for n in chain if isinstance(n, ast.stmt))
    assert isinstance(stmt, ast.Expr) and stmt.value is call, ast.dump(stmt)
    child: ast.AST = stmt
    for parent in _ancestors(tree, stmt):
        if isinstance(parent, ast.Module):
            break
        assert isinstance(parent, ast.Try) and child in parent.body, (
            f"the reaper start sits under {type(parent).__name__}, not only module-level try bodies"
        )
        child = parent
    return call


def test_engine_row_reaper_policy_is_the_one_rc_starts() -> None:
    main_tree = _main_tree()
    call = _main_reaper_start(main_tree)
    # One positional (the logs dir) and no keyword: every policy knob is the default.
    assert len(call.args) == 1 and not call.keywords, ast.dump(call)
    arg = call.args[0]
    assert isinstance(arg, ast.BinOp) and isinstance(arg.op, ast.Div), ast.dump(arg)
    # WA9 (s185 C48, ruling 2026-12-09-frozen-file-edits-wa9.md): the reaper
    # sweeps `_state_root() / "logs"`, the folder the DS log resolves into
    # (core/runtime_paths.py state_path("logs", ...)); `_state_root` is main.py's
    # one alias of core.runtime_paths.state_root, called with no argument.
    assert isinstance(arg.left, ast.Call) and not arg.left.args and not arg.left.keywords, ast.dump(arg)
    assert isinstance(arg.left.func, ast.Name) and arg.left.func.id == "_state_root", ast.dump(arg)
    root_aliases = [
        a.asname for n in main_tree.body if isinstance(n, ast.ImportFrom) and n.module == "core.runtime_paths"
        for a in n.names if a.name == "state_root"
    ]
    assert root_aliases == ["_state_root"], root_aliases
    assert isinstance(arg.right, ast.Constant) and arg.right.value == "logs"
    params = inspect.signature(log_retention.start).parameters
    assert params["interval_s"].default == log_retention._DEFAULT_INTERVAL_S == 3600
    assert params["max_age_days"].default == log_retention._DEFAULT_MAX_AGE_DAYS
    assert params["max_total_mb"].default == log_retention._DEFAULT_MAX_TOTAL_MB
    # start() hands those defaults on unchanged: it never rebinds a policy knob.
    start_tree = ast.parse(textwrap.dedent(inspect.getsource(log_retention.start)))
    knobs = {"interval_s", "max_age_days", "max_total_mb"}
    assert not [
        n.id for n in ast.walk(start_tree)
        if isinstance(n, ast.Name) and n.id in knobs and isinstance(n.ctx, ast.Store)
    ], "start() rebinds a policy knob"
    loop_calls = [
        n for n in ast.walk(start_tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
        and n.func.id in {"_loop_async", "Thread"}
    ] + [
        n for n in ast.walk(start_tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "Thread"
    ]
    assert len(loop_calls) == 2, "start() should hand the policy to the async and thread loops"
    for loop_call in loop_calls:
        # The forwarded values themselves, not names found anywhere inside
        # them (verifier round 2: `max_total_mb // 2` passed a name walk).
        if isinstance(loop_call.func, ast.Name) and loop_call.func.id == "_loop_async":
            forwarded = loop_call.args
        else:
            arg_kw = [k.value for k in loop_call.keywords if k.arg == "args"]
            assert len(arg_kw) == 1 and isinstance(arg_kw[0], ast.Tuple), ast.dump(loop_call)
            forwarded = arg_kw[0].elts
        assert len(forwarded) == 4, ast.dump(loop_call)
        assert all(isinstance(a, ast.Name) for a in forwarded[1:]), ast.dump(loop_call)
        assert [a.id for a in forwarded[1:]] == ["interval_s", "max_age_days", "max_total_mb"]
    # APP_DIR is main.py's own directory, the repo root the DS default hangs off,
    # and the sweep is not recursive: the DS log must sit directly in logs/.
    # APP_DIR is stored once in main.py, by a top-level plain assign.
    app_stores = [
        n for n in ast.walk(main_tree)
        if isinstance(n, ast.Name) and n.id == "APP_DIR" and isinstance(n.ctx, ast.Store)
    ]
    assert len(app_stores) == 1, f"main.py stores APP_DIR {len(app_stores)} times"
    app_dirs = [
        n.value for n in main_tree.body
        if isinstance(n, ast.Assign) and n.targets == [app_stores[0]]
    ]
    assert len(app_dirs) == 1, "APP_DIR is not set by a top-level plain assign"
    assert ast.unparse(app_dirs[0]) == "Path(__file__).parent.resolve()"
    assert Path(_default_rel()).parent == Path("logs")
    # WA9 (s185 C47): in dev (no RC_STATE_ROOT) the DS log's state root is the
    # checkout, so it sits in the logs/ dir the reaper sweeps.
    dev_log = runtime_paths.state_path("logs", "daemon_slayer.log", environ={})
    assert dev_log.parent == (_ROOT / "logs").resolve()
    row = _ds_row()
    assert "RC's hourly reaper (`core/log_retention.py`)" in row
    assert f"the {log_retention._DEFAULT_MAX_AGE_DAYS}-day age pass" in row
    assert f"{log_retention._DEFAULT_MAX_TOTAL_MB} MB cap" in row


# S144-D-510 (c), verifier round 3 of cycle 1046: the row's "14-day", "100 MB
# cap" and "hourly" take effect only where the two sweep loops call prune and
# wait. Run both loops: start() with the logs dir alone, as main.py calls it,
# on the thread path and on the AppLoop path, and record what prune and the
# wait really receive. Records are kept per thread so a leftover worker from
# another test cannot answer for this one.

_REAL_PRUNE = log_retention.prune
_JOIN_S = 10.0


class _OneSweepStop:
    """Stands in for log_retention._stop: one sweep, then the wait ends the loop."""

    def __init__(self) -> None:
        self.flag = False
        self.waits: list[tuple[int, object]] = []

    def is_set(self) -> bool:
        return self.flag

    def set(self) -> None:
        self.flag = True

    def clear(self) -> None:
        self.flag = False

    def wait(self, timeout: object = None) -> bool:
        import threading

        self.waits.append((threading.get_ident(), timeout))
        self.flag = True
        return True


class _FinishedTask:
    def done(self) -> bool:
        return True

    def cancel(self) -> bool:
        return False


def _sweep_policy(args: tuple, kwargs: dict) -> dict:
    bound = inspect.signature(_REAL_PRUNE).bind(*args, **kwargs)
    bound.apply_defaults()
    return dict(bound.arguments)


def _assert_row_policy(policies: list[dict], log_dir: Path) -> None:
    assert len(policies) == 1, f"want one sweep, got {policies}"
    policy = policies[0]
    assert Path(policy["log_dir"]) == log_dir
    assert policy["max_age_days"] == log_retention._DEFAULT_MAX_AGE_DAYS == 14
    assert policy["max_total_mb"] == log_retention._DEFAULT_MAX_TOTAL_MB == 100


def test_reaper_sweeps_run_the_row_policy_hourly_on_both_paths(
    tmp_path: Path, monkeypatch
) -> None:
    import threading

    from tests._asyncio_isolation import run_coro_capturing_thread
    from tests._module_view import bind_module_view

    sweeps: list[tuple[int, dict]] = []

    def _record(*args, **kwargs):
        sweeps.append((threading.get_ident(), _sweep_policy(args, kwargs)))
        return (0, 0)

    stop = _OneSweepStop()
    monkeypatch.setattr(log_retention, "_stop", stop)
    monkeypatch.setattr(log_retention, "prune", _record)
    monkeypatch.setattr(log_retention, "_thread", None)
    monkeypatch.setattr(log_retention, "_task", None)

    # Thread path. A str dir, as a caller may pass, still reaches prune as the dir.
    monkeypatch.setattr(log_retention, "_use_app_loop", lambda: None)
    log_retention.start(str(tmp_path))
    worker = log_retention._thread
    assert worker is not None, "start() spawned no sweep thread"
    worker.join(fleet_test_guard.budget(_JOIN_S))
    assert not worker.is_alive(), "the sweep thread did not end after one wait"
    _assert_row_policy([p for t, p in sweeps if t == worker.ident], tmp_path)
    assert [w for t, w in stop.waits if t == worker.ident] == [3600]

    # AppLoop path: run the coroutine start() hands the scheduler.
    sleeps: list[tuple[int, object]] = []

    async def _sleep(delay, *args, **kwargs):
        sleeps.append((threading.get_ident(), delay))
        stop.set()

    bind_module_view(monkeypatch, log_retention, "asyncio", sleep=_sleep)
    spawned: list = []

    class _Sched:
        def spawn_task(self, coro):
            spawned.append(coro)
            return _FinishedTask()

    monkeypatch.setattr(log_retention, "_use_app_loop", lambda: _Sched())
    log_retention.start(tmp_path)
    assert len(spawned) == 1, "start() did not hand the AppLoop one sweep coroutine"
    # A fresh loop on its own thread (tests/_asyncio_isolation.py): a bare
    # asyncio.run() fails in any worker a snapshot_panels test ran in first.
    # Only rows recorded from here on: on Linux a joined thread's ident is
    # handed straight to the next thread (pthread_t reuse; measured, WSL
    # Ubuntu and CI runs 47227470619 / 47497669412 "want one sweep, got 2"),
    # so the loop thread can carry the dead worker's ident and an ident
    # filter alone would also count the thread path's sweep.
    before = len(sweeps)
    ran: dict = {}
    run_coro_capturing_thread(spawned[0], ran)
    here = ran["loop_thread"]
    _assert_row_policy([p for t, p in sweeps[before:] if t == here], tmp_path)
    assert [d for t, d in sleeps if t == here] == [3600]

    assert log_retention._DEFAULT_INTERVAL_S == 3600
    assert "RC's hourly reaper (`core/log_retention.py`)" in _ds_row()
