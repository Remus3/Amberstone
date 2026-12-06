# arch: GET /api/loop-monitor (per-tool-call timeline) | section=dashboard | frozen=no
"""GET /api/loop-monitor - per-tool-call timeline for the active session.

The TIMELINE complement to GET /api/loop-status (cycle / budget / state). It
parses the active session transcript JSONL - the very files
``ops/loop/loop_controller.meter()`` reads for billing - and pairs each
``tool_use`` block (in an assistant message) with its later ``tool_result``
block (in a user message) by ``id`` / ``tool_use_id``. The wall-clock duration
of every call is ``result.timestamp - use.timestamp``.

It answers the operator question the loop never surfaced: "this cycle has been
running 30 minutes - WHY?". The ``summary`` collapses repeated calls so a
14-run pytest battery shows as one ``Bash:pytest x14 = 26m`` row (the
"unnecessary test battery" smell), and ``inflight`` lists any ``tool_use`` with
no result yet - the live "stuck on X for Nm" signal.

Read-only, fail-soft, NO engine math, NO writes, NO new dependency. Selection of
the active transcript mirrors loop_controller.session_files(): the pinned
``session_jsonl`` from ops/loop/config.json when set, else the newest top-level
``*.jsonl`` in ``transcript_dir``. Only the main (top-level) transcript is
parsed in v1; a long subagent call appears as one in-flight ``Agent`` row.

Response (always HTTP 200 unless an unexpected top-level error -> 500):
  {
    "ok": true,
    "session": <basename|null>,
    "tool_count": <int>,                       # tool_use events in the window
    "window": {"first_iso": <str|null>, "last_iso": <str|null>},
    "summary": [ {sig, name, count, total_s, max_s, errors} ... ],  # total_s desc
    "recent": [ {name, sig, target, start_iso, duration_s, is_error, inflight} ],
    "inflight": [ {name, sig, target, start_iso, elapsed_s} ... ],
    "updated_at": <iso8601 Z>
  }

Fail-soft is per LINE and per BLOCK (lane 8, s144 cycle 304, S144-T-790..797):
the transcript is bytes RC does not author, so a line that is not a JSON
object, nests past the recursion limit, carries an out-of-range timestamp, or
a block whose tool ``name`` / ``id`` / ``tool_use_id`` is not text, is
skipped (or bucketed as ``?``) and never takes the other calls down with it.
Only the bool ``true`` marks a result as an error, and an embedded duration
counts only when it is a finite non-negative number (never a bool), so the
body is always strict JSON a browser can parse. Every piece of transcript text
the body serves - the ``target`` hint, the shell ``sig`` first-word fallback
and the tool ``name`` - passes ``core.log_scrub.redact_secrets`` on the whole
field BEFORE its length cut, because commands and prompts reach every :8888
client and a cut key would slip under the pattern floor. Reading is bounded by BYTES (``MAX_TAIL_BYTES``) as well as lines: the
deque alone bounded the line count, not the bytes read on every 4 s poll.
"""
from __future__ import annotations

import json
import logging
import math
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

from core.claude_project import project_dir as claude_project_dir
from core.log_scrub import redact_secrets
from dashboard._dispatch import equals
from dashboard._errors import send_error

log = logging.getLogger("rc.web_dashboard")

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "ops" / "loop" / "config.json"
# Fallback transcript dir when config.json has none: Claude Code's project dir
# for this checkout, derived at run time (core/claude_project.py), never a
# baked-in slug of one machine's checkout path.
DEFAULT_TRANSCRIPT_DIR = claude_project_dir(ROOT)

