"""MAIN ORDER 2026-10-26 0300 (U5) item 1: every wall-clock UPPER bound in an
assertion under tests/ goes through the kit's ``fleet_test_guard.budget()``.

Why: a raw ``assert elapsed < 2.0`` is written for an idle box. While other
trees' suites hold suite-gate slots the same code runs slower and the bound
reds with no defect (kit v16 KIT-16). ``budget(seconds)`` multiplies the
idle-box seconds by the live slot-holder count, so the bound widens only
while the box is shared. Lower bounds stay raw: a slow box never makes a
real lower bound fail.

What the scan flags (AST, every ``*.py`` under tests/): inside an ``assert``
statement or a ``self.assertLess`` / ``assertLessEqual`` /
``assertGreater`` / ``assertGreaterEqual`` / ``assertTrue`` call, a
comparison whose SMALLER side is a timing value and whose LARGER side
holds no ``budget(...)`` call (directly, or through a name assigned from
one in the same file). A timing value is a clock difference
(``time.monotonic() / perf_counter() / time.time() - x``), a name or key
spelled with ``elapsed`` or ``waited``, or a name assigned from a clock difference in the
same function. A bare clock read compared with a deadline counts when the
deadline name was assigned from a clock read plus seconds with no budget().

Not flagged on purpose: ``while`` / ``if`` waits (they are polls, not
assertions), timestamps compared with timestamps (``t0 <= ts <= t1``),
``abs(x - y) < eps`` value checks, and an assertion on a VIRTUAL clock that
carries ``# timing-budget: exempt (<reason>)`` on one of its lines.

Where the unfixed code takes a finite time a widened bound would admit, the
bound is capped below it, ``min(fleet_test_guard.budget(x), cap)``, so the
test keeps telling fixed from broken on a loaded box.

Read-back for MAIN: this test green = no raw elapsed / perf_counter /
monotonic upper bound left in tests/ outside budget(). The non-vacuity tests
below prove the detector still fires on each shape it claims.

Two more scans sit below: wait-for-worker bounds inside an assertion (FLEET-9,
held at zero) and timed waits on a process, which raise with no assertion
around them (RM-2085, a per-file ratchet: the pinned ones are still raw).
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent

_CLOCK_ATTRS = {"monotonic", "perf_counter", "monotonic_ns", "perf_counter_ns"}
_TIME_ATTRS = {"time", "time_ns"}


def _is_clock_call(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call) or node.args or node.keywords:
        return False
    f = node.func
    if isinstance(f, ast.Attribute):
        if f.attr in _CLOCK_ATTRS:
            return True
        return (f.attr in _TIME_ATTRS and isinstance(f.value, ast.Name)
                and f.value.id in {"time", "_time"})
    return isinstance(f, ast.Name) and f.id in _CLOCK_ATTRS


def _is_constant_expr(node: ast.AST) -> bool:
    return all(isinstance(n, (ast.Constant, ast.BinOp, ast.UnaryOp, ast.operator,
                              ast.unaryop)) for n in ast.walk(node))


def _is_clock_diff(node: ast.AST) -> bool:
    """`clock() - start`; `time.time() - 3600` is a past TIMESTAMP, not a span."""
    return (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Sub)
            and _is_clock_call(node.left) and not _is_constant_expr(node.right))


def _has_budget(node: ast.AST, budget_names: set) -> bool:
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call):
            f = sub.func
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
            if name == "budget":
                return True
        if isinstance(sub, ast.Name) and sub.id in budget_names:
            return True
    return False


# Spellings of a measured span: `elapsed`, `fast_elapsed`, `result["elapsed_s"]`,
# `h.waited_s` (core.port_handoff's wait record).
_SPAN_WORDS = ("elapsed", "waited")


def _spells_span(text: str) -> bool:
    low = text.lower()
    return any(w in low for w in _SPAN_WORDS)


def _mentions_elapsed(node: ast.AST) -> bool:
    if isinstance(node, ast.Name):
        return _spells_span(node.id)
    if isinstance(node, ast.Attribute):
        return _spells_span(node.attr) or _mentions_elapsed(node.value)
    if isinstance(node, ast.Subscript):
        key = node.slice
        if isinstance(key, ast.Constant) and isinstance(key.value, str) and _spells_span(key.value):
            return True
        return _mentions_elapsed(node.value)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
            and node.func.attr == "get" and node.args:
        key = node.args[0]
        if isinstance(key, ast.Constant) and isinstance(key.value, str) \
                and _spells_span(key.value):
            return True
        # `elapsed.get("a", 99.0)`: the span word is on the mapping, not the key.
        return _mentions_elapsed(node.func.value)
    return False


def _assigned_names(scope: ast.AST, pred, top_only: bool = False) -> set:
    out = set()
    nodes = getattr(scope, "body", []) if top_only else ast.walk(scope)
    for sub in nodes:
        if isinstance(sub, (ast.Assign, ast.AnnAssign)) and sub.value is not None:
            targets = sub.targets if isinstance(sub, ast.Assign) else [sub.target]
            if pred(sub.value):
                out.update(t.id for t in targets if isinstance(t, ast.Name))
    return out


def _is_raw_deadline(value: ast.AST) -> bool:
    """`deadline = time.monotonic() + 5.0` (a clock read plus seconds)."""
    return (isinstance(value, ast.BinOp) and isinstance(value.op, ast.Add)
            and (_is_clock_call(value.left) or _is_clock_call(value.right)))


class _Scanner(ast.NodeVisitor):
    def __init__(self, tree: ast.AST):
        self.hits: list[int] = []
        self.budget_names = _assigned_names(tree, lambda v: _has_budget(v, set()))
        self.deadlines = _assigned_names(
            tree, lambda v: _is_raw_deadline(v) and not _has_budget(v, set()))
        self.scope_timing: list[set] = [_assigned_names(tree, _is_clock_diff, top_only=True)]

    def visit_FunctionDef(self, node):
        self.scope_timing.append(_assigned_names(node, _is_clock_diff))
        self.generic_visit(node)
        self.scope_timing.pop()

    # ast.NodeVisitor dispatches on the node class name, so the mixedCase attribute name is the API.
    visit_AsyncFunctionDef = visit_FunctionDef  # noqa: N815

    def _timing(self, node: ast.AST) -> bool:
        if _is_clock_diff(node) or _mentions_elapsed(node):
            return True
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Mult, ast.Div)):
            return self._timing(node.left) or self._timing(node.right)
        return isinstance(node, ast.Name) and node.id in self.scope_timing[-1]

    def _upper(self, small: ast.AST, big: ast.AST) -> bool:
        if _has_budget(big, self.budget_names):
            return False
        if self._timing(small):
            return True
        return (_is_clock_call(small) and isinstance(big, ast.Name)
                and big.id in self.deadlines)

    def _hit(self, stmt: ast.AST) -> None:
        self.hits.append((stmt.lineno, getattr(stmt, "end_lineno", None) or stmt.lineno))

    def _compare(self, node: ast.AST, stmt: ast.AST) -> None:
        for sub in ast.walk(node):
            if not isinstance(sub, ast.Compare):
                continue
            items = [sub.left, *sub.comparators]
            for (a, b), op in zip(zip(items, items[1:]), sub.ops):
                if ((isinstance(op, (ast.Lt, ast.LtE)) and self._upper(a, b))
                        or (isinstance(op, (ast.Gt, ast.GtE)) and self._upper(b, a))):
                    self._hit(stmt)

    def visit_Assert(self, node):
        self._compare(node.test, node)
        self.generic_visit(node)

    def visit_Call(self, node):
        f = node.func
        name = f.attr if isinstance(f, ast.Attribute) else ""
        if name in {"assertLess", "assertLessEqual"} and len(node.args) >= 2:
            if self._upper(node.args[0], node.args[1]):
                self._hit(node)
        elif name in {"assertGreater", "assertGreaterEqual"} and len(node.args) >= 2:
            if self._upper(node.args[1], node.args[0]):
                self._hit(node)
        elif name == "assertTrue" and node.args:
            self._compare(node.args[0], node)
        self.generic_visit(node)


# A bound on a VIRTUAL clock (a fake the test advances itself) is exact, and
# scaling it by box load would only weaken it. Such an assertion carries this
# pragma, with the reason in parentheses, on one of its own lines.
EXEMPT_PRAGMA = "# timing-budget: exempt ("


def raw_upper_bounds(source: str) -> list[int]:
    """Line numbers of raw wall-clock upper bounds in one module's source."""
    tree = ast.parse(source)
    scanner = _Scanner(tree)
    scanner.visit(tree)
    lines = source.splitlines()
    out = set()
    for start, end in scanner.hits:
        span = lines[start - 1:end]
        if not any(EXEMPT_PRAGMA in ln and not ln.rstrip().endswith("(") for ln in span):
            out.add(start)
    return sorted(out)


