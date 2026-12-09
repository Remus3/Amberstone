"""tools/build_shell.py - the Amberstone release shell build (s185 C45b, REL-5 B).

ADR-021 D1: the rc-shell NSIS installer is the primary artifact and bundles
the backend (`extraResources` -> resources/backend). This script is the ONE
release path that builds it, outside the repo, with every build-time rule
the shell needs and electron-builder alone does not give:

  1. VERSION (D2). `tools/stamp_version.py --check` must pass (every carrier
     equals core/version.py, electron-builder.yml buildVersion = the numeric
     FileVersion). After the --dir pack, rc-shell/scripts/exe_version.js
     writes the semver ProductVersion string (electron-builder 26.18 writes
     a numeric one and no config key reaches it), and the exe is read back
     through the Windows VersionInfo (FileVersion numeric, ProductVersion
     semver).
  2. BACKEND PIN (D3). tools/build_portable.py --distribution builds the
     backend into <out>/stage/dist/portable_staging (the electron-builder.yml
     `extraResources` source, relative to the staged shell) and writes the
     amberstoneBackendPin of the manifest it wrote into the STAGED shell
     package.json; the pin is read back out of the packed app.asar.
  3. KEY-FREE (D4). build_portable refuses a key file or key content.
  4. ELECTRON DIST. electron-builder downloads its own Electron (never a
     local electronDist, which keeps default_app.asar in resources/), with
     the download cache passed as `-c.electronDownload.cache` and every cache
     env var (ELECTRON_CACHE, electron_config_cache, ELECTRON_BUILDER_CACHE)
     pinned under <sidecar>/RC/Tools, never %LOCALAPPDATA%. The packed
     resources/ must hold app.asar and no default_app.asar.
  5. INSTALLER (--nsis): electron-builder `--win nsis --prepackaged` over the
     checked folder, so the installer carries exactly the exe read back.

Usage (from the repo root; the tree must be committed, build_portable refuses
dirty shipped files):
  python tools/build_shell.py --out <dir outside the repo> [--node-modules DIR]
         [--no-embed | --python-embed DIR] [--nsis]

--node-modules copies an existing rc-shell node_modules (read-only source)
into the stage; without it `npm ci` runs in the stage with the npm cache under
Tools. Exit 0 built and read back, 1 refused or failed.
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
import shutil
import struct
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import NoReturn

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from tools import build_portable as bp  # noqa: E402
from tools import stamp_version as sv  # noqa: E402

SHELL_DIR = "rc-shell"
ELECTRON_CACHE_NAME = "electron-cache"
BUILDER_CACHE_NAME = "electron-builder-cache"
NPM_CACHE_NAME = "npm-cache"
TOOLS_ENV = "RC_TOOLS_DIR"
EXE_NAME = "Amberstone.exe"
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_STEP_TIMEOUT_S = 3600   # npm ci or an electron-builder pack; a hung child fails
_ASAR_HEAD = 8   # two uint32: 4, then the header pickle size


class ShellBuildError(RuntimeError):
    """A refused or failed shell build."""


@dataclass(frozen=True)
class ShellBuild:
    """One release shell build: the paths and the backend runtime mode."""

    root: Path
    out: Path
    tools_dir: Path
    node_modules: Path | None = None
    embed: str = "none"
    embed_dir: Path | None = None
    nsis: bool = False
    skip_lfs_pointers: bool = False


def _fail(msg: str) -> NoReturn:
    raise ShellBuildError(msg)


def _say(msg: str) -> None:
    sys.stdout.write(f"  build_shell  {msg}\n")
    sys.stdout.flush()


def _exe(name: str) -> str:
    found = shutil.which(name)
    if found is None:
        _fail(f"{name} not found on PATH")
    return found


# --------------------------------------------------------------------------- #
# Caches: <sidecar>/RC/Tools, never %LOCALAPPDATA%
# --------------------------------------------------------------------------- #
# RC_TOOLS_DIR wins; else the fleet kit's <sidecar root>/RC/Tools.
def default_tools_dir(env: dict | None = None) -> Path:
    """Return the cache root for the shell build."""
    env = dict(os.environ) if env is None else env
    override = (env.get(TOOLS_ENV) or "").strip().strip('"')
    if override:
        return Path(override)
    kit = importlib.import_module("ops.fleet_kit.fleet_lanes")
    got = kit.sidecar_dir("RC", "Tools", root=kit.sidecar_root(environ=env) or "")
    if got is None:
        _fail(f"Tools dir unresolved: set {TOOLS_ENV} or the fleet sidecar root "
              "(it must hold an RC folder)")
    return Path(got)


def _under(child: Path, parent: Path) -> bool:
    c, p = Path(child).absolute(), Path(parent).absolute()
    return c == p or p in c.parents


# electron-builder 26 reads its Electron download cache from
# electronDownload.cache (builder_args), not from ELECTRON_CACHE; the env vars
# still pin @electron/get (the electron postinstall), the builder binaries
# (NSIS, 7zip) and npm. The stage never runs the electron npm binary, so npm
# ci is told not to fetch one into a default cache.
def builder_env(base: dict, tools_dir: Path) -> dict:
    """Return a copy of `base` with every cache pinned under `tools_dir`."""
    tools_dir = Path(tools_dir)
    local = (base.get("LOCALAPPDATA") or "").strip()
    if not tools_dir.is_absolute():
        _fail(f"Tools dir must be absolute: {tools_dir}")
    if local and _under(tools_dir, Path(local)):
        _fail(f"Tools dir {tools_dir} is under LOCALAPPDATA; caches go under "
              "<sidecar>/RC/Tools only")
    env = dict(base)
    electron_cache = str(tools_dir / ELECTRON_CACHE_NAME)
    env["ELECTRON_CACHE"] = electron_cache
    env["electron_config_cache"] = electron_cache
    env["ELECTRON_BUILDER_CACHE"] = str(tools_dir / BUILDER_CACHE_NAME)
    env["npm_config_cache"] = str(tools_dir / NPM_CACHE_NAME)
    env["ELECTRON_SKIP_BINARY_DOWNLOAD"] = "1"
    return env


def builder_args(targets: list, tools_dir: Path, out_dir: Path) -> list:
    """Return electron-builder CLI args: Windows, `targets`, its own Electron."""
    return ["--win", *targets,
            f"-c.electronDownload.cache={Path(tools_dir) / ELECTRON_CACHE_NAME}",
            f"-c.directories.output={Path(out_dir)}"]


# A local electronDist packs that copy as-is, default_app.asar included
# (electron-builder deletes it only after its own download).
def electron_dist_problems(yml_text: str) -> list:
    """Return a problem per electronDist line in the builder config."""
    return [f"electron-builder.yml line {i}: electronDist (use electron-builder's "
            "own Electron download)"
            for i, line in enumerate(yml_text.splitlines(), 1)
            if line.lstrip().startswith("electronDist")]


# --------------------------------------------------------------------------- #
# Read-back
# --------------------------------------------------------------------------- #
# asar: uint32 4, uint32 N (the header pickle size); the header pickle is
# uint32 payload size, uint32 string length L, then L bytes of JSON; file
# data starts at 8 + N and each entry's offset is relative to it.
def asar_read(path: Path, name: str) -> bytes:
    """Return the bytes of `name` (a forward-slash path) inside asar `path`."""
    try:
        with Path(path).open("rb") as fh:
            _, pickle_size = struct.unpack("<II", fh.read(_ASAR_HEAD))
            pickle = fh.read(pickle_size)
            _, str_len = struct.unpack("<II", pickle[:_ASAR_HEAD])
            header = json.loads(pickle[_ASAR_HEAD:_ASAR_HEAD + str_len].decode("utf-8"))
            node = _asar_entry(header, name, path)
            fh.seek(_ASAR_HEAD + pickle_size + int(node["offset"]))
            data = fh.read(int(node["size"]))
    except (OSError, ValueError, struct.error) as exc:
        _fail(f"{path}: unreadable asar: {exc}")
    if len(data) != int(node["size"]):
        _fail(f"{path}: {name} is truncated")
    return data


def _asar_entry(header: dict, name: str, path: Path) -> dict:
    node = header
    for part in PurePosixPath(name).parts:
        files = node.get("files") if isinstance(node, dict) else None
        node = files.get(part) if isinstance(files, dict) else None
        if node is None:
            _fail(f"{path}: no {name}")
    if node.get("unpacked") or "offset" not in node:
        _fail(f"{path}: {name} is not a packed file")
    return node


def packaged_problems(unpacked: Path) -> list:
    """Return what is wrong with a packed win-unpacked folder's resources/."""
    res = Path(unpacked) / "resources"
    problems = []
    if not (res / "app.asar").is_file():
        problems.append("resources/app.asar missing (the app must load from the asar)")
    if (res / "default_app.asar").exists():
        problems.append("resources/default_app.asar present (a local Electron copy "
                        "was packed; electron-builder's own download removes it)")
    return problems