# Newest-N tool calls returned in `recent`; a line cap AND a byte cap
# (MAX_TAIL_BYTES) on the tail read, so a multi-hour session JSONL (tens of MB)
# never blows memory - only the last lines are kept, which is exactly the
# recent activity the operator is watching.
RECENT_N = 50
MAX_LINES = 8000
# Byte cap on the tail read per poll (S144-T-797). The line cap alone let a
# transcript of a few huge lines (tool results run to 150 KB each, measured)
# cost the whole file on every 4 s refresh. 16 MiB holds thousands of
# ordinary lines; a window start inside a line drops that partial line.
MAX_TAIL_BYTES = 16 << 20
# The served target hint's length. The WHOLE field is redacted before this
# cut: a pre-cut scan window let a redaction earlier in the text shrink it and
# pull a key fragment, cut below the pattern floor at the window edge, into
# the kept characters (verifier round 1).
_TARGET_LEN = 80
# Caps on the other transcript-derived text the body serves: the shell
# signature's first-word fallback and the tool name (MCP names run to ~60).
_SIG_TOKEN_LEN = 40
_NAME_LEN = 128
# An embedded duration above 30 days is junk, not a measurement: summing
# near-max floats overflowed a summary total to inf (verifier round 1).
_MAX_EXEC_MS = 30 * 24 * 3600 * 1000

# Shell tools whose `command` carries the real signature (so a pytest battery
# is distinguishable from a git/curl run instead of all bucketing as "Bash").
_SHELL = {"Bash", "PowerShell"}
# Checked in order; first substring hit wins. py_compile before python so
# "python -m py_compile" buckets as py_compile, pytest before python likewise.
_KEYWORDS = (
    "pytest", "py_compile", "ruff", "taskkill", "schtasks", "restart_trigger",
    "git", "curl", "python", "node", "npm", "echo",
)

# Tools that can legitimately run for minutes (subagents, shell, web). For
# everything else a multi-minute use->result gap is NOT the tool's own time -
# it is a model-generation / API-retry stall straddling the call (observed as
# near-exact 10-min boundaries). Such gaps are billed to `stalls`, not the tool,
# so a 1-second Edit never masquerades as a 20-minute step.
LONG_TOOLS = {"Bash", "PowerShell", "Agent", "Task", "WebFetch", "WebSearch"}
STALL_S = 120.0

# toolUseResult fields that carry TRUE execution time (immune to stalls).
# WebFetch/Glob -> durationMs; subagents -> totalDurationMs. Bash/PowerShell/
# Edit/Write/Read/Grep embed nothing, so those fall back to the wall-clock gap.
def _embedded_exec_ms(tur) -> float | None:
    """A finite ms count in [0, 30 days], else None (wall-clock fallback).

    A bool is not a count (``True`` once read as 1 ms) and ``1e400`` parses to
    inf, which json.dumps would emit as a bare ``Infinity`` token that a
    browser's JSON.parse rejects - the page then read "(endpoint down)". The
    upper bound keeps every summary total finite: no sum of bounded terms
    from one transcript tail can reach float overflow."""
    if not isinstance(tur, dict):
        return None
    v = tur.get("durationMs")
    if v is None:
        v = tur.get("totalDurationMs")
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    try:
        ok = math.isfinite(v) and 0 <= v <= _MAX_EXEC_MS
    except OverflowError:  # an int too large for a float
        return None
    return v if ok else None


def _near_retry_quantum(wall: float) -> bool:
    """True when a gap sits within a few seconds of a 600s (10-min) multiple -
    the observed API-retry stall cadence. Lets a shell call that merely straddled
    a stall be reclassified OUT of its tool's real-time total (a genuine test
    battery is many short calls, none landing on the 10-min boundary)."""
    if wall < 540.0:
        return False
    q = round(wall / 600.0)
    return q >= 1 and abs(wall - q * 600.0) <= 12.0


# --------------------------------------------------------------------------- fail-soft IO
def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return None


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


_TS_CEILING = 32503680000.0  # 3000-01-01T00:00:00Z: past Windows' local-time range


