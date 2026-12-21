"""Internal: the Phase 3 web UI / API HTTP handler (_QuietHandler), its
threading server (_WebServer), and start_web_server.

Behavior-preserving split (s243) of agents/supervisor.py - see that
module's split note. The public surface is re-exported by
agents.supervisor.
"""
from __future__ import annotations

import http.server
import json
import os
import re
import socketserver
import threading
import time
import urllib.parse
from typing import TYPE_CHECKING, Any, ClassVar

# Lane 8 cycle 15: reuse the control-char scrubber built and verified in cycle
# 13 rather than re-rolling it (RM-228 names this reuse explicitly). Its
# fallback branch was checked there against all 1111998 non-surrogate
# codepoints with zero divergence from the stdlib table. The agents -> dashboard
# import direction already exists (agents/supervisor.py, agent2_backend/
# file_ingest.py) and dashboard/_handler.py imports nothing from agents, so
# this adds no cycle. The mc/ package is deliberately NOT given this import.
from dashboard._handler import _scrub_log
# RM-753: the :8888 dashboard's same-origin rule for state-changing POSTs,
# the one function both servers call (same import direction as above).
from dashboard._handler import _same_origin_ok
# RM-759: the :8888 dashboard's Host allowlist (DNS rebinding), the one
# gate both servers run (same import direction as above).
from dashboard._handler import HostAllowlistMixin

# RM-749: the shared RM-744 request-head deadline (stdlib-only, no cycle).
from core.http_head_deadline import HeadDeadlineMixin
from core.loopback_http import open_local

from agents.agent7_context.warm_session import WarmSessionError, warm_spawn_factory

from agents._supervisor_common import BIND_HOST, WEB_PORT, WEB_ROOT, _iso_now, log
from agents._supervisor_ephemeral import spawn_ephemeral_llm

if TYPE_CHECKING:  # runtime-free fwd-ref: Supervisor lives in the facade
    from agents.supervisor import Supervisor


# RM-853: a task's ``last_error`` reaches the /api/task/<id> reply (and the
# :8888 proxy forwards that 2xx body as is). The dispatcher stores this fixed
# line for any dispatch exception and logs the cause, scrubbed. The reply
# maps ``last_error`` through ``public_last_error`` as well, because rows a
# pre-fix supervisor persisted are replayed from task_queue.jsonl on every
# restart, and an agent0 rejection's message embeds the filer's own
# ``remote_path``. A reason passes only when it is one the server authored.
TASK_FAILED_ERROR = "task failed - see supervisor log"
_PUBLIC_TASK_ERRORS = frozenset({
    TASK_FAILED_ERROR,
    "user denied",                    # Scheduler.deny default
    "timeout-no-terminal-event",      # scheduler _RECONCILE_TIMEOUT_REASON
    "stale-gate-limbo-no-approval",   # scheduler _GATE_LIMBO_REASON
    "supervisor-restart",             # supervisor boot reconciler
    "supervisor-restart-gate-limbo",  # supervisor boot gate-limbo reaper
})
# scheduler.py stores an agent0 rejection as agent0:<code>:<label>:<message>.
_AGENT0_CODE = re.compile(r"agent0:([0-9]{1,3}):([a-z_]{1,64}):", re.ASCII)


def public_last_error(raw: object) -> str | None:
    """The wire form of a task's ``last_error``: None stays None, a
    server-authored reason passes, an agent0 rejection becomes its stable
    ``agent0:<code>:<label>`` code, anything else is the fixed line."""
    if raw is None or raw == "":
        return None
    if isinstance(raw, str):
        if raw in _PUBLIC_TASK_ERRORS:
            return raw
        m = _AGENT0_CODE.match(raw)
        if m:
            return f"agent0:{m.group(1)}:{m.group(2)}"
    return TASK_FAILED_ERROR


# RM-863: the logged cause when an exception's own str() raises - the reply
# must still go out (see _QuietHandler._send_error).
_UNPRINTABLE_CAUSE = "<unprintable exception>"

# S144-Q-225: the fixed reply for an exception a route lets out (the
# ``_guarded_dispatch`` 500); the cause goes to the supervisor log only.
_HANDLER_FAILED_ERROR = "internal error - see supervisor log"

# s144 true-audit cycle 624 (S144-T-2565 / 2566 / 2567): every client-sized
# value a log line here carries is cut. The supervisor log is a 3 MB rotating
# file with 3 backups, and measured before: one refused POST with a 20000-
# character Origin wrote a 20121-character line, a 60000-character request
# target a 60044-character access line, a raising route a 90090-character
# line, and POST /api/analyze with a 200000-character "mode" a line of that
# size (Analyzer puts the mode into its ValueError) - a few hundred requests
# flushed the whole history. A field keeps _LOG_FIELD_CAP characters, an
# access line or an exception's text _LOG_LINE_CAP, and a repeated header
# shows its first _LOG_MAX_HEADER_LINES lines. The rule is
# dashboard._handler._log_value's (cut BEFORE the scrub, so a value of
# control bytes, escaped up to four characters each, stays bounded), kept
# local so this module imports no further private name.
_LOG_FIELD_CAP = 256
_LOG_LINE_CAP = 1024
_LOG_MAX_HEADER_LINES = 4


def _log_clip(text: str, cap: int = _LOG_FIELD_CAP) -> str:
    # ``text`` cut to ``cap`` characters with a "[... N chars cut]" marker,
    # then control-escaped by the RM-228 scrub.
    if len(text) > cap:
        text = f"{text[:cap]}[... {len(text) - cap} chars cut]"
    return _scrub_log(text)


def _log_header_lines(values: list[str] | None) -> str:
    # Every line of a header for a log field (S144-T-2565): "None" when it is
    # absent, the clipped value when it is sent once (the line reads as it
    # always did), and the repr of the first _LOG_MAX_HEADER_LINES lines plus
    # a "(+N more lines)" count when it is repeated, so a foreign Origin sent
    # after a same-host one is shown. Each line is pre-cut so one long line
    # cannot hide the others' start, and the whole repr is cut again.
    if not values:
        return "None"
    if len(values) == 1:
        return _log_clip(str(values[0]))
    shown = [str(v)[:_LOG_FIELD_CAP + 1] for v in values[:_LOG_MAX_HEADER_LINES]]
    text = _log_clip(repr(shown), _LOG_FIELD_CAP * _LOG_MAX_HEADER_LINES)
    more = len(values) - len(shown)
    return f"{text} (+{more} more lines)" if more else text


# S144-R-31 (a2): the fixed 400 for a ``?since=`` value ``_parse_since``
# refuses (a zero, negative or out-of-range Nh / Nd count). Never the value.
_SINCE_INVALID_ERROR = (
    "since must be today, a positive Nh or Nd count, or an ISO timestamp"
)


class _BadJsonBody(ValueError):
    """A request body the routes cannot use; ``public_msg`` is wire-safe."""

    def __init__(self, public_msg: str) -> None:
        super().__init__(public_msg)
        self.public_msg = public_msg


