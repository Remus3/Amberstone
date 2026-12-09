"""PKG-5 (docs/PACKAGING_PLAN.md, security MUST-FIX M5), narrowed by the
operator order of 2026-12-08 ("remove tailscale as a thing";
docs/rulings/2026-12-08-remote-lcu-control.md R0): the :8888 bind host and
who may drive the control endpoints.

THE DEFECT (PKG-5). ``dashboard/server.py`` bound ``HOST = "::"`` (every
interface, the LAN included) and the RC_DASH_TOKEN gate was inert because
the token is set nowhere, so any LAN host could POST ``/api/lcu-cmd`` (lock
pick, lobby invites: it drives the League client) and the other control
writers. PKG-5 added an env-selected bind (RC_DASH_BIND) and a peer gate
that admitted loopback, this machine, the tailnet and any CIDR named in
RC_DASH_CONTROL_NETS.

THE RULE NOW (R0). RC is single-machine:

1. ``bind_host()`` is ``127.0.0.1`` in every profile, and no environment
   variable changes it. RC_DASH_BIND, RC_DASH_CONTROL_NETS, TAILNET_NETS and
   the ``"::"`` dual-stack default are gone. An IPv4 literal gets an AF_INET
   listener.
2. A control-endpoint POST is served only to a loopback peer or to this
   machine itself (peer address == the address the connection arrived on).
   Everyone else gets 403 - with or without a token: a configured
   RC_DASH_TOKEN is an ADDITIONAL gate (401 without it), never a way in for
   a non-local peer.

Every address below is a placeholder (127.0.0.1 / ::1 loopback, 100.64.0.x
for an overlay address, 192.0.2.x and 2001:db8:: documentation ranges for
the LAN); only ephemeral loopback ports are bound.
"""
from __future__ import annotations

import http.client
import io
import json
import socket
import ssl
import threading
from pathlib import Path

import pytest

from dashboard import _dispatch
from dashboard import _handler
from dashboard import server
from dashboard._handler import Handler

_ENV = ("RC_DASH_TOKEN", "RC_DASH_BIND", "RC_DASH_CONTROL_NETS")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    """The machine environment never decides a result here."""
    for name in _ENV:
        monkeypatch.delenv(name, raising=False)


# -- 1. the bind host ----------------------------------------------------------

def test_the_bind_host_is_loopback():
    assert server.HOST == "127.0.0.1"
    assert server.bind_host() == "127.0.0.1"


@pytest.mark.parametrize("value", [
    "0.0.0.0", "::", "::1", "100.64.0.5", "192.0.2.7", "fd7a:115c:a1e0::5",
    "rc-host", "", "   ",
])
def test_no_bind_env_value_moves_the_bind(monkeypatch, value):
    # The packaged and the dev profile see the same process environment the
    # service host hands main.py; neither may widen the bind.
    monkeypatch.setenv("RC_DASH_BIND", value)
    assert server.bind_host() == "127.0.0.1"


def test_the_removed_bind_and_peer_knobs_are_gone():
    for name in ("BIND_ENV", "CONTROL_NETS_ENV", "TAILNET_NETS",
                 "_extra_control_nets", "LOOPBACK_BIND"):
        assert not hasattr(server, name), name
    text = Path(server.__file__).read_text(encoding="utf-8")
    for needle in ("RC_DASH_BIND", "RC_DASH_CONTROL_NETS", "TAILNET_NETS",
                   "CONTROL_NETS"):
        assert needle not in text, needle


class _Noop(Handler):
    pass


def test_an_ipv4_loopback_bind_gets_an_af_inet_listener():
    srv = server._DualStackHTTPServer(("127.0.0.1", 0), _Noop)
    try:
        assert srv.socket.family == socket.AF_INET
        assert srv.server_address[0] == "127.0.0.1"
    finally:
        srv.server_close()


@pytest.mark.parametrize("env_value", [None, "0.0.0.0", "::"])
def test_build_server_without_a_cert_binds_loopback(tmp_path, monkeypatch,
                                                    env_value):
    if env_value is not None:
        monkeypatch.setenv("RC_DASH_BIND", env_value)
    srv, scheme = server._build_server(tmp_path, _Noop, port=0)
    try:
        assert scheme == "http"
        assert type(srv) is server._DualStackHTTPServer
        assert srv.socket.family == socket.AF_INET
        assert srv.server_address[0] == "127.0.0.1"
    finally:
        srv.server_close()


