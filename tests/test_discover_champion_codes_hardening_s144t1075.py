"""S144-T-1075..1079: scripts/discover_champion_codes.py checks what it reads.

The script reads two untrusted inputs - the League client's lockfile and the
LCU's JSON replies - and writes the TRACKED planner code maps
data/meta/tft_set<N>_champion_codes.json. Measured on the old file:

- S144-T-1075 the lockfile: a short lockfile raised IndexError, an
  undecodable or unreadable one raised, and a port like "1@other.example"
  moved the request - and its Basic-auth password - to another host.
- S144-T-1076 the transport: requests honoured an environment proxy and
  followed a redirect (urllib copies the Authorization header to the new
  URL), a non-UTF-8 200 reply was reported as status 0, and a bare
  ``except Exception`` turned every bug into a "transport failure".
- S144-T-1077 the set id: ``set_number`` joined EVERY digit, so "TFTSet9_2"
  named the file tft_set92 and "TFT9Set18" tft_set918, and non-ASCII digits
  ("TFTSet" + Arabic-Indic 18) were read as 18.
- S144-T-1078 the passive path: a reply that is not a JSON object, a
  non-str setId or a bad game-data table ended in a traceback instead of the
  script's own exit-1 message; a non-dict row raised AttributeError and a
  0 or negative code (LT-04: "a 0 code is a decode miss") was accepted.
- S144-T-1079 the legacy mutating probe: it cleared the operator's planner
  team BEFORE reading its own results file, put an unchecked set / team id
  into the URL path, and a non-hex code prefix raised mid-run, losing every
  code it had already found.

No test touches a League client: the transport tests use a local plain-HTTP
server, the path tests use recording stubs.
"""
from __future__ import annotations

import http.server
import json
import ssl
import sys
import threading
import types
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import discover_champion_codes as dcc  # noqa: E402

_GOOD_LOCK = "LeagueClient:4242:50123:s3cr3t-Pw_x:https"


def _lockfile(tmp_path: Path, text, name: str = "lockfile") -> Path:
    p = tmp_path / name
    if isinstance(text, bytes):
        p.write_bytes(text)
    else:
        p.write_bytes(text.encode("utf-8"))
    return p


# --- S144-T-1075: the lockfile -------------------------------------------------


def test_a_good_lockfile_binds_loopback_and_the_password(tmp_path):
    lcu = dcc.Lcu(_lockfile(tmp_path, _GOOD_LOCK))
    assert lcu.base == "https://127.0.0.1:50123"
    import base64
    assert lcu.hdrs["Authorization"] == "Basic " + base64.b64encode(
        b"riot:s3cr3t-Pw_x").decode()


@pytest.mark.parametrize("text", [
    "LeagueClient:4242:1@other.example:pw:https",
    "LeagueClient:4242:other.example:pw:https",
    "LeagueClient:4242:0:pw:https",
    "LeagueClient:4242:65536:pw:https",
    "LeagueClient:4242:123456:pw:https",
    "LeagueClient:4242:\u0661\u0662\u0663:pw:https",
    "LeagueClient:4242: 123:pw:https",
    "LeagueClient:4242:123::https",
    "LeagueClient:4242:123:p w:https",
    "LeagueClient:4242:123:p\u00e9w:https",
    "LeagueClient:4242:123:p\x07w:https",
    "LeagueClient:4242:123",
    "a:b",
    "",
    b"LeagueClient:4242:123:\xff\xfe:https",
], ids=["at-host", "hostname", "port-0", "port-65536", "port-6-digits",
        "arabic-digits", "space-port", "empty-pw", "space-pw", "non-ascii-pw",
        "control-pw", "three-fields", "two-fields", "empty", "not-utf8"])
def test_a_bad_lockfile_is_refused_with_value_error(tmp_path, text):
    with pytest.raises(ValueError):
        dcc.Lcu(_lockfile(tmp_path, text))


def test_an_unreadable_lockfile_is_refused_with_value_error(tmp_path):
    d = tmp_path / "lockfile"
    d.mkdir()
    with pytest.raises(ValueError):
        dcc.Lcu(d)


def test_main_reports_a_bad_lockfile_and_exits_1(tmp_path, monkeypatch, capsys):
    bad = _lockfile(tmp_path, "LeagueClient:4242:1@other.example:Sekr1tPw:https")
    monkeypatch.setattr(dcc, "LOCKFILES", (bad,))
    assert dcc.main(["--dry-run"]) == 1
    out = capsys.readouterr().out
    assert "lockfile" in out.lower()
    assert "Sekr1tPw" not in out  # the password is never echoed