def _test_files() -> list[Path]:
    return sorted(p for p in TESTS_DIR.rglob("*.py") if "__pycache__" not in p.parts)


# Every shape the scan flags needs one of these spellings in the file, so a
# file without any is skipped unparsed (the AST pass is the cost of this test).
_TRIGGER = re.compile(r"elapsed|waited|monotonic|perf_counter|time\(", re.IGNORECASE)


def test_no_raw_wall_clock_upper_bound_left_in_tests():
    files = _test_files()
    assert len(files) > 500, f"scan reached only {len(files)} files under tests/"
    offenders = []
    parsed = 0
    for path in files:
        src = path.read_text(encoding="utf-8")
        if not _TRIGGER.search(src):
            continue
        parsed += 1
        for line in raw_upper_bounds(src):
            offenders.append(f"{path.relative_to(TESTS_DIR).as_posix()}:{line}")
    assert parsed > 50, f"only {parsed} files carried a timing spelling - trigger broken?"
    assert not offenders, (
        "raw wall-clock upper bound(s) - wrap the idle-box seconds as "
        "`elapsed < fleet_test_guard.budget(<seconds>)` (tests/_timing_budget.py): "
        + ", ".join(offenders))


# ---------------------------------------------------------------- non-vacuity

_FLAGGED = {
    "elapsed_name": "def t():\n    assert elapsed < 2.0\n",
    "clock_diff_inline": "import time\ndef t():\n    assert time.monotonic() - t0 < 1.0\n",
    "perf_counter": "import time\ndef t():\n    assert time.perf_counter() - t0 < 1.0\n",
    "wall_time": "import time\ndef t():\n    assert time.time() - t0 < 45\n",
    "chained_lower_kept_upper_flagged": "def t():\n    assert 0.5 <= elapsed < 3.5\n",
    "assert_less": "def t(self):\n    self.assertLess(elapsed, 3.0)\n",
    "assert_less_get": "def t(self):\n    self.assertLess(r.get('elapsed_s', 1e9), 3.0)\n",
    "get_on_elapsed_mapping": "def t(self):\n    self.assertLess(elapsed.get('a', 99.0), 1.0)\n",
    "subscript_key": "def t():\n    assert result['elapsed'] < 1.0\n",
    "assigned_diff": "import time\ndef t():\n    dt = time.monotonic() - t0\n    assert dt < 1.0\n",
    "reversed_gt": "def t():\n    assert 2.0 > elapsed\n",
    "assert_greater": "def t(self):\n    self.assertGreater(2.0, elapsed)\n",
    "assert_true": "def t(self):\n    self.assertTrue(elapsed < 2.0)\n",
    "raw_deadline": ("import time\ndef t():\n    deadline = time.monotonic() + 5.0\n"
                     "    assert time.monotonic() < deadline\n"),
    "constant_bound": "def t():\n    assert elapsed < _HOOK_BUDGET_S\n",
    "ms_scaled": "import time\ndef t():\n    assert (time.perf_counter() - t0) * 1000 < 50\n",
    "pragma_without_reason": "def t():\n    assert elapsed < 2.0  # timing-budget: exempt (\n",
    "plain_variable_named_budget": "def t():\n    budget = 2.0\n    assert elapsed < budget\n",
    "waited_attribute": "def t():\n    assert 0.3 <= h.waited_s < 5.0\n",
}

