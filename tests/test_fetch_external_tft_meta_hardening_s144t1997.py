"""S144-T-1997..2006 (lane 8 True-Audit, s144 cycle 517) - the external TFT
meta fetch (scripts/fetch_external_tft_meta.py) keeps every reply it fetched,
writes only strict JSON and keeps its own failure lines to one per source.

Measured at the pre-fix script:
- S144-T-1997: both GraphQL shapes POST to the SAME configured url and the
  result was keyed by url, so when both answered the second overwrote the
  first and the raw file held one of two replies.
- S144-T-1998: a GraphQL reply with HTTP 200 and only ``errors`` (no
  ``data``) printed SUCCESS, was written, and main returned 0.
- S144-T-1999: a reply carrying a NaN / Infinity token parsed (json.loads
  accepts them) and was written back as a bare NaN token strict JSON readers
  refuse.
- S144-T-2000: the body was read whole with ``r.read()``, no size cap.
- S144-T-2001: a data url listed twice was fetched twice.
- S144-T-2002: an OSError writing RAW_OUT (a file where data/meta must be)
  escaped main as a traceback.
- S144-T-2003: an unconfigured Origin / Referer went out as an empty header.
- S144-T-2004: ``except Exception`` turned a programming error (TypeError)
  into a FAILED line instead of raising.
- S144-T-2005: a configured ``file:`` url was opened (urllib's default opener
  carries a FileHandler), reading a local file into the raw output.
- S144-T-2006: the reply preview was printed BEFORE the reply was kept, so a
  non-ASCII payload on a cp1252 stdout (output redirected to a file) raised
  UnicodeEncodeError, read as FAILED and the good reply was discarded.

The origin is a real local HTTP server on 127.0.0.1; nothing leaves the box.
"""
from __future__ import annotations

import http.server
import io
import json
import sys
import threading
from pathlib import Path
from urllib.parse import urlsplit

import pytest

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from scripts import fetch_external_tft_meta as FM  # noqa: E402

GOOD = {"comps": [{"name": "synthetic comp", "tier": "S"}]}


def _make_handler(routes: dict, hits: list, headers_seen: list):
    class _Handler(http.server.BaseHTTPRequestHandler):
        def _route(self, verb: str) -> None:
            path = urlsplit(self.path).path
            hits.append(f"{verb} {path}")
            headers_seen.append(dict(self.headers.items()))
            n = int(self.headers.get("Content-Length") or 0)
            body_in = self.rfile.read(n) if n else b""
            spec = routes.get(path)
            if spec is None:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            body = spec(body_in) if callable(spec) else spec
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):  # noqa: N802 - stdlib handler name
            self._route("GET")

        def do_POST(self):  # noqa: N802 - stdlib handler name
            self._route("POST")

        def log_message(self, *args):  # silence the stdlib access log
            pass

    return _Handler


@pytest.fixture
def origin():
    """(base url, routes, hits, headers) of a local origin; joined at teardown."""
    routes: dict = {}
    hits: list = []
    headers_seen: list = []
    srv = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), _make_handler(routes, hits, headers_seen))
    t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05},
                         name="s144t1997-tft-meta-origin", daemon=True)
    t.start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}", routes, hits, headers_seen
    finally:
        srv.shutdown()
        srv.server_close()
        t.join(timeout=10)


