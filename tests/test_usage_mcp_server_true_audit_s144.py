"""True-audit of ``tools/usage-mcp-server.js`` (s144 lane 8, S144-T-1887..1893).

The stdio MCP server that reads the Anthropic admin key and asks the usage
and cost report endpoints for a date range. The JSON-RPC framing was
hardened by RM-811 / RM-825 (``tests/test_mcp_mc_hardening_rm811.py``,
``tests/test_rm825_jsonrpc_scrub_host_residuals.py``); this file covers the
half those rows never reached - the HTTP client and the report:

* S144-T-1887: ``httpsGet`` had no timeout, so one stalled connection hung
  the tool call (and kept an orphaned server alive after its client left);
  and it buffered an unbounded body.
* S144-T-1888: only ``data[0]`` was read. The reports are bucketed per day,
  so a multi-day range summed its FIRST day only, under a header naming the
  whole range; and ``has_more`` / ``next_page`` were ignored (the API pages
  1d buckets), so a long range was cut silently.
* S144-T-1889: a 200 whose body is not the report shape (an HTML proxy page,
  ``null``, ``data`` not a list) read as "TOTAL: $0.00" - zero spend.
* S144-T-1890: a junk amount printed ``$NaN``, a non-string model printed
  ``[object Object]`` / ``null``, and a ``__proto__`` model's cost vanished
  from the per-model lines (an assignment to a plain object's prototype).
* S144-T-1891: a non-200 echoed the whole raw body (``JSON.stringify``),
  unbounded and unscrubbed, into the tool result; the key itself is now
  redacted from any echoed text.
* S144-T-1892: the dates were never validated - a number threw
  ``endDate.includes is not a function``, a bad string threw ``Invalid time
  value``, ``2026-02-30`` silently became March 2, and start after end
  asked the API for a negative range; all now answer an isError result
  naming the field, before the key is read.
* S144-T-1893: the ``end_date`` schema said "default: today" while the code
  defaults to yesterday (the tool description's own claim); the doc now
  says what the code does, and two dead helpers are gone.

Everything runs offline: the report tests inject a fake ``get`` and a fake
key, the transport tests use a loopback ``http`` server, and the stdio tests
drop ``ANTHROPIC_USAGE_KEY`` and point the key file nowhere real.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
USAGE_JS = ROOT / "tools" / "usage-mcp-server.js"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")

_KEY = "sk-ant-admin01-FAKEKEYFORTESTS-0123456789"  # rc-credential-scan: allow-fixture

# A fake ``get``: answers each URL from a list of canned responses keyed by
# the endpoint ("usage" / "cost") and records every URL asked.
_PRELUDE = r"""
const m = require(process.argv[1]);
const asked = [];
function fakeGet(table) {
  const seen = { usage: 0, cost: 0 };
  return async (url, headers) => {
    asked.push({ url, headers });
    const kind = url.includes('/cost_report') ? 'cost' : 'usage';
    const list = table[kind];
    const r = list[Math.min(seen[kind], list.length - 1)];
    seen[kind] += 1;
    return typeof r === 'function' ? r(url) : r;
  };
}
const deps = (table) => ({ get: fakeGet(table), loadKey: () => '""" + _KEY + r"""' });
const out = (v) => process.stdout.write(JSON.stringify(v));
"""


def _js(body: str, timeout: float = 30.0):
    """Run ``body`` (inside an async IIFE, after the prelude) and return the
    JSON it printed with ``out(...)``."""
    script = (_PRELUDE + "(async () => {\n" + body + "\n})().catch(e => {"
              " process.stderr.write(String(e && e.stack)); process.exit(3); });")
    proc = subprocess.run(
        [NODE, "-e", script, str(USAGE_JS)], capture_output=True, text=True,
        encoding="utf-8", timeout=timeout, cwd=str(ROOT), check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert proc.returncode == 0, proc.stderr[-1500:]
    return json.loads(proc.stdout)


def _bucket(results, start="2026-01-01T00:00:00Z"):
    return {"starting_at": start, "ending_at": start, "results": results}


def _ok(buckets, has_more=False, next_page=None):
    return {"status": 200, "body": {"data": buckets, "has_more": has_more,
                                    "next_page": next_page}}


_EMPTY_USAGE = _ok([_bucket([])])


def _report(cost, usage=None, start="2026-01-01", end="2026-01-03"):
    table = {"cost": cost, "usage": usage or [_EMPTY_USAGE]}
    return _js(f"""
      const text = await m.queryUsage({json.dumps(start)}, {json.dumps(end)},
                                      deps({json.dumps(table)}));
      out({{ text, asked: asked.map(a => a.url) }});
    """)


# -- S144-T-1887: transport timeout and body cap ------------------------------

def test_http_get_gives_up_on_a_server_that_never_answers():
    res = _js("""
      const http = require('http');
      const srv = http.createServer(() => {});   // accepts, never answers
      await new Promise(r => srv.listen(0, '127.0.0.1', r));
      const url = `http://127.0.0.1:${srv.address().port}/x`;
      const t0 = Date.now();
      let err = null;
      try { await m.httpsGet(url, {}, { transport: http, timeoutMs: 300 }); }
      catch (e) { err = String(e && e.message); }
      srv.closeAllConnections(); srv.close();
      out({ err, ms: Date.now() - t0 });
    """)
    assert res["err"] is not None and "timed out" in res["err"], res
    assert res["ms"] < 5000, res


def test_http_get_arms_a_default_timeout():
    """The default call path (no ``timeoutMs``) must arm the deadline too:
    a guard only on the non-default path is untested."""
    res = _js("""
      const EventEmitter = require('events');
      const delays = [];
      const real = global.setTimeout;
      global.setTimeout = (fn, ms, ...a) => { delays.push(ms); return real(() => {}, 0); };
      const req = new EventEmitter(); req.destroy = () => {};
      const transport = { get: () => req };
      m.httpsGet('https://example.invalid/', {}, { transport }).catch(() => {});
      global.setTimeout = real;
      out({ delays, def: m.DEFAULT_TIMEOUT_MS });
    """)
    assert isinstance(res["def"], (int, float)) and 0 < res["def"] <= 120_000, res
    assert res["def"] in res["delays"], res


def test_http_get_refuses_an_oversized_body():
    res = _js("""
      const http = require('http');
      const chunk = 'x'.repeat(64 * 1024);
      const srv = http.createServer((q, s) => {
        s.writeHead(200);
        let n = 0;
        const pump = () => { while (n < 64) { n += 1; if (!s.write(chunk)) { s.once('drain', pump); return; } } s.end(); };
        pump();
      });
      await new Promise(r => srv.listen(0, '127.0.0.1', r));
      const url = `http://127.0.0.1:${srv.address().port}/x`;
      let err = null, res = null;
      try { res = await m.httpsGet(url, {}, { transport: http, maxBytes: 256 * 1024 }); }
      catch (e) { err = String(e && e.message); }
      srv.closeAllConnections(); srv.close();
      out({ err, got: res && typeof res.body === 'string' ? res.body.length : null,
            def: m.MAX_BODY_BYTES });
    """)
    assert res["err"] is not None and "too large" in res["err"], res
    assert isinstance(res["def"], int) and 0 < res["def"] <= 64 * 1024 * 1024, res


def test_http_get_still_parses_a_normal_json_body():
    res = _js("""
      const http = require('http');
      const srv = http.createServer((q, s) => { s.writeHead(201); s.end('{"a": [1, 2]}'); });
      await new Promise(r => srv.listen(0, '127.0.0.1', r));
      const url = `http://127.0.0.1:${srv.address().port}/x`;
      const r = await m.httpsGet(url, { 'x-test': '1' }, { transport: http, timeoutMs: 5000 });
      srv.closeAllConnections(); srv.close();
      out(r);
    """)
    assert res == {"status": 201, "body": {"a": [1, 2]}}


# -- S144-T-1888: every bucket, every page -------------------------------------

def test_every_daily_bucket_is_summed_not_only_the_first():
    cost = [_ok([
        _bucket([{"model": "claude-a", "amount": "100"}], "2026-01-01T00:00:00Z"),
        _bucket([{"model": "claude-a", "amount": "250"},
                 {"model": "claude-b", "amount": "50"}], "2026-01-02T00:00:00Z"),
        _bucket([{"model": "claude-b", "amount": "25"}], "2026-01-03T00:00:00Z"),
    ])]
    text = _report(cost)["text"]
    assert "claude-a: $3.5000" in text, text
    assert "claude-b: $0.7500" in text, text
    assert "TOTAL: $4.25" in text, text


def test_token_rows_are_summed_per_model_across_buckets():
    usage = [_ok([
        _bucket([{"model": "claude-a", "uncached_input_tokens": 10, "output_tokens": 1}]),
        _bucket([{"model": "claude-a", "uncached_input_tokens": 5, "output_tokens": 2,
                  "cache_read_input_tokens": 7,
                  "cache_creation": {"ephemeral_5m_input_tokens": 3,
                                     "ephemeral_1h_input_tokens": 4}}]),
    ])]
    text = _report([_ok([_bucket([])])], usage)["text"]
    assert text.count("claude-a") == 1, text
    assert "in:15  out:3  cache_w:7  cache_r:7" in text, text


def test_next_page_is_followed_and_reaches_the_total():
    cost = [
        _ok([_bucket([{"model": "claude-a", "amount": "100"}])], True, "tok-2"),
        _ok([_bucket([{"model": "claude-a", "amount": "300"}])], False, None),
    ]
    res = _report(cost)
    assert "TOTAL: $4.00" in res["text"], res["text"]
    cost_urls = [u for u in res["asked"] if "/cost_report" in u]
    assert len(cost_urls) == 2, cost_urls
    assert "page=tok-2" in cost_urls[1] and "page=" not in cost_urls[0], cost_urls


def test_paging_is_bounded_and_a_cut_is_said():
    cost = [_ok([_bucket([{"model": "claude-a", "amount": "100"}])], True, "again")]
    res = _report(cost)
    cost_urls = [u for u in res["asked"] if "/cost_report" in u]
    assert 1 < len(cost_urls) <= 64, len(cost_urls)
    assert "incomplete" in res["text"].lower(), res["text"]


# -- S144-T-1889: a 200 that is not the report never reads as $0 -------------

@pytest.mark.parametrize("body", [
    "<html>502 Bad Gateway</html>", None, {"data": "nope"}, {"data": [5]},
    {"data": [{"results": "x"}]}, [1, 2], {}, {"data": None}, {"data": 5},
], ids=["html", "null", "data-str", "bucket-num", "results-str", "array",
        "no-data", "data-null", "data-num"])
def test_a_200_that_is_not_the_report_is_unreadable_not_zero(body):
    text = _report([{"status": 200, "body": body}])["text"]
    assert "TOTAL" not in text, text
    assert "unreadable" in text.lower(), text


# -- S144-T-1890: junk rows never print NaN / [object Object] ------------------

def test_junk_amounts_and_models_never_reach_the_text():
    cost = [_ok([_bucket([
        {"model": "claude-a", "amount": "abc"},
        {"model": "claude-a", "amount": "Infinity"},
        {"model": {"x": 1}, "amount": "200"},
        {"model": None, "amount": "100"},
        {"model": "__proto__", "amount": "500"},
        {"model": "claude-a", "amount": 300},
        "not-a-row", None,
    ])])]
    text = _report(cost)["text"]
    for bad in ("NaN", "Infinity", "[object Object]", "null", "undefined"):
        assert bad not in text, (bad, text)
    assert "__proto__: $5.0000" in text, text
    assert "claude-a: $3.0000" in text, text
    assert "TOTAL: $11.00" in text, text


def test_junk_token_fields_read_as_zero():
    usage = [_ok([_bucket([
        {"model": {"o": 1}, "uncached_input_tokens": {"a": 1}, "output_tokens": -5,
         "cache_read_input_tokens": "12", "cache_creation": "x"},
        7,
    ])])]
    text = _report([_ok([_bucket([])])], usage)["text"]
    for bad in ("NaN", "[object Object]", "-5", "null", "undefined"):
        assert bad not in text, (bad, text)
    assert "in:0  out:0  cache_w:0  cache_r:0" in text, text


# -- S144-T-1891: a failed call is summarized, bounded and key-free ------------

def test_an_api_error_is_summarized_not_dumped():
    err = {"type": "error", "error": {"type": "authentication_error",
                                      "message": "invalid x-api-key"},
           "request_id": "req_" + "z" * 5000}
    text = _report([{"status": 401, "body": err}])["text"]
    assert "Cost API: HTTP 401 - authentication_error: invalid x-api-key" in text, text
    assert "req_zzzz" not in text and "{" not in text, text


def test_a_huge_or_hostile_error_body_is_capped_and_scrubbed():
    body = "<html>" + "\x1b[31m\u202e" + "A" * 5_000 + "</html>"
    text = _report([{"status": 502, "body": body}])["text"]
    line = next(ln for ln in text.split("\n") if ln.startswith("Cost API"))
    assert len(line) <= 400, len(line)
    assert "\x1b" not in text and "\u202e" not in text, repr(line[:120])


def test_the_key_is_never_echoed_into_the_result():
    err = {"error": {"type": "invalid_request_error",
                     "message": f"bad key {_KEY} given"}}
    res = _report([{"status": 400, "body": err}],
                  [{"status": 500, "body": f"echo {_KEY}"}])
    assert _KEY not in res["text"], res["text"]
    assert "[redacted]" in res["text"], res["text"]


def test_the_key_still_reaches_the_request_header():
    res = _js("""
      await m.queryUsage('2026-01-01', '2026-01-01', deps({
        cost: [{ status: 200, body: { data: [] } }], usage: [{ status: 200, body: { data: [] } }] }));
      out(asked.map(a => a.headers['x-api-key']));
    """)
    assert res == [_KEY, _KEY], res


# -- S144-T-1892: dates validated before anything is asked ---------------------

@pytest.mark.parametrize("start,end,field", [
    (5, "2026-01-02", "start_date"),
    ("2026-01-01", 7, "end_date"),
    ("yesterday", "2026-01-02", "start_date"),
    ("2026-13-01", "2026-12-31", "start_date"),
    ("2026-02-28", "2026-02-30", "end_date"),
    ("2026-01-01T00:00:00Z", "2026-01-02", "start_date"),
    ("2026-01-05", "2026-01-02", "start_date"),
    ("2024-01-01", "2026-01-02", "range"),
    ("", "2026-01-02", "start_date"),
], ids=["start-num", "end-num", "start-word", "month-13", "feb-30", "iso-ts",
        "reversed", "too-long", "empty"])
def test_bad_dates_are_refused_naming_the_field(start, end, field):
    res = _js(f"""
      let err = null;
      try {{ m.parseDates({json.dumps(start)}, {json.dumps(end)}); }}
      catch (e) {{ err = String(e && e.message); }}
      out({{ err }});
    """)
    assert res["err"] is not None and field in res["err"], res


def test_good_dates_and_defaults():
    res = _js("""
      const now = new Date(Date.UTC(2026, 2, 1, 15, 0, 0));   // 2026-03-01
      out([m.parseDates('2026-02-27', '2026-02-28', now),
           m.parseDates(undefined, undefined, now),
           m.parseDates('2026-02-20', undefined, now),
           m.parseDates(null, null, now)]);
    """)
    assert res == [
        {"startDate": "2026-02-27", "endDate": "2026-02-28"},
        {"startDate": "2026-02-28", "endDate": "2026-02-28"},
        {"startDate": "2026-02-20", "endDate": "2026-02-28"},
        {"startDate": "2026-02-28", "endDate": "2026-02-28"},
    ], res


def test_the_report_range_is_exclusive_of_the_next_day():
    res = _report([_ok([])], [_ok([])], "2026-02-27", "2026-02-28")
    for u in res["asked"]:
        assert "starting_at=2026-02-27T00%3A00%3A00Z" in u, u
        assert "ending_at=2026-03-01T00%3A00%3A00Z" in u, u


# -- stdio: tools/call answers a bad input as an isError result ----------------

def _stdio(*lines: str):
    env = dict(os.environ)
    env.pop("ANTHROPIC_USAGE_KEY", None)
    env["USAGE_MCP_KEY_FILE"] = str(ROOT / "_scratch" / "no-such-usage.key")
    proc = subprocess.run(
        [NODE, str(USAGE_JS)], input="".join(f"{ln}\n" for ln in lines),
        capture_output=True, text=True, encoding="utf-8", timeout=30,
        cwd=str(ROOT), env=env, check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert proc.returncode == 0, proc.stderr[-600:]
    return [json.loads(ln) for ln in proc.stdout.splitlines() if ln.strip()]


@pytest.mark.parametrize("args,needle", [
    ({"start_date": "garbage"}, "start_date"),
    ({"end_date": 12}, "end_date"),
    ("not-an-object", "arguments"),
    ([1, 2], "arguments"),
], ids=["start-junk", "end-num", "args-str", "args-list"])
def test_tools_call_bad_input_is_an_is_error_result(args, needle):
    call = {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
            "params": {"name": "query_usage", "arguments": args}}
    replies = _stdio(json.dumps(call))
    assert len(replies) == 1, replies
    result = replies[0]["result"]
    assert result.get("isError") is True, result
    assert needle in result["content"][0]["text"], result


def test_tools_call_with_no_key_is_an_is_error_result():
    call = {"jsonrpc": "2.0", "id": 8, "method": "tools/call",
            "params": {"name": "query_usage", "arguments": {}}}
    replies = _stdio(json.dumps(call))
    result = replies[0]["result"]
    assert result.get("isError") is True, result
    assert "no API key" in result["content"][0]["text"], result


# -- S144-T-1893: the schema says what the code does ---------------------------

def test_end_date_schema_names_the_real_default():
    replies = _stdio('{"jsonrpc":"2.0","id":1,"method":"tools/list"}')
    props = replies[0]["result"]["tools"][0]["inputSchema"]["properties"]
    assert "yesterday" in props["end_date"]["description"], props
    assert "today" not in props["end_date"]["description"], props


def test_dead_helpers_are_gone_and_the_source_is_ascii_lf():
    raw = USAGE_JS.read_bytes()
    assert b"\r" not in raw
    raw.decode("ascii")
    src = raw.decode("ascii")
    assert "yesterdayStart" not in src and "yesterdayEnd" not in src
