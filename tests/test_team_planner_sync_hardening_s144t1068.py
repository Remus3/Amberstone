"""S144-T-1068..1072: scripts/team_planner_sync.py hardening (lane true-audit).

The script turns a lockfile and the TFT meta file into LCU Team Planner
WRITES (POST create, DELETE clear, POST import, PATCH name, DELETE oldest at
capacity, POST per-unit add). The audit found the lockfile and the meta file
trusted as-is on that write path:

- S144-T-1068 lockfile: the port went into ``https://127.0.0.1:{port}``
  unchecked, so a port field like ``1@other.example`` moved the request - and
  the Basic-auth LCU password, over a verification-free TLS context - to
  another host; a short lockfile raised IndexError, an undecodable or
  unreadable one raised out of main().
- S144-T-1069 transport: every request followed the environment / registry
  proxy and any redirect (carrying the Authorization header; the TLS 1.2
  floor of the default context is pinned, it was never missing), swallowed
  EVERY exception as status 0 (a
  programming error looked like an unreachable client), lost a 2xx reply
  whose body was not UTF-8, and raised out of the HTTPError branch when the
  error body could not be read.
- S144-T-1070 units: a unit name went into the per-unit fallback URL
  ``.../champions/{cid}`` unchecked (dots were stripped, so
  ``../../lol-lobby/v2/lobby`` became extra path segments, while ``/``, ``?``,
  ``#`` and a percent-encoded ``%2e%2e`` survived into the request path), a
  str ``lv9`` was imported one character at a time,
  a non-dict comp or a None unit list raised, and a comp with no usable unit
  still created, cleared and named a Team Planner slot.
- S144-T-1071 meta: a non-dict meta / tier_list / comps raised, a str tier
  entry was walked one character at a time, an unhashable name raised, a
  comp listed in both S and A synced twice, and an unreadable meta file
  (bad JSON, bad UTF-8, a directory) raised out of main().
- S144-T-1072 run control: an unreachable client was retried for every comp
  (13 calls per comp, each up to the 8 s timeout), a team evicted at Team
  Planner capacity was still counted as synced, and a run where every comp
  failed exited 0.

No test touches a League client: every request goes to an in-memory opener
bound to the script's OWN ``urllib.request`` (``bind_stdlib``, RM-801), and
the fixture refuses and records any real ``urlopen`` / ``build_opener``.
"""
from __future__ import annotations

import http.client
import importlib
import io
import json
import pathlib
import re
import ssl
import sys
import time
import urllib.error
import urllib.request

import pytest

from tests._module_view import bind_stdlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_MOD = "scripts.team_planner_sync"
_GOOD_LOCKFILE = "LeagueClient:4242:50123:synthetic-pw:https\n"
_PLANNER = "/lol-tft-team-planner/v1/sets/TFTSet17/teams/"
_SAFE_EP = re.compile(
    r"/lol-tft-team-planner/v1/sets/TFTSet17/teams/[0-9a-f-]{36}"
    r"(/champions(/TFT17_[A-Za-z0-9]+)?|/import|/name)?")
# Non-ASCII probes, built from code points so this file stays ASCII.
_ARABIC_INDIC_123 = chr(0x661) + chr(0x662) + chr(0x663)  # pass str.isdigit()
_PW_E_ACUTE = "pw" + chr(0xE9)
_DOTLESS_I_NAME = "Ka" + chr(0x131) + "Sa"


@pytest.fixture
def tps(monkeypatch):
    sys.modules.pop(_MOD, None)
    mod = importlib.import_module(_MOD)
    calls: list[object] = []

    def refuse(*args, **kwargs):
        calls.append(args)
        raise RuntimeError("test refuses network access")

    assert bind_stdlib(monkeypatch, mod, urllib.request,
                       urlopen=refuse, build_opener=refuse) >= 1
    bind_stdlib(monkeypatch, mod, time, sleep=lambda _s: None)
    yield mod
    sys.modules.pop(_MOD, None)
    assert calls == [], f"the script attempted real network access: {calls}"