# --- S144-T-1076: the transport ------------------------------------------------


class _Recorder(http.server.BaseHTTPRequestHandler):
    seen: list = []
    routes: dict = {}

    def log_message(self, *a):  # silence
        return

    def do_GET(self):
        type(self).seen.append((self.path, self.headers.get("Authorization")))
        status, headers, body = type(self).routes.get(self.path, (404, {}, b"nf"))
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def server():
    class H(_Recorder):
        seen: list = []
        routes: dict = {}
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=srv.serve_forever, name="dcc-test-http", daemon=True)
    t.start()
    try:
        yield srv, H
    finally:
        srv.shutdown()
        srv.server_close()
        t.join(5)


def _http_lcu(tmp_path, srv) -> "dcc.Lcu":
    lcu = dcc.Lcu(_lockfile(tmp_path, _GOOD_LOCK))
    lcu.base = f"http://127.0.0.1:{srv.server_address[1]}"
    return lcu


def test_a_redirect_is_not_followed(tmp_path, server):
    srv, H = server
    port = srv.server_address[1]
    H.routes["/a"] = (302, {"Location": f"http://127.0.0.1:{port}/b"}, b"")
    H.routes["/b"] = (200, {}, b"{}")
    status, _ = _http_lcu(tmp_path, srv).get("/a")
    assert status == 302
    assert [p for p, _ in H.seen] == ["/a"], "the redirect was followed"


def test_an_environment_proxy_is_not_used(tmp_path, server, monkeypatch):
    srv, H = server
    H.routes["/x"] = (200, {}, b"{}")
    # A proxy that does not exist: a request routed through it fails.
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("https_proxy", "http://127.0.0.1:9")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    monkeypatch.delenv("no_proxy", raising=False)
    monkeypatch.delenv("NO_PROXY", raising=False)
    status, body = _http_lcu(tmp_path, srv).get("/x")
    assert (status, body) == (200, "{}")
    assert H.seen and H.seen[0][0] == "/x"


def test_a_non_utf8_200_reply_keeps_its_status(tmp_path, server):
    srv, H = server
    H.routes["/x"] = (200, {}, b"\xff\xfe{}")
    status, body = _http_lcu(tmp_path, srv).get("/x")
    assert status == 200
    assert isinstance(body, str)


def test_an_http_error_keeps_its_status(tmp_path, server):
    srv, H = server
    H.routes["/x"] = (404, {}, b"\xffmissing")
    status, body = _http_lcu(tmp_path, srv).get("/x")
    assert status == 404 and "missing" in body


def test_an_unreachable_client_is_status_0(tmp_path):
    lcu = dcc.Lcu(_lockfile(tmp_path, _GOOD_LOCK))
    lcu.base = "http://127.0.0.1:9"  # discard port, nothing listens
    status, reason = lcu.get("/x")
    assert status == 0 and isinstance(reason, str)


def test_an_unexpected_exception_is_not_reported_as_unreachable(tmp_path, monkeypatch):
    lcu = dcc.Lcu(_lockfile(tmp_path, _GOOD_LOCK))

    def boom(*a, **k):
        raise KeyError("a bug, not a transport failure")
    monkeypatch.setattr(lcu.opener, "open", boom)
    with pytest.raises(KeyError):
        lcu.get("/x")


def test_the_tls_context_keeps_the_1_2_floor(tmp_path):
    lcu = dcc.Lcu(_lockfile(tmp_path, _GOOD_LOCK))
    assert lcu.ctx.minimum_version >= ssl.TLSVersion.TLSv1_2
    assert lcu.ctx.verify_mode == ssl.CERT_NONE  # Riot self-signed, loopback
    https = [h for h in lcu.opener.handlers if isinstance(h, urllib.request.HTTPSHandler)]
    assert https and https[0]._context is lcu.ctx


# --- S144-T-1077: the set id ----------------------------------------------------


@pytest.mark.parametrize("set_id,n", [("TFTSet17", 17), ("TFTSet18", 18), ("TFTSet9", 9)])
def test_set_number_reads_a_plain_set_id(set_id, n):
    assert dcc.set_number(set_id) == n


@pytest.mark.parametrize("set_id", [
    "TFTSet9_2", "TFT9Set18", "TFTSet\u0661\u0668", "TFTSet", "Set18",
    "TFTSet018", "TFTSet0", "TFTSet18 ", "tftset18x", "TFTSet18/../x", "",
    18, None,
], ids=["variant", "digit-before-set", "arabic-digits", "no-number", "no-prefix",
        "leading-zero", "zero", "trailing-space", "suffix", "path", "empty",
        "int", "none"])