# The strings Explorer and (Get-Item).VersionInfo show.
def exe_version_info(exe: Path) -> dict:
    """Return {FileVersion, ProductVersion} as Windows reports them."""
    script = ("$v=(Get-Item -LiteralPath $env:RC_BUILD_SHELL_EXE).VersionInfo;"
              "ConvertTo-Json @{FileVersion=$v.FileVersion;"
              "ProductVersion=$v.ProductVersion}")
    env = dict(os.environ, RC_BUILD_SHELL_EXE=str(exe))
    r = subprocess.run([_exe("powershell.exe"), "-NoProfile", "-NonInteractive",
                        "-Command", script], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=env,
                       timeout=120, check=False, creationflags=_NO_WINDOW)
    if r.returncode != 0:
        _fail(f"VersionInfo read failed: {r.stderr.strip()[:300]}")
    return json.loads(r.stdout)


# --------------------------------------------------------------------------- #
# Build
# --------------------------------------------------------------------------- #
def _run(cmd: list, cwd: Path, env: dict, what: str) -> None:
    _say(f"{what}: {' '.join(str(c) for c in cmd[:4])} ...")
    r = subprocess.run([str(c) for c in cmd], cwd=str(cwd), env=env, check=False,
                       timeout=_STEP_TIMEOUT_S, creationflags=_NO_WINDOW)
    if r.returncode != 0:
        _fail(f"{what} failed (exit {r.returncode})")