def _write(path: pathlib.Path, data: bytes) -> pathlib.Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _lockfile(tmp_path, text=_GOOD_LOCKFILE) -> pathlib.Path:
    data = text if isinstance(text, bytes) else text.encode("utf-8")
    return _write(tmp_path / "client" / "lockfile", data)


def _meta(tmp_path, payload) -> pathlib.Path:
    data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    return _write(tmp_path / "meta" / "tft_set17_meta.json", data)


def _recorder(monkeypatch, tps, responder=None):
    """Swap make_lcu for an in-memory LCU; returns the (method, ep, body) log."""
    seen: list[tuple] = []

    def make_lcu(port, pw):
        def lcu(method, ep, body=None, silent=False):
            seen.append((method, ep, body))
            return responder(method, ep, body) if responder else (204, "")
        return lcu

    monkeypatch.setattr(tps, "make_lcu", make_lcu)
    return seen


def _setup(monkeypatch, tps, tmp_path, meta, responder=None):
    monkeypatch.setattr(tps, "LOCKFILES", (_lockfile(tmp_path),))
    monkeypatch.setattr(tps, "META_FILE", _meta(tmp_path, meta))
    return _recorder(monkeypatch, tps, responder)


# ---------------------------------------------------------- S144-T-1068 lockfile


@pytest.mark.parametrize("port", [
    "1@other.example", "50123/x", "0", "65536", "abc", "", " 50123", "-1",
    _ARABIC_INDIC_123,
])
def test_read_lockfile_refuses_a_port_that_is_not_1_to_65535(tps, tmp_path, port):
    lf = _lockfile(tmp_path, f"LeagueClient:4242:{port}:synthetic-pw:https\n")
    assert tps.read_lockfile((lf,)) is None


@pytest.mark.parametrize("pw", ["", "pw\x00x", "pw\tx", _PW_E_ACUTE])
def test_read_lockfile_refuses_an_empty_or_unprintable_password(tps, tmp_path, pw):
    lf = _lockfile(tmp_path, f"LeagueClient:4242:50123:{pw}:https\n")
    assert tps.read_lockfile((lf,)) is None


def test_read_lockfile_keeps_a_good_lockfile_and_the_1_and_65535_ends(tps, tmp_path):
    assert tps.read_lockfile((_lockfile(tmp_path),)) == ("50123", "synthetic-pw")
    for port in ("1", "65535"):
        lf = _lockfile(tmp_path, f"LeagueClient:1:{port}:a-b_C9:https")
        assert tps.read_lockfile((lf,)) == (port, "a-b_C9")


@pytest.mark.parametrize("data", [b"LeagueClient:4242", b"", b"\xff\xfe\xfa:1:2:3:4"])
def test_read_lockfile_short_or_undecodable_is_none_not_a_raise(tps, tmp_path, data):
    assert tps.read_lockfile((_lockfile(tmp_path, data),)) is None


def test_read_lockfile_an_unreadable_lockfile_is_none(tps, tmp_path):
    lf = tmp_path / "client" / "lockfile"
    lf.mkdir(parents=True)  # exists() is True, read_text() raises OSError
    assert tps.read_lockfile((lf,)) is None