_CLEAN = {
    "budget_inline": "def t():\n    assert elapsed < fleet_test_guard.budget(2.0)\n",
    "budget_bare": "def t():\n    assert elapsed < budget(2.0)\n",
    "budget_chained": "def t():\n    assert 0.5 <= elapsed < fleet_test_guard.budget(3.5)\n",
    "budget_name": ("def t():\n    limit = fleet_test_guard.budget(2.0)\n"
                    "    assert elapsed < limit\n"),
    "budget_deadline": ("import time\ndef t():\n"
                        "    deadline = time.monotonic() + fleet_test_guard.budget(5.0)\n"
                        "    assert time.monotonic() < deadline\n"),
    "lower_bound_only": "def t():\n    assert elapsed >= 0.5\n",
    "poll_loop": ("import time\ndef t():\n    while time.monotonic() - t0 < 5.0:\n"
                  "        pass\n"),
    "if_branch": "def t():\n    if elapsed < 2.0:\n        pass\n",
    "timestamp_window": "def t():\n    assert t0 <= got['ingested_at'] <= t1\n",
    "abs_value_check": "def t():\n    assert abs(inf['elapsed_s'] - 120.0) < 0.01\n",
    "past_timestamp": "import time\ndef t():\n    assert started < time.time() + 1.0\n",
    "assert_less_budget": "def t(self):\n    self.assertLess(elapsed, budget(3.0))\n",
    "past_timestamp_name": ("import time\ndef t():\n    old = time.time() - 3600\n"
                            "    assert old < newest\n"),
    "capped_budget": ("def t():\n    assert elapsed < min(fleet_test_guard.budget(0.9), 0.95)\n"),
    "virtual_clock_pragma": ("def t(self):\n    self.assertLess(\n"
                             "        elapsed, LIMIT)  # timing-budget: exempt (virtual clock)\n"),
}