def test_build_server_with_a_cert_binds_loopback(tmp_path, monkeypatch):
    tls = tmp_path / "ops" / "tls"
    tls.mkdir(parents=True)
    (tls / "rc.pem").write_text("placeholder", encoding="ascii")
    (tls / "rc-key.pem").write_text("placeholder", encoding="ascii")
    seen = []

    def fake_ctx(cert, key):
        seen.append((cert.name, key.name))
        return ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)

    monkeypatch.setattr(server, "_tls_context", fake_ctx)
    monkeypatch.setenv("RC_DASH_BIND", "::")
    srv, scheme = server._build_server(tmp_path, _Noop, port=0)
    try:
        assert seen == [("rc.pem", "rc-key.pem")]
        assert scheme == "https"
        assert type(srv) is server._DualProtocolHTTPServer
        assert srv.socket.family == socket.AF_INET
        assert srv.server_address[0] == "127.0.0.1"
    finally:
        srv.server_close()


def test_build_server_returns_none_when_the_port_is_taken(tmp_path):
    holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    holder.bind(("127.0.0.1", 0))
    holder.listen(1)
    try:
        port = holder.getsockname()[1]
        srv, _scheme = server._build_server(tmp_path, _Noop, host="127.0.0.1",
                                            port=port)
        assert srv is None
    finally:
        holder.close()


# -- 2. the control-peer policy ------------------------------------------------

@pytest.mark.parametrize("peer", [
    "127.0.0.1", "127.8.9.10", "::1", "::ffff:127.0.0.1",
])
def test_loopback_peers_may_control(peer):
    assert server.control_peer_allowed(peer, None) is True
    assert server.control_peer_allowed(peer, "127.0.0.1") is True


@pytest.mark.parametrize("peer, local", [
    ("192.0.2.5", "192.0.2.5"),
    ("::ffff:192.0.2.5", "192.0.2.5"),
    ("192.0.2.5", "::ffff:192.0.2.5"),
    ("fe80::5%12", "fe80::5%12"),
])
def test_this_machine_via_its_own_address_may_control(peer, local):
    assert server.control_peer_allowed(peer, local) is True


# R0: none of these is this machine. 100.64.0.x arriving on 100.64.0.1 was
# the admitted "tailnet" case before 2026-12-08.
_REFUSED = [
    ("100.64.0.5", "100.64.0.1"),
    ("::ffff:100.64.0.5", "::ffff:100.64.0.1"),
    ("fd7a:115c:a1e0::5", "fd7a:115c:a1e0::1"),
    ("192.0.2.5", "192.0.2.20"),
    ("::ffff:192.0.2.5", "::ffff:192.0.2.20"),
    ("2001:db8::10", "2001:db8::5"),
    ("169.254.1.1", "169.254.1.2"),
    ("fe80::10%12", "fe80::5%12"),
    ("10.0.0.10", "10.0.0.5"),
    ("100.64.0.5", None),
    ("192.0.2.5", None),
    (None, "127.0.0.1"),
]


@pytest.mark.parametrize("peer, local", _REFUSED)
def test_no_other_peer_may_control(peer, local):
    assert server.control_peer_allowed(peer, local) is False


@pytest.mark.parametrize("peer, local", _REFUSED)
@pytest.mark.parametrize("name, value", [
    ("RC_DASH_CONTROL_NETS", "0.0.0.0/0"),
    ("RC_DASH_CONTROL_NETS", "::/0,0.0.0.0/0"),
    ("RC_DASH_TOKEN", "synthetic-dash-token"),
])
def test_no_environment_readmits_a_peer(monkeypatch, peer, local, name, value):
    monkeypatch.setenv(name, value)
    assert server.control_peer_allowed(peer, local) is False


@pytest.mark.parametrize("peer", [
    None, "", "rc-host", "not-an-ip", "999.1.1.1", 7, b"127.0.0.1",
])
def test_an_unparseable_peer_is_refused(peer):
    assert server.control_peer_allowed(peer, "127.0.0.1") is False


def test_the_policy_docstring_names_its_limit():
    doc = server.control_peer_allowed.__doc__ or ""
    assert "reverse proxy" in doc and "tunnel" in doc
    for gone in ("tailnet", "CONTROL_NETS", "0.0.0.0/0"):
        assert gone not in doc, gone


# -- 3. the handler gate (no socket: fakes carry the addresses) ----------------

class _Conn:
    """Stands in for the accepted socket: only the arrival address."""

    def __init__(self, local):
        self._local = local

    def getsockname(self):
        return (self._local, 8888)


class _ConnNoName:
    """A connection object that cannot report its local address."""


def _headers(pairs):
    msg = http.client.HTTPMessage()
    for k, v in pairs.items():
        msg[k] = v
    return msg