def _parse_ts(s) -> float | None:
    """ISO8601 (e.g. '2026-05-21T19:48:20.881Z') -> epoch seconds. None on junk.

    Only text is parsed. A naive value is read as local time, as before; one
    outside the platform's local-time range (year 1, year 9999) raises
    OSError / OverflowError on Windows, which is junk too (S144-T-792). Linux
    converts a naive year-9999 value (and any platform an aware one) without
    complaint (CI runs 47227470619 / 47497669412), so the same range is also
    applied to the result: before 1970 or from year 3000 on is junk everywhere."""
    if not isinstance(s, str) or not s:
        return None
    try:
        ts = datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except (ValueError, TypeError, OverflowError, OSError):
        return None
    return ts if 0 <= ts < _TS_CEILING else None


# --------------------------------------------------------------------------- session selection
def _transcript_dir() -> Path:
    """`transcript_dir` by loop_controller's own rule, never the CWD.

    The controller resolves _cfg_path("transcript_dir", _claude_project_dir(ROOT)):
    an ABSOLUTE value is a per-host override; absent, empty or relative is
    Claude's project dir for this checkout. The tracked config carries no
    transcript_dir since the 2026-10-09 leak removal (MAIN 2246 sec 3).
    """
    cfg = _read_json(CONFIG_PATH) or {}
    td = cfg.get("transcript_dir") if isinstance(cfg, dict) else None
    p = Path(td) if isinstance(td, str) and td else None
    return p if p is not None and p.is_absolute() else DEFAULT_TRANSCRIPT_DIR


def _active_session_path() -> Path | None:
    """Pinned session_jsonl if set+present, else newest top-level *.jsonl.

    Mirrors loop_controller.session_files() selection (top-level only - subagent
    transcripts live under <session>/subagents/ and are excluded in v1)."""
    cfg = _read_json(CONFIG_PATH)
    pin = cfg.get("session_jsonl") if isinstance(cfg, dict) else None
    if isinstance(pin, str) and pin:
        p = Path(pin)
        if p.exists():
            return p
    # Stat each candidate on its own: a transcript removed between the glob
    # and its stat is skipped, not allowed to hide every other (S144-T-794).
    best: tuple[float, Path] | None = None
    try:
        for q in _transcript_dir().glob("*.jsonl"):
            try:
                mt = q.stat().st_mtime
            except OSError:
                continue
            if best is None or mt > best[0]:
                best = (mt, q)
    except OSError:
        return None
    return best[1] if best else None


# --------------------------------------------------------------------------- signature / target hints
def _sig(name: str, inp: dict) -> str:
    """A grouping key. Shell tools -> '<name>:<keyword>' so pytest batteries
    cluster; everything else groups by tool name.

    The no-keyword fallback serves the command's first word, so it is taken
    from the REDACTED command (before lowercasing, which would hide an
    ``RGAPI-`` key from its case-sensitive pattern) and capped: a key typed
    as the first word (or ``ANTHROPIC_API_KEY=<key> claude``) reached every
    :8888 client in ``sig`` / ``after_sig`` (verifier round 2; HEAD too)."""
    if name in _SHELL:
        cmd = str(inp.get("command") or "")
        low = cmd.lower()
        for kw in _KEYWORDS:
            if kw in low:
                return f"{name}:{kw}"
        tok = redact_secrets(cmd).lower().split()
        return f"{name}:{tok[0][:_SIG_TOKEN_LEN]}" if tok else name
    return name


def _hint(v) -> str:
    """Redact the whole field, THEN cut (S144-T-795): a key starting near
    column 80 would otherwise be cut to a prefix shorter than the pattern
    floor and served. Cost is bounded by the tail read (MAX_TAIL_BYTES)."""
    return redact_secrets(str(v))[:_TARGET_LEN]


def _target(name: str, inp: dict) -> str:
    """A short human hint of what the call acted on (file / command / pattern).

    Secret-free: commands and prompts are served to every :8888 client."""
    for k in ("file_path", "pattern", "url", "notebook_path"):
        v = inp.get(k)
        if v:
            return _hint(v)
    cmd = inp.get("command")
    if cmd:
        return _hint(cmd)
    for k in ("description", "prompt", "query"):
        v = inp.get(k)
        if v:
            return _hint(v)
    return ""


