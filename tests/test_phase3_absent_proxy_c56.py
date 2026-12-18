"""s185 C56: the packaged profile runs no Phase 3, so its proxy paths answered 502.

Measured by C53 on an installed cb7fe9e5a4 build (<sidecar>/RC/Walk/c53): five
dashboard pollers (``/api/activity``, ``/api/locked-champion``, ``/api/trending``,
``/api/env``, ``/api/advisories``) got 502 ``supervisor_unreachable`` on every
tick. Root cause: those GETs are in ``SUPERVISOR_PROXY_PATHS``
(``dashboard/_handler.py``), and ``_proxy_to_supervisor`` forwards them to the
Phase 3 supervisor on ``:8890``; ``ops/launcher/services.json`` lists the
``phase3_supervisor`` service for the ``dev`` profile ONLY (packaged runs no
Phase 3 on purpose, ``RC_PHASE3_TASK_ROUTE=off``), so in the installed app
nothing ever listens on ``:8890`` and those panels were dead.

Fix: the packaged profile exports ``RC_PHASE3_SERVICE=off``; with it the
dashboard forwards nothing and answers in-process (``dashboard/_phase3_local.py``):
trending and (since RM-2176) locked-champion from the same helpers ``:8890``
calls, activity / advisories / env as the honest empty Phase-3-less shapes. No
packaged bundle ships the Phase 3 tree - the first C56 build was refused by the
bundle's import-closure check when this module imported it - so a guard below
pins that it never does. The dev profile is
unchanged - a dead ``:8890`` there is still a real outage and still a 502.
"""
from __future__ import annotations

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

import core.http_host_gate as host_gate
import dashboard._handler as handler_mod
from dashboard._handler import Handler

ROOT = Path(__file__).resolve().parent.parent
_SERVICES = ROOT / "ops" / "launcher" / "services.json"
_LOCAL_HOST = b"Host: 127.0.0.1\r\n"

POLLED = ("/api/activity?limit=6", "/api/locked-champion",
          "/api/trending?mode=aram&n=3", "/api/env", "/api/advisories")


@pytest.fixture
def served(monkeypatch):
    monkeypatch.setattr(host_gate, "_allowed_names_cache", host_gate._LOOPBACK_NAMES)
    monkeypatch.delenv("RC_DASH_TOKEN", raising=False)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.daemon_threads = True
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        yield srv.server_address[1]
    finally:
        srv.shutdown()
        srv.server_close()
        thread.join(timeout=5)