def test_detector_fires_on_every_claimed_shape():
    missed = [name for name, src in _FLAGGED.items() if not raw_upper_bounds(src)]
    assert not missed, f"detector blind to: {missed}"
    untriggered = [name for name, src in _FLAGGED.items() if not _TRIGGER.search(src)]
    assert not untriggered, f"the file pre-filter would skip: {untriggered}"


def test_detector_passes_budget_forms_and_non_bounds():
    wrong = {name: raw_upper_bounds(src) for name, src in _CLEAN.items()
             if raw_upper_bounds(src)}
    assert not wrong, f"false positives: {wrong}"


def test_timing_budget_helper_is_the_kit_budget():
    from tests import _timing_budget

    assert _timing_budget.fleet_test_guard.budget.__module__ == "fleet_test_guard"
    assert _timing_budget.fleet_test_guard.budget(2.0) >= 2.0


# ------------------------------------------------- wait-for-worker bounds (FLEET-9)
#
# The same idle-box bound spelled without a clock: `assert ev.wait(5)`,
# `assertTrue(lock.acquire(timeout=5))`, and `t.join(5)` read back by a
# not-alive assertion. A negated wait and a join read back by `assert
# t.is_alive()` stay raw on purpose: those are lower bounds.


def _is_seconds(node: ast.AST | None) -> bool:
    if isinstance(node, ast.Constant):
        return isinstance(node.value, (int, float)) and not isinstance(node.value, bool)
    return isinstance(node, ast.Name) and node.id.isupper()


def _timeout_of(call: ast.Call) -> ast.AST | None:
    for kw in call.keywords:
        if kw.arg == "timeout":
            return kw.value
    position = 1 if call.func.attr in {"acquire", "communicate"} else 0
    return call.args[position] if len(call.args) > position else None


def _has_raw_wait(expr: ast.AST) -> bool:
    if isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.Not):
        return False
    return any(isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute)
               and sub.func.attr in {"wait", "acquire"} and _is_seconds(_timeout_of(sub))
               for sub in ast.walk(expr))


def _is_named_call(stmt: ast.stmt, attr: str) -> bool:
    return (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call)
            and isinstance(stmt.value.func, ast.Attribute)
            and stmt.value.func.attr == attr)


def _reads_back_not_alive(stmt: ast.stmt) -> bool:
    if isinstance(stmt, ast.Assert):
        negated = (sub.operand for sub in ast.walk(stmt.test)
                   if isinstance(sub, ast.UnaryOp) and isinstance(sub.op, ast.Not))
    elif _is_named_call(stmt, "assertFalse"):
        negated = iter(stmt.value.args[:1])
    else:
        return False
    return any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
               and n.func.attr == "is_alive" for n in negated)


def raw_wait_bounds(source: str) -> list[int]:
    """Line numbers of raw wait-for-worker upper bounds in one module's source."""
    hits = set()
    for scope in ast.walk(ast.parse(source)):
        body = getattr(scope, "body", None)
        if not isinstance(body, list):
            continue
        for i, stmt in enumerate(body):
            if (
                (isinstance(stmt, ast.Assert) and _has_raw_wait(stmt.test))
                or (_is_named_call(stmt, "assertTrue") and stmt.value.args
                    and _has_raw_wait(stmt.value.args[0]))
                or (_is_named_call(stmt, "join") and _is_seconds(_timeout_of(stmt.value))
                    and any(_reads_back_not_alive(s) for s in body[i + 1:i + 3]))
            ):
                hits.add(stmt.lineno)
    return sorted(hits)