@pytest.fixture
def configure(monkeypatch, tmp_path):
    """Point the script at synthetic sources and a tmp RAW_OUT; return RAW_OUT."""
    for name in ("http_proxy", "https_proxy", "all_proxy",
                 "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("no_proxy", "*")
    raw = tmp_path / "out" / "raw.json"

    def _set(graphql: str = "", data_urls=(), origin_hdr: str = "",
             referer_hdr: str = "", raw_out: Path | None = None) -> Path:
        vals = {"tft_meta_graphql": graphql, "tft_meta_origin": origin_hdr,
                "tft_meta_referer": referer_hdr}

        class _Sources:
            @staticmethod
            def value(key):
                return vals.get(key, "")

            @staticmethod
            def values(key):
                return list(data_urls) if key == "tft_meta_data_urls" else []

        monkeypatch.setattr(FM, "external_sources", _Sources)
        target = raw_out if raw_out is not None else raw
        monkeypatch.setattr(FM, "RAW_OUT", target)
        return target

    return _set


def _gql_by_operation(replies: dict):
    """A GraphQL route answering per operationName."""
    def _answer(body_in: bytes) -> bytes:
        op = json.loads(body_in.decode("utf-8"))["operationName"]
        return json.dumps(replies[op]).encode("utf-8")
    return _answer


def _ops() -> list[str]:
    return [json.loads(q["body"].decode("utf-8"))["operationName"]
            for q in FM._queries("http://x.invalid/gql")]


# --- S144-T-1997: both GraphQL replies are kept --------------------------------

def test_both_graphql_replies_are_kept_not_overwritten(origin, configure):
    base, routes, _hits, _h = origin
    op_a, op_b = _ops()
    reply_a = {"data": {"tft": {"comps": [{"name": "a"}]}}}
    reply_b = {"data": {"tft": {"tierList": {"comps": [{"name": "b"}]}}}}
    routes["/gql"] = _gql_by_operation({op_a: reply_a, op_b: reply_b})
    url = f"{base}/gql"
    raw = configure(graphql=url)
    assert FM.main() == 0
    written = json.loads(raw.read_text(encoding="utf-8"))
    assert written == {f"{url}#{op_a}": reply_a, f"{url}#{op_b}": reply_b}


def test_a_data_url_keeps_its_plain_url_key(origin, configure):
    base, routes, _hits, _h = origin
    routes["/data.json"] = json.dumps(GOOD).encode("utf-8")
    url = f"{base}/data.json"
    raw = configure(data_urls=[url])
    assert FM.main() == 0
    assert json.loads(raw.read_text(encoding="utf-8")) == {url: GOOD}


# --- S144-T-1998: an errors-only GraphQL reply is a failure ----------------------

@pytest.mark.parametrize("reply", [
    {"errors": [{"message": "Cannot query field comps"}]},
    {"errors": [{"message": "x"}], "data": None},
    {"data": None},
    ["not", "an", "object"],
    {"data": "not an object"},
])
def test_a_graphql_reply_without_a_data_object_is_not_kept(origin, configure, capsys, reply):
    base, routes, _hits, _h = origin
    routes["/gql"] = json.dumps(reply).encode("utf-8")
    raw = configure(graphql=f"{base}/gql")
    assert FM.main() == 1
    assert not raw.exists()
    out = capsys.readouterr().out
    assert "SUCCESS" not in out
    assert out.count("FAILED") == 2


def test_a_graphql_reply_with_data_and_partial_errors_is_kept(origin, configure):
    base, routes, _hits, _h = origin
    reply = {"data": {"tft": {"comps": []}}, "errors": [{"message": "partial"}]}
    routes["/gql"] = json.dumps(reply).encode("utf-8")
    raw = configure(graphql=f"{base}/gql")
    assert FM.main() == 0
    assert len(json.loads(raw.read_text(encoding="utf-8"))) == 2


# --- S144-T-1999: no NaN / Infinity token is ever written -------------------------

@pytest.mark.parametrize("token", ["NaN", "Infinity", "-Infinity"])
def test_a_non_finite_number_in_a_reply_is_refused(origin, configure, capsys, token):
    base, routes, _hits, _h = origin
    routes["/bad.json"] = ('{"winRate": ' + token + '}').encode("ascii")
    routes["/good.json"] = json.dumps(GOOD).encode("utf-8")
    raw = configure(data_urls=[f"{base}/bad.json", f"{base}/good.json"])
    assert FM.main() == 0
    text = raw.read_text(encoding="utf-8")
    assert token.lstrip("-") not in text
    json.loads(text, parse_constant=lambda c: pytest.fail(f"non-strict token {c}"))
    assert f"DATA FAILED {base}/bad.json" in capsys.readouterr().out


# --- S144-T-2000: the reply read is bounded ---------------------------------------

def test_a_reply_over_the_size_cap_is_refused(origin, configure, capsys, monkeypatch):
    base, routes, _hits, _h = origin
    monkeypatch.setattr(FM, "MAX_REPLY_BYTES", 64)
    routes["/big.json"] = json.dumps({"pad": "x" * 200}).encode("utf-8")
    routes["/small.json"] = b'{"ok": 1}'
    raw = configure(data_urls=[f"{base}/big.json", f"{base}/small.json"])
    assert FM.main() == 0
    assert json.loads(raw.read_text(encoding="utf-8")) == {f"{base}/small.json": {"ok": 1}}
    out = capsys.readouterr().out
    assert f"DATA FAILED {base}/big.json" in out
    assert "64 bytes" in out


def test_a_reply_exactly_at_the_cap_is_kept(origin, configure, monkeypatch):
    base, routes, _hits, _h = origin
    body = b'{"ok": 1}'
    monkeypatch.setattr(FM, "MAX_REPLY_BYTES", len(body))
    routes["/edge.json"] = body
    raw = configure(data_urls=[f"{base}/edge.json"])
    assert FM.main() == 0
    assert json.loads(raw.read_text(encoding="utf-8")) == {f"{base}/edge.json": {"ok": 1}}


# --- S144-T-2001: a repeated data url is fetched once -----------------------------

def test_a_repeated_data_url_is_fetched_once(origin, configure):
    base, routes, hits, _h = origin
    routes["/data.json"] = json.dumps(GOOD).encode("utf-8")
    url = f"{base}/data.json"
    configure(data_urls=[url, url, url])
    assert FM.main() == 0
    assert hits == ["GET /data.json"]


# --- S144-T-2002: a failed write is one line and exit 1 ---------------------------

def test_a_write_failure_is_one_line_not_a_traceback(origin, configure, capsys, tmp_path):
    base, routes, _hits, _h = origin
    routes["/data.json"] = json.dumps(GOOD).encode("utf-8")
    blocker = tmp_path / "blocker"
    blocker.write_text("a file where a directory must be", encoding="utf-8")
    configure(data_urls=[f"{base}/data.json"], raw_out=blocker / "meta" / "raw.json")
    assert FM.main() == 1
    captured = capsys.readouterr()
    assert "WRITE FAILED" in captured.err
    assert "Traceback" not in captured.err
    assert "Wrote to" not in captured.out


# --- S144-T-2003: an unconfigured header is not sent ------------------------------

def test_an_unconfigured_origin_or_referer_is_not_sent(origin, configure):
    base, routes, _hits, headers_seen = origin
    routes["/data.json"] = json.dumps(GOOD).encode("utf-8")
    configure(data_urls=[f"{base}/data.json"])
    assert FM.main() == 0
    sent = {k.lower() for k in headers_seen[0]}
    assert "origin" not in sent and "referer" not in sent


def test_a_configured_origin_and_referer_are_sent(origin, configure):
    base, routes, _hits, headers_seen = origin
    routes["/data.json"] = json.dumps(GOOD).encode("utf-8")
    configure(data_urls=[f"{base}/data.json"], origin_hdr="https://o.example",
              referer_hdr="https://o.example/r")
    assert FM.main() == 0
    sent = {k.lower(): v for k, v in headers_seen[0].items()}
    assert sent["origin"] == "https://o.example"
    assert sent["referer"] == "https://o.example/r"


# --- S144-T-2004: a programming error is not swallowed ----------------------------

def test_an_unexpected_error_raises_instead_of_reading_as_failed(configure, monkeypatch):
    def _boom(*_a, **_k):
        raise TypeError("a bug, not a fetch failure")

    monkeypatch.setattr(FM, "open_consented", _boom)
    configure(data_urls=["http://127.0.0.1:9/data.json"])
    with pytest.raises(TypeError):
        FM.main()


@pytest.mark.parametrize("exc", [
    OSError("connection refused"),
    ValueError("bad"),
    RecursionError("too deep"),
])
def test_an_expected_fetch_error_is_one_failed_line(configure, monkeypatch, capsys, exc):
    def _raise(*_a, **_k):
        raise exc

    monkeypatch.setattr(FM, "open_consented", _raise)
    raw = configure(data_urls=["http://127.0.0.1:9/data.json"])
    assert FM.main() == 1
    assert not raw.exists()
    assert "DATA FAILED http://127.0.0.1:9/data.json" in capsys.readouterr().out


def test_a_truncated_reply_is_one_failed_line(configure, monkeypatch, capsys):
    """http.client.IncompleteRead is an HTTPException, not an OSError."""
    import http.client

    class _Reply:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, *_a):
            raise http.client.IncompleteRead(b"{", 10)

    monkeypatch.setattr(FM, "open_consented", lambda *_a, **_k: _Reply())
    raw = configure(data_urls=["http://127.0.0.1:9/data.json"])
    assert FM.main() == 1
    assert not raw.exists()
    assert "DATA FAILED" in capsys.readouterr().out