@pytest.fixture
def upstream(monkeypatch):
    """A stub :8890 that counts every request it receives."""
    hits: list[str] = []

    class _Upstream(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - stdlib hook name
            hits.append(self.path)
            body = b'{"from":"upstream"}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Upstream)
    srv.daemon_threads = True
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(handler_mod, "SUPERVISOR_ORIGIN",
                        f"http://127.0.0.1:{srv.server_address[1]}")
    try:
        yield hits
    finally:
        srv.shutdown()
        srv.server_close()
        thread.join(timeout=5)


@pytest.fixture
def closed_supervisor(monkeypatch):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    monkeypatch.setattr(handler_mod, "SUPERVISOR_ORIGIN", f"http://127.0.0.1:{port}")


@pytest.fixture
def stub_helpers(monkeypatch):
    """Never read the real mode DBs, match DB or League client."""
    import coaches.adaptation_hint as ah
    from core import champion_fallback as cf
    calls: dict[str, list] = {"trends": []}

    def _trends(mode, n=3):
        calls["trends"].append((mode, n))
        return {"mode": mode, "hot": [{"champion": "Vayne"}], "cold": []}


    monkeypatch.setattr(ah, "kda_trends", _trends)
    monkeypatch.setattr(cf, "current_champion",
                        lambda force_fresh=False: {"champion": "Jinx", "fresh": force_fresh})
    return calls


def _get(port: int, path: str) -> tuple[int, str, bytes]:
    raw = b"GET " + path.encode("ascii") + b" HTTP/1.1\r\n" + _LOCAL_HOST + \
        b"Connection: close\r\n\r\n"
    with socket.create_connection(("127.0.0.1", port), timeout=10) as sock:
        sock.sendall(raw)
        chunks = []
        while True:
            chunk = sock.recv(65536)
            if not chunk:
                break
            chunks.append(chunk)
    head, _, body = b"".join(chunks).partition(b"\r\n\r\n")
    lines = head.decode("latin-1").split("\r\n")
    ctype = next((ln.split(":", 1)[1].strip() for ln in lines[1:]
                  if ln.lower().startswith("content-type:")), "")
    return int(lines[0].split()[1]), ctype, body


# -- the manifest says which profile has no Phase 3 ----------------------------

def _profiles() -> dict:
    return json.loads(_SERVICES.read_text(encoding="utf-8"))


def test_packaged_profile_declares_no_phase3_and_dev_does_not():
    doc = _profiles()
    phase3_profiles = {p for s in doc["services"] if s["name"] == "phase3_supervisor"
                       for p in s["profiles"]}
    for prof, block in doc["profiles"].items():
        flag = block.get("env", {}).get("RC_PHASE3_SERVICE")
        if prof in phase3_profiles:
            assert flag is None, f"{prof} runs Phase 3 but says it does not"
        else:
            assert flag == "off", f"{prof} runs no Phase 3 but does not say so"
    assert "packaged" not in phase3_profiles and "dev" in phase3_profiles


# -- packaged: answered in-process, nothing forwarded ---------------------------

@pytest.mark.parametrize("path", POLLED)
def test_polled_paths_are_200_without_phase3(path, served, upstream, stub_helpers,
                                             monkeypatch):
    monkeypatch.setenv("RC_PHASE3_SERVICE", "off")
    status, ctype, body = _get(served, path)
    assert (status, ctype) == (200, "application/json"), body
    doc = json.loads(body)
    assert doc.get("from") != "upstream"
    assert upstream == [], "a Phase-3-less profile must not forward"


def test_the_local_shapes_match_what_the_pollers_read(served, closed_supervisor,
                                                      stub_helpers, monkeypatch):
    monkeypatch.setenv("RC_PHASE3_SERVICE", "off")
    monkeypatch.setenv("RC_COACH_ADAPTATION", "1")
    _, _, body = _get(served, "/api/activity?limit=6")
    act = json.loads(body)
    assert act["events"] == [] and act["snapshot"]["total"] == 0
    assert act["snapshot"]["by_status"] == {}
    _, _, body = _get(served, "/api/advisories")
    assert json.loads(body)["advisories"] == []
    _, _, body = _get(served, "/api/env")
    env = json.loads(body)
    assert env["RC_COACH_ADAPTATION"] == "1"
    assert env["warm_agent7"] == {"warm": False}
    assert env["input_latency"]["n"] == 0
    assert env["auto_analyze"]["state"] == "idle"
    assert env["phase3"] is False
    _, _, body = _get(served, "/api/trending?mode=aram&n=3")
    assert json.loads(body)["hot"] == [{"champion": "Vayne"}]
    assert stub_helpers["trends"] == [("aram", 3)]
    _, _, body = _get(served, "/api/locked-champion?fresh=1")
    assert json.loads(body) == {"champion": "Jinx", "fresh": True}


def test_the_local_module_never_imports_the_phase3_tree():
    """agents/ is excluded from every packaged bundle (tools/build_portable.py
    R_PHASE3); a static import of it here makes the bundle build refuse."""
    import ast
    tree = ast.parse((ROOT / "dashboard" / "_phase3_local.py").read_text(encoding="utf-8"))
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            mods.add(node.module)
        elif isinstance(node, ast.Import):
            mods.update(a.name for a in node.names)
    assert not any(m == "agents" or m.startswith("agents.") for m in mods), mods
    from tools import build_portable as bp
    assert bp.exclusion_reason("agents/_supervisor_http.py") == bp.R_PHASE3
    assert bp.exclusion_reason("core/champion_fallback.py") is None
    assert bp.exclusion_reason("dashboard/_phase3_local.py") is None


def test_trending_without_a_mode_maps_every_supported_mode(served, closed_supervisor,
                                                           stub_helpers, monkeypatch):
    from coaches.adaptation_hint import SUPPORTED_MODES
    monkeypatch.setenv("RC_PHASE3_SERVICE", "off")
    status, _, body = _get(served, "/api/trending?n=99")
    assert status == 200
    assert set(json.loads(body)["by_mode"]) == set(SUPPORTED_MODES)
    assert {n for _, n in stub_helpers["trends"]} == {10}   # clamped like :8890


def test_a_path_no_route_names_is_503_and_minimap_stays_204(served, upstream, monkeypatch):
    monkeypatch.setenv("RC_PHASE3_SERVICE", "off")
    status, ctype, body = _get(served, "/api/session/nope?since=today")
    assert (status, ctype) == (503, "application/json")
    assert json.loads(body) == {"error": "phase3_not_in_profile"}
    status, _, _ = _get(served, "/api/minimap-crop?mode=sr")
    assert status == 204
    assert upstream == []


def test_a_helper_failure_is_a_fixed_500_never_the_exception(served, closed_supervisor,
                                                             monkeypatch):
    import coaches.adaptation_hint as ah

    def _boom(mode, n=3):
        raise RuntimeError("secret-path C:/x")

    monkeypatch.setattr(ah, "kda_trends", _boom)
    monkeypatch.setenv("RC_PHASE3_SERVICE", "off")
    status, _, body = _get(served, "/api/trending?mode=aram")
    assert status == 500
    assert b"secret-path" not in body
    assert json.loads(body) == {"error": "internal_error"}


# -- dev: unchanged --------------------------------------------------------------

def test_dev_still_forwards_and_still_502s_on_an_outage(served, closed_supervisor,
                                                        monkeypatch):
    monkeypatch.delenv("RC_PHASE3_SERVICE", raising=False)
    status, _, body = _get(served, "/api/trending?mode=aram&n=3")
    assert status == 502
    assert json.loads(body)["error"] == "supervisor_unreachable"


def test_dev_forwards_to_the_supervisor(served, upstream, monkeypatch):
    monkeypatch.delenv("RC_PHASE3_SERVICE", raising=False)
    status, _, body = _get(served, "/api/env")
    assert status == 200 and json.loads(body) == {"from": "upstream"}
    assert upstream == ["/api/env"]
