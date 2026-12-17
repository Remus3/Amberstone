"""S144-P-986 - dashboard route comments cite code by symbol, not by line.

Four dashboard route modules located code in other files by line number, and
every one of those line cites had drifted:

  routes_loop_control.py : mc/server.py:39 (bind_addresses is at :44),
      mc/server.py:62-66 (_ssl_context is at :61, the TLS refusal is in the
      serve function), mc/handler.py:92 (do_POST is at :280), mc/auth.py:48-61
      (check is at :117), ops/loop/interrupt.py:297-298 and :235-236 (the kill
      loop is at :301, the taskkill timeout at :240), ops/loop/lane_launcher.py
      :185-191 (ensure_worktree is at :348), ops/loop/steer.py:146 (append is
      at :154)
  routes_state.py        : agents/agent1_lead/scheduler.py:315-321 (compact is
      at :334) and web/js/main.js:7506+ (the /api/health/all fetch is at :8329)
  routes_sr_user_builds.py: dashboard/routes_coach.py:214 (the guard is at :211)
  routes_coach.py        : dashboard/_screen_read.py:89 (the import is at :89
      today, but it was one edit from stale like the others)

A line cite into a file that changes every cycle is debt the day it is written,
so the comments now name the symbol. This guard pins three things:

  1. none of the five files carries a `<file>.py:<digits>` / `<file>.js:<digits>`
     cite any more;
  2. every symbol the rewritten comments name exists in the file they name, read
     from the AST or the source text, and the behaviour each comment relies on
     (the ONLY-importer claim, the 20 s taskkill timeout, the serial kill loop,
     the named-mutex serialisation, the TLS refusal, the bearer gate on POST) is
     still in that code;
  3. the cite regex fires on the old shapes (positive control).
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

_ROUTE_FILES = (
    "dashboard/routes_loop_control.py",
    "dashboard/routes_state.py",
    "dashboard/routes_sr_user_builds.py",
    "dashboard/routes_coach.py",
)

# `mc/server.py:39`, `scheduler.py:315-321`, `main.js:7506+`.
_LINE_CITE = re.compile(r"\b[A-Za-z0-9_]+\.(?:py|js|mjs):\d+")


def _text(rel: str) -> str:
    return (REPO / rel).read_text(encoding="utf-8")


def _tree(rel: str) -> ast.Module:
    return ast.parse(_text(rel))


def _functions(rel: str) -> dict[str, ast.AST]:
    """Every function / method name in a module (last definition wins)."""
    return {n.name: n for n in ast.walk(_tree(rel))
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}


def _method(rel: str, cls: str, name: str) -> ast.AST | None:
    for node in ast.walk(_tree(rel)):
        if isinstance(node, ast.ClassDef) and node.name == cls:
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name == name:
                    return item
    return None


def test_no_line_cite_remains_in_the_route_modules() -> None:
    for rel in _ROUTE_FILES:
        hits = [ln.strip() for ln in _text(rel).splitlines()
                if _LINE_CITE.search(ln)]
        assert not hits, f"{rel} still cites a file by line: {hits}"


def test_mc_perimeter_symbols_the_trust_model_names_exist() -> None:
    server = _functions("mc/server.py")
    assert "bind_addresses" in server and "_ssl_context" in server
    handler_src = _text("mc/handler.py")
    assert _method("mc/handler.py", "Handler", "do_POST") is not None or \
        "do_POST" in _functions("mc/handler.py")
    assert "auth.check(" in handler_src
    assert "check" in _functions("mc/auth.py")
    # "mc/routes.py is the ONLY production importer"
    assert "routes_loop_control" in _text("mc/routes.py")
    importers = [
        p.relative_to(REPO).as_posix()
        for p in (REPO / "mc").glob("*.py")
        if "routes_loop_control" in p.read_text(encoding="utf-8")
    ]
    assert importers == ["mc/routes.py"], importers
    # "refuses to start without the TLS cert and key files"
    server_src = _text("mc/server.py")
    assert "CERT_PATH.exists() and KEY_PATH.exists()" in server_src
    assert "refusing to start" in server_src
    # "(never a wildcard ...)": the bind list is loopback only (s185 C16).
    assert 'return ["127.0.0.1"]' in server_src


def test_interrupt_kill_loop_is_serial_with_a_twenty_second_taskkill() -> None:
    funcs = _functions("ops/loop/interrupt.py")
    assert "_taskkill" in funcs
    taskkill_src = ast.get_source_segment(_text("ops/loop/interrupt.py"),
                                          funcs["_taskkill"])
    assert "timeout=20" in taskkill_src
    assert "taskkill" in taskkill_src
    src = _text("ops/loop/interrupt.py")
    assert "for victim in order:" in src
    assert 'killer(victim["pid"])' in src


def test_lane_launcher_and_steer_symbols_exist() -> None:
    launcher = _functions("ops/loop/lane_launcher.py")
    assert "ensure_worktree" in launcher and "launch_lane" in launcher
    body = ast.get_source_segment(_text("ops/loop/lane_launcher.py"),
                                  launcher["ensure_worktree"])
    assert '"worktree", "add"' in body
    steer = _functions("ops/loop/steer.py")
    assert "append" in steer and "record" in steer
    # `append` delegates to `record`, which holds the named mutex.
    assert "return record(" in ast.get_source_segment(
        _text("ops/loop/steer.py"), steer["append"])
    steer_body = ast.get_source_segment(_text("ops/loop/steer.py"),
                                        steer["record"])
    assert "winmutex.hold(" in steer_body
    # _fire_lane is the route's own helper the comment names.
    assert "_fire_lane" in _functions("dashboard/routes_loop_control.py")


def test_state_and_user_builds_symbols_exist() -> None:
    assert _method("agents/agent1_lead/scheduler.py", "Scheduler",
                   "compact") is not None
    assert "_pick_view" in _functions("dashboard/routes_coach.py")
    pick = ast.get_source_segment(_text("dashboard/routes_coach.py"),
                                  _functions("dashboard/routes_coach.py")["_pick_view"])
    assert "isinstance(payload, dict)" in pick
    # "the fetch of /api/health/all in web/js/main.js is the only fetcher"
    # S144-U-650: the call now passes an abort signal; match its head.
    assert _text("web/js/main.js").count('fetch("/api/health/all"') == 1
    assert "read_api_key" in _text("dashboard/_screen_read.py")


def test_positive_control_cite_regex_fires_on_the_old_shapes() -> None:
    for old in ("mc/server.py:39 binds 127.0.0.1", "mc/server.py:62-66 refuses",
                "(mc/auth.py:48-61 - 503", "ops/loop/steer.py:146 serializes",
                "(agents/agent1_lead/scheduler.py:315-321)",
                "(web/js/main.js:7506+ is the only fetcher)",
                "dashboard/routes_coach.py:214 already guards"):
        assert _LINE_CITE.search(old), old
    for fine in ("mc/server.py `bind_addresses` binds", "ports 8888",
                 "dashboard/_screen_read.py already imports", "12:30 clock",
                 "ops/loop/steer.py `append` serializes"):
        assert not _LINE_CITE.search(fine), fine
