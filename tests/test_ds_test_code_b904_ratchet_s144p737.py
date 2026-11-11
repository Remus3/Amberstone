"""S144-P-737 - ruff B904 (raise inside except without ``from``) held at ZERO in the DS test corpus.

``tests/test_test_code_pth112_b904_furb_ratchet_s144p597.py`` holds B904 in ``tests/`` only. The sibling corpus
``agents/daemon_slayer/tests/`` had eleven identical sites, one per live-server test module: the ``setUpClass`` that probes
``/health`` and turns any failure into ``unittest.SkipTest(f"DS server unavailable: {e}")`` without chaining it. Each now
reads ``raise unittest.SkipTest(...) from e``, so a skipped class reports the connection error as its cause rather than as
an implicit "During handling of the above exception, another exception occurred". Behaviour is unchanged: SkipTest is
raised either way, only ``__cause__`` is set.

The run uses NO config (``--isolated``) so a per-file-ignore cannot hide a finding; the corpus baseline is empty.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None,
    reason="ruff is not importable by this interpreter",
)

_CORPUS = "agents/daemon_slayer/tests"


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--no-fix", "--no-cache",
         "--output-format", "json", "--select", "B904", *args],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin, check=False, **kwargs,
    )
    # ruff exits 1 when it reports anything; 2 is a real failure.
    assert proc.returncode in (0, 1), proc.stderr[-400:]
    return json.loads(proc.stdout)


def test_the_ds_test_corpus_has_no_unchained_raise_in_except():
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    held = {t for t in tracked if t.startswith(_CORPUS + "/")}
    assert len(held) > 100, "the tracked-file walk returned almost nothing under the DS test corpus"
    found = sorted(
        f"{relative_posix(Path(d['filename']).resolve())}:{d['location']['row']}"
        for d in _ruff([_CORPUS])
    )
    assert not found, f"B904 sites in the DS test corpus (chain with `from e`): {found}"


def test_the_fence_is_not_empty_of_findings_by_accident():
    """Positive control: the rule fires on the exact shape the corpus carried."""
    probe = (
        "import unittest\n"
        "try:\n    pass\nexcept Exception as e:\n    raise unittest.SkipTest(f'x {e}')\n"
    )
    assert [d["code"] for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=probe)] == ["B904"]
    chained = probe.replace("{e}')", "{e}') from e")
    assert _ruff(["--stdin-filename", "probe.py", "-"], stdin=chained) == []
