"""The phone push is RETIRED and REMOVED (operator order 2026-12-08, s185 C16 + C40).

RC is single-machine and loopback-only. core/operator_push used to publish to
a self-hosted push server reachable only over a private overlay network; that
transport is gone. C16 cut the module to a stub; C40 deleted the stub (its
last caller was a test), so git history is the only copy.

What this file pins:
* core/operator_push.py is gone and does not import;
* core/operator_notify's default chain is the desktop toast plus the jsonl
  floor and nothing else, and it never names core/operator_push;
* notify() reaches the floor with every network entry point denied;
* the push config template is gone, and nothing to arm remains.
"""
from __future__ import annotations

import http.client
import importlib
import socket
import urllib.request
from pathlib import Path

import pytest

from core import operator_notify as on
from tests._module_view import this_thread_only

ROOT = Path(__file__).resolve().parents[1]


class _NetworkTouchedError(AssertionError):
    """A retired push path reached for the network."""


def _deny(*_a, **_k):
    msg = "network I/O attempted by a retired push path"
    raise _NetworkTouchedError(msg)


@pytest.fixture
def no_network(monkeypatch):
    """Every network entry point fails the test if it is called.

    The module-level entry points are scoped to this test's thread (and the
    threads it starts) with this_thread_only (RM-801): core/operator_notify
    imports neither socket nor urllib, so no module-local name exists to bind.
    """
    for mod, name in (
        (socket, "socket"),
        (socket, "create_connection"),
        (socket, "getaddrinfo"),
        (urllib.request, "urlopen"),
    ):
        monkeypatch.setattr(mod, name, this_thread_only(_deny, getattr(mod, name)))
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", _deny)
    monkeypatch.setattr(http.client.HTTPConnection, "connect", _deny)
    monkeypatch.setattr(http.client.HTTPSConnection, "connect", _deny)


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    monkeypatch.setenv(on.JSONL_ENV, str(tmp_path / "floor.jsonl"))


def test_the_deny_fixture_is_live(no_network):
    """Positive control: the fixture really does trip on a network call."""
    with pytest.raises(_NetworkTouchedError):
        socket.create_connection(("127.0.0.1", 9), timeout=1)
    with pytest.raises(_NetworkTouchedError):
        urllib.request.urlopen("http://127.0.0.1:9/", timeout=1)  # noqa: S310 - denied before any I/O


def test_the_push_module_is_gone():
    assert not (ROOT / "core" / "operator_push.py").exists()
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("core.operator_push")


def test_nothing_to_arm_remains():
    assert not (ROOT / "config" / "push_notify.example.json").exists()


def test_default_chain_is_toast_then_floor_only():
    chain = on.default_chain()
    assert [m.name for m in chain.notifiers] == ["toast", "jsonl"]
    assert "operator_push" not in (ROOT / "core" / "operator_notify.py").read_text(encoding="utf-8")


def test_notify_reaches_the_floor_with_the_network_denied(no_network, tmp_path):
    ok, detail = on.notify("Live flip ready", "drain ready")
    assert ok, detail
    assert "jsonl: appended" in detail
    assert (tmp_path / "floor.jsonl").read_text(encoding="utf-8").count("\n") == 1
