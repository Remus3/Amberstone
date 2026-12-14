"""S144-P-437 - every production blocking wait with no timeout is a named, reasoned row.

``Thread.join()``, ``Future.result()``, a synchronous ``Event.wait()`` / ``Condition.wait()`` and a ``Queue.get()`` with
no timeout block their thread for as long as the other side takes: a hung child, a wedged worker or a lost wake-up
parks the caller for the rest of the process. The existing censuses cover the neighbours (S144-P-301 network
timeouts, S144-P-302 subprocess timeouts, S144-P-351 lock acquires, S144-P-357 sleeps under a lock) but not these.

Measured 2026-11-08 over every tracked production ``.py`` (AST; a call in a string, comment or docstring never counts):
every site is a named row in ``_ROWS`` below with the reason it cannot strand a request or the loop:
the daemon worker loops that park on their own queue or condition by design (``tft/rounds/store.py``,
``core/death_recap.py``, ``core/live_session_recorder.py``, ``vision_server/_pool.py``, ``core/focus_board_live.py``), the
foreground hotkey listener whose whole job is to block, and the ``Future.result()`` calls whose task is bounded by its
own timeouts or already complete.

Detector, a call is a site when it is none of: awaited, a ``wait`` passed to another call (``asyncio.wait_for(ev.wait(), t)``
hands a coroutine over, it does not block), or given any argument or ``timeout=`` keyword. Kinds: ``join`` (no arguments, so never ``str.join``), ``result``, ``wait``
(not awaited), and ``get`` only when the receiver's last name ends in ``q`` or ``queue`` (so ``cache.get()`` is ignored).
S144-P-1141 added ``communicate``: S144-P-347 counts any ``Popen.communicate(`` as a WAITED reap, so an untimed one passed
both censuses. Its first positional parameter is ``input``, so only ``timeout=``, a second positional argument or a
``**kwargs`` splat bounds it; awaited or handed to another call it is skipped like ``wait``.
The row key is ``(file, kind, receiver source)``; the set is exact, so a site that goes away must be dropped.

Out of scope: ``tests/`` and ``*/tests/``, the vendored ``ops/fleet_kit/`` and the ``agents/agent3_testing/suite/`` test
harness (its two untimed ``communicate()`` calls). Named blind spots: a wait reached through an alias or ``getattr``, and
``asyncio`` waits (an awaited wait is cancellable, which is why it is skipped).
"""
from __future__ import annotations

import ast

from tests._census_doc_counts import beyond_kept, local_counts, running_counts, stale_counts
from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

_SKIP_PREFIXES = ("tests/", "docs/", "ops/fleet_kit/", "agents/agent3_testing/suite/")

_ROWS = {
    ("core/death_recap.py", "get", "_queue"):
        "daemon worker loop: parks on its own queue between kill events by design",
    ("core/live_session_recorder.py", "get", "self._q"):
        "daemon recorder thread: parks on its own queue between samples by design",
    ("vision_server/_pool.py", "get", "self._queue"):
        "daemon pool worker: parks on its own queue between jobs by design",
    ("tft/rounds/store.py", "get", "self._q"):
        "daemon writer thread: parks on its own queue; a _STOP item ends it",
    ("tft/rounds/store.py", "wait", "self._run_gate"):
        "daemon writer thread: the gate is a pause switch the owner sets again on resume",
    ("core/focus_board_live.py", "wait", "_WORKER_COND"):
        "daemon worker: waits inside a with-block for a queued roster job or stop, the standard Condition loop",
    ("core/focus_board_live.py", "join", "thread"):
        "wait=True caller joins the daemon warm thread it just saw alive; the warm thread is the engine load itself",
    ("tools/keybind_listener.py", "wait", "keyboard"):
        "foreground hotkey listener: blocking until Ctrl+C is the program",
    ("dashboard/_state_builder.py", "result", "_lc_future"):
        "liveclient_summary is an in-process cache read (HOT-02, no I/O; "
        "test_liveclient_summary_does_no_blocking_io); any failure falls back inline",
    ("core/vision_tesseract.py", "result", "fut"):
        "as_completed loop: the future is already done",
    ("tools/ddragon_mirror_refresh.py", "result", "fut"):
        "as_completed loop: the future is already done",
    ("ops/loop/repo_review.py", "result", "fut"):
        "as_completed loop: the future is already done",
    ("tft/cv/ocr_fields.py", "result", "fut"):
        "each OCR task is a tesseract call with its own timeout, inside a with-scoped pool",
    ("core/lcu_events.py", "result", "read"):
        "an asyncio future read only after asyncio.wait reported it done",
    ("ops/loop/drain_waves_2_3.py", "result", "fut"):
        "each slice is a kit spawn with its own run timeout, inside a with-scoped pool",
}


