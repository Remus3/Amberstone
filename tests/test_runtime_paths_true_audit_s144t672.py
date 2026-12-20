r"""True-audit pass on core/runtime_paths.py (s144 lane 8, cycle 672).

The resolver takes two values from the environment it does not author,
RC_STATE_ROOT (handed over by the shell / service host) and APPDATA. Its
contract: a value that does not name an absolute folder is ignored, so the
state root falls back exactly as it does for an unset or relative value, and
every helper's result lies UNDER the root it reports.

Findings pinned here (each red on the pre-audit module):

- S144-T-2694: a UNC value with a host but no share (``\\server``) is
  "absolute" to pathlib but has no root, so joining a sub-path re-anchors it:
  ``state_path("ops", "runtime")`` landed on the share ``ops`` and
  ``logs_dir()`` on the share ``logs`` - every sub-folder a different share,
  none of them under ``state_root()``. Same for APPDATA in
  ``default_packaged_root``.
- S144-T-2695: a value holding a control character (NUL or 0x01-0x1F, which
  no Windows path component may hold) was accepted, so every writer failed
  later and far from the cause (ValueError on NUL, OSError on the rest).
- S144-T-2696: a non-str value in a caller-supplied environ raised
  AttributeError / TypeError out of the resolver instead of being ignored.
"""
from __future__ import annotations

import sys
from pathlib import Path, PureWindowsPath

import pytest

from core import runtime_paths as rp

WINDOWS = sys.platform == "win32"
needs_windows = pytest.mark.skipif(not WINDOWS, reason="Windows path grammar")

INSTALL = rp.install_root()


# --- characterization: what must NOT change -------------------------------

@pytest.mark.parametrize("raw", ["", "   ", "relative/dir", "rel"])
def test_unset_empty_and_relative_values_still_fall_back(raw):
    env = {rp.STATE_ROOT_ENV: raw}
    assert rp.state_root_override(env) is None
    assert rp.state_root(env) == INSTALL


def test_missing_key_falls_back():
    assert rp.state_root_override({}) is None
    assert rp.state_root({}) == INSTALL
    assert rp.default_packaged_root({}) is None


def test_absolute_value_is_used_and_stripped(tmp_path):
    env = {rp.STATE_ROOT_ENV: f"  {tmp_path}\n"}
    assert rp.state_root_override(env) == tmp_path
    assert rp.runtime_dir(env) == tmp_path / "ops" / "runtime"
    assert rp.logs_dir(env) == tmp_path / "logs"
    assert rp.data_dir(env) == tmp_path / "data"
    assert rp.state_path("a", "b.json", environ=env) == tmp_path / "a" / "b.json"


@needs_windows
@pytest.mark.parametrize("raw", [
    "C:\\data",
    "\\\\server\\share",
    "\\\\server\\share\\deeper",
    "\\\\?\\C:\\data",
    "\\\\?\\UNC\\server\\share",
])
def test_well_formed_windows_roots_are_accepted(raw):
    env = {rp.STATE_ROOT_ENV: raw}
    assert rp.state_root_override(env) == Path(raw)


@needs_windows
@pytest.mark.parametrize("raw", ["C:", "C:state", "\\state", "/state"])
def test_drive_or_root_relative_windows_values_are_ignored(raw):
    assert rp.state_root_override({rp.STATE_ROOT_ENV: raw}) is None


def test_default_packaged_root_shape(tmp_path):
    env = {"APPDATA": str(tmp_path)}
    assert rp.default_packaged_root(env) == tmp_path / rp.PRODUCT_DIR / rp.BACKEND_DIR
    assert rp.default_packaged_root({"APPDATA": "rel"}) is None