def test_set_number_refuses_anything_else(set_id):
    with pytest.raises(ValueError):
        dcc.set_number(set_id)


def test_a_variant_set_id_writes_no_file(tmp_path, capsys):
    lcu = _GetOnlyLcu({
        dcc.PLANNER_CONTEXT: {"setId": "TFTSet9_2"},
        dcc.PLANNER_GAME_DATA: {"TFTSet9_2": [
            {"display_name": "Jinx", "team_planner_code": 18}]},
    })
    assert dcc.passive(lcu, None, tmp_path, dry_run=False) == 1
    assert not (tmp_path / "data").exists()


# --- S144-T-1078: the passive path ---------------------------------------------


class _GetOnlyLcu:
    """Serves raw reply text per endpoint; any non-GET verb fails the test."""

    def __init__(self, routes: dict, raw: dict | None = None):
        self.routes = routes
        self.raw = raw or {}
        self.calls: list[str] = []

    def get(self, ep):
        self.calls.append(ep)
        if ep in self.raw:
            return 200, self.raw[ep]
        return 200, json.dumps(self.routes[ep])

    def request(self, method, ep, body=None):
        raise AssertionError(f"passive path issued {method} {ep}")


_TABLE = {"TFTSet18": [{"display_name": "Ahri", "team_planner_code": 1001}]}


@pytest.mark.parametrize("ctx_raw", ["not json", "[]", '"TFTSet18"', "null",
                                     '{"setId": 18}', '{"setId": ["TFTSet18"]}'],
                         ids=["not-json", "list", "str", "null", "int-setid", "list-setid"])
def test_a_bad_previous_context_exits_1_without_a_write(tmp_path, ctx_raw, capsys):
    lcu = _GetOnlyLcu({dcc.PLANNER_GAME_DATA: _TABLE}, raw={dcc.PLANNER_CONTEXT: ctx_raw})
    assert dcc.passive(lcu, None, tmp_path, dry_run=False) == 1
    assert not (tmp_path / "data").exists()
    assert capsys.readouterr().out.strip()


@pytest.mark.parametrize("data_raw", ["not json", "[]", "null", '{"TFTSet18": "x"}',
                                      '{"TFTSet18": ["Ahri"]}',
                                      '{"TFTSet18": [{"display_name": "Ahri", "team_planner_code": 0}]}',
                                      '{"TFTSet18": [{"display_name": "Ahri", "team_planner_code": -3}]}',
                                      '{"TFTSet17": []}'],
                         ids=["not-json", "list", "null", "str-rows", "str-row",
                              "zero-code", "negative-code", "set-absent"])
def test_a_bad_game_data_table_exits_1_without_a_write(tmp_path, data_raw, capsys):
    lcu = _GetOnlyLcu({dcc.PLANNER_CONTEXT: {"setId": "TFTSet18"}},
                      raw={dcc.PLANNER_GAME_DATA: data_raw})
    assert dcc.passive(lcu, None, tmp_path, dry_run=False) == 1
    assert not (tmp_path / "data").exists()
    assert capsys.readouterr().out.strip()


def test_a_bad_set_override_exits_1_before_any_request(tmp_path):
    lcu = _GetOnlyLcu({})
    assert dcc.passive(lcu, "TFTSet9_2", tmp_path, dry_run=False) == 1
    assert lcu.calls == []


@pytest.mark.parametrize("rows", [
    ["Ahri"],
    [None],
    [{"display_name": "Ahri", "team_planner_code": 0}],
    [{"display_name": "Ahri", "team_planner_code": -1}],
    [{"display_name": "Ahri", "team_planner_code": True}],
], ids=["str-row", "none-row", "zero-code", "negative-code", "bool-code"])
def test_codes_from_game_data_raises_value_error_on_a_bad_row(rows):
    with pytest.raises(ValueError):
        dcc.codes_from_game_data({"TFTSet18": rows}, "TFTSet18")


def test_the_tracked_code_maps_pass_the_hardened_row_check():
    """Already-bad state: every tracked map is a positive-int, non-empty-name map."""
    files = sorted((ROOT / "data" / "meta").glob("tft_set*_champion_codes.json"))
    assert len(files) >= 2  # anchored: an empty glob cannot pass
    for f in files:
        doc = json.loads(f.read_bytes().decode("utf-8"))
        n = dcc.set_number("TFTSet" + f.name[len("tft_set"):].split("_", 1)[0])
        table = {f"TFTSet{n}": [{"display_name": k, "team_planner_code": v}
                                for k, v in doc.items()]}
        assert dcc.codes_from_game_data(table, f"TFTSet{n}") == doc
        assert dcc.codes_path(f"TFTSet{n}", ROOT) == f