# --------------------------------------------------------------------------- tail read
def _tail_lines(sp: Path, max_lines: int, max_bytes: int) -> deque:
    """The last ``max_lines`` lines inside the last ``max_bytes`` bytes.

    When the window starts inside a line, that partial line is dropped (it
    would be a JSON fragment, or worse a different valid object); when it
    starts exactly at a line start, that whole line is kept. The cut can
    split a UTF-8 sequence only inside the dropped partial line."""
    with sp.open("rb") as fh:
        size = fh.seek(0, 2)
        start = max(0, size - max(0, max_bytes))
        if start > 0:
            fh.seek(start - 1)
            data = fh.read()
            nl = data.find(b"\n")
            data = data[nl + 1:] if nl >= 0 else b""
        else:
            fh.seek(0)
            data = fh.read()
    # Split the BYTES on LF only: str.splitlines would also split on U+2028 /
    # U+2029, which JSON.stringify leaves raw inside a string value.
    return deque((b.decode("utf-8", errors="replace")
                  for b in data.split(b"\n") if b.strip()),
                 maxlen=max(0, max_lines))


def _event(line: str):
    """One transcript line as a dict, or None. Fail-soft per line
    (S144-T-790): a non-object or a recursion-deep line is skipped."""
    try:
        o = json.loads(line)
    except (ValueError, RecursionError):
        return None
    return o if isinstance(o, dict) else None


def _text_id(v) -> str | None:
    return v if isinstance(v, str) and v else None