def test_no_raw_wait_for_worker_bound_left_in_tests():
    offenders = []
    parsed = 0
    for path in _test_files():
        src = path.read_text(encoding="utf-8")
        if not re.search(r"\.(wait|acquire|join)\(", src):
            continue
        parsed += 1
        offenders += [f"{path.relative_to(TESTS_DIR).as_posix()}:{line}"
                      for line in raw_wait_bounds(src)]
    assert parsed > 50, f"only {parsed} files carried a wait spelling - trigger broken?"
    assert not offenders, (
        "raw wait-for-worker bound(s) - wrap the idle-box seconds as "
        "`ev.wait(fleet_test_guard.budget(<seconds>))`: " + ", ".join(offenders))


_WAIT_FLAGGED = {
    "assert_wait": "def t():\n    assert ev.wait(5)\n",
    "assert_wait_kw": "def t():\n    assert ev.wait(timeout=5.0), 'never'\n",
    "assert_wait_const": "def t():\n    assert ev.wait(_HOLD_S)\n",
    "assert_true_wait": "def t(self):\n    self.assertTrue(ev.wait(5))\n",
    "assert_acquire": "def t():\n    assert lock.acquire(timeout=10)\n",
    "process_wait": "def t():\n    assert host.wait(60) == 0\n",
    "join_assert_not": "def t():\n    th.join(5)\n    assert not th.is_alive()\n",
    "join_assert_false": ("def t(self):\n    th.join(timeout=2.0)\n"
                          "    self.assertFalse(th.is_alive())\n"),
    "join_pair": ("def t():\n    a.join(5)\n    b.join(5)\n"
                  "    assert not a.is_alive() and not b.is_alive()\n"),
}

_WAIT_CLEAN = {
    "budget_wait": "def t():\n    assert ev.wait(fleet_test_guard.budget(5))\n",
    "budget_join": ("def t():\n    th.join(fleet_test_guard.budget(5))\n"
                    "    assert not th.is_alive()\n"),
    "negated_wait": "def t():\n    assert not ev.wait(0.1)\n",
    "still_alive_join": "def t():\n    th.join(timeout=0.5)\n    assert th.is_alive()\n",
    "cleanup_join": "def t():\n    th.join(5)\n    assert out == 1\n",
    "unbounded_wait": "def t():\n    assert ev.wait()\n",
    "bare_wait": "def t():\n    ev.wait(5)\n",
    "nonblocking_acquire": "def t():\n    assert lock.acquire(False)\n",
}


def test_wait_detector_fires_on_every_claimed_shape():
    missed = [name for name, src in _WAIT_FLAGGED.items() if not raw_wait_bounds(src)]
    assert not missed, f"detector blind to: {missed}"


def test_wait_detector_passes_budget_forms_and_lower_bounds():
    wrong = {name: raw_wait_bounds(src) for name, src in _WAIT_CLEAN.items()
             if raw_wait_bounds(src)}
    assert not wrong, f"false positives: {wrong}"


# ------------------------------------------------- raising process waits (RM-2085)
#
# A bare `ev.wait(5)` is soft: an Event returns False and the test goes on. A timed
# `wait` / `communicate` on a process RAISES TimeoutExpired, so it is a hard bound
# with no assertion around it, in a `finally` too. It stays raw only where the
# timeout is absorbed: a handler or `suppress` for it that does not fail the test,
# or a `pytest.raises` that wants it (a lower bound).


# A wait needs a process to raise, so a file without one of these is skipped unparsed.
_PROCESS_TRIGGER = re.compile(r"popen|communicate\(|psutil\.Process", re.IGNORECASE)

# What absorbs subprocess's and psutil's TimeoutExpired. `psutil.Error` is left out: it
# absorbs psutil's own only, and the receiver's library is not tracked.
_TIMEOUT_CATCHERS = {"TimeoutExpired", "SubprocessError", "Exception", "BaseException"}

_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _last_name(node: ast.AST) -> str:
    return node.attr if isinstance(node, ast.Attribute) else getattr(node, "id", "")


def _target_names(target: ast.AST) -> list[ast.AST]:
    if isinstance(target, (ast.Tuple, ast.List)):
        return [n for elt in target.elts for n in _target_names(elt)]
    return [target] if isinstance(target, (ast.Name, ast.Attribute)) else []


