"""tools/stamp_version.py - REL-1 (ADR-021 D2) version stamp and drift check.

`core/version.py` RC_VERSION is the ONE product version. This script reads
every carrier and compares it with that source:

  rc-shell/package.json   "version" (electron-builder writes it into the exe
                          file-version resource; app.getVersion() feeds the
                          About box, rc-shell/src/legal.js aboutDialogOptions)
  rc-gep/package.json     "version"
  backend manifest        tools/build_portable.py resolve_backend_version()
                          for this tree, no explicit --backend-version
  /api/health rc_version  core/version.py version_string() (build tag dropped)

and checks rc-shell/electron-builder.yml sets no `buildVersion` and no
`extraMetadata` (either would override the package.json version in the exe).

  python tools/stamp_version.py --check   exit 1 on any drift (the default)
  python tools/stamp_version.py --write   stamp the two package.json files,
                                          then check; idempotent, ASCII + LF

Only the top-level "version" value is rewritten, in place, so the files keep
their formatting. The backend manifest and /api/health read core/version.py
directly and need no stamp. ENGINE_VERSION (Daemon Slayer) is not a carrier.
A release is a vX.Y.Z tag cut by hand later; this script never tags.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence
    from types import ModuleType

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))


# Imported after the sys.path bootstrap so a direct `python tools/...` run
# resolves the repo packages.
def _repo_module(name: str) -> ModuleType:
    """Import the in-repo module `name` (the sys.path bootstrap above makes it resolvable)."""
    return importlib.import_module(name)


version_mod = _repo_module("core.version")
build_portable = _repo_module("tools.build_portable")
polled_json = _repo_module("core.polled_json")

SOURCE = "core/version.py"
PACKAGE_FILES = ("rc-shell/package.json", "rc-gep/package.json")
BUILDER_YML = "rc-shell/electron-builder.yml"
BACKEND = "backend manifest"
HEALTH = "/api/health rc_version"
# Top-level keys of electron-builder.yml that would override package.json's
# version in the built exe.
_BUILDER_OVERRIDE_RE = re.compile(r"^(buildVersion|extraMetadata)\s*:", re.MULTILINE)
# The FIRST "version" key in the file. A package.json written by npm puts the
# top-level one before any nested object; _stamp_text verifies that.
_VERSION_KEY_RE = re.compile(r'^(\s*"version"\s*:\s*")([^"\\]*)(")', re.MULTILINE)


def _package_version(path: Path) -> str | None:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    v = doc.get("version") if isinstance(doc, dict) else None
    return v if isinstance(v, str) else None


def _health_version(root: Path) -> str | None:
    """Return version_string() of <root>/core/version.py, build tag dropped.

    The footer appends `+<tag>` to a hot-fix build of the same version.
    """
    path = Path(root) / "core" / "version.py"
    try:
        spec = importlib.util.spec_from_file_location("_rel1_version_probe", path)
        if spec is None or spec.loader is None:
            return None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return str(mod.version_string()).split("+", 1)[0]
    except (OSError, ImportError, SyntaxError, AttributeError, TypeError, ValueError):
        # Any failure reads as a missing carrier.
        return None


def _backend_version(root: Path) -> str | None:
    # No explicit --backend-version, so this never raises BundleError.
    return build_portable.resolve_backend_version(None, None, repo=Path(root))


def read_carriers(root: Path = _PROJECT_ROOT) -> dict[str, str | None]:
    """Return carrier name -> the version it holds (None when unreadable)."""
    root = Path(root)
    out: dict[str, str | None] = {}
    for rel in PACKAGE_FILES:
        out[rel] = _package_version(root / rel)
    out[BACKEND] = _backend_version(root)
    out[HEALTH] = _health_version(root)
    return out


def builder_overrides(root: Path = _PROJECT_ROOT) -> list[str]:
    """Return the top-level electron-builder.yml keys that override the version."""
    try:
        text = (Path(root) / BUILDER_YML).read_text(encoding="utf-8")
    except OSError:
        return []
    return _BUILDER_OVERRIDE_RE.findall(text)


def drift(root: Path = _PROJECT_ROOT) -> list[tuple[str, str]]:
    """Return every disagreement as (carrier, message); [] when all agree."""
    root = Path(root)
    source = version_mod.read_rc_version(root)
    if not source or not version_mod.SEMVER_RE.match(source):
        return [(SOURCE, f"RC_VERSION {source!r} is not semver X.Y.Z[-pre]")]
    bad = [(name, f"holds {value!r}, {SOURCE} holds {source!r}")
           for name, value in read_carriers(root).items() if value != source]
    bad += [(BUILDER_YML, f"`{key}` overrides the package.json version in the exe")
            for key in builder_overrides(root)]
    return bad


def _stamp_text(text: str, version: str) -> str:
    """Return `text` (a package.json) with its top-level version set.

    Refuses when the first "version" key is not the top-level one, or when
    the rewrite would change anything else.
    """
    m = _VERSION_KEY_RE.search(text)
    if m is None:
        msg = 'no "version" key'
        raise ValueError(msg)
    new = text[:m.start(2)] + version + text[m.end(2):]
    before, after = json.loads(text), json.loads(new)
    if not isinstance(after, dict) or after.get("version") != version:
        msg = 'the first "version" key is not the top-level one'
        raise ValueError(msg)
    before["version"] = version
    if before != after:
        msg = "stamping changed more than the top-level version"
        raise ValueError(msg)
    return new


def write(root: Path = _PROJECT_ROOT) -> list[str]:
    """Stamp the package.json carriers from core/version.py.

    Returns the files changed. Raises ValueError on a non-semver source.
    """
    root = Path(root)
    source = version_mod.read_rc_version(root)
    if not source or not version_mod.SEMVER_RE.match(source):
        msg = f"{SOURCE} RC_VERSION {source!r} is not semver X.Y.Z[-pre]"
        raise ValueError(msg)
    changed = []
    for rel in PACKAGE_FILES:
        path = root / rel
        raw = path.read_bytes()
        text = raw.decode("ascii").replace("\r\n", "\n")
        new = _stamp_text(text, source)
        data = new.encode("ascii")
        if data != raw:
            polled_json.atomic_write_bytes(path, data)
            changed.append(rel)
    return changed


def main(argv: Sequence[str] | None = None) -> int:
    """Run --check (default) or --write; return the process exit code."""
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true",
                      help="exit 1 when any carrier disagrees (default)")
    mode.add_argument("--write", action="store_true",
                      help="stamp the package.json carriers, then check")
    ap.add_argument("--root", type=Path, default=_PROJECT_ROOT, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    if args.write:
        try:
            for rel in write(args.root):
                sys.stdout.write(f"stamped {rel}\n")
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            sys.stderr.write(f"stamp_version: {exc}\n")
            return 1
    bad = drift(args.root)
    for name, msg in bad:
        sys.stderr.write(f"DRIFT {name}: {msg}\n")
    if bad:
        return 1
    sys.stdout.write(f"version {version_mod.read_rc_version(args.root)}: every carrier agrees\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