def test_resolve_for_profile_contract(tmp_path):
    install = tmp_path / "install"
    install.mkdir()
    shell = tmp_path / "shell"
    appdata = tmp_path / "appdata"
    env = {rp.STATE_ROOT_ENV: str(shell), "APPDATA": str(appdata)}
    assert rp.resolve_for_profile("dev", install, env) == install
    assert rp.resolve_for_profile("packaged", install, env) == shell
    env_no_shell = {"APPDATA": str(appdata)}
    assert rp.resolve_for_profile("packaged", install, env_no_shell) == install
    (install / rp.INSTALLED_MARKER).write_text("{}", encoding="utf-8")
    assert rp.resolve_for_profile("packaged", install, env_no_shell) == (
        appdata / rp.PRODUCT_DIR / rp.BACKEND_DIR)
    with pytest.raises(ValueError, match="unknown profile"):
        rp.resolve_for_profile("Packaged", install, env)


# --- S144-T-2694: a rootless UNC value re-anchors every sub-path -----------

@needs_windows
@pytest.mark.parametrize("raw", ["\\\\server", "\\\\server\\", "//server"])
def test_rootless_unc_state_root_is_ignored(raw):
    env = {rp.STATE_ROOT_ENV: raw}
    assert rp.state_root_override(env) is None
    assert rp.state_root(env) == INSTALL


@needs_windows
@pytest.mark.parametrize("raw", ["\\\\server", "\\\\server\\"])
def test_rootless_unc_appdata_is_ignored(raw):
    assert rp.default_packaged_root({"APPDATA": raw}) is None


@needs_windows
def test_rootless_unc_would_have_split_the_state_across_shares():
    # The defect itself, measured on the pure path grammar: the joined path
    # leaves the root it was joined to. The resolver must never hand out such
    # a root, whatever pathlib calls "absolute".
    bad = PureWindowsPath("\\\\server")
    assert bad.is_absolute()
    joined = bad.joinpath("ops", "runtime")
    assert joined.anchor != bad.anchor


@pytest.mark.parametrize("raw_suffix", ["", "\\deeper", "/deeper"])
def test_every_helper_stays_under_the_reported_root(tmp_path, raw_suffix):
    env = {rp.STATE_ROOT_ENV: f"{tmp_path}{raw_suffix}"}
    root = rp.state_root(env)
    for p in (rp.runtime_dir(env), rp.logs_dir(env), rp.data_dir(env),
              rp.state_path("config", "x.json", environ=env)):
        assert p.anchor == root.anchor
        assert p.is_relative_to(root)


# --- S144-T-2695: control characters --------------------------------------

@pytest.mark.parametrize("bad", ["\x00", "\x01", "\x1f", "\n", "\t", "\r"])
def test_state_root_with_an_inner_control_character_is_ignored(tmp_path, bad):
    raw = f"{tmp_path}{bad}x"
    env = {rp.STATE_ROOT_ENV: raw}
    assert rp.state_root_override(env) is None
    assert rp.state_root(env) == INSTALL


@pytest.mark.parametrize("bad", ["\x00", "\x07", "\n"])
def test_appdata_with_an_inner_control_character_is_ignored(tmp_path, bad):
    assert rp.default_packaged_root({"APPDATA": f"{tmp_path}{bad}x"}) is None


# --- S144-T-2696: non-str values in a caller-supplied environ --------------

@pytest.mark.parametrize("value", [5, 1.5, b"C:\\x", ["C:\\x"], object()])
def test_non_str_state_root_is_ignored(value):
    env = {rp.STATE_ROOT_ENV: value}
    assert rp.state_root_override(env) is None
    assert rp.state_root(env) == INSTALL


@pytest.mark.parametrize("value", [5, b"C:\\x", ["C:\\x"]])
def test_non_str_appdata_is_ignored(value):
    assert rp.default_packaged_root({"APPDATA": value}) is None


def test_os_environ_is_still_the_default(monkeypatch, tmp_path):
    monkeypatch.setenv(rp.STATE_ROOT_ENV, str(tmp_path))
    assert rp.state_root() == tmp_path
    monkeypatch.delenv(rp.STATE_ROOT_ENV)
    assert rp.state_root() == INSTALL