def _tracked_shell_files(root: Path) -> list:
    cmd = [_exe("git"), "-C", str(root), "ls-files", "-z", "--", SHELL_DIR]
    r = subprocess.run(cmd, capture_output=True, check=False, timeout=120,
                       creationflags=_NO_WINDOW)
    files = [f for f in r.stdout.decode("utf-8").split("\0") if f]
    if r.returncode != 0 or not files:
        _fail("git ls-files rc-shell failed or was empty")
    return files


# Copy the tracked rc-shell files into <stage>/rc-shell (a kept node_modules
# survives a rebuild) and give it a node_modules: copied, else `npm ci`.
def stage_shell(root: Path, stage: Path, node_modules: Path | None, env: dict) -> Path:
    """Stage the shell project for electron-builder; return its folder."""
    shell = stage / SHELL_DIR
    keep = shell / "node_modules"
    for child in (shell.iterdir() if shell.is_dir() else ()):
        if child != keep:
            _remove(child)
    for rel in _tracked_shell_files(root):
        dst = stage / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / rel, dst)
    if keep.is_dir():
        return shell
    if node_modules is not None:
        _say(f"copying node_modules from {node_modules}")
        shutil.copytree(node_modules, keep, symlinks=True)
    else:
        _run([_exe("npm.cmd" if os.name == "nt" else "npm"), "ci", "--no-audit",
              "--no-fund"], shell, env, "npm ci")
    return shell