def _json_object_body(raw: bytes) -> dict:
    """The request body as a JSON object, ``{}`` when empty (RM-753).

    ``json.loads`` on bytes raises more than ``JSONDecodeError``: a body that
    is not valid UTF-8 raises ``UnicodeDecodeError`` (a ``ValueError``, not a
    ``JSONDecodeError``) and a deeply nested one ``RecursionError``. Each
    used to escape the handler and drop the connection with no reply, and a
    valid non-object body (``[]``, ``42``) reached ``.get`` and raised
    ``AttributeError``. All of them are a ``_BadJsonBody`` now (a 400).
    """
    if not raw:
        return {}
    try:
        body = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise _BadJsonBody("malformed JSON body") from exc
    if not isinstance(body, dict):
        raise _BadJsonBody("JSON body must be an object")
    return body


def _str_field(body: dict, key: str) -> str:
    """``(body.get(key) or "").strip()`` for a field that must be text.

    Same root cause as ``_json_object_body`` one level down (RM-753 sibling
    sweep): a truthy non-string (``{"text": 5}``) reached ``.strip()`` and
    raised ``AttributeError``. Falsy values keep reading as "".
    """
    value = body.get(key)
    if not value:
        return ""
    if not isinstance(value, str):
        raise _BadJsonBody(f"'{key}' must be a string")
    return value.strip()


