"""S144-P-337 - every ThreadPoolExecutor in production code is bounded and is either scoped by `with` or a named module pool.

S144-P-336 left ThreadPoolExecutor out of the daemon census because the interpreter joins pool workers at exit. That
join is also the hazard: a pool that is never shut down keeps its workers (and a hung task) alive until exit, and a pool
built with no ``max_workers`` defaults to ``min(32, cpu + 4)`` threads. Measured 2026-11-07 over every tracked production
``.py``: 7 pools. Five are the context expression of a ``with`` block (``core/vision_tesseract.py``,
``tft/cv/ocr_fields.py``, ``tools/ddragon_mirror_refresh.py``, ``ops/loop/repo_review.py``,
``ops/loop/drain_waves_2_3.py``), so the block's exit shuts them down. The rest are the long-lived module-level
pools listed in ``_OWNED_POOLS``, deliberately never shut down (their callers are request threads that live as long as
the process): on that date ``dashboard/_state_builder.py`` ``_RELAY_POOL`` (4 workers) and
``tools/ds_matchdb_mcp_server.py`` ``_DISPATCH_POOL`` (8 workers); each carries a ``thread_name_prefix`` so a stack
dump names the owner. All seven pass ``max_workers``.

Detector (AST over every tracked ``.py`` outside ``tests/``, ``docs/`` and the vendored ``ops/fleet_kit/``; a call in a
string, comment or docstring never counts). A call to ``ThreadPoolExecutor`` (bare or qualified) is flagged when:
- it passes no ``max_workers`` (keyword or first positional argument), or
- it is not a ``with`` item and is not a module-level ``NAME = ThreadPoolExecutor(..., thread_name_prefix=...)`` whose
  ``(file, NAME)`` is in ``_OWNED_POOLS``.

A new pool therefore starts guarded: use ``with``, or add a module pool here with a prefix and the reason it never shuts
down. The owned set is exact (a pool that goes away must be dropped from it).

Named blind spots (measured absent from the tree 2026-11-07, so not a live gap): a pool reached through an ``as`` alias or
``getattr``, a ``ThreadPoolExecutor`` subclass, and ``asyncio.to_thread`` / ``run_in_executor`` (the loop's default pool).
"""
from __future__ import annotations

import ast
import re

from tests._census_doc_counts import COUNT, END, NOT_AFTER_DIGIT_COMMA, beyond_kept, running_counts, stale_counts
from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

_SKIP_PREFIXES = ("tests/", "docs/", "ops/fleet_kit/")

# (file, module-level name) of the long-lived pools that are never shut down on purpose: only request / dispatch threads
# that live as long as the process submit to them.
_OWNED_POOLS = {
    ("dashboard/_state_builder.py", "_RELAY_POOL"),
    ("tools/ds_matchdb_mcp_server.py", "_DISPATCH_POOL"),
}


def _pool_counts(doc: str) -> list[str]:
    """Return every count followed within five words by "pools" (any case) in DOC: the docstring guard's local pin.

    Kept private on purpose (S144-Q-196): any five words may sit between the count and "pools", wider than the
    named-qualifier slot of the shared ``local_counts``, so moving it there would narrow it. Like the shared readers it
    reads no count right after a digit and a comma (S144-Q-208: "1,2 pools" read "2 pools"), no count right after a
    word character, a dot or a hyphen, and no "pools" that heads a "-" or ":" compound (S144-Q-209: "1.2 pools" read
    "2 pools" and "two pools-wide" read "two pools"). No between-word may itself start with "pools" (S144-Q-210): the
    lazy span stops at a "pools" it turned down instead of running on to a later one, so "7 pools-wide 7 pools" reads
    "7 pools", not one span from the first count. The shared ``END`` looks past closing backticks (S144-Q-211: "one
    ``pools``-wide" read "one ``pools").
    """
    between = r"(?:\s+(?!\W*(?i:pools)\b)\S+){0,5}?"
    return re.findall(rf"(?<![\w.-]){NOT_AFTER_DIGIT_COMMA}(?i:{COUNT}){between}\s+\W*(?i:pools){END}", doc)


