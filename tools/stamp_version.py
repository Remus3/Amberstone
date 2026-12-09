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

  rc-shell/electron-builder.yml  top-level `buildVersion` = the exe
                          FileVersion, windows_file_version(RC_VERSION) (s185
                          C45b, ADR-021 D2: FileVersion is four numeric parts;
                          the full semver is the ProductVersion, which
                          tools/build_shell.py writes after electron-builder)

and checks electron-builder.yml sets no `extraMetadata` (it would override the
package.json version in the exe).

FILEVERSION MAPPING (C45b, recorded here and in ADR-021 D2's slice notes):
X.Y.Z[-pre] -> X.Y.Z.N, each part 0..65535, where N orders like semver:

  -alpha.K -> 1000 + K      -beta.K -> 2000 + K      -rc.K -> 3000 + K
  (a bare -alpha / -beta / -rc is K = 0; K is 0..999)
  release  -> 9000          anything else (dev.1, beta.1.2) is refused

so 1.0.0-beta.1 -> 1.0.0.2001 and 1.0.0 -> 1.0.0.9000, and a release sorts
after every prerelease of the same X.Y.Z.

  python tools/stamp_version.py --check   exit 1 on any drift (the default)
  python tools/stamp_version.py --write   stamp the two package.json files and
                                          the builder buildVersion, then check;
                                          idempotent, ASCII + LF
  python tools/stamp_version.py --check --bundle DIR --package FILE
                                          also check that FILE's
                                          amberstoneBackendPin names DIR's
                                          backend manifest (C45b)

Only the top-level "version" value (and the buildVersion line) is rewritten,
in place, so the files keep their formatting. The backend manifest and
/api/health read core/version.py directly and need no stamp. ENGINE_VERSION
(Daemon Slayer) is not a carrier. A release is a vX.Y.Z tag cut by hand
later; this script never tags.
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
# version in the built exe. buildVersion is NOT one: it is the FileVersion
# carrier (C45b), required to equal windows_file_version(RC_VERSION).
_BUILDER_OVERRIDE_RE = re.compile(r"^(extraMetadata)\s*:", re.MULTILINE)
# The top-level buildVersion line, quoted or bare.
_BUILD_VERSION_RE = re.compile(r'^buildVersion:[ \t]*"?([^"\n]*?)"?[ \t]*$',
                               re.MULTILINE)
# --write puts a missing buildVersion line directly after this comment line,
# and refuses (never guesses a spot) when neither exists.
BUILD_VERSION_MARKER = "# buildVersion: written by tools/stamp_version.py --write"
# FileVersion 4th part per prerelease stage; a release is RELEASE_BUILD.
_STAGE_BASE = {"alpha": 1000, "beta": 2000, "rc": 3000}
RELEASE_BUILD = 9000
_MAX_STAGE_NUM = 999
_MAX_WIN_PART = 65535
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


# The FILEVERSION MAPPING in the module docstring. A version it does not map
# raises ValueError (the release must use a mapped prerelease form).
def windows_file_version(version: str) -> str:
    """Return the four-part numeric exe FileVersion for semver `version`."""
    return ".".join(str(p) for p in _win_parts(str(version)))


def _win_parts(v: str) -> list[int]:
    if not version_mod.SEMVER_RE.match(v):
        msg = f"FileVersion: {v!r} is not semver X.Y.Z[-pre]"
        raise ValueError(msg)
    core, _, pre = v.partition("-")
    parts = [int(p) for p in core.split(".")]
    if pre:
        stage, _, num = pre.partition(".")
        if stage not in _STAGE_BASE or (num and not num.isdigit()):
            msg = (f"FileVersion: prerelease {pre!r} is not alpha[.K], beta[.K] or "
                   "rc[.K]")
            raise ValueError(msg)
        k = int(num) if num else 0
        if k > _MAX_STAGE_NUM:
            msg = f"FileVersion: prerelease number {k} is above {_MAX_STAGE_NUM}"
            raise ValueError(msg)
        build = _STAGE_BASE[stage] + k
    else:
        build = RELEASE_BUILD
    parts.append(build)
    if any(p > _MAX_WIN_PART for p in parts):
        msg = f"FileVersion: a part of {v!r} is above {_MAX_WIN_PART}"
        raise ValueError(msg)
    return parts


def exe_versions(version: str) -> dict[str, str]:
    """Return the exe version strings ADR-021 D2 wants for semver `version`."""
    return {"FileVersion": windows_file_version(version),
            "ProductVersion": str(version)}


def _builder_text(root: Path) -> str | None:
    try:
        return (Path(root) / BUILDER_YML).read_text(encoding="utf-8")
    except OSError:
        return None


def builder_overrides(root: Path = _PROJECT_ROOT) -> list[str]:
    """Return the top-level electron-builder.yml keys that override the version."""
    text = _builder_text(root)
    return [] if text is None else _BUILDER_OVERRIDE_RE.findall(text)


def builder_build_version(root: Path = _PROJECT_ROOT) -> str | None:
    """Return electron-builder.yml's top-level buildVersion, or None."""
    text = _builder_text(root)
    found = [] if text is None else _BUILD_VERSION_RE.findall(text)
    return found[0] if len(found) == 1 else None


def _builder_drift(root: Path, source: str) -> list[tuple[str, str]]:
    bad = [(BUILDER_YML, f"`{key}` overrides the package.json version in the exe")
           for key in builder_overrides(root)]
    try:
        want = windows_file_version(source)
    except ValueError as exc:
        return [*bad, (BUILDER_YML, str(exc))]
    have = builder_build_version(root)
    if have != want:
        msg = (f"buildVersion (the exe FileVersion) holds {have!r}, "
               f"windows_file_version({source!r}) is {want!r}")
        bad.append((BUILDER_YML, msg))
    return bad


def drift(root: Path = _PROJECT_ROOT) -> list[tuple[str, str]]:
    """Return every disagreement as (carrier, message); [] when all agree."""
    root = Path(root)
    source = version_mod.read_rc_version(root)
    if not source or not version_mod.SEMVER_RE.match(source):
        return [(SOURCE, f"RC_VERSION {source!r} is not semver X.Y.Z[-pre]")]
    bad = [(name, f"holds {value!r}, {SOURCE} holds {source!r}")
           for name, value in read_carriers(root).items() if value != source]
    return bad + _builder_drift(root, source)


# C45b: `package_json`'s amberstoneBackendPin against `bundle_dir`'s backend
# manifest (tools/build_portable.py shell_pin_problems holds the rule).
def pin_drift(bundle_dir: Path, package_json: Path) -> list[tuple[str, str]]:
    """Return (carrier, message) per backend pin disagreement; [] when they agree."""
    problems = build_portable.shell_pin_problems(Path(package_json), Path(bundle_dir))
    return [(str(package_json), msg) for msg in problems]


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
    file_version = windows_file_version(source)
    planned = []
    for rel in PACKAGE_FILES:
        path = root / rel
        raw = path.read_bytes()
        text = raw.decode("ascii").replace("\r\n", "\n")
        planned.append((rel, path, raw, _stamp_text(text, source).encode("ascii")))
    path = root / BUILDER_YML
    raw = path.read_bytes()
    text = raw.decode("ascii").replace("\r\n", "\n")
    planned.append((BUILDER_YML, path, raw,
                    _stamp_builder_text(text, file_version).encode("ascii")))
    # Every carrier is computed (and refused) before the first byte is written.
    changed = []
    for rel, path, raw, data in planned:
        if data != raw:
            polled_json.atomic_write_bytes(path, data)
            changed.append(rel)
    return changed


# Return electron-builder.yml `text` with its top-level buildVersion set:
# replace the one existing line, else insert it right after
# BUILD_VERSION_MARKER; refuse a duplicate key or a missing marker.
def _stamp_builder_text(text: str, file_version: str) -> str:
    line = f'buildVersion: "{file_version}"'
    found = list(_BUILD_VERSION_RE.finditer(text))
    if len(found) > 1:
        msg = f"{BUILDER_YML} holds more than one buildVersion line"
        raise ValueError(msg)
    if found:
        m = found[0]
        return text[:m.start()] + line + text[m.end():]
    at = text.find(BUILD_VERSION_MARKER + "\n")
    if at == -1 or (at and text[at - 1] != "\n"):
        msg = (f"{BUILDER_YML} has no buildVersion line and no "
               f"{BUILD_VERSION_MARKER!r} line to put one after")
        raise ValueError(msg)
    end = at + len(BUILD_VERSION_MARKER) + 1
    return text[:end] + line + "\n" + text[end:]


def main(argv: Sequence[str] | None = None) -> int:
    """Run --check (default) or --write; return the process exit code."""
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true",
                      help="exit 1 when any carrier disagrees (default)")
    mode.add_argument("--write", action="store_true",
                      help="stamp the package.json carriers and the builder "
                           "buildVersion, then check")
    ap.add_argument("--bundle", type=Path, default=None,
                    help="a built backend bundle (tools/build_portable.py output)")
    ap.add_argument("--package", type=Path, default=None,
                    help="the shell package.json whose amberstoneBackendPin must name "
                         "--bundle's backend manifest")
    ap.add_argument("--root", type=Path, default=_PROJECT_ROOT, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    if (args.bundle is None) != (args.package is None):
        ap.error("--bundle and --package go together")
    if args.bundle is not None:
        bad = pin_drift(args.bundle, args.package)
        for name, msg in bad:
            sys.stderr.write(f"DRIFT {name}: {msg}\n")
        if bad:
            return 1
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