class _QuietHandler(HostAllowlistMixin, HeadDeadlineMixin,
                    http.server.SimpleHTTPRequestHandler):
    """Web handler for the Phase 3 UI.

    RM-759: a request whose Host this machine does not answer to (DNS
    rebinding: measured 200 on GET /api/queue for a rebound name before the
    fix) gets 421 before any route or file response, by the :8888
    dashboard's own gate (``HostAllowlistMixin``). RM-773: a head whose
    header block the stdlib parse lost lines of gets 400 first, by the same
    mixin (measured 200 for ``X-Junk`` then a rebound Host before the fix).
    RM-774: so does a target that is not origin-form (measured: the
    rootless target ``index.html`` was served 200 before the fix).

    Audit L4: deny dotfiles and common secret filenames so a misplaced
    ``.env`` in ``web/`` never reaches the wire, even inside the LAN.

    Added 2026-04-22: ``POST /api/input`` -> Agent 7 NL parser. The parser
    files any resulting task via Agent 1's scheduler and returns the
    parse result as JSON.

    RM-749: one TOTAL deadline for the request line + headers
    (``head_read_timeout_s``, core/http_head_deadline.py, RM-744), removed
    once the head is parsed, so body reads, file responses and the :8888
    ``_proxy_to_supervisor`` calls see the socket as before. Without it an
    idle client held its request thread indefinitely. Never a class-level
    ``timeout``: it is per receive and lasts the whole connection (RM-152).
    """

    _DENYLIST_NAMES: ClassVar[set] = {".env", ".git", ".htpasswd", "secrets.json",
                       "api-key-claude.txt", "credentials.json"}
    host_refusal_log = log

    def _is_forbidden(self, path: str) -> bool:
        # Lane 8 cycle 15: this used to test the RAW request target, but
        # SimpleHTTPRequestHandler.translate_path unquotes before opening the
        # file - so the gate and the file-opener disagreed about what the path
        # IS, and every denylisted name was reachable by percent-encoding any
        # one of its characters (`/%2Eenv` served `.env`; `/%61pi-key-claude
        # .txt` served the key file). Decode the SAME way translate_path does,
        # including its UnicodeDecodeError fallback, so the two cannot diverge.
        #
        # Decode exactly ONCE. translate_path unquotes once, so a loop here
        # would block `%252Eenv` - a request for the literal filename `%2Eenv`,
        # which is not `.env` and is honestly a 404.
        clean = path.split("?", 1)[0].split("#", 1)[0]
        try:
            clean = urllib.parse.unquote(clean, errors="surrogatepass")
        except UnicodeDecodeError:
            clean = urllib.parse.unquote(clean)
        # Check BOTH readings of the separator and forbid if EITHER says so.
        #
        # An earlier revision of this fix normalised the backslash and tested
        # only that reading, and the cycle-15 verifier measured it going the
        # WRONG WAY: `/..\OUTSIDE.txt` had been 403 (the slash-only basename
        # `..\OUTSIDE.txt` starts with a dot) and became a 301 to the directory
        # listing, because the normalised basename is the innocent
        # `OUTSIDE.txt`. Normalising picked a single reading and that reading
        # was sometimes the more permissive one, so the gate got LOOSER for
        # backslash-shaped targets - the opposite of the intent.
        #
        # Taking the union is what actually delivers "never looser than the
        # opener": translate_path DROPS any segment whose os.path.dirname is
        # non-empty (on Windows that includes `a\b`), so it serves neither
        # reading, and the gate must refuse both rather than pick one.
        tail = clean.rsplit("/", 1)[-1].lower()
        candidates = {tail, tail.rsplit("\\", 1)[-1]}
        for basename in candidates:
            if basename.startswith("."):
                return True
            if basename in self._DENYLIST_NAMES:
                return True
        return False

    # S144-Q-225: set by send_response, so the dispatch guard can tell a route
    # that failed BEFORE it replied (answer 500) from one that failed after its
    # status line went out (write nothing: a second status line would corrupt
    # the first reply). Reset at the start of every guarded dispatch because a
    # keep-alive connection reuses this instance.
    _reply_started = False

    def send_response(self, code: int, message: str | None = None) -> None:
        self._reply_started = True
        super().send_response(code, message)

    def _guarded_dispatch(self, route: Any) -> None:
        """Run one request's routing; an exception it lets out never closes
        the socket with no reply (S144-Q-225, S144-R-36).

        Measured before: ``do_GET`` / ``do_POST`` had no try, so a raising
        handler unwound into socketserver, whose default ``handle_error``
        printed the traceback to stderr (nothing under pythonw, never the
        supervisor log) and closed the connection with no HTTP reply - the
        :8888 proxy then reported a dead supervisor. The :8888 twin is
        ``dashboard._handler.Handler._guarded_dispatch`` (RM-1288).

        The reply is ``_send_error``'s fixed 500 line; one warning names the
        method, the path (no query) and the cause, scrubbed. A route that
        already sent its status line gets nothing more. A client that went
        away (``ConnectionError``) is not answered and logs at debug only.
        The connection is closed after any failure: a route that died
        part-way leaves the request stream in an unknown state.
        """
        self._reply_started = False
        try:
            route()
        except Exception as exc:  # noqa: BLE001 - the dispatch boundary
            self.close_connection = True
            path = _log_clip(str(self.path).split("?", 1)[0])
            kind = _log_clip(type(exc).__name__)
            if isinstance(exc, ConnectionError):
                log.debug("web %s %s: client went away: %s",
                          self.command, path, kind)
                return
            try:
                cause = f"{kind}: {_log_clip(str(exc), _LOG_LINE_CAP)}"
            except Exception:  # noqa: BLE001 - never cost the reply
                cause = f"{kind}: {_UNPRINTABLE_CAUSE}"
            log.warning("web %s %s: uncaught handler failure peer=%s "
                        "started=%s: %s", self.command, path,
                        self.address_string(), self._reply_started, cause)
            if not self._reply_started:
                try:
                    self._send_error(500, _HANDLER_FAILED_ERROR)
                except Exception:  # noqa: BLE001 - the client may be gone
                    pass

    def do_GET(self) -> None:
        self._guarded_dispatch(self._route_get)

    def do_HEAD(self) -> None:
        self._guarded_dispatch(self._route_head)

    def do_POST(self) -> None:
        self._guarded_dispatch(self._route_post)

    def _route_get(self) -> None:
        if self._is_forbidden(self.path):
            self.send_error(403, "Forbidden")
            return None
        if self.path == "/api/queue":
            return self._handle_queue_snapshot()
        if self.path.startswith("/api/adaptation"):
            return self._handle_adaptation()
        if self.path == "/api/env":
            return self._handle_env()
        if self.path.startswith("/api/minimap-crop"):
            return self._handle_minimap_crop()
        if self.path.startswith("/api/insight-card"):
            return self._handle_insight_card()
        if self.path.startswith("/api/activity"):
            return self._handle_activity()
        if self.path.startswith("/api/task/"):
            return self._handle_task_detail()
        if self.path.startswith("/api/trending"):
            return self._handle_trending()
        if self.path.startswith("/api/session-games"):
            return self._handle_session_games()
        if self.path.startswith("/api/session"):
            return self._handle_session()
        if self.path.startswith("/api/advisories"):
            return self._handle_advisories()
        if self.path.startswith("/api/time-of-day"):
            return self._handle_time_of_day()
        if self.path.startswith("/api/day-of-week"):
            return self._handle_day_of_week()
        if self.path.startswith("/api/duration"):
            return self._handle_duration()
        if self.path.startswith("/api/digest"):
            return self._handle_digest()
        if self.path.startswith("/api/locked-champion"):
            return self._handle_locked_champion()
        return super().do_GET()

    def _route_head(self) -> None:
        if self._is_forbidden(self.path):
            self.send_error(403, "Forbidden")
            return None
        # Route /api/* HEAD through the GET routing. Handlers check
        # ``self.command == "HEAD"`` and skip body writes per RFC 7231.
        if self.path.startswith("/api/"):
            return self._route_get()
        return super().do_HEAD()

    def _rejects_chunked(self) -> bool:
        """Reject a body RC cannot read, instead of silently dispatching {}.

        Lane 8 cycle 15: every body control here keys off Content-Length - the
        256 KiB cap and the read itself. A `Transfer-Encoding: chunked` POST
        carries none, so `_read_body` returned b"" and the route ran as though
        the client had sent an empty object. That is a body DISCARDED, not
        merely uncapped, and it was measured: `_read_body` returns b"" for a
        well-formed chunked request whose payload is 23 bytes.

        `get_all`, not `get`: cycle 13 measured that `email.message.Message.get`
        returns only the FIRST header of a repeated name, so
        `Transfer-Encoding: identity` followed by `Transfer-Encoding: chunked`
        walks straight past a `get`-based guard. A comma-joined view cannot be
        split across duplicate headers.
        """
        values = self.headers.get_all("Transfer-Encoding") or []
        return "chunked" in ",".join(values).lower()

    def _route_post(self) -> None:
        # RM-753: every POST here changes state (task dispatch, LLM spawn,
        # analysis, task completion), and a cross-site simple POST
        # (text/plain, no preflight) from any page open in a browser on this
        # machine used to reach the dispatcher. Same rule as the :8888
        # dashboard: a foreign Origin / Referer is refused before any route
        # runs; script callers (no Origin) and same-host / loopback pages pass.
        if not _same_origin_ok(self.headers):
            log.warning("web POST cross-origin reject peer=%s path=%s "
                        "origin=%s referer=%s host=%s",
                        self.address_string(), _log_clip(str(self.path)),
                        _log_header_lines(self.headers.get_all("Origin")),
                        _log_header_lines(self.headers.get_all("Referer")),
                        _log_header_lines(self.headers.get_all("Host")))
            # Drain the (capped) body first and discard it: closing with it
            # unread makes Windows send an RST, and the client then reads a
            # reset instead of this 403 (the DS _drain_request_body note).
            self._read_body()
            self._send_json(403, {"error": "cross_origin"})
            return None
        if self._rejects_chunked():
            self._send_error(411, "chunked request bodies are not supported")
            return None
        if self.path == "/api/input":
            return self._handle_input()
        if self.path == "/api/analyze":
            return self._handle_analyze()
        if self.path == "/api/file-task":
            return self._handle_file_task()
        if self.path.startswith("/api/task/") and self.path.endswith("/dismiss"):
            return self._handle_task_dismiss()
        return self.send_error(404, "Not Found")

    # ------ API handlers --------------------------------------------
    def _read_body(self) -> bytes:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        # 256 KiB cap on request body - prevent accidental huge uploads.
        if length <= 0 or length > 256 * 1024:
            return b""
        return self.rfile.read(length)

    def _send_json(self, status: int, obj: Any) -> None:
        # allow_nan=False rejects bare NaN/Infinity tokens (a strict
        # JSON.parse on the dashboard throws on those). If a handler
        # accidentally bubbles a non-finite float into the body, fall
        # back to a generic error envelope rather than emitting an
        # un-parseable token (cycle 5-11 non-finite-token class).
        try:
            body = json.dumps(obj, default=str, allow_nan=False).encode("utf-8")
        except ValueError:
            log.error("response body had a non-finite float; sending generic error")
            status = 500
            body = json.dumps(
                {"error": "internal error - see supervisor log"},
            ).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _send_error(self, status: int, public_msg: str, exc: BaseException | None = None) -> None:
        """Send a generic, user-safe error body and log the raw cause.

        CLAUDE.md Error-Handling rule: never surface a raw exception string
        (str(exc) / f"...{exc}") in a wire-JSON error field reachable by the
        dashboard - it can leak internal paths, import details, or secret-
        shaped traceback fragments. The caller passes a friendly message; the
        cause ``exc`` (if any) goes to the supervisor log only.

        RM-863: logged with its type name and its text through ``_scrub_log``
        (the RM-321 delegate of ``core.log_scrub.scrub_log``; the RM-853
        dispatcher idiom). The supervisor logger had no scrub filter then
        (it carries one since S144-T-2568, as a backstop), so an
        exception carrying a client's control characters (a terminal escape,
        a CR/LF that forges a log line) used to reach the log raw. The text
        is rendered eagerly now, so an exception whose own ``str()`` raises
        is logged as ``_UNPRINTABLE_CAUSE``: the reply always goes out (the
        old lazy ``%s`` was rendered inside logging, which swallows that).
        """
        if exc is not None:
            try:
                cause = (f"{_log_clip(type(exc).__name__)}: "
                         f"{_log_clip(str(exc), _LOG_LINE_CAP)}")
            except Exception:  # noqa: BLE001 - never cost the reply
                cause = _UNPRINTABLE_CAUSE
            log.warning("%s: %s", public_msg, cause)
        self._send_json(status, {"error": public_msg})

    def _handle_input(self) -> None:
        t0 = time.monotonic()
        raw = self._read_body()
        try:
            payload = _json_object_body(raw)
            text = _str_field(payload, "text")
            sim_fixture = _str_field(payload, "sim_fixture") or None
        except _BadJsonBody as e:
            self._send_error(400, e.public_msg, e.__cause__ or e)
            return
        if not text:
            self._send_json(400, {"error": "missing 'text' field"})
            return

        # Round 42: sim-mode UI-feedback routing. Body carries
        # ``sim_context: true`` + optional ``history`` (last ~5 turns
        # client-side) + ``sim_fixture`` name. When present, the
        # message is scoped strictly to dashboard UI.
        sim_context = bool(payload.get("sim_context"))
        history = payload.get("history") or []
        if not isinstance(history, list):
            history = []

        sup = self.server.supervisor
        warm = sup.warm_agent7
        spawn_fn = spawn_ephemeral_llm
        spawn_path = "ephemeral_cli"
        if warm is not None:
            warm_spawn = warm_spawn_factory(warm)
            def _spawn_with_fallback(agent, task_id, op, pl):
                try:
                    return warm_spawn(agent, task_id, op, pl)
                except WarmSessionError as exc:
                    log.warning("warm session failed, falling back to ephemeral: %s", exc)
                    return spawn_ephemeral_llm(agent, task_id, op, pl)
            spawn_fn = _spawn_with_fallback
            spawn_path = "warm_then_ephemeral"

        if sim_context:
            from agents.agent7_context.ui_feedback import UIFeedbackParser
            ui_parser = UIFeedbackParser(
                scheduler=sup.scheduler, llm_spawn=spawn_fn,
            )
            try:
                ui_result = ui_parser.parse(
                    text, history=history[-5:], sim_fixture=sim_fixture,
                )
            except Exception as e:          # noqa: BLE001
                log.exception("ui_feedback parse raised: %s", e)
                self._send_error(500, "coaching paused - retrying")
                return
            elapsed_ms = (time.monotonic() - t0) * 1000.0
            sup.record_input_latency(elapsed_ms)
            self._send_json(200, {
                "reply": ui_result.reply,
                "intent": ui_result.intent,
                "filed": ui_result.filed,
                "used_llm": ui_result.used_llm,
                "spawn_path": spawn_path if ui_result.used_llm else None,
                "proposed_changes": ui_result.proposed_changes,
                "refused": ui_result.refused,
                "refused_reason": ui_result.refused_reason,
                "bypass_dev": ui_result.bypass_dev,
                "sim_mode": True,
                "elapsed_ms": round(elapsed_ms, 1),
            })
            return

        from agents.agent7_context import InputParser
        parser = InputParser(
            scheduler=sup.scheduler,
            llm_spawn=spawn_fn,
        )
        try:
            result = parser.parse(text)
        except Exception as e:         # noqa: BLE001
            log.exception("agent7 parse raised: %s", e)
            self._send_error(500, "coaching paused - retrying")
            return

        elapsed_ms = (time.monotonic() - t0) * 1000.0
        sup.record_input_latency(elapsed_ms)
        self._send_json(200, {
            "reply": result.reply,
            "intent": result.intent,
            "filed": result.filed,
            "used_llm": result.used_llm,
            "spawn_path": spawn_path if result.used_llm else None,
            "elapsed_ms": round(elapsed_ms, 1),
        })

    def _handle_queue_snapshot(self) -> None:
        sched = self.server.supervisor.scheduler
        self._send_json(200, sched.snapshot())

    def _handle_env(self) -> None:
        """GET /api/env - selective environment surface for the dashboard.

        Only exposes flags the UI needs; never full env (which could
        leak the API key path). Keep this whitelist short.
        Also reports warm-session status, input-latency rollup, and
        auto-analyze state so the dashboard shows health at a glance.
        """
        whitelist = ("RC_COACH_ADAPTATION",)
        out: dict[str, Any] = {k: os.environ.get(k, "") for k in whitelist}
        sup = self.server.supervisor
        warm = sup.warm_agent7
        out["warm_agent7"] = warm.stats() if warm else {"warm": False}
        out["input_latency"] = sup.input_latency_stats()
        out["auto_analyze"] = sup.auto_analyze_stats()
        # RM-173: singleton-lock health. This endpoint is the live reader for
        # it - the frozen _Phase3Watcher polls the lockfile but never looks at
        # these fields, so without this the only signal was a log line. A
        # sentinel_repairs or sentinel_conflicts above zero means something
        # removed or replaced the lock claim under a running daemon.
        from agents._supervisor_common import lock_health
        out["lock"] = lock_health()
        self._send_json(200, out)

    def _handle_minimap_crop(self) -> None:
        """GET /api/minimap-crop?mode=sr - fetches the latest in-process
        vision frame from the local vision server (:8889 on Legion), crops
        the minimap region, returns PNG.

        Mode-specific bboxes are empirically calibrated for 1920x1080
        windowed-borderless. Override via query string
        ``?bbox=x1,y1,x2,y2`` for debugging.

        Never blocks the supervisor - fails closed with a clear status
        if the vision server is cold or PIL isn't available.
        """
        from urllib.parse import urlparse, parse_qs
        qs = parse_qs(urlparse(self.path).query)
        mode = (qs.get("mode") or ["sr"])[0].lower()
        bbox_raw = (qs.get("bbox") or [""])[0]

        # Bbox resolution order: ?bbox= override -> persisted calibration in
        # data/vision_regions.json (`_minimap_<mode>` key) -> hardcoded
        # 1920x1080 fallback. Arena has no minimap - falls through to 404.
        if bbox_raw:
            try:
                from agents._minimap_bbox import parse_http_override as _parse_bbox
                bbox = _parse_bbox(bbox_raw)
            except ValueError as ve:
                self._send_error(
                    400,
                    "bbox must be x1,y1,x2,y2 with r>l,b>t,coords in [0,10000]",
                    ve,
                )
                return
        else:
            from agents._minimap_bbox import resolve as _resolve_minimap_bbox
            bbox = _resolve_minimap_bbox(mode)
            if bbox is None:
                self._send_json(404, {"error": f"no minimap for mode {mode!r}"})
                return

        try:
            import io
            import base64
            import urllib.request
            from PIL import Image
            from core.vision_token import get_vision_token
        except ImportError as e:
            self._send_error(500, "minimap crop unavailable - missing dependency", e)
            return

        tok = get_vision_token()

        # Fast path: a dedicated minimap stream uploads pre-cropped frames
        # to source=minimap on the local vision server at high cadence
        # (5-10Hz). When fresh, serve it directly - no decode/re-encode on
        # the supervisor.
        # Falls through to the slow path on any failure.
        try:
            req = urllib.request.Request(
                "http://127.0.0.1:8889/latest-frame?source=minimap",
                headers={"X-RC-Token": tok},
            )
            with open_local(req, timeout=1.5) as r:
                fast = json.loads(r.read())
            fast_b64 = fast.get("b64") if isinstance(fast, dict) else None
            fast_ts = float(fast.get("ts", 0) or 0)
            if fast_b64 and (time.time() - fast_ts) < 3.0:
                raw = base64.b64decode(fast_b64)
                # Source frame is JPEG from the agent; re-encode only if the
                # caller specifically wants PNG semantics. For overlay use,
                # JPEG is fine and ~5x smaller - pass through as-is.
                ctype = "image/jpeg" if fast_b64.startswith("/9j/") else "image/png"
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(raw)
                return
        except Exception:  # noqa: BLE001
            pass

        # Slow path: crop on demand from the global full-frame cache.
        try:
            req = urllib.request.Request(
                "http://127.0.0.1:8889/latest-frame",
                headers={"X-RC-Token": tok},
            )
            with open_local(req, timeout=2.0) as r:
                frame = json.loads(r.read())
        except Exception as e:              # noqa: BLE001
            self._send_error(502, "vision server unreachable", e)
            return

        b64 = frame.get("b64") if isinstance(frame, dict) else None
        if not b64:
            self._send_json(504, {"error": "vision server has no cached frame"})
            return

        try:
            img = Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB")
            crop = img.crop(bbox)
            buf = io.BytesIO()
            crop.save(buf, format="PNG", optimize=True)
            body = buf.getvalue()
        except Exception as e:              # noqa: BLE001
            self._send_error(500, "minimap crop failed", e)
            return

        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(body)))
        # No cache - the minimap should refresh with each poll.
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _handle_task_detail(self) -> None:
        """GET /api/task/<id> - current snapshot of a single task plus
        its event history from the jsonl. Powers the activity-ticker
        click-to-detail modal.
        """
        # Path: /api/task/<id>
        parts = self.path.split("?", 1)[0].split("/")
        if len(parts) < 4 or not parts[3]:
            self._send_json(400, {"error": "task id required"})
            return
        task_id = parts[3].strip()
        if len(task_id) > 64 or not all(c.isalnum() or c in "-_" for c in task_id):
            self._send_json(400, {"error": "invalid task id"})
            return
        sched = self.server.supervisor.scheduler
        task = sched.get(task_id)
        # Walk the jsonl for this task's event history - small scan,
        # queue log is KB-range.
        events: list[dict[str, Any]] = []
        try:
            with sched._queue_log.open("r", encoding="utf-8") as f:
                for raw_line in f:
                    line = raw_line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    t = rec.get("task") or {}
                    if t.get("id") == task_id:
                        events.append({
                            "ts": rec.get("ts"),
                            "event": rec.get("event"),
                            "status": t.get("status"),
                        })
        except OSError:
            pass

        if task is None and not events:
            self._send_json(404, {"error": "task not found"})
            return

        payload_preview: dict[str, Any] = {}
        result_preview: Any = None
        if task is not None:
            # Clip large payload fields so modal doesn't blow up.
            for k, v in (task.payload or {}).items():
                sv = json.dumps(v, default=str) if not isinstance(v, str) else v
                if len(sv) > 400:
                    sv = sv[:400] + "..."
                payload_preview[k] = sv
            if task.result is not None:
                rs = json.dumps(task.result, default=str)
                result_preview = rs if len(rs) <= 800 else rs[:800] + "..."

        self._send_json(200, {
            "id": task_id,
            "op": task.op if task else None,
            "owner_agent": task.owner_agent if task else None,
            "status": task.status if task else None,
            "priority": task.priority if task else None,
            "created_at": task.created_at if task else None,
            "updated_at": task.updated_at if task else None,
            "categories": list(task.categories) if task else None,
            "payload_preview": payload_preview,
            "result_preview": result_preview,
            # RM-853: never the stored text verbatim (see public_last_error).
            "last_error": public_last_error(task.last_error) if task else None,
            "events": events,
        })

    # Advisory ops are filed by the cold-streak detector + insight
    # detector (and future similar producers) - READY tasks carrying
    # user-visible notices.
    ADVISORY_OPS = frozenset({"cold-streak-advisory", "coaching-insight-advisory"})

    def _handle_advisories(self) -> None:
        """GET /api/advisories[?mode=aram&limit=10&include_completed=0].

        Returns the list of advisory tasks (currently cold-streak
        notifications) the user should see on the dashboard. Default
        scope is READY only so dismissed advisories disappear cleanly.
        """
        from urllib.parse import urlparse, parse_qs
        qs = parse_qs(urlparse(self.path).query)
        mode_filter = (qs.get("mode") or [""])[0].strip() or None
        include_completed = (qs.get("include_completed") or ["0"])[0] in ("1", "true")
        try:
            limit = max(1, min(50, int((qs.get("limit") or ["10"])[0])))
        except ValueError:
            limit = 10

        sched = self.server.supervisor.scheduler
        statuses = ["ready"] + (["completed"] if include_completed else [])
        entries: list[dict[str, Any]] = []
        for status in statuses:
            for t in sched.list_by_status(status):
                if t.op not in self.ADVISORY_OPS:
                    continue
                p = t.payload or {}
                if mode_filter and p.get("mode") != mode_filter:
                    continue
                entry = {
                    "id": t.id,
                    "op": t.op,
                    "status": t.status,
                    "created_at": t.created_at,
                    "priority": t.priority,
                    "mode": p.get("mode"),
                    "message": p.get("message"),
                    "detected_at": p.get("detected_at"),
                }
                if t.op == "cold-streak-advisory":
                    entry.update({
                        "champion": p.get("champion"),
                        "delta": p.get("delta"),
                        "sample": p.get("sample"),
                        "baseline_kda_ratio": p.get("baseline_kda_ratio"),
                        "recent_kda_ratio": p.get("recent_kda_ratio"),
                    })
                elif t.op == "coaching-insight-advisory":
                    entry.update({
                        "insight_type": p.get("insight_type"),
                        "severity": p.get("severity"),
                        "champion": p.get("champion"),
                    })
                entries.append(entry)
        # Sort newest-first then clip.
        entries.sort(key=lambda e: e.get("created_at") or "", reverse=True)
        self._send_json(200, {"advisories": entries[:limit]})

    def _handle_task_dismiss(self) -> None:
        """POST /api/task/<id>/dismiss - completes the task with a
        ``{dismissed_at, source: "user"}`` result marker. Useful for
        advisory tasks the user has read and wants out of the active list.
        A running task is refused (409): dismissing it stops nothing, and the
        Phase 3 watcher would take this process for idle.
        """
        # Path: /api/task/<id>/dismiss
        parts = self.path.split("?", 1)[0].split("/")
        # ["", "api", "task", "<id>", "dismiss"]
        if len(parts) < 5 or parts[1] != "api" or parts[2] != "task" \
                or parts[4] != "dismiss" or not parts[3]:
            self._send_json(400, {"error": "malformed dismiss url"})
            return
        task_id = parts[3].strip()
        if len(task_id) > 64 or not all(c.isalnum() or c in "-_" for c in task_id):
            self._send_json(400, {"error": "invalid task id"})
            return

        sched = self.server.supervisor.scheduler
        existing = sched.get(task_id)
        if existing is None:
            self._send_json(404, {"error": "task not found"})
            return
        # Idempotent: dismissing an already-completed task is a 200 no-op.
        if existing.status == "completed":
            self._send_json(200, {
                "id": task_id, "status": "completed",
                "already_completed": True,
            })
            return

        result = {
            "dismissed_at": _iso_now(),
            "source": "user",
            "prior_status": existing.status,
        }
        t = sched.dismiss(task_id, result=result)
        if t is None:
            self._send_json(409, {
                "id": task_id, "status": "in_progress",
                "error": "task is running and cannot be dismissed",
            })
            return
        self._send_json(200, {
            "id": task_id,
            "status": t.status,
            "dismissed_at": result["dismissed_at"],
        })

    def _handle_activity(self) -> None:
        """GET /api/activity?limit=N - last N scheduler events for the
        dashboard activity ticker. Keeps the autonomous framework's
        work visible to the operator.
        """
        from urllib.parse import urlparse, parse_qs
        qs = parse_qs(urlparse(self.path).query)
        try:
            limit = int((qs.get("limit") or ["10"])[0])
        except ValueError:
            limit = 10
        sched = self.server.supervisor.scheduler
        self._send_json(200, {
            "events": sched.recent_events(limit=limit),
            "snapshot": sched.snapshot(),
        })

    def _handle_insight_card(self) -> None:
        """GET /api/insight-card?champion=X&mode=Y[&enemies=A,B].

        Returns ``{"card": "<text>"}`` with a compact summary line for
        copying to Discord / clipboard / voice-to-text. Empty string if
        the champion has no bucket yet.
        """
        from urllib.parse import urlparse, parse_qs
        qs = parse_qs(urlparse(self.path).query)
        mode = (qs.get("mode") or ["aram"])[0]
        champion = (qs.get("champion") or [""])[0].strip()
        enemies_raw = (qs.get("enemies") or [""])[0].strip()
        enemies = [e.strip() for e in enemies_raw.split(",") if e.strip()] \
                  if enemies_raw else None
        if not champion:
            self._send_json(400, {"error": "champion required"})
            return
        try:
            from coaches.adaptation_hint import insight_card
        except Exception as e:              # noqa: BLE001
            log.exception("insight_card import failed: %s", e)
            self._send_error(500, "coaching data temporarily unavailable")
            return
        card = insight_card(champion, mode, enemies=enemies)
        self._send_json(200, {
            "champion": champion,
            "mode": mode,
            "enemies": enemies,
            "card": card,
            "chars": len(card),
        })

    def _handle_adaptation(self) -> None:
        """GET /api/adaptation?champion=X&mode=Y[&enemies=A,B,C].

        Returns Agent 4's aggregates for the requested champion in the
        requested mode, plus the top activated matchups. Without
        ``champion``: returns ``top_champions`` for the mode.
        """
        from urllib.parse import urlparse, parse_qs
        qs = parse_qs(urlparse(self.path).query)
        mode = (qs.get("mode") or ["aram"])[0]
        champion = (qs.get("champion") or [""])[0].strip()
        enemies_raw = (qs.get("enemies") or [""])[0].strip()
        enemies = [e.strip() for e in enemies_raw.split(",") if e.strip()] if enemies_raw else None
        top_n = int((qs.get("top") or ["10"])[0] or "10")

        try:
            from coaches.adaptation_hint import for_champion, format_hint_line, top_champions
        except Exception as e:               # noqa: BLE001
            log.exception("adaptation helper import failed: %s", e)
            self._send_error(500, "internal error - see supervisor log")
            return

        if champion:
            data = for_champion(champion, mode)
            data["hint"] = format_hint_line(champion, mode, enemies=enemies)
            self._send_json(200, data)
            return

        self._send_json(200, {
            "mode": mode,
            "top": top_champions(mode, n=top_n, min_games=1),
        })

    def _handle_trending(self) -> None:
        """GET /api/trending?mode=aram[&n=3].

        Returns the hot/cold KDA streaks for ``mode`` via
        ``coaches.adaptation_hint.kda_trends``. Without ``mode``, returns
        a map of mode -> trends so the dashboard can pick without a
        round-trip per mode.
        """
        from urllib.parse import urlparse, parse_qs
        qs = parse_qs(urlparse(self.path).query)
        mode = (qs.get("mode") or [""])[0].strip() or None
        try:
            n = max(1, min(10, int((qs.get("n") or ["3"])[0])))
        except ValueError:
            n = 3
        try:
            from coaches.adaptation_hint import kda_trends, SUPPORTED_MODES
        except Exception as e:                  # noqa: BLE001
            log.exception("trending helper import failed: %s", e)
            self._send_error(500, "internal error - see supervisor log")
            return
        if mode:
            self._send_json(200, kda_trends(mode, n=n))
            return
        self._send_json(200, {
            "by_mode": {m: kda_trends(m, n=n) for m in SUPPORTED_MODES}
        })

    def _handle_session(self) -> None:
        """GET /api/session[?since=today|24h|7d|<ISO>].

        Returns ``session_summary`` across all mode DBs. Default
        ``since`` is local midnight (today's games).
        """
        from urllib.parse import urlparse, parse_qs
        qs = parse_qs(urlparse(self.path).query)
        since_spec = (qs.get("since") or ["today"])[0].strip() or "today"
        try:
            from coaches.adaptation_hint import session_summary, _parse_since
        except Exception as e:                  # noqa: BLE001
            log.exception("session helper import failed: %s", e)
            self._send_error(500, "internal error - see supervisor log")
            return
        try:
            since = _parse_since(since_spec)
        except ValueError:
            self._send_error(400, _SINCE_INVALID_ERROR)
            return
        self._send_json(200, session_summary(since))

    def _handle_session_games(self) -> None:
        """GET /api/session-games[?since=today|24h|7d|<ISO>&limit=N].

        Chronological per-match timeline since ``since``. Supports
        an optional ``limit`` (tail clamp, most-recent N).
        """
        from urllib.parse import urlparse, parse_qs
        qs = parse_qs(urlparse(self.path).query)
        since_spec = (qs.get("since") or ["today"])[0].strip() or "today"
        limit_raw = (qs.get("limit") or [""])[0].strip()
        limit: int | None = None
        if limit_raw:
            try:
                limit = max(1, min(500, int(limit_raw)))
            except ValueError:
                limit = None
        try:
            from coaches.adaptation_hint import session_games, _parse_since
        except Exception as e:                  # noqa: BLE001
            log.exception("session_games import failed: %s", e)
            self._send_error(500, "internal error - see supervisor log")
            return
        try:
            since = _parse_since(since_spec)
        except ValueError:
            self._send_error(400, _SINCE_INVALID_ERROR)
            return
        games = session_games(since, limit=limit)
        self._send_json(200, {"since": since_spec, "games": games})

    def _handle_time_of_day(self) -> None:
        """GET /api/time-of-day[?mode=aram&since=today|24h|7d|<ISO>&min=3].

        Returns per-hour win-rate + KDA buckets for the requested mode
        (or all modes). Used by the dashboard's "when am I best?" view.
        """
        from urllib.parse import urlparse, parse_qs
        qs = parse_qs(urlparse(self.path).query)
        mode = (qs.get("mode") or [""])[0].strip() or None
        since_spec = (qs.get("since") or [""])[0].strip() or ""
        try:
            min_games = max(1, min(50, int((qs.get("min") or ["3"])[0])))
        except ValueError:
            min_games = 3
        try:
            from coaches.adaptation_hint import time_of_day_analysis, _parse_since
        except Exception as e:                  # noqa: BLE001
            log.exception("time_of_day import failed: %s", e)
            self._send_error(500, "internal error - see supervisor log")
            return
        try:
            since = _parse_since(since_spec) if since_spec else None
        except ValueError:
            self._send_error(400, _SINCE_INVALID_ERROR)
            return
        self._send_json(200, time_of_day_analysis(
            mode=mode, since_iso=since, min_games=min_games,
        ))

    def _handle_day_of_week(self) -> None:
        """GET /api/day-of-week[?mode=aram&since=today|30d|<ISO>&min=3]."""
        from urllib.parse import urlparse, parse_qs
        qs = parse_qs(urlparse(self.path).query)
        mode = (qs.get("mode") or [""])[0].strip() or None
        since_spec = (qs.get("since") or [""])[0].strip() or ""
        try:
            min_games = max(1, min(50, int((qs.get("min") or ["3"])[0])))
        except ValueError:
            min_games = 3
        try:
            from coaches.adaptation_hint import day_of_week_analysis, _parse_since
        except Exception as e:                  # noqa: BLE001
            log.exception("day_of_week import failed: %s", e)
            self._send_error(500, "internal error - see supervisor log")
            return
        try:
            since = _parse_since(since_spec) if since_spec else None
        except ValueError:
            self._send_error(400, _SINCE_INVALID_ERROR)
            return
        self._send_json(200, day_of_week_analysis(
            mode=mode, since_iso=since, min_games=min_games,
        ))

    def _handle_duration(self) -> None:
        """GET /api/duration[?mode=X&champion=Y&since=Z&min=N].

        Buckets matches by game length into stomp / quick / standard /
        long tiers. Per-tier win-rate + KDA. Filterable by champion for
        "my Tristana is a late-game carry" style insights.
        """
        from urllib.parse import urlparse, parse_qs
        qs = parse_qs(urlparse(self.path).query)
        mode = (qs.get("mode") or [""])[0].strip() or None
        champion = (qs.get("champion") or [""])[0].strip() or None
        since_spec = (qs.get("since") or [""])[0].strip() or ""
        try:
            min_games = max(1, min(50, int((qs.get("min") or ["3"])[0])))
        except ValueError:
            min_games = 3
        try:
            from coaches.adaptation_hint import duration_analysis, _parse_since
        except Exception as e:                  # noqa: BLE001
            log.exception("duration_analysis import failed: %s", e)
            self._send_error(500, "internal error - see supervisor log")
            return
        try:
            since = _parse_since(since_spec) if since_spec else None
        except ValueError:
            self._send_error(400, _SINCE_INVALID_ERROR)
            return
        self._send_json(200, duration_analysis(
            mode=mode, champion=champion, since_iso=since,
            min_games=min_games,
        ))

    def _handle_digest(self) -> None:
        """GET /api/digest[?mode=X&since=Y&top=N].

        Bundles the top actionable insights (cold streaks, time-of-day
        outliers, weak days, problem durations) into a single ranked
        list. One-shot endpoint for dashboards / voice assistants.
        """
        from urllib.parse import urlparse, parse_qs
        qs = parse_qs(urlparse(self.path).query)
        mode = (qs.get("mode") or [""])[0].strip() or None
        since_spec = (qs.get("since") or [""])[0].strip() or ""
        try:
            top_n = max(1, min(30, int((qs.get("top") or ["5"])[0])))
        except ValueError:
            top_n = 5
        try:
            from coaches.adaptation_hint import coaching_digest, _parse_since
        except Exception as e:                  # noqa: BLE001
            log.exception("coaching_digest import failed: %s", e)
            self._send_error(500, "internal error - see supervisor log")
            return
        try:
            since = _parse_since(since_spec) if since_spec else None
        except ValueError:
            self._send_error(400, _SINCE_INVALID_ERROR)
            return
        self._send_json(200, coaching_digest(
            mode=mode, since_iso=since, top_n=top_n,
        ))

    def _handle_locked_champion(self) -> None:
        """GET /api/locked-champion[?fresh=1].

        Best-effort champion identification when the live-client
        pipeline isn't producing data. Tries LCU -> match_db -> recent
        user-notes. Cached 10s by default; ``?fresh=1`` forces re-probe.
        """
        from urllib.parse import urlparse, parse_qs
        qs = parse_qs(urlparse(self.path).query)
        force = (qs.get("fresh") or ["0"])[0] in ("1", "true")
        try:
            from core.champion_fallback import current_champion
        except Exception as e:  # noqa: BLE001
            log.exception("champion_fallback import failed: %s", e)
            self._send_error(500, "internal error - see supervisor log")
            return
        self._send_json(200, current_champion(force_fresh=force))

    def _handle_file_task(self) -> None:
        """POST /api/file-task - file a task directly into the running
        supervisor's in-memory heap.

        Request body (JSON)::

            {
              "op": "some-op",          # required
              "owner_agent": "6",       # required - string "0".."7"
              "priority": 50,           # optional int (default 100)
              "categories": [1, 5],     # optional int list
              "payload": {...},         # optional dict
              "user_override": false,   # optional bool
              "blocks": [],             # optional task_id list
              "blocked_by": []          # optional task_id list
            }

        Returns the filed task's id + status so callers can track it.
        Goes through all existing gating (hard-gate, frozen-file guard,
        Agent 0 review). Fails with 400 on malformed input.

        Trust model: same as /api/input - whoever can reach 8890 can
        dispatch tasks. Bound to 127.0.0.1 only (RM-231; no override since
        s185 C35), so that is this machine alone.
        """
        raw = self._read_body()
        try:
            body = _json_object_body(raw)
            op = _str_field(body, "op")
        except _BadJsonBody as e:
            self._send_error(400, e.public_msg, e.__cause__ or e)
            return

        owner = str(body.get("owner_agent") or "").strip()
        if not op or not owner:
            self._send_json(400, {"error": "op and owner_agent are required"})
            return

        try:
            priority = int(body.get("priority", 100))
        except (TypeError, ValueError):
            self._send_json(400, {"error": "priority must be int"})
            return

        cats_raw = body.get("categories") or []
        if not isinstance(cats_raw, list) or not all(isinstance(c, int) for c in cats_raw):
            self._send_json(400, {"error": "categories must be list[int]"})
            return

        payload = body.get("payload") or {}
        if not isinstance(payload, dict):
            self._send_json(400, {"error": "payload must be object"})
            return

        sup = self.server.supervisor
        try:
            task = sup.scheduler.file_task(
                op=op,
                owner_agent=owner,
                priority=priority,
                categories=list(cats_raw),
                payload=payload,
                user_override=bool(body.get("user_override", False)),
                blocks=list(body.get("blocks") or []),
                blocked_by=list(body.get("blocked_by") or []),
            )
        except Exception as e:       # noqa: BLE001
            log.exception("file_task from HTTP raised: %s", e)
            self._send_error(500, "internal error - see supervisor log")
            return

        self._send_json(200, {
            "id": task.id,
            "status": task.status,
            "priority": task.priority,
            "owner_agent": task.owner_agent,
            "op": task.op,
            "categories": task.categories,
            "frozen_file_hits": task.payload.get("_frozen_file_hits"),
        })

    def _handle_analyze(self) -> None:
        """POST /api/analyze - optional JSON body ``{"mode": "aram"}`` to run
        one mode, otherwise runs all. Synchronous - returns the summary.
        Intended for on-demand refresh from the iPad after a match ends.
        """
        raw = self._read_body()
        # RM-753: an undecodable body is a 400 here too. It used to read as
        # "no body" and run EVERY mode; only an empty body means "all".
        try:
            body = _json_object_body(raw)
            mode = _str_field(body, "mode") or None
        except _BadJsonBody as e:
            self._send_error(400, e.public_msg, e.__cause__ or e)
            return
        try:
            from agents.agent4_coach_mentor import analyze_mode, analyze_all
            result = analyze_mode(mode) if mode else analyze_all()
        except ValueError as e:
            self._send_error(400, "invalid analyze request (check 'mode')", e)
            return
        except FileNotFoundError as e:
            self._send_error(404, "analyze data not found", e)
            return
        except Exception as e:               # noqa: BLE001
            log.exception("analyze raised: %s", e)
            self._send_error(500, "internal error - see supervisor log")
            return

        self._send_json(200, result if mode else {"per_mode": result})

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # Lane 8 cycle 15 (RM-228 for this file): BaseHTTPRequestHandler.
        # log_message ends with `message.translate(self._control_char_table)`,
        # a deliberate stdlib hardening that lives INSIDE the method - so any
        # override drops it with no warning and no lint. This one did, at INFO,
        # on a port measured live as 0.0.0.0-bound. Measured before the fix: a
        # request target carrying ESC/BS/DEL put raw 0x1b, 0x08 and 0x7f into
        # the record, and the backspaces erase characters when the operator
        # reads logs/YYYY-MM-DD.log with cat or tail.
        #
        # The peer (address_string) was already correct here and is kept.
        # s144 true-audit cycle 624 (S144-T-2566): cut to _LOG_LINE_CAP, then
        # scrubbed - the request line can be 65536 characters.
        log.info("web %s - %s", self.address_string(),
                 _log_clip(format % args, _LOG_LINE_CAP))


