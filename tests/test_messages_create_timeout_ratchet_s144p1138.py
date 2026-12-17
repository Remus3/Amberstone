"""S144-P-1138 - every production ``messages.create`` / ``messages.stream`` names a timeout.

The Anthropic SDK's default request timeout is 600 s, and no ``anthropic.Anthropic(...)``
construction in this repo passes a client-level one (RM-314 measured all of them; the base-URL
pin in tests/test_anthropic_base_url_pin.py enumerates them), so the per-call ``timeout=`` is
the only bound a coach, vision or analysis call has. RM-314 (tests/test_vision_request_timeout_rm314.py)
pins the four vision-path sites it fixed and sweeps only its own files; RM-302
(tests/test_tft_live_analysis_rm302_timeout.py) sweeps tft/tft_live_analysis.py. Nothing read
the rest of the tree, so a new untimed call in any other module passed every test.

Measured 2026-12-14 over every tracked ``.py`` outside test code (AST, not grep): 18
``messages.create`` calls in 14 files, every one passing ``timeout=``, no ``messages.stream``
call, no ``with_options`` call, and exactly one read of ``<x>.messages.create`` as a value -
``core.anthropic_client.tracked_anthropic`` keeps the SDK method as ``original_create`` and its
wrapper forwards the caller's own keywords to it, so the caller's ``timeout=`` still reaches
the SDK. That one read is pinned by function name and read count below; any other value read
(an alias such as ``create = client.messages.create``, called later with no visible keywords) is
reported, since the guard cannot follow it. The offender list is empty on purpose: a new unbounded call fails.

A call is bounded when it passes ``timeout=`` with any value but a literal ``None`` or a
``NOT_GIVEN`` sentinel, splats ``**kwargs`` (the timeout may ride in it - the guard cannot see
inside, so it does not guess), or is reached through ``<x>.with_options(timeout=...)`` on its
receiver chain. Test code (any ``tests`` directory, ``test_*.py``, ``conftest.py``) calls fake
clients and is out of scope, as are the vendored ``oss/`` and ``ops/fleet_kit/`` trees.

Known limit: ``getattr(client.messages, "create")`` and a client built by a factory outside
the tree are not followed; none exists in the tree at the measurement above.
"""
from __future__ import annotations

import ast
from collections import Counter

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

_METHODS = frozenset({"create", "stream"})
_SKIP_PREFIXES = ("oss/", "ops/fleet_kit/")

# (relpath, enclosing function) -> (value reads allowed there, why that is safe). The count
# keeps a second alias in the same function from riding on the first one's row.
_VALUE_READS = {
    ("core/anthropic_client.py", "tracked_anthropic"): (
        1, "keeps the SDK method as original_create; wrapped_create forwards the caller's keywords"),
}


def _is_test_code(rel: str) -> bool:
    parts = rel.split("/")
    return "tests" in parts[:-1] or parts[-1].startswith("test_") or parts[-1] == "conftest.py"


def _is_messages_method(node: ast.AST) -> bool:
    """``<x>.messages.create`` / ``<x>.messages.stream`` as an attribute node."""
    return (isinstance(node, ast.Attribute) and node.attr in _METHODS
            and isinstance(node.value, ast.Attribute) and node.value.attr == "messages")


def _unbounded_value(value: ast.expr) -> bool:
    if isinstance(value, ast.Constant) and value.value is None:
        return True
    if isinstance(value, ast.Name) and value.id == "NOT_GIVEN":
        return True
    return isinstance(value, ast.Attribute) and value.attr == "NOT_GIVEN"


def _bounded_keywords(call: ast.Call) -> bool | None:
    """True / False when ``call`` settles the timeout, None when it names none."""
    if any(k.arg is None for k in call.keywords):
        return True
    explicit = [k for k in call.keywords if k.arg == "timeout"]
    if explicit:
        return not _unbounded_value(explicit[0].value)
    return None


def _receiver_bounded(attr: ast.Attribute) -> bool:
    """A ``with_options(timeout=...)`` call somewhere on the receiver chain."""
    node: ast.AST = attr.value
    while isinstance(node, (ast.Attribute, ast.Call)):
        if isinstance(node, ast.Call):
            if (isinstance(node.func, ast.Attribute) and node.func.attr == "with_options"
                    and _bounded_keywords(node)):
                return True
            node = node.func
        else:
            node = node.value
    return False


def _enclosing(tree: ast.AST) -> dict[int, str]:
    """id(node) -> name of the innermost enclosing def ("" at module level)."""
    out: dict[int, str] = {}

    def visit(node: ast.AST, owner: str) -> None:
        for child in ast.iter_child_nodes(node):
            name = owner
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = child.name
            out[id(child)] = name
            visit(child, name)

    visit(tree, "")
    return out


