"""S185 C35 - every RC listener binds 127.0.0.1 and no env, config or CLI value moves it.

Operator order 2026-12-08 ("remove tailscale as a thing"): RC is a single-PC, loopback-only app. The dashboard
(:8888) and Mission Control (:8895) were locked first; this slice locks the rest:

- vision :8889 (``vision_server._bind_host`` / ``make_server``): the ``RC_VISION_BIND`` env override is gone.
- Phase 3 :8890 / :8891 (``agents._supervisor_common.BIND_HOST``): the ``RC_PHASE3_BIND_HOST`` env override is gone.
- Phase 3 WS (``agents.agent2_backend.ws_server.WSServer``): a ``host`` argument is inert and the standalone CLI
  has no ``--host`` option.
- Daemon Slayer :8860 (``agents.daemon_slayer.server.start_server`` and ``cli serve``): a ``host`` argument is
  inert and ``serve`` has no ``--host`` option.
- ds-matchdb-mcp (``tools/ds_matchdb_mcp_server.py``): no ``--host`` option (``serve_forever`` already refuses a
  non-loopback host).

``core/game_host.py`` ``RC_GAME_HOST`` is untouched: it is an OUTBOUND client target (where League's :2999 and the
LCU live), not a bind.

The repo-wide guard scans every tracked non-test ``.py`` for a wildcard bind literal (the shared detector of
``tests/test_wildcard_bind_census_s144p333.py``), a non-loopback host literal handed to a server constructor, a
``RC_*BIND*`` / ``RC_*LISTEN*`` env-knob name, and an argparse ``--host`` / ``--bind`` / ``--listen`` option. Test
code is exempt (``_is_test_path``) because tests feed wildcard and non-loopback values on purpose, to prove they
are ignored, and hold the detector's own positive controls.
"""
from __future__ import annotations

import ast
import logging
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests._asyncio_isolation import run_coro
from tests._repo_walk import REPO_ROOT, relative_posix, repo_files
from tests.test_wildcard_bind_census_s144p333 import _callee, _is_test_path
from tests.test_wildcard_bind_census_s144p333 import _scan as _wildcard_scan