# --------------------------------------------------------------------------- builder
def build_loop_timeline(session_path: Path | None = None, *,
                        recent_n: int = RECENT_N, now_ts: float | None = None,
                        max_lines: int = MAX_LINES,
                        max_bytes: int = MAX_TAIL_BYTES) -> dict:
    now = now_ts if now_ts is not None else time.time()
    sp = session_path or _active_session_path()
    out = {
        "ok": True,
        "session": (sp.name if sp else None),
        "tool_count": 0,
        "window": {"first_iso": None, "last_iso": None},
        "summary": [],
        "recent": [],
        "inflight": [],
        "stalls": [],
        "updated_at": _now_iso(),
    }
    if not sp or not sp.exists():
        return out

    uses: dict[str, dict] = {}     # id -> {name, sig, target, start_ts, start_iso}
    results: dict[str, dict] = {}  # id -> {end_ts, is_error}
    try:
        lines = _tail_lines(sp, max_lines, max_bytes)
    except OSError:
        return out

    for line in lines:
        o = _event(line)
        if o is None:
            continue
        m = o.get("message")
        if not isinstance(m, dict):
            continue
        content = m.get("content")
        if not isinstance(content, list):
            continue
        ts = _parse_ts(o.get("timestamp"))
        if ts is None:
            continue
        for b in content:
            if not isinstance(b, dict):
                continue
            bt = b.get("type")
            # Ids and names must be text (S144-T-791): a list or dict raised
            # TypeError as a dict key or set member and 500'd the endpoint.
            if bt == "tool_use":
                tid = _text_id(b.get("id"))
                if tid is None:
                    continue
                name = _text_id(b.get("name"))
                # served as-is in name / sig: redacted and capped like target
                name = redact_secrets(name)[:_NAME_LEN] if name else "?"
                inp = b.get("input") if isinstance(b.get("input"), dict) else {}
                uses[tid] = {
                    "name": name, "sig": _sig(name, inp), "target": _target(name, inp),
                    "start_ts": ts, "start_iso": o.get("timestamp"),
                }
            elif bt == "tool_result":
                tid = _text_id(b.get("tool_use_id"))
                if tid is not None:
                    results[tid] = {
                        "end_ts": ts,
                        # only the bool true: "false" is truthy text
                        "is_error": b.get("is_error") is True,
                        "exec_ms": _embedded_exec_ms(o.get("toolUseResult")),
                    }

    calls = []
    stalls = []
    for tid, u in uses.items():
        r = results.get(tid)
        if not r:
            # no result yet: the call is running NOW. now-start is a real elapsed.
            calls.append({**u, "duration_s": round(max(0.0, now - u["start_ts"]), 2),
                          "approx": False, "suspect": False,
                          "inflight": True, "is_error": False})
            continue
        wall = max(0.0, r["end_ts"] - u["start_ts"])
        exec_ms = r.get("exec_ms")
        if exec_ms is not None:
            dur, approx, suspect = exec_ms / 1000.0, False, False
        else:
            dur, approx = wall, True
            # fast/local tool burning minutes == a stall straddling the call,
            # not the tool's work -> flag it, and bill the gap to `stalls`.
            suspect = wall > STALL_S and (
                u["name"] not in LONG_TOOLS or _near_retry_quantum(wall))
            if suspect:
                stalls.append({"at": u["start_iso"], "gap_s": round(wall, 1),
                               "after_sig": u["sig"]})
        calls.append({**u, "duration_s": round(dur, 2),
                      "approx": approx, "suspect": suspect,
                      "inflight": False, "is_error": r["is_error"]})
    calls.sort(key=lambda c: c["start_ts"])

    out["tool_count"] = len(calls)
    if calls:
        out["window"] = {"first_iso": calls[0]["start_iso"],
                         "last_iso": calls[-1]["start_iso"]}

    # Summary: suspect (stall-inflated) calls count toward `count` but contribute
    # NO time, so a tool's total reflects real work, never a straddling stall.
    agg: dict[str, dict] = {}
    for c in calls:
        a = agg.setdefault(c["sig"], {"sig": c["sig"], "name": c["name"],
                                      "count": 0, "total_s": 0.0, "max_s": 0.0,
                                      "errors": 0, "approx": 0})
        a["count"] += 1
        if c["is_error"]:
            a["errors"] += 1
        if c["approx"] and not c["suspect"]:
            a["approx"] += 1
        if not c["suspect"]:
            a["total_s"] += c["duration_s"]
            a["max_s"] = max(a["max_s"], c["duration_s"])
    summary = sorted(agg.values(), key=lambda a: a["total_s"], reverse=True)
    for a in summary:
        a["total_s"] = round(a["total_s"], 2)
        a["max_s"] = round(a["max_s"], 2)
    out["summary"] = summary

    out["recent"] = [
        {"name": c["name"], "sig": c["sig"], "target": c["target"],
         "start_iso": c["start_iso"], "duration_s": c["duration_s"],
         "approx": c["approx"], "suspect": c["suspect"],
         "is_error": c["is_error"], "inflight": c["inflight"]}
        # calls[-0:] is the WHOLE list, so a non-positive cap is spelled out
        # (S144-T-796).
        for c in (reversed(calls[-recent_n:]) if recent_n > 0 else ())
    ]
    out["inflight"] = [
        {"name": c["name"], "sig": c["sig"], "target": c["target"],
         "start_iso": c["start_iso"], "elapsed_s": c["duration_s"]}
        for c in calls if c["inflight"]
    ]
    out["stalls"] = sorted(stalls, key=lambda s: s["gap_s"], reverse=True)
    return out


# --------------------------------------------------------------------------- handler
def _serve_loop_monitor(h) -> None:
    """GET /api/loop-monitor handler."""
    try:
        payload = build_loop_timeline()
        h._send(200, json.dumps(payload).encode("utf-8"), "application/json")
    except Exception as exc:  # noqa: BLE001 - last-resort guard, never 500 raw
        log.warning("api/loop-monitor: %s", exc)
        try:
            send_error(h, exc)
        except Exception:  # noqa: BLE001
            pass