def scan(source: str) -> tuple[list[tuple[int, str]], list[tuple[int, str]], int]:
    """(unbounded calls, value reads as (line, enclosing def), call count) in ``source``."""
    tree = ast.parse(source)
    owner = _enclosing(tree)
    called: set[int] = set()
    unbounded: list[tuple[int, str]] = []
    calls = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _is_messages_method(node.func):
            called.add(id(node.func))
            calls += 1
            if _bounded_keywords(node) or _receiver_bounded(node.func):
                continue
            unbounded.append((node.lineno, f"messages.{node.func.attr}"))
    reads = sorted((node.lineno, owner.get(id(node), ""))
                   for node in ast.walk(tree)
                   if _is_messages_method(node) and id(node) not in called
                   and isinstance(node.ctx, ast.Load))
    return sorted(unbounded), reads, calls


def test_every_production_messages_call_names_a_timeout():
    offenders: list[str] = []
    reads: list[str] = []
    seen_reads: Counter[tuple[str, str]] = Counter()
    calls = 0
    files_with_calls = 0
    for path in repo_files(REPO_ROOT, ("*.py",)):
        rel = relative_posix(path)
        if rel.startswith(_SKIP_PREFIXES) or _is_test_code(rel):
            continue
        source = path.read_text(encoding="utf-8")
        if "messages" not in source:
            continue
        hits, value_reads, n = scan(source)
        calls += n
        files_with_calls += bool(n)
        offenders.extend(f"{rel}:{line} {what}" for line, what in hits)
        for line, fn in value_reads:
            if (rel, fn) in _VALUE_READS:
                seen_reads[(rel, fn)] += 1
            else:
                reads.append(f"{rel}:{line} in {fn or '<module>'}")
    assert calls >= 15, f"enumeration collapsed: {calls} calls in {files_with_calls} files"
    assert files_with_calls >= 8, f"enumeration collapsed: {calls} calls in {files_with_calls} files"
    assert not offenders, (
        "messages call with no timeout (the SDK default is 600 s); add timeout=...:\n  "
        + "\n  ".join(offenders))
    assert not reads, (
        "<x>.messages.create read as a value: the guard cannot see the call it reaches; "
        "call it directly with timeout=..., or name the site in _VALUE_READS with why:\n  "
        + "\n  ".join(reads))
    allowed = {key: count for key, (count, _why) in _VALUE_READS.items()}
    assert dict(seen_reads) == allowed, (
        "value reads in an allowlisted function differ from its _VALUE_READS count "
        f"(a new alias, or a stale row): seen {dict(seen_reads)}, allowed {allowed}")


def test_scanner_flags_the_unbounded_forms_and_passes_the_bounded_ones():
    unbounded, _reads, calls = scan(
        "c.messages.create(model='m', max_tokens=1, messages=[])\n"
        "self._client.messages.create(model='m', timeout=None)\n"
        "c.beta.messages.create(model='m')\n"
        "c.messages.stream(model='m')\n"
        "c.messages.create(model='m', timeout=NOT_GIVEN)\n"
        "c.messages.create(model='m', timeout=anthropic.NOT_GIVEN)\n"
        "c.with_options(max_retries=1).messages.create(model='m')\n"
        "c.with_options(timeout=None).messages.create(model='m')\n"
    )
    assert [line for line, _ in unbounded] == [1, 2, 3, 4, 5, 6, 7, 8]
    assert calls == 8
    unbounded, reads, calls = scan(
        "c.messages.create(model='m', timeout=20)\n"
        "c.messages.create(model='m', timeout=_MODEL_TIMEOUT_S)\n"
        "c.messages.stream(model='m', timeout=httpx.Timeout(5.0))\n"
        "c.messages.create(**kw)\n"
        "c.with_options(timeout=9).messages.create(model='m')\n"
        "c.messages.count_tokens(model='m')\n"     # not a generation call
        "c.completions.create(model='m')\n"        # not the messages API
        "fake.messages.create.return_value = 1\n"  # a mock attribute, not a call
    )
    assert unbounded == []
    assert calls == 5
    assert reads == [(8, "")]


def test_scanner_reports_value_reads_with_their_enclosing_def():
    _unbounded, reads, calls = scan(
        "def tracked_anthropic(client):\n"
        "    original_create = client.messages.create\n"
        "    client.messages.create = original_create\n"
        "    return client\n"
        "create = c.messages.stream\n"
    )
    assert calls == 0
    assert reads == [(2, "tracked_anthropic"), (5, "")]


def test_test_code_is_recognised():
    assert _is_test_code("tests/test_x.py")
    assert _is_test_code("agents/daemon_slayer/tests/helpers.py")
    assert _is_test_code("agents/agent3_testing/suite/test_warm_session.py")
    assert _is_test_code("tools/conftest.py")
    assert not _is_test_code("coaches/aram_coach.py")
    assert not _is_test_code("agents/agent3_testing/suite/runner.py")
    assert not _is_test_code("tests.py")