def _remove(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink()


def _preflight(job: ShellBuild) -> dict:
    if _under(job.out, job.root) or _under(job.root, job.out):
        _fail("--out must be outside the repo (and not hold it)")
    bad = sv.drift(job.root)
    if bad:
        _fail("version drift (run tools/stamp_version.py --write): "
              + "; ".join(f"{n}: {m}" for n, m in bad))
    yml = (job.root / SHELL_DIR / "electron-builder.yml").read_text(encoding="utf-8")
    bad_dist = electron_dist_problems(yml)
    if bad_dist:
        _fail("; ".join(bad_dist))
    return sv.exe_versions(sv.version_mod.read_rc_version(job.root))


def _backend(job: ShellBuild, stage: Path, pkg: Path) -> dict:
    backend = stage / "dist" / "portable_staging"
    rc = bp.build(job.root, backend, embed=job.embed, embed_dir=job.embed_dir,
                  distribution=True, shell_package=pkg,
                  skip_lfs_pointers=job.skip_lfs_pointers)
    if rc != 0:
        _fail(f"backend build refused (build_portable exit {rc})")
    bad = sv.pin_drift(backend, pkg)
    if bad:
        _fail("; ".join(m for _, m in bad))
    return bp.backend_pin(backend)


def _readback(unpacked: Path, want: dict, pin: dict) -> list:
    problems = packaged_problems(unpacked)
    info = exe_version_info(unpacked / EXE_NAME)
    problems.extend(f"{EXE_NAME} {key} reads {info.get(key)!r}, want {value!r}"
                    for key, value in want.items() if info.get(key) != value)
    res = unpacked / "resources"
    packed = json.loads(asar_read(res / "app.asar", "package.json")).get(bp.PIN_KEY)
    if packed != pin:
        problems.append(f"packed package.json {bp.PIN_KEY} {packed!r} != {pin!r}")
    shipped = bp.backend_pin(res / "backend")
    if shipped != pin:
        problems.append(f"resources/backend manifest pin {shipped!r} != {pin!r}")
    if not problems:
        _say(f"read back: {EXE_NAME} FileVersion {info['FileVersion']} ProductVersion "
             f"{info['ProductVersion']}; no default_app.asar; {bp.PIN_KEY} "
             f"{pin['version']} {pin['manifestSha256']}")
    return problems


def _installer(job: ShellBuild, shell: Path, env: dict, packed: Path) -> None:
    cli = shell / "node_modules" / "electron-builder" / "cli.js"
    unpacked = packed / "win-unpacked"
    args = builder_args(["nsis", "--prepackaged", str(unpacked)], job.tools_dir, packed)
    _run([_exe("node"), cli, *args], shell, env, "electron-builder nsis")
    setups = sorted(packed.glob("*Setup*.exe"))
    if not setups:
        _fail("no installer exe written")
    info = exe_version_info(setups[-1])
    _say(f"installer {setups[-1].name}: FileVersion {info.get('FileVersion')} "
         f"ProductVersion {info.get('ProductVersion')}")


def _build(job: ShellBuild, base_env: dict) -> None:
    env = builder_env(base_env, job.tools_dir)
    want = _preflight(job)
    stage = job.out / "stage"
    stage.mkdir(parents=True, exist_ok=True)
    shell = stage_shell(job.root, stage, job.node_modules, env)
    pin = _backend(job, stage, shell / "package.json")
    node = _exe("node")
    packed = job.out / "dist"
    cli = shell / "node_modules" / "electron-builder" / "cli.js"
    _run([node, cli, *builder_args(["--dir"], job.tools_dir, packed)], shell, env,
         "electron-builder --dir")
    unpacked = packed / "win-unpacked"
    _run([node, shell / "scripts" / "exe_version.js", unpacked / EXE_NAME,
          "--file-version", want["FileVersion"],
          "--product-version", want["ProductVersion"]], shell, env, "exe version")
    problems = _readback(unpacked, want, pin)
    if problems:
        _fail("packed build read-back failed: " + "; ".join(problems))
    if job.nsis:
        _installer(job, shell, env, packed)


def build(job: ShellBuild, base_env: dict | None = None) -> int:
    """Build, pack and read back the release shell; return the exit code."""
    job = ShellBuild(**{**job.__dict__, "root": Path(job.root).resolve(),
                        "out": Path(job.out).resolve()})
    try:
        _build(job, dict(os.environ) if base_env is None else base_env)
    except (ShellBuildError, bp.BundleError, OSError, ValueError) as exc:
        sys.stderr.write(f"  ERROR   {exc}\n")
        return 1
    return 0


def main(argv: list | None = None) -> int:
    """Parse the CLI and run build(); return the exit code."""
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", required=True, help="build root, outside the repo")
    ap.add_argument("--tools-dir", default=None,
                    help=f"cache root (default {TOOLS_ENV}, else <sidecar>/RC/Tools)")
    ap.add_argument("--node-modules", default=None,
                    help="an existing rc-shell node_modules to copy (read-only source)")
    ap.add_argument("--nsis", action="store_true", help="also build the NSIS installer")
    ap.add_argument("--skip-lfs-pointers", action="store_true",
                    help="omit git-lfs pointer files from the backend (build_portable)")
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--no-embed", action="store_true",
                       help="backend without the embedded runtime (cannot start alone)")
    group.add_argument("--python-embed", default=None, metavar="DIR",
                       help="reuse a prebuilt runtime (verified against the lock)")
    args = ap.parse_args(argv)
    try:
        tools = Path(args.tools_dir) if args.tools_dir else default_tools_dir()
    except ShellBuildError as exc:
        sys.stderr.write(f"  ERROR   {exc}\n")
        return 1
    embed = "none" if args.no_embed else ("dir" if args.python_embed else "build")
    return build(ShellBuild(
        root=_PROJECT_ROOT, out=Path(args.out), tools_dir=tools,
        node_modules=Path(args.node_modules) if args.node_modules else None,
        embed=embed, embed_dir=Path(args.python_embed) if args.python_embed else None,
        nsis=args.nsis, skip_lfs_pointers=args.skip_lfs_pointers))


if __name__ == "__main__":
    sys.exit(main())