def _post(path, *, peer="192.0.2.10", local="192.0.2.5", token=None,
          conn=None, body=b"{}"):
    h = Handler.__new__(Handler)
    hdrs = {"Content-Length": str(len(body))}
    if token is not None:
        hdrs["X-RC-Token"] = token
    h.headers = _headers(hdrs)
    h.path = path
    h.rfile = io.BytesIO(body)
    if peer is not None:
        h.client_address = (peer, 50000)
    h.connection = conn if conn is not None else _Conn(local)
    h._csrf_ok = lambda: True
    sent = []
    h._send = lambda code, payload, ctype=None: sent.append((code, payload))
    h.do_POST()
    return sent


@pytest.fixture
def dispatched(monkeypatch):
    calls = []

    def fake(handler, payload):
        calls.append(handler.path)
        handler._send(200, b'{"ok":1}', "application/json")
        return True

    monkeypatch.setattr(_dispatch, "dispatch_post", fake)
    return calls


_CONTROL_PATHS = sorted(_handler._CONTROL_ENDPOINTS) + [
    "/api/decisions/respond_active", "/api/decisions/abc123",
]
_NON_LOCAL = [("192.0.2.10", "192.0.2.5"), ("100.64.0.5", "100.64.0.1"),
              ("fd7a:115c:a1e0::5", "fd7a:115c:a1e0::1"),
              ("169.254.1.1", "169.254.1.2")]


def test_the_gated_set_is_the_recorded_membership():
    # RM-296c + RM-240: the peer gate covers exactly the token gate's set.
    assert {"/api/lcu-cmd", "/api/loadout/apply", "/api/sr-draft/apply",
            "/api/command", "/api/input", "/api/lcu/auto-accept"} \
        <= _handler._CONTROL_ENDPOINTS
    assert len(_CONTROL_PATHS) > 8, "the control enumeration came back empty"
    for path in _CONTROL_PATHS:
        assert _handler.is_control_endpoint(path)


@pytest.mark.parametrize("peer, local", _NON_LOCAL)
@pytest.mark.parametrize("path", _CONTROL_PATHS)
def test_a_non_local_peer_is_refused_every_control_endpoint(path, peer, local,
                                                            dispatched):
    sent = _post(path, peer=peer, local=local)
    assert sent == [(403, b'{"error":"control_peer_refused"}')]
    assert dispatched == []


@pytest.mark.parametrize("path", _CONTROL_PATHS)
def test_a_token_does_not_admit_a_non_local_peer(path, monkeypatch,
                                                 dispatched):
    monkeypatch.setenv("RC_DASH_TOKEN", "s3cret")
    sent = _post(path, token="s3cret")
    assert sent == [(403, b'{"error":"control_peer_refused"}')]
    assert dispatched == []


@pytest.mark.parametrize("path", _CONTROL_PATHS)
def test_the_control_nets_variable_no_longer_readmits(path, monkeypatch,
                                                      dispatched):
    monkeypatch.setenv("RC_DASH_CONTROL_NETS", "0.0.0.0/0")
    sent = _post(path)
    assert sent[-1][0] == 403
    assert dispatched == []


def test_positive_control_a_new_control_route_is_caught(monkeypatch,
                                                        dispatched):
    """A synthetic control route added to the set is gated like the rest."""
    synthetic = "/api/__c13_synthetic_control__"
    assert not _handler.is_control_endpoint(synthetic)
    assert _post(synthetic)[-1][0] == 200, "ungated before it joins the set"
    monkeypatch.setattr(_handler, "_CONTROL_ENDPOINTS",
                        _handler._CONTROL_ENDPOINTS | {synthetic})
    assert _handler.is_control_endpoint(synthetic)
    assert _post(synthetic) == [(403, b'{"error":"control_peer_refused"}')]
    assert _post(synthetic, peer="127.0.0.1", local="127.0.0.1")[-1][0] == 200


def test_the_query_string_does_not_bypass_the_gate(dispatched):
    sent = _post("/api/lcu-cmd?x=1")
    assert sent[-1][0] == 403
    assert dispatched == []


@pytest.mark.parametrize("peer, local", [
    ("127.0.0.1", "127.0.0.1"),
    ("::1", "::1"),
    ("::ffff:127.0.0.1", "::ffff:127.0.0.1"),
    ("192.0.2.5", "192.0.2.5"),
])
def test_loopback_and_this_machine_reach_control(peer, local, dispatched):
    sent = _post("/api/lcu-cmd", peer=peer, local=local)
    assert sent[-1][0] == 200
    assert dispatched == ["/api/lcu-cmd"]


def test_a_non_control_post_from_another_peer_is_not_gated(dispatched):
    sent = _post("/api/ds-preview")
    assert sent[-1][0] == 200
    assert dispatched == ["/api/ds-preview"]