def _is_pool_call(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    fn = node.func
    name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
    return name == "ThreadPoolExecutor"


def _scan(source: str) -> list[tuple[int, str, str | None]]:
    """``(lineno, problem, owned_name)`` per pool; ``problem`` is "" for a clean one.

    ``owned_name`` is the module-level assignment target when the pool is a module pool (clean or not).
    """
    tree = ast.parse(source)
    parents = {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    out: list[tuple[int, str, str | None]] = []
    for node in ast.walk(tree):
        if not _is_pool_call(node):
            continue
        problems: list[str] = []
        none_kw = any(k.arg == "max_workers" and isinstance(k.value, ast.Constant) and k.value.value is None
                      for k in node.keywords)
        if none_kw or (not node.args and not any(k.arg == "max_workers" for k in node.keywords)):
            problems.append("no max_workers")
        parent = parents.get(node)
        module_name: str | None = None
        if isinstance(parent, ast.withitem):
            pass
        elif (isinstance(parent, ast.Assign) and len(parent.targets) == 1
              and isinstance(parent.targets[0], ast.Name) and isinstance(parents.get(parent), ast.Module)):
            module_name = parent.targets[0].id
            if not any(k.arg == "thread_name_prefix" for k in node.keywords):
                problems.append("module pool without thread_name_prefix")
        else:
            problems.append("not a with item or a module-level named pool")
        out.append((node.lineno, "; ".join(problems), module_name))
    return sorted(out)


def _production_files():
    return [p for p in repo_files(REPO_ROOT, ("*.py",))
            if not relative_posix(p).startswith(_SKIP_PREFIXES) and "/tests/" not in relative_posix(p)]


def test_every_production_thread_pool_is_bounded_and_scoped_or_owned():
    files = _production_files()
    assert len(files) > 100, "the tracked-file walk returned almost nothing"
    hits: list[str] = []
    owned_found: set[tuple[str, str]] = set()
    pools = 0
    for p in files:
        rel = relative_posix(p)
        try:
            src = p.read_text(encoding="utf-8")
            found = _scan(src)
        except (OSError, UnicodeDecodeError, SyntaxError):
            continue
        for lineno, problem, name in found:
            pools += 1
            flagged = problem
            if name is not None:
                if (rel, name) in _OWNED_POOLS:
                    owned_found.add((rel, name))
                else:
                    flagged = "; ".join(x for x in (problem, "module pool not in _OWNED_POOLS") if x)
            if flagged:
                hits.append(f"{rel}:{lineno} {flagged}")
    assert pools >= 7, "the walk saw almost no pool, so an empty hit list proves nothing"
    assert not hits, f"unbounded or unscoped ThreadPoolExecutor (use `with`, or own it here): {hits}"
    assert owned_found == _OWNED_POOLS, f"stale _OWNED_POOLS entry (drop it): {_OWNED_POOLS - owned_found}"


def test_the_detector_flags_each_bad_shape():
    cases = {
        "import concurrent.futures as cf\np = cf.ThreadPoolExecutor()\n":
            [(2, "no max_workers; module pool without thread_name_prefix", "p")],
        "import concurrent.futures as cf\ncf.ThreadPoolExecutor(max_workers=2).submit(f)\n":
            [(2, "not a with item or a module-level named pool", None)],
        "from concurrent.futures import ThreadPoolExecutor\nwith ThreadPoolExecutor() as ex:\n    pass\n":
            [(2, "no max_workers", None)],
        "from concurrent.futures import ThreadPoolExecutor\nP = ThreadPoolExecutor(max_workers=2)\n":
            [(2, "module pool without thread_name_prefix", "P")],
        "from concurrent.futures import ThreadPoolExecutor\n"
        "def f():\n    ex = ThreadPoolExecutor(max_workers=2)\n    return ex\n":
            [(3, "not a with item or a module-level named pool", None)],
        "from concurrent.futures import ThreadPoolExecutor\n"
        "class C:\n    def __init__(self):\n        self.p = ThreadPoolExecutor(max_workers=2)\n":
            [(4, "not a with item or a module-level named pool", None)],
    }
    for src, want in cases.items():
        assert _scan(src) == want, src


def test_the_detector_accepts_each_scoped_or_named_shape():
    clean = (
        "import concurrent.futures as cf\n"
        "from concurrent.futures import ThreadPoolExecutor\n"
        "with ThreadPoolExecutor(max_workers=4) as ex:\n    pass\n"
        "with cf.ThreadPoolExecutor(3) as ex:\n    pass\n"
        "P = cf.ThreadPoolExecutor(max_workers=2, thread_name_prefix='x')\n"
        "doc = 'ThreadPoolExecutor()'\n"
        "# ThreadPoolExecutor()\n"
    )
    assert [(n, prob) for n, prob, _ in _scan(clean)] == [(3, ""), (5, ""), (7, "")]


def test_the_docstring_restates_no_count_of_the_owned_pools() -> None:
    """S144-Q-187 slice 5: the docstring names ``_OWNED_POOLS`` and restates no count of it.

    The body said "Two are long-lived module-level pools", the size of ``_OWNED_POOLS`` restated in prose that a lane
    adding an owned pool would have to edit by hand (the S144-Q-140 / S144-Q-180 shape). One count is KEPT on purpose:
    "7 pools" is the dated 2026-11-07 measurement of every production pool, and the ``with`` pools in it are listed by
    no set. Pinned locally, because the shared detector reads only "sites", "files" and "calls": a count followed
    within five words by "pools", in ``_pool_counts`` (any case and any word between since S144-Q-195).
    """
    doc = __doc__ or ""
    assert "``_OWNED_POOLS``" in doc, "the docstring must point at the set that holds the owned pools"
    stale = beyond_kept(stale_counts(doc), ())
    assert not stale, f"the docstring restates a count (drop it, name the set): {stale}"
    running = running_counts(doc)
    assert not running, f"the docstring carries a running count parenthetical (drop it, name the set): {running}"
    beyond = beyond_kept(_pool_counts(doc), ("7 pools",))
    assert not beyond, f"the docstring restates the size of _OWNED_POOLS beyond the dated measurement: {beyond}"


def test_the_pool_count_pin_reads_any_case_and_any_word_between() -> None:
    """S144-Q-195 (b): the local "pools" pin reads the noun in any case and any non-space word before it.

    The slice-5 pin read "pools" lower case only and allowed only words of letters, digits, underscores and hyphens
    between the count and the noun, so "Two Pools" and "two ``with`` pools" (a backticked word in between) passed. Now
    the noun is read case-insensitively, may sit in backticks, and any non-space word may sit between. Named blind
    spot that still passes: a count more than five words before the noun (the pair words "both" and "a pair of" are
    read since S144-Q-205 put them in the shared ``COUNT``; S144-Q-209). Known over-reach, failing closed (the guard
    goes red, never silently green): a between-word may carry punctuation, so a match can span a sentence break ("3
    modules. The pools") or a parenthesis ("one (pools)"), or run from an earlier count to the counted one ("3 files:
    7 pools" reads one span; S144-Q-210 stops a span only at a turned-down "pools"); reword such prose rather than
    widen the kept list.
    """
    caught = (
        "Two Pools are owned.",
        "TWO POOLS are owned.",
        "Two ``with`` pools exit.",
        "two are the long-lived ``module-level`` pools here",
        "the 2 owned pools stay",
        "two ``pools`` stay",
    )
    for text in caught:
        assert len(_pool_counts(text)) == 1, f"the pin passed a restated pool count: {text!r}"
    passed = (
        "the pools listed in ``_OWNED_POOLS``",
        "S144 pools",
        "two pool",
        "two a b c d e f pools",
        "two ``_OWNED_POOLS`` entries",
    )
    for text in passed:
        assert _pool_counts(text) == [], f"the pin caught prose that restates no pool count: {text!r}"
