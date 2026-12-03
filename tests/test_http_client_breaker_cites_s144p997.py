"""S144-P-997 - the HttpClient breaker contract test names symbols, not lines.

tests/test_http_client_breaker_contract_lane8_cycle27.py located the code it
guards in lib/http/client.py by position: "client.py:500-504", "(:506-517)",
"client.py :391-410", "(:182, :190)", "(client.py:427)" and about twenty more,
in the module docstring and in the docstrings of individual tests. They were
written against the pre-merge snapshot of the file; the module has since gained
the blocklist reload machinery above the breaker, so none of them pointed at
what it claimed (measured at HEAD: "client.py:526-528", the `finally` cite, is
the `def _on_failure` header, and "client.py:391-410", the `_check_breaker`
cite, lands in the blocklist reload code). A line cite into a module that
changes every cycle is debt the day it is written, so each now names the method
or branch, and this guard pins:

  1. no position cite (`client.py:<n>`, `(:<n>...)`, a wrapped `:<n>` line)
     remains in that test file;
  2. the replacement prose is still there;
  3. every symbol the prose names still resolves in lib/http/client.py, read
     from the AST and the source of `HttpClient.request` / `_check_breaker`;
  4. the cite regex fires on the old shapes (positive control);
  5. the file is ASCII with LF endings.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
_TARGET = REPO / "tests" / "test_http_client_breaker_contract_lane8_cycle27.py"
_CLIENT = REPO / "lib" / "http" / "client.py"

# `client.py:500`, `client.py\n  :513-515`, `(:506-517)`, `(:182, :190)`, and a
# docstring line that opens on a bare `:<n>`.
_POSITION_CITE = re.compile(
    r"client\.py\s*:\d+|\(:\d+|,\s*:\d+\)|^\s+:\d+", re.MULTILINE)

# (prose that must remain in the test file)
NEW_PROSE = (
    "`HttpClient._check_breaker` (lib/http/client.py) now does all of it",
    "the `elif was_probe` branch in",
    "(declared on `_HostState`, taken in",
    "the `except Blocked` branch (the redirect handler's refusal)",
    "`self._opener.open` in `HttpClient.request`",
    "(the `500 <= e.code < 600` branch of `request()`)",
    "the `with st.lock:` block of `_check_breaker` wraps the lot.",
    "(the last statement of `request()`)",
)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _client_class() -> ast.ClassDef:
    tree = ast.parse(_read(_CLIENT))
    return next(n for n in tree.body
                if isinstance(n, ast.ClassDef) and n.name == "HttpClient")


def _method_source(name: str) -> str:
    cls = _client_class()
    fn = next(n for n in cls.body
              if isinstance(n, ast.FunctionDef) and n.name == name)
    return ast.get_source_segment(_read(_CLIENT), fn) or ""


def test_no_position_cite_remains() -> None:
    hits = _POSITION_CITE.findall(_read(_TARGET))
    assert not hits, f"{_TARGET.name} cites lib/http/client.py by position: {hits}"


def test_each_replacement_prose_is_still_present() -> None:
    text = " ".join(_read(_TARGET).split())
    for prose in NEW_PROSE:
        assert " ".join(prose.split()) in text, f"lost {prose!r}"


def test_the_named_methods_exist_on_httpclient() -> None:
    names = {n.name for n in _client_class().body
             if isinstance(n, ast.FunctionDef)}
    assert {"request", "_check_breaker", "_on_success", "_on_failure",
            "_clear_probe", "_rate_gate"} <= names


def test_hoststate_declares_the_two_fields_the_prose_names() -> None:
    tree = ast.parse(_read(_CLIENT))
    host = next(n for n in tree.body
                if isinstance(n, ast.ClassDef) and n.name == "_HostState")
    slots: set[str] = set()
    for node in host.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "__slots__"
                for t in node.targets):
            slots = {e.value for e in ast.walk(node.value)
                     if isinstance(e, ast.Constant) and isinstance(e.value, str)}
    assert {"probe_in_flight", "rate_lock"} <= slots


def test_request_still_has_every_branch_the_prose_names() -> None:
    src = _method_source("request")
    for needle in ("self._opener.open(", "except Blocked:",
                   "except urllib_error.HTTPError", "500 <= e.code < 600",
                   "except (urllib_error.URLError, TimeoutError, OSError)",
                   "if not settled:", "self._clear_probe(host)",
                   "self._on_success(host)", "self._rate_gate(host)"):
        assert needle in src, f"HttpClient.request lost {needle!r}"
    # `finally` is the last statement of the method body.
    fn = next(n for n in _client_class().body
              if isinstance(n, ast.FunctionDef) and n.name == "request")
    last = fn.body[-1]
    assert isinstance(last, ast.Try) and last.finalbody


def test_check_breaker_and_on_failure_keep_the_cited_shape() -> None:
    assert "with st.lock:" in _method_source("_check_breaker")
    on_failure = _method_source("_on_failure")
    assert "elif was_probe" in on_failure and "with st.lock:" in on_failure
    assert "with st.rate_lock:" in _method_source("_rate_gate")


def test_positive_control_cite_regex_fires_on_the_old_shapes() -> None:
    for old in ("(client.py:500-504), 4xx/5xx", "Fixed: client.py\n       :391-410 now",
                "(:506-517), URLError", "on `_HostState` (:182,\n       :190) plus",
                "`rate_lock` (:182, :186, :445).", "client.py\n        :513-515 treats"):
        assert _POSITION_CITE.search(old), old
    for fine in ("`HttpClient._check_breaker` (lib/http/client.py)",
                 "the `finally: if not settled` at the end", "port :8888 serves",
                 "pass :param x"):
        assert not _POSITION_CITE.search(fine), fine


def test_target_is_ascii_and_lf() -> None:
    raw = _TARGET.read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