_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>RC Loop Monitor</title>
<style>
:root{--bg:#0a1428;--panel:#0f1c2e;--line:#1e2d44;--gold:#c8aa6e;--teal:#0ac8b9;
--tx:#cdd2e0;--mut:#7c869c;--red:#c8455a;--grn:#3fb950;--org:#d29922}
*{box-sizing:border-box}
body{margin:0 auto;max-width:1180px;background:var(--bg);color:var(--tx);padding:14px;
font:14px/1.5 'Segoe UI',system-ui,sans-serif}
header{display:flex;align-items:baseline;gap:12px;border-bottom:1px solid var(--line);
padding-bottom:8px;margin-bottom:12px;flex-wrap:wrap}
header h1{font-size:16px;margin:0;color:var(--gold);letter-spacing:.5px}
.sess{color:var(--mut);font-family:ui-monospace,Consolas,monospace;font-size:12px}
#updated{margin-left:auto;color:var(--mut);font-size:12px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:8px;
padding:10px 12px;margin-bottom:10px}
h2{font-size:12px;text-transform:uppercase;letter-spacing:.6px;color:var(--teal);margin:0 0 8px}
.muted{color:var(--mut);font-weight:400;text-transform:none;letter-spacing:0}
/* .row/.kv/.pill/.commit/.stop went with the loop-status panel they styled -
   see the comment on rStatus below. Grepped before deleting: no other rule or
   emitted markup in this file referenced any of them. */
