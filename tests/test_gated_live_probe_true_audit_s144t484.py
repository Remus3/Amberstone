"""Lane-8 true-audit of tools/gated_live_probe.py (s144 cycle 484).

The probe is the lane-9 pre-flight for live-gated rows. Its module docstring
promises it is READ-ONLY, fail-soft ("any probe that cannot reach its endpoint
yields a null section and a noted reason, never an exception") and that a
non-zero exit means "could not reach RC". The audit measured eight ways the
shipped file broke those promises or leaked a secret:

- S144-T-1810 the vision relay secret (X-RC-Token) rode on the /api/state GET
  to the DASHBOARD base too, so `--base https://<any host>` handed it to that
  host. Only the relay base may receive it.
- S144-T-1811 a JSON body that is not an object (a list, a string, a number,
  `null`) or a payload whose liveclient / coach / minimap_dots / mode_key had
  the wrong type raised AttributeError / TypeError out of collect(); a `null`
  body printed "RC UNREACHABLE: None".
- S144-T-1812 a deeply nested payload raised RecursionError out of _scan_keys.
- S144-T-1813 the markdown report crashed with UnicodeEncodeError on a
  legacy-codepage stdout when any payload string was not encodable.
- S144-T-1814 --base / --relay accepted any urllib scheme (file:// reads a
  local file) and a trailing "/" doubled every path.
- S144-T-1815 every body was read unbounded.
- S144-T-1816 relay_present was True for any parseable 200 body, even a
  non-object or one without the relay's `data` field (vision_server/_http.py
  /latest-liveclient serves 404 unless `data` is set).
- S144-T-1817 the entry-point subprocess test in
  tests/test_gated_live_probe_relay_auth.py ran with the DEFAULT bases, i.e.
  against the live :8888 dashboard and :8889 relay (hermeticity).

Every test here talks only to an in-process stub on an ephemeral loopback port.
"""
from __future__ import annotations

import http.server
import io
import json
import threading

import pytest

from tools import gated_live_probe as glp

TOKEN_HEADER = "X-RC-Token"
SECRET = "probe-secret-token-for-tests"  # rc-credential-scan: allow-fixture


class _Stub(http.server.BaseHTTPRequestHandler):
    """Serves a configurable body per path and records the headers it saw."""

    def do_GET(self):  # noqa: N802 - stdlib naming
        srv = self.server
        # requestline, not self.path: http.server collapses a leading "//"
        # in self.path, which would hide a doubled-slash request.
        raw_path = self.requestline.split(" ")[1]
        srv.seen.append((raw_path, self.headers.get(TOKEN_HEADER)))
        status, body = srv.routes.get(self.path, (404, b'{"error": "nope"}'))
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_a):
        return


@pytest.fixture
def stub(monkeypatch):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Stub)
    srv.seen = []
    srv.routes = {}
    monkeypatch.setattr(glp, "_relay_token", lambda: SECRET)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    srv.base = f"http://127.0.0.1:{srv.server_address[1]}"
    yield srv
    srv.shutdown()
    srv.server_close()


def _state(srv, payload) -> None:
    body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    srv.routes["/api/state"] = (200, body)


GOOD_STATE = {
    "mode_key": "aram",
    "liveclient": {"champion": "Lee Sin", "level": 3},
    "coach": {"action": "farm", "immediate": "x"},
    "minimap_dots": [1, 2],
}


# --- S144-T-1810: the relay secret never reaches the dashboard host ----------

def test_dashboard_request_carries_no_relay_token(stub):
    _state(stub, GOOD_STATE)
    glp.collect(stub.base, stub.base)
    by_path = dict(stub.seen)
    assert by_path["/api/state"] is None
    # the relay endpoints still authenticate
    assert by_path["/latest-frame"] == SECRET
    assert by_path["/latest-liveclient"] == SECRET


# --- S144-T-1811: wrong-shape payloads never raise ---------------------------

@pytest.mark.parametrize("payload", [[], [1, 2], "str", 7, True])
def test_non_object_state_is_a_noted_error_not_a_crash(stub, payload):
    _state(stub, payload)
    out = glp.collect(stub.base, stub.base)
    assert out["reachable"] is False
    assert out["in_game"] is False
    assert out["state_error"] and "object" in out["state_error"]


def test_null_state_names_the_payload_not_none(stub):
    _state(stub, b"null")
    out = glp.collect(stub.base, stub.base)
    assert out["reachable"] is False
    assert out["state_error"] is not None
    assert "None" not in glp._render(out).splitlines()[1]


@pytest.mark.parametrize(
    "patch",
    [
        {"liveclient": ["a", "b"]},
        {"liveclient": "in game"},
        {"coach": ["x"]},
        {"coach": "paused"},
        {"mode_key": ["sr"]},
        {"mode_key": {"k": 1}},
        {"minimap_dots": 5},
        {"minimap_dots": "abcdef"},
        {"minimap_dots": {"a": 1}},
    ],
)
def test_wrong_typed_fields_never_raise(stub, patch):
    _state(stub, {**GOOD_STATE, **patch})
    out = glp.collect(stub.base, stub.base)
    assert out["reachable"] is True
    assert isinstance(out["in_game"], bool)
    assert isinstance(out["minimap_dot_count"], int)
    glp._render(out)