class _ProcessNames:
    """Which names of one module can hold a process.

    A fixed point over assignments, loops, `with ... as`, `append`, the module's own
    helpers (returned, yielded, passed in). A name is tracked per function, an attribute
    by its own name across the file (`self.host` and `run.host` are one).
    """

    def __init__(self, tree: ast.AST):
        self.parent = {c: n for n in ast.walk(tree) for c in ast.iter_child_nodes(n)}
        self.functions = {n.name: n for n in ast.walk(tree) if isinstance(n, _FUNCTIONS)}
        self.held: set = set()
        nodes = list(ast.walk(tree))
        before = -1
        while len(self.held) != before:
            before = len(self.held)
            for node in nodes:
                self._learn(node)

    def scope(self, node: ast.AST) -> ast.AST | None:
        node = self.parent.get(node)
        while node is not None and not isinstance(node, (*_FUNCTIONS, ast.Lambda)):
            node = self.parent.get(node)
        return node

    def _key(self, node: ast.AST) -> tuple:
        return ("attr", node.attr) if isinstance(node, ast.Attribute) \
            else (self.scope(node), node.id)

    def _hold(self, target: ast.AST | None, value: ast.AST) -> None:
        if target is None:
            return
        if (isinstance(target, ast.Tuple) and isinstance(value, ast.Tuple)
                and len(target.elts) == len(value.elts)):
            for t, v in zip(target.elts, value.elts):
                self._hold(t, v)
        elif self.holds(value):
            self.held.update(self._key(n) for n in _target_names(target))

    def _learn(self, node: ast.AST) -> None:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                self._hold(target, node.value)
        elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
            self._hold(node.target, node.value)
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
            self._hold(node.target, node.iter)
        elif isinstance(node, ast.withitem):
            self._hold(node.optional_vars, node.context_expr)
        elif isinstance(node, (ast.Return, ast.Yield)) and node.value is not None:
            if self.holds(node.value):
                self.held.add(("makes", getattr(self.scope(node), "name", "")))
        elif isinstance(node, ast.Call):
            self._learn_call(node)

    def _learn_call(self, call: ast.Call) -> None:
        if _last_name(call.func) == "append" and call.args and self.holds(call.args[0]):
            self.held.update(self._key(n) for n in _target_names(call.func.value))
        helper = self.functions.get(_last_name(call.func))
        if helper is None:
            return
        params = [a.arg for a in (*helper.args.posonlyargs, *helper.args.args)]
        if isinstance(call.func, ast.Attribute) and params[:1] == ["self"]:
            params = params[1:]
        passed = [*zip(params, call.args), *((k.arg, k.value) for k in call.keywords)]
        self.held.update((helper, name) for name, value in passed if self.holds(value))

    def holds(self, node: ast.AST) -> bool:
        if isinstance(node, ast.Call):
            name = _last_name(node.func)
            return (name.lower().endswith("popen") or ("makes", name) in self.held
                    or ast.unparse(node.func) == "psutil.Process")
        if isinstance(node, ast.Attribute):
            return ("attr", node.attr) in self.held
        if isinstance(node, ast.Name):
            scope = self.scope(node)
            while scope is not None and (scope, node.id) not in self.held:
                scope = self.scope(scope)
            return (scope, node.id) in self.held
        if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
            return any(self.holds(e) for e in node.elts)
        if isinstance(node, (ast.ListComp, ast.GeneratorExp, ast.SetComp)):
            return self.holds(node.elt)
        if isinstance(node, ast.IfExp):
            return self.holds(node.body) or self.holds(node.orelse)
        return isinstance(node, ast.Subscript) and self.holds(node.value)


def _names_timeout(node: ast.AST | None) -> bool:
    if isinstance(node, ast.Tuple):
        return any(_names_timeout(e) for e in node.elts)
    return node is None or _last_name(node) in _TIMEOUT_CATCHERS


def _fails_the_test(handler: ast.ExceptHandler) -> bool:
    return any(isinstance(n, (ast.Raise, ast.Assert))
               or (isinstance(n, ast.Call) and _last_name(n.func) == "fail")
               for stmt in handler.body for n in ast.walk(stmt))