def test_main_with_a_hostile_lockfile_never_builds_a_client(
        tps, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(tps, "LOCKFILES", (
        _lockfile(tmp_path, "LeagueClient:1:1@other.example:pw:https"),))
    monkeypatch.setattr(tps, "META_FILE", tmp_path / "absent.json")
    built = []
    monkeypatch.setattr(tps, "make_lcu", lambda *a: built.append(a))
    assert tps.main() == 1
    assert built == []
    assert "NO_LOCKFILE" in capsys.readouterr().out


# --------------------------------------------------------- S144-T-1069 transport


class _Resp:
    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> bool:
        return False


class _BrokenFp:
    def read(self, *a):
        raise ConnectionResetError("reset while reading the error body")

    def close(self) -> None:
        pass


def _opener(monkeypatch, tps, outcome):
    built: list[tuple] = []
    opened: list[tuple] = []

    class _Opener:
        def open(self, req, timeout=None):
            opened.append((req.get_method(), req.full_url, timeout,
                           req.get_header("Authorization")))
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome

    def build_opener(*handlers):
        built.append(handlers)
        return _Opener()

    bind_stdlib(monkeypatch, tps, urllib.request, build_opener=build_opener)
    return built, opened


def test_make_lcu_builds_one_no_proxy_no_redirect_tls12_opener(tps, monkeypatch):
    # A configured proxy must still be bypassed: a bare ProxyHandler() would
    # read these and route the Basic-auth request through it.
    for var in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        monkeypatch.setenv(var, "http://proxy.invalid:3128")
    for var in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(var, raising=False)
    built, opened = _opener(monkeypatch, tps, _Resp(200, b"{}"))
    lcu = tps.make_lcu("50123", "synthetic-pw")
    assert lcu("GET", "/x") == (200, "{}")
    assert lcu("GET", "/y") == (200, "{}")
    assert len(built) == 1, "one opener per client, reused across requests"
    handlers = built[0]
    proxies = [h for h in handlers if isinstance(h, urllib.request.ProxyHandler)]
    assert proxies and all(h.proxies == {} for h in proxies)
    redirects = [h for h in handlers
                 if isinstance(h, urllib.request.HTTPRedirectHandler)]
    assert redirects
    req = urllib.request.Request("https://127.0.0.1:50123/x")
    for h in redirects:
        assert h.redirect_request(req, None, 302, "Found", {},
                                  "https://other.example/") is None
    https = [h for h in handlers if isinstance(h, urllib.request.HTTPSHandler)]
    assert https
    for h in https:
        ctx = h._context
        assert ctx.minimum_version >= ssl.TLSVersion.TLSv1_2
        assert ctx.verify_mode == ssl.CERT_NONE and not ctx.check_hostname
    assert [o[:3] for o in opened] == [
        ("GET", "https://127.0.0.1:50123/x", 8),
        ("GET", "https://127.0.0.1:50123/y", 8)]
    assert all(o[3].startswith("Basic ") for o in opened)


def test_a_2xx_body_that_is_not_utf8_is_still_the_reply(tps, monkeypatch):
    _opener(monkeypatch, tps, _Resp(200, b"ok\xff"))
    status, body = tps.make_lcu("50123", "pw")("GET", "/x")
    assert status == 200 and body.startswith("ok")


def test_an_http_error_with_an_unreadable_body_is_still_its_status(
        tps, monkeypatch, capsys):
    err = urllib.error.HTTPError("https://127.0.0.1:50123/x", 409, "Conflict",
                                 {}, _BrokenFp())
    _opener(monkeypatch, tps, err)
    assert tps.make_lcu("50123", "pw")("POST", "/x") == (409, "")
    assert "HTTP 409" in capsys.readouterr().out


def test_an_http_error_body_is_capped_and_decoded_leniently(tps, monkeypatch):
    err = urllib.error.HTTPError("https://127.0.0.1:50123/x", 400, "Bad", {},
                                 io.BytesIO(b"\xff" + b"capacity " * 100))
    _opener(monkeypatch, tps, err)
    status, msg = tps.make_lcu("50123", "pw")("POST", "/x", silent=True)
    assert status == 400 and len(msg) <= 200 and "capacity" in msg


@pytest.mark.parametrize("exc", [
    urllib.error.URLError(ConnectionRefusedError(10061, "refused")),
    TimeoutError("timed out"),
    ConnectionResetError("reset"),
    http.client.RemoteDisconnected("closed"),
])
def test_a_transport_failure_is_status_0(tps, monkeypatch, exc):
    _opener(monkeypatch, tps, exc)
    status, _msg = tps.make_lcu("50123", "pw")("GET", "/x", silent=True)
    assert status == 0


def test_a_programming_error_surfaces_instead_of_reading_as_unreachable(
        tps, monkeypatch):
    _opener(monkeypatch, tps, KeyError("bug"))
    with pytest.raises(KeyError):
        tps.make_lcu("50123", "pw")("GET", "/x", silent=True)


# ------------------------------------------------------------- S144-T-1070 units


@pytest.mark.parametrize("name", [
    "../../lol-lobby/v2/lobby", "Jhin/../x", "Jhin?x=1", "Jhin#frag", "Jhin%2F",
    "Nunu & Willump", "Jhin\n", "Jhin\r\nX: y", _DOTLESS_I_NAME, "", "TFT17_Jhin",
    "J" * 41, None, 5, ["Jhin"],
])
def test_champ_to_lcu_id_refuses_anything_but_a_plain_ascii_name(tps, name):
    assert tps.champ_to_lcu_id(name) is None


def test_champ_to_lcu_id_keeps_the_known_spellings(tps):
    assert tps.champ_to_lcu_id("Kai'Sa") == "TFT17_KaiSa"
    assert tps.champ_to_lcu_id("Dr. Mundo") == "TFT17_DrMundo"
    assert tps.champ_to_lcu_id("Jhin") == "TFT17_Jhin"
    assert tps.champ_to_lcu_id("J" * 40) == "TFT17_" + "J" * 40


def test_a_hostile_unit_name_never_reaches_an_lcu_url_or_body(
        tps, tmp_path, monkeypatch, capsys):
    hostile = "../../../lol-lobby/v2/lobby"

    def responder(method, ep, body):
        return (500, "import broken") if ep.endswith("/import") else (204, "")

    seen = _setup(monkeypatch, tps, tmp_path, {
        "tier_list": {"S": ["Sniper Squad"]},
        "comps": {"Sniper Squad": {"lv9": ["Jhin", hostile, "Kai'Sa"]}},
    }, responder)
    tps.main()
    assert seen, "the good units still sync"
    for method, ep, body in seen:
        assert _SAFE_EP.fullmatch(ep), (method, ep)
        assert hostile not in json.dumps(body)
    imported = [b for m, ep, b in seen if ep.endswith("/import")]
    assert imported == [["TFT17_Jhin", "TFT17_KaiSa"]]
    adds = [ep.rsplit("/", 1)[1] for m, ep, b in seen
            if "/champions/" in ep and m == "POST"]
    assert adds == ["TFT17_Jhin", "TFT17_KaiSa"]
    assert hostile not in capsys.readouterr().out


def test_a_str_lv9_is_not_imported_one_character_at_a_time(tps):
    assert tps.units_for({"lv9": "Jhin", "core_units": ["Ahri"],
                          "flex_units": ["Kai'Sa"]}) == ["Ahri", "Kai'Sa"]


@pytest.mark.parametrize("comp, units", [
    (None, []), (["Jhin"], []), ("Jhin", []),
    ({"core_units": None, "flex_units": ["Jhin"]}, ["Jhin"]),
    ({"core_units": "Jhin", "flex_units": ["Ahri"]}, ["Ahri"]),
    ({"lv9": [], "core_units": ["Jhin"]}, ["Jhin"]),
    ({"lv9": ["Ahri"], "core_units": ["Jhin"]}, ["Ahri"]),
])
def test_units_for_reads_only_list_fields(tps, comp, units):
    assert tps.units_for(comp) == units


def test_a_comp_with_no_usable_unit_fails_without_any_lcu_write(
        tps, tmp_path, monkeypatch, capsys):
    seen = _setup(monkeypatch, tps, tmp_path, {
        "tier_list": {"S": ["Broken", "Good"]},
        "comps": {"Broken": ["Jhin"], "Good": {"lv9": ["Jhin"]}},
    })
    rc = tps.main()
    good = tps.team_uuid_for("Good")
    assert seen and all(good in ep for _m, ep, _b in seen), seen
    out = capsys.readouterr().out
    assert "[S] Broken: * FAILED" in out and "Done: 1 synced, 1 failed" in out
    assert rc == 1


# -------------------------------------------------------------- S144-T-1071 meta


@pytest.mark.parametrize("meta", [
    [], None, "x", {"tier_list": [], "comps": {}}, {"tier_list": {}, "comps": []},
])
def test_collect_target_comps_on_a_wrong_shaped_meta_is_empty(tps, meta):
    assert tps.collect_target_comps(meta) == []


def test_a_str_tier_entry_is_not_walked_one_character_at_a_time(tps):
    meta = {"tier_list": {"S": "Alpha"}, "comps": {"A": {}, "Alpha": {}}}
    assert tps.collect_target_comps(meta) == []


def test_an_unhashable_or_non_str_name_is_skipped(tps):
    meta = {"tier_list": {"S": [{"name": ["Alpha"]}, {"name": {"x": 1}}, 5,
                                 {"name": 7}, "Alpha"]},
            "comps": {"Alpha": {}, "5": {}, "7": {}}}
    assert tps.collect_target_comps(meta) == [("Alpha", "S")]


def test_a_comp_listed_in_s_and_a_is_synced_once_as_s(tps):
    meta = {"tier_list": {"A": ["Alpha", "Bravo"], "S": ["Alpha", "Alpha"]},
            "comps": {"Alpha": {}, "Bravo": {}}}
    assert tps.collect_target_comps(meta) == [("Alpha", "S"), ("Bravo", "A")]


@pytest.mark.parametrize("data", [b"{not json", b"\xff\xfe{}", b"[" * 100000])
def test_main_with_an_unreadable_meta_returns_1_before_any_write(
        tps, tmp_path, monkeypatch, capsys, data):
    seen = _setup(monkeypatch, tps, tmp_path, data)
    assert tps.main() == 1
    assert seen == []
    assert "Meta file unreadable" in capsys.readouterr().out


def test_main_with_a_meta_directory_returns_1(tps, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(tps, "LOCKFILES", (_lockfile(tmp_path),))
    d = tmp_path / "metadir"
    d.mkdir()
    monkeypatch.setattr(tps, "META_FILE", d)
    seen = _recorder(monkeypatch, tps)
    assert tps.main() == 1 and seen == []
    assert "Meta file unreadable" in capsys.readouterr().out


# ------------------------------------------------------- S144-T-1072 run control


def test_an_unreachable_client_stops_the_run_after_one_call(
        tps, tmp_path, monkeypatch, capsys):
    seen = _setup(monkeypatch, tps, tmp_path, {
        "tier_list": {"S": ["Alpha", "Bravo"]},
        "comps": {"Alpha": {"lv9": ["Jhin"]}, "Bravo": {"lv9": ["Ahri"]}},
    }, lambda m, ep, b: (0, "refused"))
    assert tps.main() == 1
    assert len(seen) == 1 and seen[0][0] == "POST"
    assert "LCU unreachable" in capsys.readouterr().out


def test_a_team_evicted_at_capacity_is_not_counted_as_synced(
        tps, tmp_path, monkeypatch, capsys):
    state = {"capacity_hits": 0}
    bravo = tps.team_uuid_for("Bravo")

    def responder(method, ep, body):
        if ep.endswith("/import") and bravo in ep and state["capacity_hits"] == 0:
            state["capacity_hits"] += 1
            return 400, "Team Planner at capacity"
        return 204, ""

    seen = _setup(monkeypatch, tps, tmp_path, {
        "tier_list": {"S": ["Alpha", "Bravo"]},
        "comps": {"Alpha": {"lv9": ["Jhin"]}, "Bravo": {"lv9": ["Ahri"]}},
    }, responder)
    assert tps.main() == 0
    alpha = tps.team_uuid_for("Alpha")
    assert ("DELETE", _PLANNER + alpha, None) in seen
    out = capsys.readouterr().out
    assert "Done: 1 synced, 0 failed" in out
    assert "evicted" in out


def test_a_run_where_every_comp_failed_exits_1(tps, tmp_path, monkeypatch, capsys):
    alpha = tps.team_uuid_for("Alpha")

    def responder(method, ep, body):
        if method in ("DELETE", "PATCH") or ep.endswith(alpha):
            return 204, ""
        return 500, "nope"

    _setup(monkeypatch, tps, tmp_path, {
        "tier_list": {"S": ["Alpha"]}, "comps": {"Alpha": {"lv9": ["Jhin"]}},
    }, responder)
    assert tps.main() == 1
    assert "Done: 0 synced, 1 failed" in capsys.readouterr().out