def test_non_list_minimap_dots_count_zero(stub):
    _state(stub, {**GOOD_STATE, "minimap_dots": "abcdef"})
    assert glp.collect(stub.base, stub.base)["minimap_dot_count"] == 0


def test_non_dict_liveclient_is_not_in_game(stub):
    _state(stub, {**GOOD_STATE, "liveclient": ["a", "b"]})
    out = glp.collect(stub.base, stub.base)
    assert out["in_game"] is False
    assert out["champion"] is None


def test_good_state_still_reports_in_game(stub):
    _state(stub, GOOD_STATE)
    out = glp.collect(stub.base, stub.base)
    assert out["in_game"] is True
    assert out["champion"] == "Lee Sin"
    assert out["minimap_dot_count"] == 2


# --- S144-T-1812: deep nesting is bounded, not a RecursionError --------------

def test_scan_keys_bounded_on_deep_nesting():
    deep = 1
    for _ in range(3000):
        deep = {"a": deep}
    deep = {"cc_x": 1, "nest": deep}
    hits = glp._scan_keys(deep, glp._is_cc_key)
    assert hits == ["/cc_x"]


def test_scan_keys_still_finds_shallow_nested_hits():
    obj = {"a": {"b": {"c": {"team_cc": 1}}}}
    assert glp._scan_keys(obj, glp._is_cc_key) == ["/a/b/c/team_cc"]


# --- S144-T-1813: report output never dies on an unencodable string ---------

def test_main_report_survives_a_legacy_codepage_stdout(stub, monkeypatch):
    _state(stub, {**GOOD_STATE, "liveclient": {"champion": "\uc548\ub155", "level": 1}})
    raw = io.BytesIO()
    out = io.TextIOWrapper(raw, encoding="cp1252", errors="strict")
    monkeypatch.setattr(glp.sys, "stdout", out)
    rc = glp.main(["--base", stub.base, "--relay", stub.base])
    out.flush()
    assert rc == 0
    text = raw.getvalue().decode("cp1252")
    assert "IN-GAME: True" in text
    assert "\\uc548" in text


# --- S144-T-1814: base URLs are http(s) only; trailing slash tolerated -------

@pytest.mark.parametrize("flag", ["--base", "--relay"])
@pytest.mark.parametrize("bad", ["file:///tmp/probe.json", "ftp://h/", "127.0.0.1:8888", ""])
def test_non_http_base_is_refused(flag, bad, monkeypatch, capsys):
    def _no_network(*_a, **_k):
        raise AssertionError("collect() must not run for a refused base")

    monkeypatch.setattr(glp, "collect", _no_network)
    with pytest.raises(SystemExit) as ei:
        glp.main([flag, bad])
    assert ei.value.code == 2


def test_trailing_slash_does_not_double_the_path(stub):
    _state(stub, GOOD_STATE)
    out = glp.collect(stub.base + "/", stub.base + "/")
    assert out["reachable"] is True
    paths = [p for p, _ in stub.seen]
    assert "/api/state" in paths
    assert not any(p.startswith("//") for p in paths)


# --- S144-T-1815: bodies are read with a cap ---------------------------------

def test_oversized_body_is_a_noted_error(stub, monkeypatch):
    monkeypatch.setattr(glp, "_MAX_BYTES", 64)
    _state(stub, {**GOOD_STATE, "pad": "x" * 500})
    out = glp.collect(stub.base, stub.base)
    assert out["reachable"] is False
    assert "64" in out["state_error"]


def test_oversized_frame_is_a_noted_error(stub, monkeypatch):
    monkeypatch.setattr(glp, "_MAX_BYTES", 64)
    stub.routes["/latest-frame"] = (200, b"y" * 500)
    n, err = glp._get_nbytes(f"{stub.base}/latest-frame")
    assert n is None
    assert err and "64" in err


# --- S144-T-1816: relay_present follows the relay's own `data` contract ------

@pytest.mark.parametrize("body", [b"[]", b"{}", b'{"data": null}', b'"x"', b"null"])
def test_relay_present_false_without_data(stub, body):
    _state(stub, GOOD_STATE)
    stub.routes["/latest-liveclient"] = (200, body)
    out = glp.collect(stub.base, stub.base)
    assert out["vision"]["relay_present"] is False


def test_relay_present_true_with_data(stub):
    _state(stub, GOOD_STATE)
    stub.routes["/latest-liveclient"] = (200, b'{"data": {"x": 1}, "ts": 1}')
    out = glp.collect(stub.base, stub.base)
    assert out["vision"]["relay_present"] is True
