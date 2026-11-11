"""S144-P-743 - ruff S323 (``ssl._create_unverified_context``) is held at zero; the shared factory builds every no-verify client.

``ssl._create_unverified_context()`` is the stdlib's private spelling of "TLS client, no certificate or hostname
check". RC already owns the public one: ``core.tls_policy.client_context_noverify()`` (RM-752) - the same
``PROTOCOL_TLS_CLIENT`` / ``check_hostname=False`` / ``CERT_NONE`` shape, plus the one RC protocol floor read at call
time. Measured 2026-11-11 with ``ruff check --isolated`` over the tracked tree: two findings, both loopback peers
(``tools/recover_match_via_match_v5.py`` POSTing to the :8888 dashboard, ``vision_server/_relay.py`` self-reading
Riot's :2999). Both now call the factory, so S323 is at zero with no baseline row, and the two files left the
S144-P-313 no-verify census (a file that builds no verify-off context of its own carries no census row).

Scope: every tracked ``.py`` except the vendored ``ops/fleet_kit`` (byte-pinned by its MANIFEST). Test code is in scope
and clean. The run uses NO config (``--isolated``) so a per-file-ignore cannot hide a finding.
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

_RULE = "S323"
_OUT_OF_SCOPE = ("ops/fleet_kit/",)
# The two sites this slice moved onto the factory: the row is the proof they stay moved.
_ON_FACTORY = (
    "tools/recover_match_via_match_v5.py",
    "vision_server/_relay.py",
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


@pytest.fixture(scope="module")
def tree_findings() -> list[str]:
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    assert len(tracked) > 100, "the tracked-file walk returned almost nothing"
    found = []
    for d in _ruff(["--select", _RULE, "."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in tracked and not rel.startswith(_OUT_OF_SCOPE):
            found.append(f"{rel}:{d['location']['row']}")
    return found


def test_no_unverified_context_call_anywhere(tree_findings):
    assert not tree_findings, f"ruff {_RULE} findings (use core.tls_policy.client_context_noverify): {tree_findings}"


@pytest.mark.parametrize("rel", _ON_FACTORY)
def test_moved_site_stays_on_the_factory(rel, tree_findings):
    text = (REPO_ROOT / rel).read_text(encoding="utf-8")
    assert "client_context_noverify()" in text, f"{rel} no longer builds its context through core.tls_policy"
    assert not [f for f in tree_findings if f.startswith(rel + ":")]


def test_probe_is_live():
    """The isolated run reports a minimal offender, so an empty tree result is a real scan."""
    probe = "import ssl\nctx = ssl._create_unverified_context()\n"
    found = _ruff(["--select", _RULE, "--stdin-filename", "probe_mod.py", "-"], stdin=probe)
    assert _RULE in {d["code"] for d in found}


def test_factory_context_is_the_shape_the_private_call_built():
    """Behaviour parity for the swap: the stdlib private call builds a PROTOCOL_TLS_CLIENT context with the
    hostname check and chain check off and the interpreter's default floor; the factory builds that shape and
    pins the RC floor on top. The expected values are spelled out, never read from the private call itself,
    because this file is in the S323 scan."""
    import ssl

    from core import tls_policy

    ctx = tls_policy.client_context_noverify()
    assert ctx.protocol == ssl.PROTOCOL_TLS_CLIENT
    assert ctx.check_hostname is False
    assert ctx.verify_mode == ssl.CERT_NONE
    assert ctx.minimum_version >= ssl.TLSVersion.TLSv1_2
