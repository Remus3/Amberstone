"""The phone push is RETIRED (operator order 2026-12-08, s185 C16).

RC is single-machine and loopback-only. core/operator_push used to publish to
a self-hosted push server reachable only over a private overlay network; that
transport is gone, so the notifier was removed rather than left disabled.

What this file pins:
* core/operator_push imports no network module and performs no network I/O -
  every socket / urllib / http.client entry point is made to fail the test if
  it is touched, then every public callable of the module is driven;
* core/operator_notify's default chain is the desktop toast plus the jsonl
  floor and nothing else, and it no longer reaches for core/operator_push;
* the push config template is gone, and nothing to arm remains;
* ``sweep_refusal`` (kept for the sibling-name sweep tests) still fails closed.
"""
from __future__ import annotations

import ast
import http.client
import importlib
import socket
import urllib.request
from pathlib import Path

import pytest

from core import operator_notify as on
from core import operator_push as op

ROOT = Path(__file__).resolve().parents[1]
SIBLING = "zqxwvsibling"  # synthetic needle, armed via RC_MOON_SYNC_REPOS

_NETWORK_MODULES = {"socket", "ssl", "urllib", "http", "requests", "httpx",
                    "aiohttp", "websockets", "smtplib", "ftplib"}


class _NetworkTouchedError(AssertionError):
    """A retired push path reached for the network."""


def _deny(*_a, **_k):
    msg = "network I/O attempted by a retired push path"
    raise _NetworkTouchedError(msg)


@pytest.fixture
def no_network(monkeypatch):
    """Every network entry point fails the test if it is called."""
    monkeypatch.setattr(socket, "socket", _deny)
    monkeypatch.setattr(socket, "create_connection", _deny)
    monkeypatch.setattr(socket, "getaddrinfo", _deny)
    monkeypatch.setattr(urllib.request, "urlopen", _deny)
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", _deny)
    monkeypatch.setattr(http.client.HTTPConnection, "connect", _deny)
    monkeypatch.setattr(http.client.HTTPSConnection, "connect", _deny)


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    monkeypatch.setenv("RC_MOON_SYNC_REPOS", str(tmp_path / "fakeroot" / SIBLING))
    monkeypatch.delenv("RC_MOON_SYNC_NARROWED_NAMES", raising=False)
    monkeypatch.setenv(on.JSONL_ENV, str(tmp_path / "floor.jsonl"))


def _imports(rel):
    tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    return names


def test_the_deny_fixture_is_live(no_network):
    """Positive control: the fixture really does trip on a network call."""
    with pytest.raises(_NetworkTouchedError):
        socket.create_connection(("127.0.0.1", 9), timeout=1)
    with pytest.raises(_NetworkTouchedError):
        urllib.request.urlopen("http://127.0.0.1:9/", timeout=1)  # noqa: S310 - denied before any I/O


def test_operator_push_imports_no_network_module():
    found = _imports("core/operator_push.py") & _NETWORK_MODULES
    assert not found, f"core/operator_push.py imports {sorted(found)}"


def test_operator_push_public_surface_does_no_network_io(no_network):
    mod = importlib.reload(op)
    assert mod.RETIRED is True
    assert "retired" in mod.RETIRED_DETAIL
    public = sorted(n for n in vars(mod) if not n.startswith("_") and callable(vars(mod)[n])
                    and getattr(vars(mod)[n], "__module__", "") == mod.__name__)
    assert public == ["sweep_refusal"], public
    assert mod.sweep_refusal("plain text, nothing to find") is None
    refused = mod.sweep_refusal(f"merged from {SIBLING} today")
    assert refused and "refused" in refused
    assert SIBLING not in refused


def test_nothing_to_arm_remains():
    for gone in ("NtfyNotifier", "from_config", "publish", "poll", "fleet_deliver",
                 "CONFIG_ENV", "DEFAULT_CONFIG"):
        assert not hasattr(op, gone), gone
    assert not (ROOT / "config" / "push_notify.example.json").exists()


def test_sweep_refusal_still_fails_closed(monkeypatch, tmp_path):
    monkeypatch.delenv("RC_MOON_SYNC_REPOS")
    refused = op.sweep_refusal("harmless text", root=tmp_path)
    assert refused and "refused" in refused


def test_default_chain_is_toast_then_floor_only():
    chain = on.default_chain()
    assert [m.name for m in chain.notifiers] == ["toast", "jsonl"]
    assert "operator_push" not in (ROOT / "core" / "operator_notify.py").read_text(encoding="utf-8")


def test_notify_reaches_the_floor_with_the_network_denied(no_network, tmp_path):
    ok, detail = on.notify("Live flip ready", "drain ready")
    assert ok, detail
    assert "jsonl: appended" in detail
    assert (tmp_path / "floor.jsonl").read_text(encoding="utf-8").count("\n") == 1
