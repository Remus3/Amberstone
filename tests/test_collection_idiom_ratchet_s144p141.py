"""RM-1527 - eight small ruff idiom rules are held at a baseline that only shrinks.

None of these rules is selected by ruff.toml. Measured 2026-11-05 with ``ruff check --isolated``
(target py39): production code carried 14 sites in 11 modules outside the owned paths below.

- TRY201: ``raise exc`` inside ``except Exception as exc`` (three coach ``_run_coach`` bodies);
  bare ``raise`` re-raises the same object without adding the handler line to the traceback.
- C408: ``dict(a=1, ...)`` call with literal keyword names; ``{"a": 1, ...}`` builds the same dict.
- C416: ``{k: v for k, v in pairs}``; ``dict(pairs)`` is the same mapping.
- RSE102: ``raise Cls()`` written with empty parentheses on a class that is only instantiated.
- SIM117: two nested ``with`` statements where one carries both contexts.
- ISC002: two string literals joined by a backslash continuation; parentheses are the explicit form.
- PLC0206: ``for key in d: d[key] = f(d[key])``; ``d.items()`` names the value once.
- PERF402: a ``for`` loop whose only statement is ``out.append(x)``; ``out.extend(...)`` is the same.

``_BASELINE`` holds the findings that stay because someone else owns the file: the packaged-app
launcher and the portable build tool (excluded from lanes by the main session). A baseline entry
that stops offending fails ``test_baseline_is_exact`` until it is dropped; a new finding anywhere
else fails ``test_no_new_findings``.

Scope: production code. ``tests/``, any ``*/tests/`` directory, ``agents/daemon_slayer``, the
``agents/agent3_testing/suite`` test suite and ``tools/ds_cross_eval`` are out of scope. The run
uses NO config (``--isolated``) so a per-file-ignore cannot hide a finding.

``ops/fleet_kit/`` is out of scope too (s162): it is vendored byte-for-byte and pinned by its
MANIFEST.json, so RC cannot fix a finding there. Kit v30 brought one ISC002 into
``fleet_rewrite.py`` and reddened this guard. A fence, not a baseline row, so the next kit version
cannot trip it either; ``test_fence_hides_only_manifest_pinned_kit_files`` keeps the fence off
RC-authored code and ``test_an_rc_authored_finding_is_still_counted`` proves the count path.
Precedent: ``tests/test_isc001_same_line_concat_ratchet_s144p507.py`` (``_OUT_OF_SCOPE``).
"""
from __future__ import annotations

import collections
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests._census_doc_counts import beyond_kept, local_counts, running_counts, stale_counts
from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None,
    reason="ruff is not importable by this interpreter",
)

_RULES = ("C408", "C416", "ISC002", "PERF402", "PLC0206", "RSE102", "SIM117", "TRY201")
# Vendored byte-for-byte, pinned by ops/fleet_kit/MANIFEST.json: MAIN's bytes, never RC-authored.
_VENDORED = "ops/fleet_kit/"
_OUT_OF_SCOPE = (
    "tests/",
    "tools/tests/",
    "agents/daemon_slayer/",
    "agents/agent3_testing/suite/",
    "tools/ds_cross_eval/",
    _VENDORED,
)
# file -> finding count that stays because another owner holds the file. Only shrinks.
_BASELINE = {
    "ops/launcher/update_cycle.py": 2,
    "tools/build_portable.py": 1,
}
_FIXED = (
    "coaches/aram_coach.py",
    "coaches/arena_coach.py",
    "coaches/brawl_coach.py",
    "core/build_order.py",
    "dashboard/_lcu_inprocess.py",
    "dashboard/routes_ds_profile.py",
    "dashboard/routes_state.py",
    "lcu/lcu_postgame_collector.py",
    "lib/http/client.py",
    "lib/ingest_receipt.py",
    "scripts/retrofill_match_metrics.py",
)


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39",
         "--no-fix", "--no-cache", "--output-format", "json", *args],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin, check=False, **kwargs,
    )
    # ruff exits 1 when it reports anything; 2 is a real failure.
    assert proc.returncode in (0, 1), proc.stderr[-400:]
    return json.loads(proc.stdout)


def _in_scope(rel: str) -> bool:
    return not rel.startswith(_OUT_OF_SCOPE) and "/tests/" not in rel


def _count(findings: list[dict], tracked: set[str]) -> dict[str, int]:
    counts: collections.Counter = collections.Counter()
    for d in findings:
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in tracked and _in_scope(rel):
            counts[rel] += 1
    return dict(counts)


@pytest.fixture(scope="module")
def tracked() -> set[str]:
    files = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    assert len(files) > 100, "the tracked-file walk returned almost nothing"
    return files


@pytest.fixture(scope="module")
def tree_counts(tracked) -> dict[str, int]:
    return _count(_ruff(["--select", ",".join(_RULES), "."]), tracked)


def test_no_new_findings(tree_counts):
    extra = {f: n for f, n in tree_counts.items() if n > _BASELINE.get(f, 0)}
    assert not extra, f"ruff {_RULES} findings beyond the baseline, file: count: {extra}"


def test_baseline_is_exact(tree_counts):
    """A baseline row that no longer offends (or offends less) must shrink or go."""
    stale = {f: n for f, n in _BASELINE.items() if tree_counts.get(f, 0) != n}
    assert not stale, f"baseline rows to shrink or drop (file: recorded): {stale}"