def _last_name(node: ast.AST) -> str:
    if isinstance(node, ast.Attribute):
        return node.attr
    return getattr(node, "id", "")


def _scan(source: str) -> list[tuple[int, str, str]]:
    """``(lineno, kind, receiver source)`` per unbounded blocking wait."""
    tree = ast.parse(source)
    parents = {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    out: list[tuple[int, str, str]] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        kind = node.func.attr
        if kind == "communicate":
            # input comes first, timeout second; a ``**kw`` splat is trusted, as in S144-P-302.
            if len(node.args) >= 2 or any(k.arg in ("timeout", None) for k in node.keywords):
                continue
        elif kind not in {"join", "result", "wait", "get"} or node.args or node.keywords:
            continue
        parent = parents.get(node)
        if isinstance(parent, ast.Await) or (kind in ("wait", "communicate") and isinstance(parent, ast.Call)):
            continue
        recv = node.func.value
        if kind == "get" and not _last_name(recv).lower().endswith(("q", "queue")):
            continue
        out.append((node.lineno, kind, ast.unparse(recv)))
    return sorted(out)


def _production_files():
    return [p for p in repo_files(REPO_ROOT, ("*.py",))
            if not relative_posix(p).startswith(_SKIP_PREFIXES) and "/tests/" not in relative_posix(p)]


def test_every_unbounded_blocking_wait_is_a_named_row():
    files = _production_files()
    assert len(files) > 100, "the tracked-file walk returned almost nothing"
    found: dict[tuple[str, str, str], int] = {}
    for p in files:
        rel = relative_posix(p)
        try:
            sites = _scan(p.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, SyntaxError):
            continue
        for _lineno, kind, recv in sites:
            found[(rel, kind, recv)] = found.get((rel, kind, recv), 0) + 1
    assert len(found) >= 10, "the walk saw almost no wait, so an empty list proves nothing"
    new = sorted(set(found) - set(_ROWS))
    assert not new, (
        f"unbounded blocking wait with no timeout (pass timeout=, or name the row and its reason here): {new}")
    stale = sorted(set(_ROWS) - set(found))
    assert not stale, f"stale _ROWS entry (the wait is gone, drop it): {stale}"
    assert all(_ROWS.values()), "every row carries a reason"


def test_the_detector_flags_each_unbounded_shape():
    cases = {
        "t.join()\n": [(1, "join", "t")],
        "def f():\n    return self.fut.result()\n": [(2, "result", "self.fut")],
        "ev.wait()\n": [(1, "wait", "ev")],
        "item = self._q.get()\n": [(1, "get", "self._q")],
        "item = jobs_queue.get()\n": [(1, "get", "jobs_queue")],
        "import subprocess\nparts = x\n_cond.wait()\n": [(3, "wait", "_cond")],
    }
    for src, want in cases.items():
        assert _scan(src) == want, src


def test_the_detector_ignores_bounded_awaited_and_unrelated_shapes():
    clean = (
        "t.join(5)\n"
        "t.join(timeout=5)\n"
        "fut.result(timeout=1)\n"
        "ev.wait(0.5)\n"
        "q.get(timeout=1)\n"
        "q.get_nowait()\n"
        "''.join(parts)\n"
        "cache.get()\n"
        "async def f():\n"
        "    await ev.wait()\n"
        "    await asyncio.wait_for(ev.wait(), timeout=2)\n"
        "    f = asyncio.ensure_future(ev.wait())\n"
    )
    assert _scan(clean) == []


def test_the_detector_flags_an_untimed_communicate():
    """S144-P-1141: ``Popen.communicate()`` with no timeout blocks until the child exits and its pipes close.

    S144-P-347 accepts any ``.communicate(`` as a WAITED reap, and this census had no ``communicate`` kind, so an
    untimed one in production passed both. Its first positional parameter is ``input``, not ``timeout``, so an
    argument alone does not bound it: only ``timeout=`` or a second positional argument does.
    """
    cases = {
        "out, err = proc.communicate()\n": [(1, "communicate", "proc")],
        "out, _ = self._proc.communicate(b'x')\n": [(1, "communicate", "self._proc")],
        "p.communicate(input=data)\n": [(1, "communicate", "p")],
    }
    for src, want in cases.items():
        assert _scan(src) == want, src


def test_the_detector_ignores_a_bounded_or_awaited_communicate():
    clean = (
        "proc.communicate(timeout=5)\n"
        "proc.communicate(data, 5)\n"
        "proc.communicate(input=data, timeout=t)\n"
        "proc.communicate(**kw)\n"
        "async def f():\n"
        "    await proc.communicate()\n"
        "    await asyncio.wait_for(proc.communicate(), timeout=2)\n"
    )
    assert _scan(clean) == []


def test_the_production_communicate_sites_are_seen_and_bounded():
    """Non-vacuity for the communicate kind: the walk reaches at least one real call, and none is a site."""
    seen = 0
    for p in _production_files():
        try:
            src = p.read_text(encoding="utf-8")
            tree = ast.parse(src)
        except (OSError, UnicodeDecodeError, SyntaxError):
            continue
        calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
                 and isinstance(n.func, ast.Attribute) and n.func.attr == "communicate"]
        seen += len(calls)
        if calls:
            sites = [s for s in _scan(src) if s[1] == "communicate"]
            assert not sites, f"{relative_posix(p)}: untimed communicate() {sites}"
    assert seen >= 1, "the walk saw no communicate() call, so the kind is untested on the real tree"