def _absorbs(block: ast.AST, child: ast.AST) -> bool:
    """True when BLOCK swallows, or wants, a TimeoutExpired raised in CHILD."""
    if isinstance(block, ast.Try) and child in block.body:
        return any(_names_timeout(h.type) and not _fails_the_test(h) for h in block.handlers)
    if isinstance(block, (ast.With, ast.AsyncWith)) and child in block.body:
        calls = [i.context_expr for i in block.items if isinstance(i.context_expr, ast.Call)]
        return any(_last_name(c.func) in {"suppress", "raises", "assertRaises"} and c.args
                   and any(_names_timeout(a) for a in c.args) for c in calls)
    return False


def raw_process_waits(source: str) -> list[int]:
    """Line numbers of raw timed process waits whose TimeoutExpired would escape."""
    tree = ast.parse(source)
    names = _ProcessNames(tree)
    hits = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr in {"wait", "communicate"} and _is_seconds(_timeout_of(node))):
            continue
        if node.func.attr == "wait" and not names.holds(node.func.value):
            continue
        block, child = names.parent.get(node), node
        while block is not None and not isinstance(block, _FUNCTIONS) \
                and not _absorbs(block, child):
            block, child = names.parent.get(block), block
        if block is None or isinstance(block, _FUNCTIONS):
            hits.append(node.lineno)
    return sorted(hits)


# `subprocess.run(timeout=...)` is out of this scan on purpose (S144-Q-532). It raises
# the same way, but its job is to stop a hung child, and 570 of the 621 literal ones
# allow 60 s or more. They sit in over 500 test files, too many to pin one by one.
# Reverses if: one is measured timing out on a loaded box with nothing hung.

# Raw process waits left in tests/ per file (RM-2085). Lower a pin as its waits are
# wrapped; never raise one.
_RAW_PROCESS_WAITS: dict[str, int] = {
    "test_launcher_first_run.py": 2,
    "test_launcher_host_restart_pkg6b.py": 2,
    "test_launcher_service_host.py": 4,
    "test_launcher_update_hardening_pkg6b.py": 1,
    "test_loop_concurrency.py": 1,
}


def test_process_wait_ratchet():
    found = {}
    for path in _test_files():
        src = path.read_text(encoding="utf-8")
        if not _PROCESS_TRIGGER.search(src):
            continue
        lines = raw_process_waits(src)
        if lines:
            found[path.relative_to(TESTS_DIR).as_posix()] = lines
    grown = {f: lines for f, lines in found.items() if len(lines) > _RAW_PROCESS_WAITS.get(f, 0)}
    assert not grown, (
        "raw timed wait(s) on a process, which raise TimeoutExpired on a loaded box - wrap "
        f"the idle-box seconds as `proc.wait(fleet_test_guard.budget(<seconds>))`: {grown}")
    counts = {f: len(lines) for f, lines in found.items()}
    assert counts == _RAW_PROCESS_WAITS, "a pinned file has fewer raw waits now - lower its pin"


_P = "    p = subprocess.Popen(cmd)\n"