.now{font-size:14px;padding:4px 0;color:var(--gold)}
.now .tgt{color:var(--mut);font-family:ui-monospace,Consolas,monospace;font-size:12px}
table{width:100%;border-collapse:collapse}
td{padding:3px 6px;border-bottom:1px solid rgba(30,45,68,.5);vertical-align:middle}
.sig{font-family:ui-monospace,Consolas,monospace}
.cnt{color:var(--mut);text-align:right;width:46px}
.tgt{color:var(--mut);font-family:ui-monospace,Consolas,monospace;font-size:12px;
max-width:340px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.d{font-family:ui-monospace,Consolas,monospace;text-align:right;white-space:nowrap}
.d-fast{color:var(--mut)}.d-ok{color:var(--grn)}.d-warn{color:var(--org)}.d-slow{color:var(--red)}
.bar{width:28%}.bar div{height:8px;background:linear-gradient(90deg,var(--teal),var(--gold));border-radius:4px}
.err{color:var(--red);font-weight:700}.tilde{color:var(--org)}
.rinf{background:rgba(63,185,80,.06)}.rsus{background:rgba(210,153,34,.05)}
</style></head><body>
<header><h1>RC LOOP MONITOR</h1><span class="sess" id="sess"></span><span id="updated"></span></header>
<div class="card" id="loopstatus"></div>
<div class="card" id="inflight"></div>
<div class="card" id="stalls"></div>
<div class="card" id="summary"></div>
<div class="card" id="recent"></div>
<script>
var $=function(i){return document.getElementById(i)};
function dur(s){if(s==null)return'-';if(s<60)return s.toFixed(1)+'s';
if(s<3600)return (s/60).toFixed(1)+'m';return (s/3600).toFixed(2)+'h'}
function dcl(s){if(s==null)return'';if(s<1)return'd-fast';if(s<10)return'd-ok';
if(s<60)return'd-warn';return'd-slow'}
function esc(t){return (t==null?'':String(t)).replace(/[&<>]/g,function(c){
return {'&':'&amp;','<':'&lt;','>':'&gt;'}[c]})}
function tm(s){return esc((s||'').slice(11,19))}
async function jget(u){try{var r=await fetch(u,{cache:'no-store'});return r.ok?await r.json():null}catch(e){return null}}
async function load(){
 var m=await jget('/api/loop-monitor');
 $('updated').textContent=m?('updated '+(m.updated_at||'')):'(endpoint down)';
 $('sess').textContent=m&&m.session?m.session:'';
 rStatus();rMon(m);
}
// THE /api/loop-status FETCH THAT USED TO LIVE HERE IS GONE, AND ITS ABSENCE
// IS THE FIX. This page fetched /api/loop-status from THIS port, which has not
// served that route since Mission Control S10 moved the loop routes onto the
// standalone :8895 control plane (dashboard/_dispatch.py `_gather_get` registers only
// routes_loop_monitor). Every load therefore issued a request that 404'd and
// rendered "loop-status unavailable" - a panel that had been permanently empty
// and a request that could never succeed, failing soft enough that nobody
// noticed. Re-registering the route here was the alternative and was rejected:
// it would reverse S10 and put loop state back on a process that
// restart_trigger.txt bounces for game overlay changes. So the panel now
// states where the data actually is instead of pretending to look for it.
function rStatus(){
 $('loopstatus').innerHTML='<div class="muted">loop status is served by '
  +'Mission Control on :8895 (GET /api/loop-status), not by this dashboard. '
  +'This page owns the tool-call timeline below.</div>';
}
function rMon(m){
 if(!m){$('inflight').innerHTML='<div class="muted">monitor endpoint down</div>';
  $('stalls').innerHTML='';$('summary').innerHTML='';$('recent').innerHTML='';return}
 var inf=m.inflight||[];
 $('inflight').innerHTML='<h2>Running now</h2>'+(inf.length?inf.map(function(c){
  return '<div class="now">&#9656; '+esc(c.sig)+' <span class="tgt">'+esc(c.target)
   +'</span> <span class="d d-slow">'+dur(c.elapsed_s)+'</span></div>'}).join('')
  :'<div class="muted">idle / between tool calls</div>');
 var sl=m.stalls||[];
 $('stalls').innerHTML='<h2>Stalls <span class="muted">(idle gaps - not tool time)</span></h2>'
  +(sl.length?'<table>'+sl.slice(0,8).map(function(s){
   return '<tr><td class="d d-slow">'+dur(s.gap_s)+'</td><td>after '+esc(s.after_sig)
    +'</td><td class="muted">'+tm(s.at)+'</td></tr>'}).join('')+'</table>'
   :'<div class="muted">none detected</div>');
 var sum=m.summary||[],mx=1;
 sum.forEach(function(r){if(r.total_s>mx)mx=r.total_s});
 $('summary').innerHTML='<h2>Time by tool <span class="muted">('+m.tool_count+' calls)</span></h2>'
  +'<table>'+sum.slice(0,14).map(function(r){
   var w=Math.round(100*(r.total_s||0)/mx);
   return '<tr><td class="sig">'+esc(r.sig)+(r.approx?' <span class="tilde">~</span>':'')+'</td>'
    +'<td class="cnt">x'+r.count+'</td>'
    +'<td class="bar"><div style="width:'+w+'%"></div></td>'
    +'<td class="d '+dcl(r.total_s)+'">'+dur(r.total_s)+'</td>'
    +'<td class="d muted">max '+dur(r.max_s)+'</td>'
    +(r.errors?'<td class="err">'+r.errors+'e</td>':'<td></td>')+'</tr>'}).join('')+'</table>';
 var rec=m.recent||[];
 $('recent').innerHTML='<h2>Recent calls <span class="muted">(newest first)</span></h2>'
  +'<table>'+rec.slice(0,30).map(function(c){
   return '<tr class="'+(c.inflight?'rinf':(c.suspect?'rsus':''))+'">'
    +'<td class="muted">'+tm(c.start_iso)+'</td><td class="sig">'+esc(c.sig)+'</td>'
    +'<td class="d '+(c.inflight?'d-slow':dcl(c.duration_s))+'">'+dur(c.duration_s)
    +(c.approx?' ~':'')+'</td><td class="tgt">'+esc(c.target)
    +(c.is_error?' <span class="err">!</span>':'')+'</td></tr>'}).join('')+'</table>';
}
load();setInterval(load,4000);
</script></body></html>"""


def _serve_loop_monitor_page(h) -> None:
    """GET /loop-monitor - the human-readable auto-refreshing view."""
    try:
        h._send(200, _PAGE.encode("utf-8"), "text/html; charset=utf-8")
    except Exception as exc:  # noqa: BLE001
        log.warning("loop-monitor page: %s", exc)
        try:
            send_error(h, exc)
        except Exception:  # noqa: BLE001
            pass


GET_ROUTES = [
    (equals("/api/loop-monitor"), _serve_loop_monitor),
    (equals("/loop-monitor"), _serve_loop_monitor_page),
]

POST_ROUTES: list = []