# --- S144-T-1079: the legacy mutating probe --------------------------------------


class _PlannerLcu:
    """A fake team planner: a one-unit team's code carries the unit's hex at [2:5]."""

    def __init__(self, prev, hexes: dict):
        self.prev = prev
        self.hexes = hexes  # TFT17_<clean> -> 3-char prefix
        self.calls: list[tuple[str, str]] = []
        self.unit = None

    def get(self, ep):
        self.calls.append(("GET", ep))
        return 200, self.prev if isinstance(self.prev, str) else json.dumps(self.prev)

    def request(self, method, ep, body=None):
        self.calls.append((method, ep))
        if method == "DELETE":
            self.unit = None
            return 204, ""
        if "/team-code/" in ep:
            prefix = self.hexes.get(self.unit, "000")
            return 200, json.dumps("AB" + prefix + "CDEF")
        unit = ep.rsplit("/", 1)[-1]
        if unit in self.hexes:
            self.unit = unit
            return 200, ""
        return 404, "no such unit"


def _mutations(lcu) -> list:
    return [c for c in lcu.calls if c[0] != "GET"]


def _seed_all_but(root: Path, missing: set) -> Path:
    out = root / "data" / "meta" / "tft_set17_champion_codes.json"
    out.parent.mkdir(parents=True)
    known = {dcc.LEGACY_DISPLAY.get(c, c): 1 for c in dcc.LEGACY_CHAMPIONS
             if dcc.LEGACY_DISPLAY.get(c, c) not in missing}
    out.write_bytes(dcc.encode(known))
    return out


@pytest.fixture
def no_sleep(monkeypatch):
    # The script's own `time` name only; the stdlib module is left alone.
    monkeypatch.setattr(dcc, "time", types.SimpleNamespace(sleep=lambda s: None))


def test_legacy_reads_its_results_file_before_touching_the_planner(tmp_path, no_sleep):
    out = tmp_path / "data" / "meta" / "tft_set17_champion_codes.json"
    out.parent.mkdir(parents=True)
    out.write_bytes(b"{not json")
    lcu = _PlannerLcu({"optionalTeamId": "team-1", "setId": "TFTSet17"}, {})
    assert dcc.legacy_probe(lcu, tmp_path) == 1
    assert _mutations(lcu) == []
    assert out.read_bytes() == b"{not json"


@pytest.mark.parametrize("prev", [
    "not json", [], {"optionalTeamId": "", "setId": "TFTSet17"},
    {"optionalTeamId": "../x", "setId": "TFTSet17"},
    {"optionalTeamId": 7, "setId": "TFTSet17"},
    {"optionalTeamId": "team-1", "setId": "TFTSet17/../x"},
    {"optionalTeamId": "team-1", "setId": 17},
], ids=["not-json", "list", "empty-team", "path-team", "int-team", "path-set", "int-set"])
def test_legacy_refuses_a_bad_context_before_any_mutation(tmp_path, prev, no_sleep):
    lcu = _PlannerLcu(prev, {})
    assert dcc.legacy_probe(lcu, tmp_path) == 1
    assert _mutations(lcu) == []
    assert not (tmp_path / "data").exists()


def test_legacy_skips_a_non_hex_code_and_keeps_every_code_found(tmp_path, no_sleep):
    out = _seed_all_but(tmp_path, {"Aatrox", "Caitlyn"})
    lcu = _PlannerLcu({"optionalTeamId": "team-1", "setId": "TFTSet17"},
                      {"TFT17_Aatrox": "ZZZ", "TFT17_Caitlyn": "012"})
    assert dcc.legacy_probe(lcu, tmp_path) == 0
    doc = json.loads(out.read_bytes())
    assert doc["Caitlyn"] == 0x012
    assert "Aatrox" not in doc


def test_legacy_happy_path_still_writes_the_found_code(tmp_path, no_sleep):
    out = _seed_all_but(tmp_path, {"Jinx"})
    lcu = _PlannerLcu({"optionalTeamId": "team-1", "setId": "TFTSet17"},
                      {"TFT17_Jinx": "01B"})
    assert dcc.legacy_probe(lcu, tmp_path) == 0
    assert json.loads(out.read_bytes())["Jinx"] == 0x01B
    assert ("POST", "/lol-tft-team-planner/v1/sets/TFTSet17/teams/team-1/champions/TFT17_Jinx") in lcu.calls