_PROCESS_FLAGGED = {
    "bare_wait": "def t():\n" + _P + "    p.wait(timeout=15)\n",
    "positional": "def t():\n" + _P + "    p.wait(15)\n",
    "constant_name": "def t():\n" + _P + "    p.wait(_EXIT_S)\n",
    "assigned": "def t():\n" + _P + "    rc = p.wait(15)\n",
    "bare_popen_name": "def t():\n    p = Popen(cmd)\n    p.wait(15)\n",
    "in_finally": "def t():\n" + _P + "    try:\n        go()\n    finally:\n        p.wait(15)\n",
    "communicate_any_receiver": "def t(x):\n    x.communicate(timeout=30)\n",
    "communicate_positional": "def t(x):\n    x.communicate(None, 30)\n",
    "psutil_process": "def t():\n    psutil.Process(pid).wait(10)\n",
    "with_popen": "def t():\n    with subprocess.Popen(cmd) as p:\n        p.wait(15)\n",
    "helper_return": ("def start():\n" + _P + "    return p, path\n"
                      "def t():\n    proc, path = start()\n    proc.wait(15)\n"),
    "helper_yield": ("def child():\n" + _P + "    yield p, line\n"
                     "def t():\n    with child() as (proc, line):\n        proc.wait(15)\n"),
    "helper_parameter": ("def reap(pid, proc):\n    proc.wait(15)\n"
                         "def t():\n" + _P + "    reap(1, p)\n"),
    "helper_keyword": ("def reap(*, proc):\n    proc.wait(15)\n"
                       "def t():\n" + _P + "    reap(proc=p)\n"),
    "attribute": ("class R:\n    def up(self):\n        self.host = subprocess.Popen(cmd)\n"
                  "def t():\n    run.host.wait(10)\n"),
    "loop_over_tuple": "def t():\n" + _P + "    for q in (p, other):\n        q.wait(10)\n",
    "loop_over_list": ("def t():\n    kids = [subprocess.Popen(c) for c in cmds]\n"
                       "    for k in kids:\n        k.wait(10)\n"),
    "appended": ("def t():\n    kids = []\n    kids.append(subprocess.Popen(cmd))\n"
                 "    for k in kids:\n        k.wait(10)\n"),
    "module_level_name": "P = subprocess.Popen(cmd)\ndef t():\n    P.wait(10)\n",
    "helper_method": ("class R:\n    def reap(self, proc):\n        proc.wait(15)\n"
                      "def t():\n" + _P + "    R().reap(p)\n"),
    "closure": "def t():\n" + _P + "    def end():\n        p.wait(15)\n    end()\n",
    "either_branch": "def t():\n    p = None if dry else subprocess.Popen(cmd)\n    p.wait(15)\n",
    "item_of_a_list": "def t():\n    kids = [subprocess.Popen(cmd)]\n    kids[0].wait(15)\n",
    "walrus": "def t():\n    if (p := subprocess.Popen(cmd)):\n        p.wait(15)\n",
    "annotated": "def t():\n    p: Any = subprocess.Popen(cmd)\n    p.wait(15)\n",
    "handler_for_another_error": ("def t():\n" + _P + "    try:\n        p.wait(5)\n"
                                  "    except OSError:\n        pass\n"),
    "handler_that_fails_the_test": ("def t():\n" + _P + "    try:\n        p.wait(5)\n"
                                    "    except subprocess.TimeoutExpired:\n"
                                    "        pytest.fail('slow')\n"),
    "wait_inside_the_handler": ("def t():\n" + _P + "    try:\n        go()\n"
                                "    except subprocess.TimeoutExpired:\n        p.wait(5)\n"),
}

_PROCESS_CLEAN = {
    "event_wait": "def t():\n    ev = threading.Event()\n    ev.wait(5)\n",
    "unknown_receiver": "def t(release):\n    release.wait(5)\n",
    "budget": "def t():\n" + _P + "    p.wait(timeout=fleet_test_guard.budget(15))\n",
    "unbounded": "def t():\n" + _P + "    p.wait()\n    p.communicate()\n",
    "communicate_input_only": "def t():\n" + _P + "    p.communicate(5)\n",
    "absorbed": ("def t():\n" + _P + "    try:\n        p.wait(5)\n"
                 "    except subprocess.TimeoutExpired:\n        p.kill()\n"),
    "absorbed_in_tuple": ("def t():\n" + _P + "    try:\n        p.wait(5)\n"
                          "    except (OSError, subprocess.TimeoutExpired):\n        pass\n"),
    "suppressed": ("def t():\n" + _P + "    with contextlib.suppress(subprocess.TimeoutExpired):\n"
                   "        p.wait(5)\n"),
    "timeout_wanted": ("def t():\n" + _P + "    with pytest.raises(subprocess.TimeoutExpired):\n"
                       "        p.wait(1)\n"),
    "timeout_wanted_unittest": ("def t(self):\n" + _P
                                + "    with self.assertRaises(subprocess.TimeoutExpired):\n"
                                "        p.wait(1)\n"),
    "paired_with_an_event": ("def t():\n    p, ev = subprocess.Popen(cmd), threading.Event()\n"
                             "    p.wait()\n    ev.wait(5)\n"),
    "same_name_in_another_function": ("def a():\n" + _P + "    p.wait()\n"
                                      "def b():\n    p = threading.Event()\n    p.wait(5)\n"),
}


def test_process_wait_detector_fires_on_every_claimed_shape():
    missed = [name for name, src in _PROCESS_FLAGGED.items() if len(raw_process_waits(src)) != 1]
    assert not missed, f"detector blind to: {missed}"
    skipped = [name for name, src in _PROCESS_FLAGGED.items() if not _PROCESS_TRIGGER.search(src)]
    assert not skipped, f"the file pre-filter would skip: {skipped}"


def test_process_wait_detector_passes_soft_and_budgeted_waits():
    wrong = {name: raw_process_waits(src) for name, src in _PROCESS_CLEAN.items()
             if raw_process_waits(src)}
    assert not wrong, f"false positives: {wrong}"
