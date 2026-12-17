"""S144-P-1042: tests/test_handler_trust_boundary_hygiene.py names its producers by symbol.

Slice 26 of the S144-P-998 series (position cites in test files).

The request-log / body-framing test located the code it pins by
``dashboard/server.py:35``, ``_handler.py:114``, ``_handler.py:533`` (three times),
``_handler.py:551-553`` and ``dashboard/_handler.py:675``. Measured against HEAD every
one had drifted (the token read in ``Handler.do_POST`` is now near line 745, the
supervisor proxy method starts near 526, the CORS read sits in
``_cors_allowed_origin``). Each cite names its symbol.

This guard pins the repair:

  1. no ``name.ext:NNN``, bare ``:NNN`` or ``line N`` position cite in the file (a
     regex positive control proves the patterns still match the old shapes and still
     ignore ports);
  2. the replacement prose is present;
  3. every symbol the prose names still resolves, read from the AST of the real
     source (never a text search a comment could satisfy), and the two names the
     prose attaches to ``Handler.do_POST`` (the ``dash_token`` local and the
     ``surrogatepass`` encode) are really in that function's AST;
  4. the file is ASCII and LF and still parses.

Tier-1, read-only.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "tests" / "test_handler_trust_boundary_hygiene.py"

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json|ps1):\d+")
# A bare ``(:660`` / `` :20-25`` / ``):24-177`` position; a port is not one.
_BARE_CITE = re.compile(r"[\s()]:(?!(?:2999|8\d{3})\b)\d{2,4}(?:-\d+)?\b")
_LINE_CITE = re.compile(r"\bline[- ]\d+\b")

_REPLACEMENT_PROSE = (
    "(``HOST`` in ``dashboard/server.py``)",
    "``_cors_allowed_origin`` for the CORS allow-list",
    "``Handler.do_POST`` for the token",
    "(``Handler._proxy_to_supervisor``)",
    "the ``surrogatepass`` encode in `Handler.do_POST`",
    "READS it (``dash_token``)",
    "the ``dash_token`` read the gate is skipped entirely",
    "the ``dash_token`` read in Handler.do_POST",
)

# (file, qualname): a function, method or module-level name the prose names.
_SYMBOLS = (
    ("dashboard/server.py", "HOST"),
    ("dashboard/_handler.py", "_cors_allowed_origin"),
    ("dashboard/_handler.py", "Handler"),
    ("dashboard/_handler.py", "Handler.do_POST"),
    ("dashboard/_handler.py", "Handler._proxy_to_supervisor"),
)

_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _text(path: Path) -> str:
    return path.read_bytes().decode("ascii")


def _binds(node: ast.AST, name: str) -> bool:
    if isinstance(node, (*_FUNCS, ast.ClassDef)):
        return node.name == name
    if isinstance(node, ast.AnnAssign):
        return isinstance(node.target, ast.Name) and node.target.id == name
    if isinstance(node, ast.Assign):
        return any(isinstance(t, ast.Name) and t.id == name for t in node.targets)
    return False


def _body_of(rel: str, qualname: str, root: Path = ROOT):
    """Return (the node list that binds the leaf, the leaf name) or (None, leaf)."""
    tree = ast.parse((root / rel).read_text(encoding="utf-8"))
    body = tree.body
    *owners, leaf = qualname.split(".")
    for owner in owners:
        scope = [n for n in body if isinstance(n, ast.ClassDef) and n.name == owner]
        if not scope:
            return None, leaf
        body = scope[0].body
    return body, leaf


def _resolves(rel: str, qualname: str, root: Path = ROOT) -> bool:
    body, leaf = _body_of(rel, qualname, root)
    return body is not None and any(_binds(n, leaf) for n in body)


def _function_node(rel: str, qualname: str) -> ast.AST:
    body, leaf = _body_of(rel, qualname)
    assert body is not None, qualname
    return next(n for n in body if isinstance(n, _FUNCS) and n.name == leaf)


def _flat(text: str) -> str:
    """Fold whitespace so prose may wrap across docstring lines."""
    return re.sub(r"\s+", " ", text)


def _cites(text: str) -> list[str]:
    return (_POSITION_CITE.findall(text) + _BARE_CITE.findall(text)
            + _LINE_CITE.findall(text))


def test_target_carries_no_position_cite():
    found = _cites(_text(TARGET))
    assert not found, f"position cites came back in {TARGET.name}: {found}"


def test_position_cite_patterns_match_the_old_shapes():
    """Positive control: the patterns must catch every shape that was there."""
    for old in (
        "ThreadingHTTPServer (``dashboard/server.py:35``),",
        "(``_handler.py:114`` for the CORS allow-list and",
        "``_handler.py:533`` for the token), so overlaying",
        "# (dashboard/_handler.py:675), so no module-global name",
        "This test guards `_handler.py:551-553`.",
        "the token read at _handler.py:533: {status!r}",
        "the writer (:336-337) caches",
        "see the schedule at line 164 of the reader",
    ):
        assert _cites(old), old
    for fine in ("the :8889 relay", "whenever :2999 is down",
                 "real GETs to :8889/latest-lcu", "x.py::test", "02:54 to 20:44",
                 "INTERVAL = 1.0s", "a :8860 restart"):
        assert not _cites(fine), fine


def test_replacement_prose_present():
    flat = _flat(_text(TARGET))
    missing = [s for s in _REPLACEMENT_PROSE if _flat(s) not in flat]
    assert not missing, f"replacement prose lost in {TARGET.name}: {missing}"


def test_every_named_symbol_resolves_in_its_file():
    bad = [(r, n) for r, n in _SYMBOLS if not _resolves(r, n)]
    assert not bad, f"symbols the target names no longer resolve: {bad}"


def test_every_symbol_is_actually_named_by_the_target():
    """The table must not list a name the target does not name (no dead rows)."""
    text = _text(TARGET)
    unnamed = [n for _r, n in _SYMBOLS if n.rsplit(".", 1)[-1] not in text]
    assert not unnamed, f"table rows the target never names: {unnamed}"


def test_do_post_really_holds_the_token_read_and_surrogatepass_encode():
    """The prose pins two things to ``Handler.do_POST``; read them from its AST."""
    fn = _function_node("dashboard/_handler.py", "Handler.do_POST")
    names = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name)}
    consts = {n.value for n in ast.walk(fn)
              if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert "dash_token" in names
    assert "RC_DASH_TOKEN" in consts
    assert "surrogatepass" in consts


def test_proxy_method_really_imports_urllib_request_inside_itself():
    """The prose says the proxy imports urllib.request INSIDE the method."""
    fn = _function_node("dashboard/_handler.py", "Handler._proxy_to_supervisor")
    mods = {a.name for n in ast.walk(fn) if isinstance(n, ast.Import) for a in n.names}
    assert "urllib.request" in mods


def test_symbol_resolver_rejects_a_missing_name():
    """Positive control: the resolver is not vacuously true."""
    assert _resolves("dashboard/_handler.py", "Handler.do_POST")
    assert _resolves("dashboard/server.py", "HOST")
    assert not _resolves("dashboard/_handler.py", "no_such_fn")
    assert not _resolves("dashboard/_handler.py", "NoSuchClass.do_POST")
    assert not _resolves("dashboard/_handler.py", "Handler.no_such")


def test_target_is_ascii_lf_and_parses():
    raw = TARGET.read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    ast.parse(raw.decode("ascii"))