@pytest.mark.parametrize("rel", _FIXED)
def test_fixed_module_is_ascii_and_lf(rel):
    raw = (REPO_ROOT / rel).read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw


@pytest.mark.parametrize("rel", _FIXED)
def test_fixed_module_stays_clean(rel, tree_counts):
    assert rel not in tree_counts


_PROBE = (
    "def f(h, pairs, xs, lock, p):\n"
    "    d = {k: 1 for k in h}\n"
    "    a = dict(x=1)\n"
    "    b = {k: v for k, v in pairs}\n"
    "    out = []\n"
    "    for x in xs:\n"
    "        out.append(x)\n"
    "    for key in d:\n"
    "        d[key] = d[key] + 1\n"
    "    with lock:\n"
    "        with open(p) as fh:\n"
    "            fh.read()\n"
    "    s = 'a' \\\n"
    "        'b'\n"
    "    try:\n"
    "        pass\n"
    "    except Exception as exc:\n"
    "        raise exc\n"
    "    raise ValueError()\n"
)


def test_probe_is_live():
    """The isolated run reports minimal offenders, so an empty tree result is a real scan."""
    found = _ruff(["--select", ",".join(_RULES), "--stdin-filename", "probe_mod.py", "-"],
                  stdin=_PROBE)
    assert {d["code"] for d in found} == set(_RULES), sorted({d["code"] for d in found})


_ISC002_PROBE = 'S = "a" \\\n    "b"\n'


@pytest.mark.parametrize("rel", ["core/build_order.py", "ops/launcher/update_cycle.py"])
def test_an_rc_authored_finding_is_still_counted(rel, tracked):
    """The vendored fence drops the kit only: the same ISC002 under an RC-authored path is counted."""
    args = ["--select", ",".join(_RULES), "--stdin-filename"]
    found = _ruff([*args, rel, "-"], stdin=_ISC002_PROBE)
    assert {d["code"] for d in found} == {"ISC002"}, found
    assert _count(found, tracked) == {rel: 1}
    kit = _ruff([*args, _VENDORED + "fleet_rewrite.py", "-"], stdin=_ISC002_PROBE)
    assert {d["code"] for d in kit} == {"ISC002"}, kit
    assert _count(kit, tracked) == {}


def test_fence_hides_only_manifest_pinned_kit_files(tracked):
    """Every tracked .py the fence drops is a MANIFEST.json-pinned kit file, so no RC-authored file hides there."""
    manifest = json.loads((REPO_ROOT / _VENDORED / "MANIFEST.json").read_text(encoding="utf-8"))
    fenced = {rel for rel in tracked if rel.startswith(_VENDORED)}
    assert fenced, f"no tracked .py under {_VENDORED}: the fence guards nothing, drop it"
    unpinned = sorted(rel for rel in fenced if rel[len(_VENDORED):] not in manifest["files"])
    assert not unpinned, f"not pinned by MANIFEST.json, so RC-authored and in scope: {unpinned}"


def test_rewrites_are_equivalent():
    """The premise of each fix: same value or same exception object, same order."""
    pairs = [("b", 1), ("a", 2)]
    assert {k: v for k, v in pairs} == dict(pairs)  # noqa: C416 - the identity form IS the premise
    assert list(dict(pairs)) == ["b", "a"]
    assert dict(level=1, mode="x") == {"level": 1, "mode": "x"}
    src = [1, 2, 3]
    looped: list = []
    for x in src:
        looped.append(x)  # noqa: PERF402 - the loop form IS the premise
    ext: list = []
    ext.extend(src)
    assert looped == ext
    d = {"p": 1, "q": 2}
    for key, cur in d.items():
        d[key] = cur + 10
    assert d == {"p": 11, "q": 12}
    err = RuntimeError("boom")
    handled: list = []

    def _handle_then_reraise():
        try:
            raise err
        except Exception:
            handled.append(True)
            raise

    with pytest.raises(RuntimeError) as bare:
        _handle_then_reraise()
    assert bare.value is err and handled == [True]


def test_the_docstring_restates_no_count_of_the_baseline() -> None:
    """S144-Q-194 slice 1: the docstring names ``_BASELINE`` and restates no count of it.

    The counts it keeps are the dated 2026-11-05 measurement, none held by ``_BASELINE``: "14 sites" and
    "11 modules". Read through the shared detector, and through ``local_counts`` for the ratchet's own nouns
    (findings, hits, modules, rows), so any other count fails.
    """
    doc = __doc__ or ""
    assert "``_BASELINE``" in doc, "the docstring must point at the dict that holds the baseline"
    stale = beyond_kept(stale_counts(doc, qualifiers=("production", "test")), ("14 sites",))
    assert not stale, f"the docstring restates a count (drop it, name the dict): {stale}"
    running = running_counts(doc)
    assert not running, f"the docstring carries a running count parenthetical (drop it, name the dict): {running}"
    local = beyond_kept(
        local_counts(doc, ("findings?", "hits?", "modules?", "rows?"), ("production", "test")), ("11 modules",)
    )
    assert not local, f"the docstring restates a count of findings, hits, modules or rows: {local}"