# --- S144-T-2005: only http(s) urls are opened ------------------------------------

@pytest.mark.parametrize("graphql", [False, True])
def test_a_file_url_is_refused_before_it_is_opened(configure, capsys, tmp_path, graphql):
    secret = tmp_path / "local.json"
    secret.write_text('{"local": "file contents"}', encoding="utf-8")
    url = secret.as_uri()
    raw = configure(graphql=url) if graphql else configure(data_urls=[url])
    assert FM.main() == 1
    assert not raw.exists()
    out = capsys.readouterr().out
    assert "file contents" not in out
    assert "not an http(s) url" in out


def test_no_socket_is_opened_for_a_refused_scheme(configure, monkeypatch):
    calls = []
    monkeypatch.setattr(FM, "open_consented", lambda *a, **k: calls.append(a))
    configure(data_urls=["ftp://127.0.0.1/data.json", "data:,{}"])
    assert FM.main() == 1
    assert calls == []


# --- S144-T-2006: a non-ASCII reply on a cp1252 stdout is kept ---------------------

def test_a_non_ascii_reply_survives_a_cp1252_stdout(origin, configure, monkeypatch):
    base, routes, _hits, _h = origin
    payload = {"name": "\u4e2d\u6587 comp \u2014 \u00e9"}
    routes["/data.json"] = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    url = f"{base}/data.json"
    raw = configure(data_urls=[url])
    buf = io.BytesIO()
    out = io.TextIOWrapper(buf, encoding="cp1252", errors="strict")
    monkeypatch.setattr(sys, "stdout", out)
    rc = FM.main()
    out.flush()
    printed = buf.getvalue().decode("ascii")
    assert rc == 0
    assert json.loads(raw.read_text(encoding="utf-8")) == {url: payload}
    assert f"DATA SUCCESS {url}" in printed