LOOPBACK = "127.0.0.1"
# Values a stale env var or config could still carry: a wildcard, a LAN / tailnet address, a host name, and a
# second loopback address (the lock is 127.0.0.1 exactly, not "any loopback").
_NON_DEFAULT = ("0.0.0.0", "::", "192.0.2.10", "100.64.0.1", "rc-host", "127.0.0.2")
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _run(args: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(args, cwd=REPO_ROOT, env=env, capture_output=True, text=True, timeout=120,
                          creationflags=_NO_WINDOW, check=False)


# --- vision :8889 -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("value", _NON_DEFAULT)
def test_vision_bind_host_ignores_rc_vision_bind(monkeypatch, value):
    import vision_server
    monkeypatch.setenv("RC_VISION_BIND", value)
    assert vision_server._bind_host() == LOOPBACK


@pytest.mark.parametrize("value", ["0.0.0.0", "192.0.2.10"])
def test_vision_make_server_binds_loopback_whatever_host_it_is_given(value):
    import vision_server
    srv = vision_server.make_server(value, 0)
    try:
        assert srv.server_address[0] == LOOPBACK
    finally:
        srv.server_close()


def test_vision_reads_no_bind_env():
    src = (REPO_ROOT / "vision_server" / "__init__.py").read_text(encoding="utf-8")
    assert "RC_VISION_BIND" not in _code_strings(src)


# --- Phase 3 :8890 / :8891 ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("value", ["0.0.0.0", "192.0.2.10", "127.0.0.2"])
def test_phase3_bind_host_ignores_rc_phase3_bind_host(value):
    env = dict(os.environ, RC_PHASE3_BIND_HOST=value)
    out = _run([sys.executable, "-c", "from agents._supervisor_common import BIND_HOST; print(BIND_HOST)"], env)
    assert out.returncode == 0, out.stderr[-800:]
    assert out.stdout.strip() == LOOPBACK


def test_phase3_has_no_bind_env_reader():
    from agents import _supervisor_common as common
    assert not hasattr(common, "_env_bind_host")
    src = (REPO_ROOT / "agents" / "_supervisor_common.py").read_text(encoding="utf-8")
    assert "RC_PHASE3_BIND_HOST" not in _code_strings(src)


# --- Phase 3 WS :8891 (ws_server) --------------------------------------------------------------------------------

@pytest.mark.parametrize("value", ["0.0.0.0", "192.0.2.10"])
def test_ws_server_binds_loopback_whatever_host_it_is_given(monkeypatch, value):
    from agents.agent2_backend import ws_server
    # UNREGISTERED loggers (not getLogger), so the NOW-7 logger-leak gate stays quiet and no log file opens.
    monkeypatch.setattr(ws_server, "_build_logger",
                        lambda name, _path: logging.Logger(f"test_loopback_only_listeners_s185c35.{name}"))
    srv = ws_server.WSServer(host=value, port=0, origin_hosts=())
    assert srv.host == LOOPBACK

    async def _bound() -> list[str]:
        await srv.start()
        try:
            return sorted({s.getsockname()[0] for s in srv._server.sockets})
        finally:
            await srv.stop()

    # RM-100 / RM-1974c: the sanctioned off-main-thread runner, never a bare asyncio.run().
    assert run_coro(_bound()) == [LOOPBACK]


def test_ws_server_cli_has_no_host_option():
    out = _run([sys.executable, "-m", "agents.agent2_backend.ws_server", "--host", "0.0.0.0", "--port", "1"])
    assert out.returncode == 2, (out.returncode, out.stderr[-800:])
    assert "unrecognized arguments: --host" in out.stderr


# --- Daemon Slayer :8860 ------------------------------------------------------------------------------------------

def test_ds_start_server_binds_loopback_whatever_host_it_is_given():
    from agents.daemon_slayer import server as ds_server
    from agents.daemon_slayer.data_loader import DataSnapshot
    srv = ds_server.start_server(host="0.0.0.0", port=0, snapshot=DataSnapshot.load())
    try:
        assert srv.server_address[0] == LOOPBACK
    finally:
        srv.server_close()


def test_ds_cli_serve_has_no_host_option(capsys):
    from agents.daemon_slayer import cli
    with pytest.raises(SystemExit) as exc:
        cli.build_parser().parse_args(["serve", "--host", "0.0.0.0"])
    assert exc.value.code == 2
    assert "--host" in capsys.readouterr().err


def test_ds_cli_serve_passes_no_host(monkeypatch):
    from agents.daemon_slayer import cli
    seen: list[dict] = []
    monkeypatch.setattr(cli, "serve_forever", lambda **kw: seen.append(kw) or 0)
    assert cli.main(["serve", "--port", "1"]) == 0
    assert seen and "host" not in seen[0], seen


# --- ds-matchdb-mcp ------------------------------------------------------------------------------------------------

def test_matchdb_cli_has_no_host_option(monkeypatch, capsys):
    from tools import ds_matchdb_mcp_server as mdb
    monkeypatch.setattr(sys, "argv", ["ds_matchdb_mcp_server.py", "--host", "0.0.0.0"])
    with pytest.raises(SystemExit) as exc:
        mdb.main()
    assert exc.value.code == 2
    assert "--host" in capsys.readouterr().err


def test_matchdb_cli_serves_loopback(monkeypatch):
    from tools import ds_matchdb_mcp_server as mdb
    seen: list[tuple] = []
    monkeypatch.setattr(mdb, "serve_forever", lambda *a, **k: seen.append((a, k)) or 0)
    monkeypatch.setattr(sys, "argv", ["ds_matchdb_mcp_server.py", "--port", "1"])
    assert mdb.main() == 0
    assert seen == [((LOOPBACK, 1), {})], seen


# --- every listener's bind constant, read off the module ----------------------------------------------------------

def test_every_listener_bind_constant_is_loopback():
    from tools import ds_matchdb_mcp_server as mdb
    from tools import replay_session as rs
    import vision_server
    from agents import _supervisor_common as common
    from agents.agent2_backend import ws_server
    from agents.daemon_slayer import server as ds_server
    from core import local_hosts
    from dashboard import server as dash_server
    from mc import server as mc_server
    binds = {
        "core.local_hosts.BIND_HOST": local_hosts.BIND_HOST,
        "vision_server._bind_host()": vision_server._bind_host(),
        "agents._supervisor_common.BIND_HOST": common.BIND_HOST,
        "ws_server.DEFAULT_HOST": ws_server.DEFAULT_HOST,
        "daemon_slayer.server.DEFAULT_HOST": ds_server.DEFAULT_HOST,
        "ds_matchdb_mcp_server.HOST": mdb.HOST,
        "replay_session.LOOPBACK": rs.LOOPBACK,
        "dashboard.server.HOST": dash_server.HOST,
    }
    assert binds == dict.fromkeys(binds, LOOPBACK)
    assert mc_server.BIND_ADDRESSES == [LOOPBACK]


# --- repo-wide guard -----------------------------------------------------------------------------------------------

_LOOPBACK_LITERALS = {"127.0.0.1", "localhost", "::1"}
# An env var that says where to listen: RC_VISION_BIND, RC_PHASE3_BIND_HOST, RC_DASH_BIND, RC_X_LISTEN_ADDR ...
_ENV_KNOB = re.compile(r"RC_\w*(?:BIND|LISTEN)\w*")
# An argparse option that says where to listen.
_BIND_FLAG = re.compile(r"--(?:host|bind|listen)(?:[-_][\w-]+)?")


def _docstring_ids(tree: ast.AST) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                ids.add(id(body[0].value))
    return ids


def _code_strings(source: str) -> set[str]:
    """Every string constant in executable code (docstrings excluded; comments never reach the AST)."""
    tree = ast.parse(source)
    docs = _docstring_ids(tree)
    return {n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs}


def _listener_scan(source: str) -> list[tuple[int, str]]:
    """(line, what) of every way a production file can widen a listener."""
    found = [(line, f"wildcard bind {name}") for line, name in _wildcard_scan(source)]
    tree = ast.parse(source)
    docs = _docstring_ids(tree)
    for node in ast.walk(tree):
        if (isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs
                and _ENV_KNOB.fullmatch(node.value)):
            found.append((node.lineno, f"bind env knob {node.value}"))
        if not isinstance(node, ast.Call):
            continue
        callee = _callee(node)
        if callee == "add_argument":
            found.extend((node.lineno, f"bind option {a.value}") for a in node.args
                         if isinstance(a, ast.Constant) and isinstance(a.value, str) and _BIND_FLAG.fullmatch(a.value))
        addr = node.args[0] if node.args else None
        if ((callee.endswith("Server") or callee == "bind") and isinstance(addr, ast.Tuple) and addr.elts
                and isinstance(addr.elts[0], ast.Constant) and isinstance(addr.elts[0].value, str)
                and addr.elts[0].value.strip() not in _LOOPBACK_LITERALS):
            found.append((node.lineno, f"non-loopback bind {callee}({addr.elts[0].value!r})"))
    return sorted(set(found))


def _scan_file(path: Path) -> list[tuple[int, str]]:
    return _listener_scan(path.read_text(encoding="utf-8"))


_LISTENER_FILES = (
    "vision_server/__init__.py", "agents/_supervisor_common.py", "agents/_supervisor_http.py",
    "agents/agent2_backend/ws_server.py", "agents/daemon_slayer/server.py", "agents/daemon_slayer/cli.py",
    "tools/ds_matchdb_mcp_server.py", "tools/replay_session.py", "mc/server.py", "dashboard/server.py",
)


def test_no_production_file_can_widen_a_listener():
    files = repo_files(REPO_ROOT, ("*.py",))
    walked: set[str] = set()
    hits: dict[str, list[tuple[int, str]]] = {}
    for p in files:
        rel = relative_posix(p)
        if _is_test_path(rel):
            continue
        try:
            found = _scan_file(p)
        except (OSError, UnicodeDecodeError, SyntaxError):
            continue
        walked.add(rel)
        if found:
            hits[rel] = found
    assert len(walked) > 100, "the parse walk returned almost nothing"
    missing = [rel for rel in _LISTENER_FILES if rel not in walked]
    assert not missing, f"the walk no longer reaches these listeners: {missing}"
    assert hits == {}, ("RC listeners bind 127.0.0.1 only, with no env / config / CLI override "
                        f"(operator order 2026-12-08): {hits}")


_INJECTIONS = {
    'HOST = "0.0.0.0"\n': "wildcard bind HOST",
    '_bind = os.environ.get("RC_VISION_BIND")\n': "bind env knob RC_VISION_BIND",
    'srv = PooledHTTPServer(("192.0.2.10", 8889), Handler)\n': "non-loopback bind PooledHTTPServer('192.0.2.10')",
    'sock.bind(("0.0.0.0", 9))\n': "wildcard bind bind",
    'p.add_argument("--host", default="127.0.0.1")\n': "bind option --host",
}


@pytest.mark.parametrize("line, want", list(_INJECTIONS.items()))
def test_positive_control_an_injected_bind_in_a_listener_copy_is_caught(tmp_path, line, want):
    """Copy the real vision listener, confirm the copy scans clean, inject one widening line, and confirm the
    same file reader the repo walk uses catches it on the injected line."""
    copy = tmp_path / "vision_server_copy.py"
    shutil.copyfile(REPO_ROOT / "vision_server" / "__init__.py", copy)
    assert _scan_file(copy) == []
    base = copy.read_text(encoding="utf-8")
    copy.write_text(base + line, encoding="utf-8", newline="\n")
    injected_line = base.count("\n") + 1
    found = _scan_file(copy)
    assert (injected_line, want) in found, found


def test_the_guard_does_not_flag_loopback_binds_or_outbound_targets():
    clean = (
        'BIND_HOST = "127.0.0.1"\n'
        'srv = PooledHTTPServer(("127.0.0.1", 0), Handler)\n'
        'sock.bind(("127.0.0.1", 0))\n'
        'GAME = os.environ.get("RC_GAME_HOST", "127.0.0.1")\n'
        'LEGION = os.environ.get("RC_LEGION_HOST")\n'
        'p.add_argument("--port", type=int, default=8860)\n'
        'status = "LISTEN"\n'
        'conn = socket.create_connection(("192.0.2.237", 445))\n'
        '"""RC_VISION_BIND in a docstring is history, not a knob"""\n'
    )
    assert _listener_scan(clean) == []


def test_the_walk_exempts_test_code_only():
    for rel, want in {"tests/test_loopback_only_listeners_s185c35.py": True,
                      "agents/daemon_slayer/tests/test_server.py": True,
                      "vision_server/__init__.py": False, "tools/ds_matchdb_mcp_server.py": False}.items():
        assert _is_test_path(rel) is want, rel
