"""S144-P-886 - ruff CPY001 (missing copyright notice at the top of a file) is pinned as a production invariant: NO production file carries a per-file notice.

Measured 2026-11-13 with ``ruff --isolated --preview --target-version py39 --select CPY001`` (ruff 0.17.3, the CI
pin; the run passes ``--preview`` so the same command also works on ruff 0.15.x, where the rule is preview-only) over every tracked ``.py`` that is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored
``ops/fleet_kit`` and the agent3 suite: every one of the 1036 production files is flagged, one message ("Missing
copyright notice at top of file"), every finding anchored at row 1, column 1 (an empty span; the rule is a file-level
check, not a node check). ``ruff.toml`` does not select the rule, so no test named it. VERSION FACT, measured: ruff
0.17.3 reports CPY001 WITHOUT ``--preview`` (its ``ruff rule CPY001`` page carries no preview note), while ruff 0.15.22
reports nothing without it - the rule was stabilised in between. This test therefore carries no preview-only assertion
(unlike the PLR6201 / RUF105 / E221 census files, whose rules are still preview on 0.17.3). Found by running ``--select ALL --preview`` over production and subtracting every rule code any test
mentions (S144-P-883 listed the six unnamed codes; DOC201, DOC501 and PLW0717 remain).

The copyright holder line lives in ``NOTICE`` and ``LICENSE`` (Apache-2.0, the repo is public), not in per-file
headers: that is the repo's standing convention, and no document or test recorded it as a choice. This file records it.

Why this is an invariant and not a per-file census like its siblings: the rule flags EVERY file that lacks a notice, so
an exact count (or a per-file row table) would force a re-pin on every production file anyone adds or deletes. What is
worth guarding is the shape: the set of flagged files equals the set of tracked production files. It fails on the one
event that changes the policy - a file that gains a notice - and on nothing else.

- ``test_every_production_file_lacks_a_notice`` runs ruff and compares the flagged set to the tracked production set.
- ``test_no_production_file_carries_a_notice_by_text`` is the independent read: it applies the rule's own default
  regex to the first 4096 bytes of every production file, so a ruff that stops flagging cannot read as "policy held".
- ``test_every_finding_is_a_file_level_row_one_span`` pins the finding shape.
- ``test_notice_lives_in_notice_and_license`` grounds the "lives in NOTICE and LICENSE" claim in the tracked bytes.
- ``test_probe_*`` is the positive control: a notice at the top clears the rule, no notice or one past the window
  does not.

Test code is not pinned. The run uses NO config (``--isolated``). Run it under the CI ruff (0.17.3); a different ruff
may count differently (S144-P-874 measured the same trap for E272).
"""
from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None,
    reason="ruff is not importable by this interpreter",
)

_RULES = "CPY001"
_MESSAGE = "Missing copyright notice at top of file"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")
# ruff's flake8-copyright default ``notice-rgx`` (without the non-ASCII copyright sign), searched in the first 4096 bytes.
_NOTICE_RGX = re.compile(r"(?i)Copyright\s+((?:\(C\)\s+)?)\d{4}((-|,\s)\d{4})*")
_WINDOW = 4096


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    cmd = [sys.executable, "-m", "ruff", "check", "--isolated", "--preview", "--target-version", "py39", "--no-fix",
           "--no-cache", "--output-format", "json", "--select", _RULES, *args]
    proc = subprocess.run(
        cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin, check=False, **kwargs,
    )
    # ruff exits 1 when it reports anything; 2 is a real failure.
    assert proc.returncode in (0, 1), proc.stderr[-400:]
    return json.loads(proc.stdout)


def _is_prod(rel: str) -> bool:
    return not (rel.startswith("tests/") or "/tests/" in rel or rel.startswith(_OUT_OF_SCOPE))


def _held() -> set[str]:
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    held = {t for t in tracked if _is_prod(t)}
    assert len(held) > 300, "the tracked-file walk returned almost nothing for production code"
    return held


def _prod_findings() -> list[tuple[str, int, int, int, int, str]]:
    """(file, row, col, end_row, end_col, message), columns 0-based, sorted."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1, d["end_location"]["row"],
                        d["end_location"]["column"] - 1, d["message"]))
    return sorted(out)


def test_every_production_file_lacks_a_notice():
    held = _held()
    flagged = {rel for rel, *_ in _prod_findings()}
    carrying = sorted(held - flagged)
    assert not carrying, (
        "a production file now carries a copyright notice, so the repo no longer keeps its holder line only in "
        f"NOTICE / LICENSE: decide the per-file header policy on purpose, then re-pin. files={carrying[:10]}"
    )
    assert flagged == held, f"ruff flagged files outside the tracked production set: {sorted(flagged - held)[:10]}"


def test_no_production_file_carries_a_notice_by_text():
    """The independent read: the rule's own regex over the same 4096-byte window, so ruff going quiet cannot pass."""
    carrying = []
    for rel in sorted(_held()):
        head = (REPO_ROOT / rel).read_bytes()[:_WINDOW].decode("utf-8", errors="replace")
        if _NOTICE_RGX.search(head):
            carrying.append(rel)
    assert not carrying, f"production files with a notice in the first {_WINDOW} bytes: {carrying[:10]}"


def test_every_finding_is_a_file_level_row_one_span():
    findings = _prod_findings()
    assert findings, "ruff reported nothing: the rule did not run, or the invariant has changed"
    bad = [f for f in findings if f[1:5] != (1, 0, 1, 0) or f[5] != _MESSAGE]
    assert not bad, f"a finding is not the file-level row 1 span with the known message: {bad[:5]}"
    assert len({f[0] for f in findings}) == len(findings), "a file was flagged more than once"


def test_notice_lives_in_notice_and_license():
    for name in ("NOTICE", "LICENSE"):
        text = (REPO_ROOT / name).read_text(encoding="utf-8")
        assert _NOTICE_RGX.search(text), f"{name} carries no copyright line the rule's regex reads"


def test_probe_flags_a_file_without_a_notice_but_not_the_near_misses():
    """A top-of-file notice clears the rule; no notice, or one past the 4096-byte window, does not."""
    bare = "x = 1\n"
    with_notice = "# Copyright 2026 Example Holder\n" + bare
    late = "# " + "pad " * 1100 + "\n# Copyright 2026 Example Holder\n" + bare
    assert len(late.split("Copyright")[0].encode()) > _WINDOW
    probe = ["--stdin-filename", "probe_mod.py", "-"]
    found = [(d["location"]["row"], d["message"]) for d in _ruff(probe, stdin=bare)]
    assert found == [(1, _MESSAGE)]
    assert _ruff(probe, stdin=with_notice) == []
    assert [d["location"]["row"] for d in _ruff(probe, stdin=late)] == [1]