class _CappedStartEvent(threading.Event):
    """``Thread._started`` with a ceiling on the wait ``Thread.start()`` makes."""

    def __init__(self, cap_s: float) -> None:
        super().__init__()
        self._cap_s = cap_s

    def wait(self, timeout: float | None = None) -> bool:
        if timeout is None or timeout > self._cap_s:
            timeout = self._cap_s
        return super().wait(timeout)


class _RequestThread(threading.Thread):
    """RM-738: a per-request thread whose ``start()`` cannot park the accept loop.

    ``Thread.start()`` waits on ``self._started`` with no timeout, and only the
    NEW thread sets it (``_bootstrap_inner``, after ``_set_native_id``). A
    thread that dies in bootstrap - MemoryError under commit-charge
    exhaustion, RM-735 / RM-737 - would park ``serve_forever`` for good. Here
    that wait is capped; a thread not started by then is abandoned and the
    server drops the connection. One that starts late sees the abandon in
    ``run()`` and returns without touching the dropped socket.
    """

    def __init__(self, server: "_WebServer", request: Any, client_address: Any) -> None:
        super().__init__(daemon=server.daemon_threads)
        self._started = _CappedStartEvent(server.thread_start_timeout_s)
        self._job: tuple | None = (server, request, client_address)
        self._gate = threading.Lock()
        self._outcome: str | None = None        # "claimed" | "abandoned"

    def run(self) -> None:
        with self._gate:
            if self._outcome is not None:
                return
            self._outcome = "claimed"
            job, self._job = self._job, None
        server, request, client_address = job
        server.process_request_thread(request, client_address)

    def abandon_if_unstarted(self) -> bool:
        if self._started.is_set():
            return False
        with self._gate:
            if self._outcome is not None:
                return False
            self._outcome = "abandoned"
            self._job = None
            return True