def test_a_connection_with_no_peer_address_is_refused(dispatched):
    sent = _post("/api/lcu-cmd", peer=None)
    assert sent[-1][0] == 403
    assert dispatched == []


def test_unknown_arrival_address_keeps_loopback_only(dispatched):
    assert _post("/api/lcu-cmd", peer="127.0.0.1",
                 conn=_ConnNoName())[-1][0] == 200
    assert _post("/api/lcu-cmd", peer="100.64.0.7",
                 conn=_ConnNoName())[-1][0] == 403


def test_no_socket_means_no_network_peer(dispatched):
    # The _read_body_deadlined convention (dashboard/_handler.py): a handler
    # with no connection is an in-process double, never a served request
    # (socketserver sets client_address and the socket before handle()).
    h = Handler.__new__(Handler)
    h.headers = _headers({"Content-Length": "2"})
    h.path = "/api/lcu-cmd"
    h.rfile = io.BytesIO(b"{}")
    h._csrf_ok = lambda: True
    sent = []
    h._send = lambda code, payload, ctype=None: sent.append((code, payload))
    h.do_POST()
    assert sent[-1][0] == 200


# -- 4. a configured token is an additional gate for loopback ------------------

def test_token_set_loopback_with_the_token_is_served(monkeypatch, dispatched):
    monkeypatch.setenv("RC_DASH_TOKEN", "s3cret")
    assert _post("/api/lcu-cmd", peer="127.0.0.1", local="127.0.0.1",
                 token="s3cret")[-1][0] == 200


def test_token_set_loopback_with_a_wrong_token_is_401(monkeypatch, dispatched):
    monkeypatch.setenv("RC_DASH_TOKEN", "s3cret")
    assert _post("/api/lcu-cmd", peer="127.0.0.1", local="127.0.0.1",
                 token="nope")[-1][0] == 401
    assert dispatched == []


def test_token_set_loopback_without_the_token_is_still_401(monkeypatch,
                                                           dispatched):
    monkeypatch.setenv("RC_DASH_TOKEN", "s3cret")
    assert _post("/api/lcu-cmd", peer="127.0.0.1",
                 local="127.0.0.1")[-1][0] == 401


def test_token_set_non_local_peer_with_a_wrong_token_is_403(monkeypatch,
                                                            dispatched):
    # The peer gate runs first: a remote caller learns nothing about the token.
    monkeypatch.setenv("RC_DASH_TOKEN", "s3cret")
    assert _post("/api/lcu-cmd", token="nope")[-1][0] == 403


# -- 5. end to end on a real loopback socket ------------------------------------

def _serve(srv):
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return t


def _raw_post(host, port, path):
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    with socket.socket(family, socket.SOCK_STREAM) as s:
        s.settimeout(8.0)
        s.connect((host, port))
        hosthdr = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
        s.sendall((f"POST {path} HTTP/1.1\r\nHost: {hosthdr}\r\n"
                   "Content-Type: application/json\r\nContent-Length: 2\r\n"
                   "Connection: close\r\n\r\n{}").encode("ascii"))
        buf = b""
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            buf += chunk
    return int(buf.split(b" ", 2)[1])


@pytest.mark.parametrize("bind, connect", [
    ("127.0.0.1", "127.0.0.1"),
    ("::1", "::1"),
])
def test_a_loopback_client_reaches_control_over_a_real_socket(bind, connect,
                                                              dispatched):
    srv = server._DualStackHTTPServer((bind, 0), Handler)
    t = _serve(srv)
    try:
        status = _raw_post(connect, srv.server_address[1], "/api/lcu-cmd")
    finally:
        srv.shutdown()
        srv.server_close()
        t.join(5)
    assert status == 200
    assert dispatched == ["/api/lcu-cmd"]


def test_a_real_socket_peer_outside_the_policy_is_refused(monkeypatch,
                                                          dispatched):
    # Only loopback can be bound in a test, so the classifier is told the
    # loopback peer is not allowed: proves the served path consults it with
    # the real socket's addresses and refuses before dispatch.
    seen = []

    def deny(peer, local):
        seen.append((peer, local))
        return False

    monkeypatch.setattr(_handler, "control_peer_allowed", deny)
    srv = server._DualStackHTTPServer(("127.0.0.1", 0), Handler)
    t = _serve(srv)
    try:
        status = _raw_post("127.0.0.1", srv.server_address[1], "/api/lcu-cmd")
    finally:
        srv.shutdown()
        srv.server_close()
        t.join(5)
    assert status == 403
    assert dispatched == []
    assert seen == [("127.0.0.1", "127.0.0.1")]


