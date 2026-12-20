# arch: WA9 runtime-state root resolver (install dir vs per-user data) | section=core | frozen=no
r"""WA9 (ADR-021 D7, s185 C45a): the ONE resolver for where RC writes runtime state.

An app update replaces the install dir, and a per-user install may be
read-only, so in the packaged profile every file the backend writes at
runtime (ops/runtime/*, logs/, data/ caches and databases, signal files,
token files) belongs under the per-user data folder, never the install dir.
Read-only shipped data (champion tables, DDragon snapshots, web assets)
stays in the install dir and is still read through ``install_root()``.

The switch is ONE environment variable, ``RC_STATE_ROOT``:

- unset (or empty, or a relative path): ``state_root()`` is the install
  root, the checkout this file lives in. The dev profile never sets it, so a
  dev run writes exactly where it always did.
- an absolute path: ``state_root()`` is that folder. The service host sets it
  for every service it spawns in the packaged profile
  (ops/launcher/service_host.py ``resolve_state_root``), and every RC
  process below a service (main.py under the supervisor, the vision server
  and DS under their watchdogs) inherits it.

The layout under the state root mirrors the install root (``ops/runtime``,
``logs``, ``data``, ``config``), so routing a writer is a change of ROOT,
never of relative path.

Target root (ADR-021 D7): "User data, settings, logs and runtime state live
under app.getPath('userData') (%APPDATA%\Amberstone)". D7 names the userData
folder but no sub-folder for the backend, so the backend's share is
``<userData>\backend`` (decision s185 C45a; alternatives: the userData root
itself, which mixes the shell's own files with the backend's; %LOCALAPPDATA%,
which D7 does not name. Why: one folder the shell can hand over whole,
beside the shell's own state, and roaming like the rest of userData). The
shell, which owns userData, hands the path over in ``RC_STATE_ROOT``;
without one the host derives the same folder from %APPDATA%
(``default_packaged_root``), but only for an installed bundle
(``is_installed_bundle``), so a test or dev run of the packaged profile
never writes into the real per-user folder.

Stdlib only and no RC import: the service host loads this file by path
under ``python -I`` with no RC package on sys.path.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

STATE_ROOT_ENV = "RC_STATE_ROOT"
# ADR-021 D7: userData = %APPDATA%\Amberstone (productName "Amberstone").
PRODUCT_DIR = "Amberstone"
BACKEND_DIR = "backend"
PROFILES = ("packaged", "dev")
# Written at the root of every staged backend bundle (tools/build_portable.py,
# WA13) and read by the updater as the install's baseline
# (ops/launcher/updater.py INSTALLED_MANIFEST; a test pins the pair).
INSTALLED_MARKER = "backend-manifest.json"

_INSTALL_ROOT = Path(__file__).resolve().parent.parent


def install_root() -> Path:
    """Return the backend root this file ships in (read-only shipped data)."""
    return _INSTALL_ROOT


def _env(environ: Mapping[str, str] | None) -> Mapping[str, str]:
    return os.environ if environ is None else environ


def _absolute_folder(raw: object) -> Path | None:
    r"""Return the folder an environment value names, or None if it names none.

    The value comes from a process RC does not author (the shell, the service
    host, the user's environment), so it is checked here, at the boundary,
    rather than failing later in every writer (s144 true-audit, S144-T-2694
    to S144-T-2696). None for: a non-str value; an empty or blank one; one
    holding a control character (NUL raises ValueError in every file call
    and no Windows path component may hold 0x01-0x1F); a relative one
    (it would resolve against the cwd); and one with no root, such as a
    UNC host with no share (``\\server``): pathlib calls that absolute, but
    joining a sub-path re-anchors it, so ``ops/runtime`` and ``logs`` would
    land on two different shares and neither under the reported root.
    """
    if not isinstance(raw, str):
        return None
    raw = raw.strip()
    if not raw or any(ord(ch) < 0x20 for ch in raw):
        return None
    p = Path(raw)
    return p if p.is_absolute() and p.root else None


def state_root_override(environ: Mapping[str, str] | None = None) -> Path | None:
    """Return the absolute folder ``RC_STATE_ROOT`` names, else None.

    A relative value is ignored on purpose: it would resolve against the
    process cwd, which is the install dir for every service. So is any value
    that names no folder (``_absolute_folder``): the state root then falls
    back exactly as for an unset one.
    """
    return _absolute_folder(_env(environ).get(STATE_ROOT_ENV))


def state_root(environ: Mapping[str, str] | None = None) -> Path:
    """Return where runtime state is written: ``RC_STATE_ROOT`` or the install root."""
    override = state_root_override(environ)
    return override if override is not None else _INSTALL_ROOT


def state_path(*parts: str, environ: Mapping[str, str] | None = None) -> Path:
    """Return ``state_root() / parts``: a runtime file at its install-relative path."""
    return state_root(environ).joinpath(*parts)


def runtime_dir(environ: Mapping[str, str] | None = None) -> Path:
    """Return ``<state root>/ops/runtime``."""
    return state_path("ops", "runtime", environ=environ)


def logs_dir(environ: Mapping[str, str] | None = None) -> Path:
    """Return ``<state root>/logs``."""
    return state_path("logs", environ=environ)


def data_dir(environ: Mapping[str, str] | None = None) -> Path:
    """Return ``<state root>/data``, the WRITABLE data folder (caches, databases)."""
    return state_path("data", environ=environ)


def default_packaged_root(environ: Mapping[str, str] | None = None) -> Path | None:
    r"""Return ``%APPDATA%\Amberstone\backend`` (ADR-021 D7), or None without a usable APPDATA."""
    base = _absolute_folder(_env(environ).get("APPDATA"))
    return None if base is None else base / PRODUCT_DIR / BACKEND_DIR


def is_installed_bundle(install: Path) -> bool:
    """Report whether ``install`` is a staged backend bundle (it ships the marker)."""
    return (Path(install) / INSTALLED_MARKER).is_file()


def resolve_for_profile(profile: str, install: Path,
                        environ: Mapping[str, str] | None = None) -> Path:
    """Return the state root a service host running ``profile`` hands its services.

    dev: the install root (the operator's checkout), whatever the
    environment says. packaged: the shell's ``RC_STATE_ROOT``; else, for an
    installed bundle (``is_installed_bundle``), ``default_packaged_root``.
    Otherwise the install root, the pre-WA9 behaviour: a packaged-profile
    run against a tree that is not a staged bundle (a checkout, a test tree)
    never writes into the real per-user folder, and neither does a box with
    no APPDATA.

    Raises:
        ValueError: ``profile`` is not one of ``PROFILES``.

    """
    if profile not in PROFILES:
        msg = f"unknown profile {profile!r}; expected one of {PROFILES}"
        raise ValueError(msg)
    install = Path(install)
    if profile == "dev":
        return install
    override = state_root_override(environ)
    if override is not None:
        return override
    default = default_packaged_root(environ) if is_installed_bundle(install) else None
    return default if default is not None else install