class _WebServer(socketserver.ThreadingTCPServer):
    """Wraps the supervisor handle so HTTP handlers can access the
    scheduler + ephemeral-spawn closure."""

    daemon_threads = True
    supervisor: "Supervisor"
    # RM-738: a thread start normally takes well under a millisecond.
    # RM-740 (d), measured 2026-10-14 under a gated -n 8 suite: max 25 ms,
    # 157 ms with a GIL-busy thread in the process; 2.0 s (~13x) is KEPT - a
    # larger cap only parks the accept loop longer behind a start that truly
    # died. tests/test_rm740d_thread_start_caps.py pins both.
    thread_start_timeout_s = 2.0
    thread_start_failures = 0

    def process_request(self, request: Any, client_address: Any) -> None:
        # ThreadingMixIn.process_request with a capped start. The stdlib's
        # _threads bookkeeping is not carried: it never holds daemon threads.
        t = _RequestThread(self, request, client_address)
        start_error: Exception | None = None
        try:
            t.start()
        except Exception as exc:  # noqa: BLE001 - e.g. "can't start new thread"
            # RM-740 (b): a start that raises is a failed start too - dropped,
            # counted and logged here, never left to escape to handle_error.
            # No traceback kept: it would pin this frame (and the request).
            # abandon_if_unstarted() still arbitrates: a thread that did
            # come up before the raise owns its request.
            start_error = exc.with_traceback(None)
        if not t.abandon_if_unstarted():
            return
        # Count and log BEFORE the close (the dashboard's order), so a client
        # that has seen its connection dropped can rely on both.
        self.thread_start_failures += 1
        try:
            if self.thread_start_failures == 1 or self.thread_start_failures % 100 == 0:
                why = (f"did not start within {self.thread_start_timeout_s:.1f}s"
                       if start_error is None else f"start raised {start_error!r}")
                log.warning("web: request thread %s - dropped connection #%d "
                            "from %s (RM-738)", why,
                            self.thread_start_failures, client_address)
        except Exception:  # noqa: BLE001 - logging can fail under the same memory pressure
            pass
        self.shutdown_request(request)


