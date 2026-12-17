"""core/distribution.py true-audit pass (S144-T-2691): the marker gate fails CLOSED.

is_distribution() is a SECURITY gate, not a display flag: core/anthropic_key.py
reads no local key, core/riot_api.py refuses, core/tft_worker.py drops the key,
tools/lcu_agent.py refuses remote LCU control and dashboard/routes_auto_accept.py
refuses when it is True. HEAD probed the marker with Path.is_file(), which reads
False for a marker that is PRESENT but is not a regular file (a directory, a
dangling link) and for one that cannot be stat'ed at all (os.path.isfile
swallows every OSError) - so a bundle whose marker was damaged, replaced or
locked read as the operator's personal tool and every gate above opened.

Now any entry at the marker name, or any probe error other than a clean
"not found", reads as a distributed build. The personal checkout (no entry)
and the env flag are unchanged.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from core import distribution


@pytest.fixture(autouse=True)
def _no_env_flag(monkeypatch):
    monkeypatch.delenv(distribution.ENV_FLAG, raising=False)


def test_no_marker_is_the_personal_tool(tmp_path):
    assert distribution.is_distribution(tmp_path) is False


def test_regular_marker_file_is_distributed(tmp_path):
    (tmp_path / distribution.MARKER_NAME).write_bytes(b"")
    assert distribution.is_distribution(tmp_path) is True


def test_marker_present_as_a_directory_is_distributed(tmp_path):
    (tmp_path / distribution.MARKER_NAME).mkdir()
    assert distribution.is_distribution(tmp_path) is True


def test_dangling_marker_link_is_distributed(tmp_path):
    link = tmp_path / distribution.MARKER_NAME
    try:
        os.symlink(tmp_path / "gone", link)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation not permitted on this host")
    assert not link.exists()
    assert distribution.is_distribution(tmp_path) is True


@pytest.mark.parametrize("exc", [PermissionError(13, "denied"),
                                 OSError(5, "io error")])
def test_unstatable_marker_fails_closed(tmp_path, monkeypatch, exc):
    target = os.fspath(tmp_path / distribution.MARKER_NAME)
    real_lstat = os.lstat

    def fake_lstat(path, *a, **kw):
        if os.fspath(path) == target:
            raise exc
        return real_lstat(path, *a, **kw)

    monkeypatch.setattr(distribution.os, "lstat", fake_lstat)
    assert distribution.is_distribution(tmp_path) is True


def test_root_that_is_a_file_is_not_a_marker(tmp_path):
    # A root that is not a directory cannot hold a marker: a clean "not found".
    f = tmp_path / "plain.txt"
    f.write_bytes(b"x")
    assert distribution.is_distribution(f) is False


def test_str_root_is_accepted(tmp_path):
    (tmp_path / distribution.MARKER_NAME).write_bytes(b"")
    assert distribution.is_distribution(str(tmp_path)) is True


def test_env_flag_still_forces_on_and_never_off(tmp_path, monkeypatch):
    monkeypatch.setenv(distribution.ENV_FLAG, " Yes ")
    assert distribution.is_distribution(tmp_path) is True
    monkeypatch.setenv(distribution.ENV_FLAG, "0")
    (tmp_path / distribution.MARKER_NAME).mkdir()
    assert distribution.is_distribution(tmp_path) is True


def test_default_root_is_this_checkout_and_unmarked():
    # The operator's own checkout carries no marker (the personal tool).
    assert distribution._PROJECT_ROOT == Path(distribution.__file__).resolve().parent.parent
    assert not os.path.lexists(distribution._PROJECT_ROOT / distribution.MARKER_NAME)
    assert distribution.is_distribution() is False


def test_blank_spike_keys_follows_a_directory_marker(tmp_path, monkeypatch):
    (tmp_path / distribution.MARKER_NAME).mkdir()
    monkeypatch.setattr(distribution, "_PROJECT_ROOT", tmp_path)
    out = distribution.blank_spike_keys(
        {"next_spike": {"lvl": 6}, "callouts": [{"kind": "level_spike"}, {"kind": "drake"}]})
    assert out == {"next_spike": None, "callouts": [{"kind": "drake"}]}
