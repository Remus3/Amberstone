"""S144-P-742 - ruff PYI034 (``__enter__`` annotated with its own class name) held at ZERO in test code.

``tests/test_pyi_fly_prod_ratchet_s144p216.py`` holds PYI034 in production code only. Test code carried twelve sites,
one per fake context manager: ``_FakeResp`` / ``_Resp`` (urlopen stand-ins), ``_Server`` (a loopback
``ThreadingHTTPServer`` wrapper) and ``_RegionsFileSwap`` (a path patcher). Each wrote ``def __enter__(self) -> "<Class>"``
and returned ``self``; the quoted name types a subclass as its base. Test stand-ins are not type-checked and have no
subclasses, so the annotation is dropped: the method body is unchanged, ``__enter__`` still returns ``self``, and ruff's
rule fires only on an annotated return. A new stand-in that annotates the class name fails ``test_test_code_is_clean``.

Scope: tracked ``.py`` files under ``tests/`` or any ``*/tests/`` directory, minus the vendored ``ops/fleet_kit`` and
the ``agents/agent3_testing/suite`` suite. The run uses NO config (``--isolated``) so a per-file-ignore cannot hide a
finding; the baseline is empty.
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

_OUT_OF_SCOPE = ("agents/agent3_testing/suite/", "ops/fleet_kit/")

# The twelve files that carried the annotation; each still defines a context manager returning self.
_FIXED = (
    "tests/fu01_minimap/test_minimap_bbox.py",
    "tests/test_dashboard_post_trust_boundary.py",
    "tests/test_download_aram_icons_no_import_probe_s144p22.py",
    "tests/test_ds_client_malformed_rows_s144d26.py",
    "tests/test_ds_client_null_strings_s144d28.py",
    "tests/test_ds_client_onhit_tags_s144d27.py",
    "tests/test_ds_client_post_json_non_object_s144d25.py",
    "tests/test_liveclient_cache_envelope_validation.py",
    "tests/test_shared_vision_frame_age_skew.py",
    "tests/test_vision_monitor_cwd_s144q11.py",
    "tests/test_vision_server_bind_rm150.py",
    "tests/test_vision_server_http_hardening.py",
)


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
         "--no-cache", "--output-format", "json", "--select", "PYI034", *args],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin, check=False, **kwargs,
    )
    # ruff exits 1 when it reports anything; 2 is a real failure.
    assert proc.returncode in (0, 1), proc.stderr[-400:]
    return json.loads(proc.stdout)


def _is_test_code(rel: str) -> bool:
    return (rel.startswith("tests/") or "/tests/" in rel) and not rel.startswith(_OUT_OF_SCOPE)


def test_test_code_is_clean():
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    held = {t for t in tracked if _is_test_code(t)}
    assert len(held) > 500, "the tracked-file walk returned almost nothing for test code"
    found = sorted(
        f"{rel}:{d['location']['row']}"
        for d in _ruff(["."])
        if (rel := relative_posix(Path(d["filename"]).resolve())) in held
    )
    assert not found, f"PYI034 sites in test code (drop the quoted class return annotation): {found}"


def test_probe_is_live():
    """The isolated run reports the exact shape the twelve files carried, so an empty tree result is a real scan."""
    probe = (
        "class _FakeResp:\n"
        "    def __enter__(self) -> '_FakeResp':\n"
        "        return self\n"
    )
    assert {d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=probe)} == {"PYI034"}


def test_fixed_files_still_return_self_from_enter():
    """Dropping the annotation is the whole change: each file still has an ``__enter__`` that returns self."""
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    for rel in _FIXED:
        assert rel in tracked, rel
        src = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert "def __enter__(self):" in src, rel
        assert "def __enter__(self) ->" not in src, rel