def test_liveclient_summary_does_no_blocking_io():
    """The row for dashboard/_state_builder.py `_lc_future.result()` rests on this.

    HOT-02 moved liveclient_summary onto the shared core.liveclient_cache
    snapshot, so the pooled call has no socket of its own to time out. A
    network, sleep or subprocess call put back in its body (directly) would
    make the untimed .result() a real hang on the /api/state path.
    """
    tree = ast.parse((REPO_ROOT / "dashboard" / "_liveclient.py").read_text(encoding="utf-8"))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "liveclient_summary")
    calls = {ast.unparse(n.func) for n in ast.walk(fn) if isinstance(n, ast.Call)}
    assert "liveclient_cache.get" in calls, "the summary no longer reads the shared cache"
    blocking = {"urlopen", "urllib.request.urlopen", "socket.socket", "socket.create_connection",
                "time.sleep", "sleep", "subprocess.run", "subprocess.Popen", "requests.get"}
    assert not calls & blocking, f"liveclient_summary does blocking I/O now: {sorted(calls & blocking)}"


def test_the_docstring_restates_no_count_of_the_rows() -> None:
    """S144-Q-187: the docstring names ``_ROWS`` as the live row set and restates no count of it.

    The prose said "15 sites in 13 files": the size of ``_ROWS`` and the number of files its keys name, so a lane that
    adds or drops a wait edits the dict and not the prose and the count goes stale (the S144-Q-140 / S144-Q-180 shape).
    No count is kept. "its two untimed ``communicate()`` calls" stays: it describes the out-of-scope test harness, which no row
    and no scan reaches, and the shared detector does not read a count with a code span before its noun. "<count>
    [named] rows" and "<count> [blocking] waits" are not phrases ``stale_counts`` reads, so they are pinned here
    through ``local_counts`` (S144-Q-191: "Two NAMED rows", "fifteen blocking waits", "15 waits" and "6 bare calls"
    passed this guard).
    """
    doc = __doc__ or ""
    assert "``_ROWS``" in doc, "the docstring must point at the dict that holds the named rows"
    stale = beyond_kept(stale_counts(doc, qualifiers=("production", "blocking", "bare")), ())
    assert not stale, f"the docstring restates a count _ROWS already holds (drop it, name the dict): {stale}"
    running = running_counts(doc)
    assert not running, f"the docstring carries a running count parenthetical (drop it, name the dict): {running}"
    rows = local_counts(doc, ("rows?",), ("named", "production", "blocking", "bare"))
    assert not rows, f"the docstring restates a row count _ROWS already holds: {rows}"
    waits = local_counts(doc, ("waits?",), ("production", "blocking", "unbounded", "bare"))
    assert not waits, f"the docstring restates a count of the waits _ROWS already holds: {waits}"
