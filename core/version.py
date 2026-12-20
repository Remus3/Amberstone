"""
core/version.py - single source of truth for the Amberstone product version.

ADR-021 D2 (REL-1): this file is the ONE version source. Public semver,
MAJOR.MINOR.PATCH with an optional prerelease (`1.0.0-beta.1`):
  * MAJOR - breaking product changes
  * MINOR - feature batches that ship together
  * PATCH - bug fixes + small refactors that don't add features
  * -beta.N - a prerelease on the beta channel (electron-updater reads the
    prerelease identifier, so `1.0.0-beta.1` publishes `beta.yml`)

A release is a `vX.Y.Z` tag (prereleases `vX.Y.Z-beta.N`) with a CHANGELOG.md
entry. Bump RC_VERSION below, then run `python tools/stamp_version.py --write`:
it stamps rc-shell/package.json (the exe file-version resource and the About
box read it) and rc-gep/package.json. The backend manifest
(tools/build_portable.py resolve_backend_version) and /api/health
(version_string) read this file directly. `python tools/stamp_version.py
--check` fails on any drift. ENGINE_VERSION (Daemon Slayer) is a separate
engine counter, not a product version.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

# 1.0.0-beta.1 - 2026-12-08 (s185 REL-1)
#   First public semver (ADR-021 D2): the first packaged Amberstone release.
#   Replaces the internal 3.5.0 stamp of 2026-04-28.
RC_VERSION = "1.0.0-beta.1"

# Optional build tag - surfaced alongside the version in the dashboard
# footer and /api/health so a hot-fix build is distinguishable from the
# tagged release without a full version bump.
RC_BUILD_TAG = ""

# Semver 2.0 core plus an optional prerelease; no build metadata (RC_BUILD_TAG
# carries that). Same grammar as ops/launcher/updater.py VERSION_RE, with the
# semver rule that a numeric prerelease identifier has no leading zero.
_NUM = r"(?:0|[1-9][0-9]*)"
_PRE_ID = r"(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
# Anchored with \Z, never `$`: `$` also matches before a trailing newline,
# so "1.0.0\n" passed the stamp gate (S144-T-2774).
SEMVER_RE = re.compile(rf"^{_NUM}\.{_NUM}\.{_NUM}(?:-{_PRE_ID}(?:\.{_PRE_ID})*)?\Z")


def version_string() -> str:
    """Compact version + build for footer display, e.g. '1.0.0-beta.1' or
    '1.0.0-beta.1+hotfix-2026-04-28'."""
    return f"{RC_VERSION}+{RC_BUILD_TAG}" if RC_BUILD_TAG else RC_VERSION


def _binds_rc_version(target: ast.expr) -> bool:
    """True when an assignment target (or a tuple / list / starred part of
    one) binds the name RC_VERSION."""
    if isinstance(target, ast.Name):
        return target.id == "RC_VERSION"
    if isinstance(target, (ast.Tuple, ast.List)):
        return any(_binds_rc_version(t) for t in target.elts)
    if isinstance(target, ast.Starred):
        return _binds_rc_version(target.value)
    return False


def _literal_str(value: ast.expr | None) -> str | None:
    if isinstance(value, ast.Constant) and isinstance(value.value, str):
        return value.value
    return None


def read_rc_version(root: Path) -> str | None:
    """Return the RC_VERSION string literal in `<root>/core/version.py`.

    Read with ast, never imported, so a build or stamp of another tree reads
    THAT tree's version. None when the file or a string literal is absent.

    The file is parsed as BYTES, the way an import reads it, so a UTF-8 BOM
    or a coding cookie is honoured (S144-T-2775). The value is the LAST
    top-level binding, the one an import leaves bound; a plain or annotated
    assignment of a string literal reads as that string, and any other
    binding of the name (a call, a number, an augmented or unpacking
    assignment) reads as None rather than as an earlier literal (S144-T-2776).
    """
    path = Path(root) / "core" / "version.py"
    try:
        tree = ast.parse(path.read_bytes(), filename=str(path))
    except (OSError, SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    found: str | None = None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            if not any(_binds_rc_version(t) for t in node.targets):
                continue
            simple = all(isinstance(t, ast.Name) or not _binds_rc_version(t)
                         for t in node.targets)
            found = _literal_str(node.value) if simple else None
        elif isinstance(node, ast.AnnAssign):
            if node.value is not None and _binds_rc_version(node.target):
                found = _literal_str(node.value)
        elif isinstance(node, ast.AugAssign):
            if _binds_rc_version(node.target):
                found = None
    return found