# -- 6. fix round: three more client-driving writers, and the ingest path ------
#
# /api/lcu/auto-accept persists the ready-check flag the frozen
# lcu/lcu_client.py auto-accept tick reads before it accepts a queue pop;
# /api/vision-reference hands a caller-supplied path to Image.open
# (core/vision_profiles.py ingest_reference_from_path), so a UNC path made
# this machine open an outbound SMB connection; /api/coach-choice appends to
# the same data/decisions_log.jsonl the RM-240 decision writers gate.

_FIX_ROUND = ("/api/lcu/auto-accept", "/api/vision-reference",
              "/api/coach-choice")


@pytest.mark.parametrize("path", _FIX_ROUND)
def test_fix_round_writers_are_control_endpoints(path):
    assert _handler.is_control_endpoint(path)


@pytest.mark.parametrize("path", _FIX_ROUND)
def test_fix_round_writers_refuse_a_lan_peer(path, dispatched):
    sent = _post(path)
    assert sent == [(403, b'{"error":"control_peer_refused"}')]
    assert dispatched == []


@pytest.mark.parametrize("path", _FIX_ROUND)
def test_fix_round_writers_still_serve_loopback(path, dispatched):
    assert _post(path, peer="127.0.0.1", local="127.0.0.1")[-1][0] == 200


class _Reply:
    """The two things a route touches on a handler: path and _send."""

    def __init__(self):
        self.path = "/api/vision-reference"
        self.sent = None

    def _send(self, code, body, ctype=None):
        self.sent = (code, json.loads(body.decode("utf-8")))


@pytest.fixture
def ingest(tmp_path, monkeypatch):
    """REFERENCE_DIR -> tmp_path/ref; ingest records the path it was given."""
    from dashboard import routes_vision_calibrator as vc
    ref = tmp_path / "ref"
    ref.mkdir()
    monkeypatch.setattr(vc.vp, "REFERENCE_DIR", ref)
    calls = []

    def fake(path, state, config_key=None):
        calls.append(path)
        return {"ok": True, "state": state, "width": 1, "height": 1}

    monkeypatch.setattr(vc.vp, "ingest_reference_from_path", fake)

    def post(path):
        h = _Reply()
        vc._serve_reference_post(h, {"state": "self_dead", "path": path})
        return h.sent

    return post, calls, ref


@pytest.mark.parametrize("path", [
    "\\\\host\\share\\x.png",
    "//host/share/x.png",
    "\\\\?\\C:\\x.png",
    "\\\\.\\pipe\\x",
    "\\/host/share/x.png",
    "file://host/share/x.png",
    "..\\..\\x.png",
    "../../x.png",
    "sub\\..\\..\\x.png",
    "x.png\x00.jpg",
])
def test_vision_reference_refuses_network_and_traversal_paths(path, ingest):
    post, calls, ref = ingest
    code, payload = post(path)
    assert code == 400
    assert payload["ok"] is False
    assert calls == []


def test_vision_reference_refuses_an_absolute_path_outside_the_dir(ingest,
                                                                   tmp_path):
    post, calls, ref = ingest
    outside = tmp_path / "elsewhere" / "x.png"
    code, payload = post(str(outside))
    assert code == 400 and calls == []
    # The refusal names the expected folder relative to the repo, never a
    # machine path.
    assert str(tmp_path) not in payload["error"]
    assert "vision_calib_reference" in payload["error"]


def test_vision_reference_refuses_the_dir_itself(ingest):
    post, calls, ref = ingest
    assert post(str(ref))[0] == 400
    assert calls == []


@pytest.mark.parametrize("rel", ["x.png", "sub/x.png", "sub\\x.png"])
def test_vision_reference_accepts_a_path_inside_the_dir(rel, ingest):
    post, calls, ref = ingest
    code, payload = post(rel)
    assert code == 200 and payload["ok"] is True
    want = (ref / rel.replace("\\", "/")).resolve()
    assert calls == [str(want)]


def test_vision_reference_accepts_an_absolute_path_inside_the_dir(ingest):
    post, calls, ref = ingest
    inside = ref / "shot.png"
    code, _ = post(str(inside))
    assert code == 200
    assert calls == [str(inside.resolve())]


def test_vision_reference_refuses_a_link_that_escapes_the_dir(ingest,
                                                              tmp_path):
    post, calls, ref = ingest
    target = tmp_path / "outside"
    target.mkdir()
    link = ref / "escape"
    try:
        link.symlink_to(target, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks need a privilege this session lacks")
    assert post("escape/x.png")[0] == 400
    assert calls == []