def start_web_server(port: int = WEB_PORT, supervisor: "Supervisor" | None = None) -> socketserver.TCPServer:
    """Bind and serve the :8890 web app. A bind failure (RM-761a: a held port
    used to surface as socketserver's raw OSError, e.g. WinError 10048 - the
    _port_available preflight missed an SO_REUSEADDR holder on Windows until
    RM-777, and a holder can still arrive after the preflight) raises
    a RuntimeError naming host:port with the preflight's netstat hint; no
    "web-http" thread is started in that case."""
    WEB_ROOT.mkdir(parents=True, exist_ok=True)
    handler = lambda *a, **kw: _QuietHandler(*a, directory=str(WEB_ROOT), **kw)  # noqa: E731
    try:
        srv = _WebServer((BIND_HOST, port), handler)
    except OSError as e:
        raise RuntimeError(
            f"web server cannot bind {BIND_HOST}:{port} - port already in use? "
            f"run: `netstat -ano | findstr :{port}` to identify the holder ({e})"
        ) from e
    srv.supervisor = supervisor  # type: ignore[assignment]
    t = threading.Thread(target=srv.serve_forever, name="web-http", daemon=True)
    t.start()
    log.info("web HTTP server listening on %s:%d (root=%s)", BIND_HOST, port, WEB_ROOT)
    return srv
