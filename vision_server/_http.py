# arch: BaseHTTPRequestHandler routing for :8889 | section=vision | frozen=no
"""HTTP handler - routes /health, /stats, /monitor, /latest-frame, /upload-*,
/vision, /coach, /ocr, /lcu-*, /sync.

Split out of moon_vision_server.py during Phase 2.4.
"""
from __future__ import annotations

import hmac
import json
import os
import re
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import unquote

from core.http_host_gate import HostAllowlistMixin
from core.log_scrub import scrub_log
from core.polled_json import atomic_write_bytes

from ._config import (AUTH_HEADER, AUTH_TOKEN, SYNC_DIR, VISION_MODEL,
                      _START_TIME, api_key_present, log)
from ._frame import get_latest_frame, handle_upload_frame
from ._inference import handle_coach, handle_ocr, handle_vision
from ._relay import (get_latest_liveclient, get_latest_lcu,
                     handle_upload_liveclient, handle_upload_lcu,
                     lcu_drain_pending, lcu_get_result, lcu_queue_command,
                     lcu_record_result)
from ._stats import get_stats

MONITOR_HTML_PATH = Path(__file__).parent.parent / "moon_monitor.html"

# Cap the request body BEFORE reading it. Well above the 7 MiB frame cap
# inside handle_upload_frame.
MAX_BODY_BYTES = 10 * 1024 * 1024

# RM-268: fixed client-facing token for a POST body that is valid JSON but
# not an object. Never echoes the body.
_BAD_BODY = "body must be a JSON object"
# RM-760c: fixed client-facing token for a body that is not valid JSON at all.
# Never echoes the parser's message; the detail goes to the log.
_BAD_JSON = "invalid JSON body"
# s144 true-audit (S144-T-1108 / -1109): fixed tokens for a /lcu-cmd whose
# "cmd" is not a str and a /lcu-cmd-done whose "id" is not a positive int.
_BAD_CMD = "cmd must be a string"
_BAD_ID = "id must be a positive integer"
_PUBLIC_TOKENS = frozenset({_BAD_BODY, _BAD_JSON, _BAD_CMD, _BAD_ID})

# s144 true-audit (S144-T-1112): a PUT file name is ONE plain segment. The
# old `Path(last segment).name` took "" / "." (the inbox DIRECTORY itself, a
# 500), "x.txt:ads" (an NTFS alternate data stream), "nul.txt" (the NUL
# device: 200 and nothing stored), "x." (Windows drops the dot, so a
# different file), a query string as part of the name and percent-escapes
# verbatim. ASCII letters / digits first, then those plus . _ -, at most 128.
_PUT_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
# Win32 reserved device names, matched on the part before the FIRST dot
# ("nul.tar.gz" is NUL). CONIN$ / CONOUT$ / CLOCK$ need a "$" the pattern
# above already refuses.
_WIN_DEVICE_STEMS = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{i}" for i in range(1, 10)}
    | {f"lpt{i}" for i in range(1, 10)})
_BAD_NAME = "bad file name"
# s185 C31b: the ValueError _inbox_file raises for a name outside the inbox.
_BAD_INBOX_NAME = "name escapes the inbox"

# s144 true-audit (S144-T-1115): RFC 9110 Content-Length is 1*DIGIT. int()
# also took "+5" and "1_0" (read as 10 bytes). Surrounding header
# whitespace is still stripped, as RFC 9110 allows.
_CONTENT_LENGTH_RE = re.compile(r"[0-9]{1,19}")
# S144-T-1111: a /lcu-cmd-result id is plain ASCII digits; int() took "1_0"
# as 10 and "+7" / "-7" as ids.
_QUERY_ID_RE = re.compile(r"[0-9]{1,18}")


class _BadBody(ValueError):
    """A POST body the dispatch refuses with a 400 before anything is queued.

    RM-838: the client gets ``public_msg``, never ``str(self)``: the token it
    was raised with when that is one of the fixed tokens above, else
    ``_BAD_BODY``. The reply used to be ``str(e)``, safe only while every
    raiser passed a fixed token."""

    def __init__(self, token: str) -> None:
        super().__init__(token)
        self.public_msg = token if token in _PUBLIC_TOKENS else _BAD_BODY


def _json_object(body: bytes) -> dict:
    """Parse ONCE and require a dict. `lcu_queue_command` annotates
    `cmd: dict` and the RC-LCUAgent calls `.get` on what it drains, so a
    list / string / number must stop here (RM-268).

    RM-760c: malformed text, invalid UTF-8 and a 5000-digit integer raise
    ValueError (JSONDecodeError / UnicodeDecodeError / int-max-str-digits) and
    100k-deep nesting raises RecursionError; all of them are bad input, so
    they are a 400, not the generic 500 in do_POST.

    s144 true-audit (S144-T-1107): an EMPTY body is refused too. It used to be
    read as ``{}``, so an empty POST /lcu-cmd queued an empty command (and a
    chunked one, whose body was never read, did the same)."""
    if not body:
        raise _BadBody(_BAD_BODY)
    try:
        obj = json.loads(body)
    except (ValueError, RecursionError) as e:
        log.warning("bad JSON body: %s: %s", type(e).__name__, e)
        raise _BadBody(_BAD_JSON) from None
    if not isinstance(obj, dict):
        raise _BadBody(_BAD_BODY)
    return obj


def _post_lcu_cmd(body: bytes) -> dict:
    obj = _json_object(body)
    # S144-T-1108: the RC-LCUAgent tests `cmd.get("cmd") in
    # LATENCY_SENSITIVE_CMDS` (a set) OUTSIDE its per-command try, so a list
    # or dict here raised TypeError out of the drain loop: the bad command and
    # every LATER command of that drained batch were lost (the queue was
    # already cleared; earlier ones had run). A missing "cmd" stays legal
    # (the agent answers it "unknown cmd").
    if "cmd" in obj and not isinstance(obj["cmd"], str):
        raise _BadBody(_BAD_CMD)
    return {"id": lcu_queue_command(obj)}


def _post_lcu_cmd_done(body: bytes) -> dict:
    obj = _json_object(body)
    cid = obj.get("id")
    # S144-T-1109: ids are the relay's own ints from 1 up, and
    # /lcu-cmd-result looks up an int only, so a result recorded under None,
    # "7", True or 1.5 could never be read and only evicted real ones.
    if type(cid) is not int or cid < 1:
        raise _BadBody(_BAD_ID)
    lcu_record_result(cid, obj.get("result"))
    return {"ok": True}


def _put_file_name(path: str) -> str | None:
    """The file name a PUT stores, or None when it is not a safe plain name.

    The last path segment, the query string dropped first (S144-T-1112)."""
    name = path.split("?", 1)[0].rsplit("/", 1)[-1]
    if not _PUT_NAME_RE.fullmatch(name) or name.endswith("."):
        return None
    if name.split(".", 1)[0].lower() in _WIN_DEVICE_STEMS:
        return None
    return name


def _inbox_file(inbox: Path, name: str) -> Path:
    # The real path of ``name`` inside ``inbox``; a name that escapes it
    # raises ValueError (a comment, not a docstring: the DOC501 census).
    # s185 C31b, CodeQL py/path-injection 118 / 119 / 120-125: the sanitiser
    # CodeQL models is a normalised path (os.path.realpath) checked with
    # startswith against the normalised root plus a separator. The old
    # resolve() + relative_to() was correct but is not modelled, so the
    # request path reached the read (GET /sync/get) and the polled_json
    # writer (PUT) as tainted.
    # A rooted, drive-qualified or UNC name is refused LEXICALLY first,
    # before any filesystem call: realpath() of a UNC name opens it, which
    # would make an SMB connection (and an NTLM handshake) to a host the
    # request names. A NUL is refused too. Symlinks resolve, so a link out
    # of the inbox is refused like "..".
    if not name or "\x00" in name or name[0] in "/\\" or os.path.isabs(name):
        raise ValueError(_BAD_INBOX_NAME)
    if os.path.splitdrive(name)[0]:
        raise ValueError(_BAD_INBOX_NAME)
    # s187: a backslash or a colon anywhere is refused on EVERY OS. On POSIX
    # neither is a separator or a drive, so "..\\x" and "C:\\x" read as plain
    # relative names (Linux CI run 48458353952); on Windows a colon is also
    # an NTFS alternate-data-stream selector. Windows forbids both in a file
    # name and _PUT_NAME_RE never admits them, so no real inbox name has one.
    if "\\" in name or ":" in name:
        raise ValueError(_BAD_INBOX_NAME)
    root = os.path.realpath(inbox)
    prefix = root if root.endswith(os.sep) else root + os.sep
    real = os.path.realpath(os.path.join(root, name))
    if not real.startswith(prefix):
        raise ValueError(_BAD_INBOX_NAME)
    return Path(real)


def _query_id(path: str) -> int | None:
    """The single ``id=`` of the query as an int, else None (S144-T-1111).

    Two ``id=`` parameters are ambiguous and refused; the old loop kept the
    LAST parseable one and skipped a bad one after a good one."""
    q = path.split("?", 1)[1] if "?" in path else ""
    vals = [kv[3:] for kv in q.split("&") if kv.startswith("id=")]
    if len(vals) != 1 or not _QUERY_ID_RE.fullmatch(vals[0]):
        return None
    return int(vals[0])


class Handler(HostAllowlistMixin, BaseHTTPRequestHandler):
    # RM-819: the shared RM-759 Host gate (core/http_host_gate.py), FIRST so
    # it runs on the parsed head: a Host this machine does not answer to is
    # 421 before any route (DNS rebinding: /health and /monitor are public,
    # and a rebound page reads them same-origin); a head whose parse lost
    # lines (RM-773) or a target that is not origin-form (RM-774) is 400;
    # HTTP/0.9 is closed. The X-RC-Token still gates every data route.
    host_refusal_log = log

    # Set by send_response; do_GET resets it per request (a keep-alive
    # handler would serve several) so its safety net knows whether a reply
    # already started.
    _reply_started = False

    def send_response(self, code: int, message: str | None = None) -> None:
        self._reply_started = True
        super().send_response(code, message)

    def _auth(self) -> bool:
        # compare_digest, not ==: the token is compared against a header the
        # caller controls. RM-150 narrowed the bind to loopback, which makes
        # that caller local rather than anything on the LAN - it does not make
        # the comparison safe to relax.
        # S144-T-1110: compare_digest on two str raises TypeError when either
        # holds a non-ASCII character, and http.server decodes header values
        # as latin-1, so a byte above 0x7F in the header dropped the
        # connection with no reply. The token itself is printable ASCII
        # (core.vision_token._checked), so a non-ASCII header can never match.
        supplied = self.headers.get(AUTH_HEADER, "")
        if not isinstance(supplied, str) or not supplied.isascii():
            return False
        return hmac.compare_digest(supplied.encode("ascii"),
                                   AUTH_TOKEN.encode("ascii"))

    # -- GET ----------------------------------------------------------------
    def do_GET(self) -> None:
        """Route one GET; an unexpected error is a 500, never a dropped reply.

        S144-T-1114: an exception used to leave do_GET, so the client saw the
        connection close with no status at all (the pooled server's
        handle_error logs it, the client learns nothing). A peer that hung up
        stays the server's routine case and is re-raised untouched."""
        self._reply_started = False
        try:
            self._route_get()
        except (ConnectionError, TimeoutError):
            raise
        except Exception as e:  # noqa: BLE001 - the route-level safety net
            if self._reply_started:
                # Half a reply is on the wire; a second status would corrupt
                # the stream. Log it and end the connection.
                log.error("GET %s failed after the reply started: %s: %s",
                          scrub_log(self.path), type(e).__name__,
                          scrub_log(str(e)))
                self.close_connection = True
                return
            self._err500(f"GET {self.path}", e)

    def _route_get(self) -> None:
        # Public: health and the monitor page. /stats is NOT public (RM-267):
        # it carries per-kind counters, model ids and a 30-entry request log,
        # and no in-repo page fetches it, so it gates like every data GET.
        if self.path == "/health":
            health = {"alive": True, "model": VISION_MODEL,
                      "api_key_ok": api_key_present(),
                      "uptime_s": int(time.monotonic() - _START_TIME)}
            # RM-735: live worker count of the pooled server, so a pool that
            # loses workers over hours shows up before it stops answering.
            workers = getattr(self.server, "workers_alive", None)
            if workers is not None:
                health["workers"] = workers
            self._j(200, health)
        elif self.path in ("/stats", "/stats/"):
            if not self._auth():
                self._j(401, {"error": "unauthorized"})
                return
            try:
                self._j(200, get_stats())
            except Exception as e:  # noqa: BLE001
                self._err500("Stats error", e)
        elif self.path in ("/monitor", "/monitor.html"):
            try:
                # Look beside the server package (the repo root, where a PUT
                # writes it), then the Desktop and the sync inbox. Never the
                # process CWD (RM-1022): live it IS the repo root, anywhere
                # else it served whatever file the CWD happened to hold.
                candidates = [
                    MONITOR_HTML_PATH,
                    Path(__file__).parent.parent / "moon_monitor.html",
                    Path.home() / "Desktop" / "moon_monitor.html",
                    SYNC_DIR / "moon_monitor.html",   # delivered via PUT
                    SYNC_DIR / "monitor.html",        # alternate PUT name
                ]
                found = next((p for p in candidates if p.exists()), None)
                if found:
                    html = found.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(html)))
                    # s185 C31b: the CORS grant that stood here is gone (see
                    # do_OPTIONS); the page is served typed and unsniffed.
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    self.wfile.write(html)
                else:
                    # RM-150: the 404 used to return `searched` - every
                    # candidate as an absolute path, including Path.home().
                    # That handed the install layout and the account name to
                    # anything that could reach the port. The list is a
                    # developer aid, so it goes to the log instead.
                    log.warning("moon_monitor.html not found; searched %s",
                                [str(p) for p in candidates])
                    self._j(404, {"error": "moon_monitor.html not found"})
            except Exception as e:  # noqa: BLE001
                self._err500("Monitor serve error", e)
        elif self.path == "/latest-frame" or self.path.startswith("/latest-frame?"):
            if not self._auth():
                self._j(401, {"error": "unauthorized"})
                return
            src = self._query_source()
            f = get_latest_frame(src)
            if not f.get("b64"):
                self._j(404, {"error": "no_frame_yet", "ts": 0, "source": src})
                return
            self._j(200, f)
        elif self.path == "/latest-frame/meta" or self.path.startswith("/latest-frame/meta?"):
            # Lightweight: metadata only, no payload. Useful for monitor pages.
            if not self._auth():
                self._j(401, {"error": "unauthorized"})
                return
            src = self._query_source()
            f = get_latest_frame(src)
            f.pop("b64", None)
            self._j(200, f)
        elif self.path == "/latest-liveclient":
            # Live Client API snapshot from the Legion-local relay.
            if not self._auth():
                self._j(401, {"error": "unauthorized"})
                return
            lc = get_latest_liveclient()
            if not lc.get("data"):
                self._j(404, {"error": "no_liveclient_yet", "ts": 0})
                return
            self._j(200, lc)
        elif self.path == "/latest-lcu":
            if not self._auth():
                self._j(401, {"error": "unauthorized"})
                return
            s = get_latest_lcu()
            if not s.get("data"):
                self._j(404, {"error": "no_lcu_yet", "ts": 0})
                return
            self._j(200, s)
        elif self.path == "/lcu-cmd-pending":
            # Agent drains queued commands. Returns and clears queue.
            if not self._auth():
                self._j(401, {"error": "unauthorized"})
                return
            self._j(200, {"commands": lcu_drain_pending()})
        elif self.path == "/lcu-cmd-result" or self.path.startswith("/lcu-cmd-result?"):
            if not self._auth():
                self._j(401, {"error": "unauthorized"})
                return
            rid = _query_id(self.path)
            if rid is None:
                self._j(400, {"error": "id required"})
                return
            # RM-266: the one lookup, not a second inline copy of it.
            rec = lcu_get_result(rid)
            if rec is None:
                self._j(404, {"error": "pending"})
                return
            self._j(200, rec)
        elif self.path == "/sync/list":
            if not self._auth():
                self._j(401, {"error": "unauthorized"})
                return
            # S144-T-1114: a missing or unreadable inbox raised OSError out
            # of do_GET (no reply); it is a logged 500 now.
            try:
                names = sorted(f.name for f in SYNC_DIR.iterdir() if f.is_file())
            except OSError as e:
                self._err500("GET /sync/list", e)
                return
            self._j(200, {"files": names})
        elif self.path.startswith("/sync/get/"):
            if not self._auth():
                self._j(401, {"error": "unauthorized"})
                return
            # SECURITY (lane 8, 2026-08-03): this was `SYNC_DIR / self.path[10:]`
            # with no containment - an arbitrary file read, measured live on the
            # real handler, and :8889 bound 0.0.0.0 at the time (RM-150 has
            # since narrowed that to loopback). TWO distinct escapes:
            # ".." walks out, and an ABSOLUTE component replaces the base
            # entirely under pathlib semantics, which a ".." filter alone does
            # NOT catch. Containment copied from ``_serve_web_asset`` in dashboard/routes_static.py
            # (resolve root, resolve candidate, assert relative_to) - that
            # comment records a bypassable str.startswith PREFIX check being
            # deliberately replaced by relative_to, with its ".." filter
            # normalized and RETAINED alongside as defense in depth.
            # A refusal is a plain 404 so the route is not a file-existence
            # oracle for paths outside the inbox.
            # s185 C31b (CodeQL 118 / 119): the containment is now
            # _inbox_file (realpath + startswith on root + sep), the form
            # CodeQL models as a sanitiser; same verdicts as relative_to.
            rel = self.path[len("/sync/get/"):].split("?", 1)[0]
            if "\x00" in rel:
                self._j(400, {"error": "bad path"})
                return
            try:
                root = SYNC_DIR
                fp = _inbox_file(root, rel)
            except (ValueError, OSError) as err:
                log.debug("GET /sync/get refused: %s", type(err).__name__)
                self._j(404, {"error": "not found"})
                return
            # S144-T-1114: a file that vanished or is locked between the
            # check and the read raised OSError out of do_GET (no reply).
            try:
                data = fp.read_bytes() if fp.is_file() else None
            except OSError as e:
                self._err500("GET /sync/get", e)
                return
            if data is None:
                self._j(404, {"error": "not found"})
                return
            self.send_response(200)
            # Raw inbox bytes, never a page: name the type and forbid sniffing.
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        else:
            self._j(404, {"error": "unknown"})

    # -- POST ---------------------------------------------------------------
    def do_POST(self) -> None:
        if not self._auth():
            self._refuse_unread(401, "unauthorized")
            return
        # SAFETY: cap body size BEFORE rfile.read so a bad Content-Length can't
        # OOM us. 10 MiB is well above the 7 MiB frame cap inside
        # handle_upload_frame.
        cl = self._body_length()
        if cl is None:
            return
        body = self.rfile.read(cl)
        try:
            handlers = {
                "vision": handle_vision,
                "coach": handle_coach,
                "ocr": handle_ocr,
                "upload-frame": handle_upload_frame,
                "upload-liveclient": handle_upload_liveclient,
                "upload-lcu": handle_upload_lcu,
                "lcu-cmd": _post_lcu_cmd,
                "lcu-cmd-done": _post_lcu_cmd_done,
            }
            h = handlers.get(self.path.lstrip("/"))
            if h:
                self._j(200, h(body))
            else:
                self._j(404, {"error": "unknown"})
        except _BadBody as e:
            if str(e) != e.public_msg:
                # A raiser passed its own text: log it, never send it.
                log.warning("bad body on %s: %s: %s", scrub_log(self.path),
                            type(e).__name__, scrub_log(str(e)))
            self._j(400, {"error": e.public_msg})
        except Exception as e:  # noqa: BLE001
            self._err500(self.path, e)

    # -- PUT ----------------------------------------------------------------
    def do_PUT(self) -> None:
        if not self._auth():
            self._refuse_unread(401, "unauthorized")
            return
        # Same body gate as do_POST. This used to parse Content-Length OUTSIDE
        # the try, so a malformed value raised through the handler and the
        # client got a connection reset instead of a 400 - and PUT carried no
        # size cap at all while POST capped at 10 MiB.
        cl = self._body_length()
        if cl is None:
            return
        data = self.rfile.read(cl)
        fname = _put_file_name(self.path)
        if fname is None:
            log.warning("PUT refused: bad file name in %s", scrub_log(self.path))
            self._j(400, {"error": _BAD_NAME})
            return
        # s185 C31b (CodeQL 120-125): the name is already one plain segment
        # (_put_file_name), but the polled_json writer is reached from this
        # request, so the inbox containment guard is applied here too.
        try:
            dest = _inbox_file(SYNC_DIR, fname)
        except (ValueError, OSError):
            log.warning("PUT refused: name escapes the inbox in %s",
                        scrub_log(self.path))
            self._j(400, {"error": _BAD_NAME})
            return
        try:
            # Write monitor files beside the server AND into the sync inbox for
            # discoverability. This was Path.cwd(), which is the repo root only
            # when the process was spawned there (RM-1022); MONITOR_HTML_PATH
            # is that same file, anchored, and the first /monitor candidate.
            # S144-T-1113: atomic (scratch file + replace) - /monitor reads the
            # page and the inbox reader reads notes, both mid-write otherwise.
            if fname in ("moon_monitor.html", "monitor.html"):
                atomic_write_bytes(MONITOR_HTML_PATH, data)
            atomic_write_bytes(dest, data)
            self._j(200, {"ok": True})
        except OSError as e:
            # This site had no log call at all before RM-150, so a failed PUT
            # was both leaked to the client and lost to the operator.
            # Narrowed from `except Exception` (the BLE ratchet's direction):
            # a write fails with OSError; anything else is a handler bug that
            # the pooled server's handle_error logs with its traceback.
            self._err500(f"PUT {self.path}", e)

    def _body_length(self) -> int | None:
        """Validated Content-Length, or None after already sending the error.

        SAFETY: cap the body BEFORE rfile.read so a bad Content-Length cannot
        OOM us. 10 MiB is well above the 7 MiB frame cap inside
        handle_upload_frame. A NEGATIVE value is rejected too: it passed the
        oversize check and reached rfile.read(-1), which reads to EOF, so a
        client that never closes wedged the handler thread for as long as it
        liked (measured, lane 8 2026-08-03).

        S144-T-1106: a Transfer-Encoding body (chunked) carries no
        Content-Length, so it was read as 0 bytes: POST /lcu-cmd queued
        ``{}`` and PUT truncated its file to zero bytes. Any Transfer-Encoding
        line is a 411 and the connection closes (EVERY line is read: a first
        ``identity`` line hid a second ``chunked`` one from
        ``Message.get``, the dashboard's 2026-08-30 lesson).
        S144-T-1115: the value is 1*DIGIT, and repeated Content-Length lines
        must agree; int() took "+5" and "1_0" (read as 10 bytes).
        """
        if self.headers.get_all("Transfer-Encoding"):
            log.warning("%s with Transfer-Encoding refused: %s", self.command,
                        scrub_log(self.path))
            self._refuse_unread(411, "length required")
            return None
        values = {v.strip() for v in self.headers.get_all("Content-Length") or []}
        raw = values.pop() if len(values) == 1 else ("0" if not values else "")
        if not _CONTENT_LENGTH_RE.fullmatch(raw):
            self._refuse_unread(400, "bad content-length")
            return None
        cl = int(raw)
        if cl > MAX_BODY_BYTES:
            self._refuse_unread(413, "payload too large")
            return None
        return cl

    def _refuse_unread(self, code: int, error: str) -> None:
        """Refuse a request whose body is left unread, and close.

        Defense in depth: the handler speaks HTTP/1.0 (the stdlib default
        ``protocol_version``), so every connection already ends after one
        reply. Should it ever move to HTTP/1.1 keep-alive, the unread body
        bytes would be parsed as the NEXT request on the connection; the
        explicit close keeps that from happening."""
        self.close_connection = True
        self._j(code, {"error": error})

    def do_OPTIONS(self) -> None:
        """Answer OPTIONS with the method list and NO CORS grant (s185 C31b)."""
        # Every reply used to send Access-Control-Allow-Origin: * (and allow
        # the X-RC-Token header). RC is loopback-only (operator order
        # 2026-12-08) and no browser page calls :8889 cross-origin: its
        # callers are Python (the relay, the LCU agent, the screen agent, the
        # coaches) and /monitor, which is served from :8889 itself, so every
        # browser read is same-origin. Measured s185: no web/ or rc-shell/
        # script names :8889. With no caller the grant is dropped rather than
        # narrowed, so no other origin can read a :8889 reply.
        self.send_response(204)
        self.send_header("Allow", "GET, POST, PUT, OPTIONS")
        self.send_header("Content-Length", "0")
        self.end_headers()

    # -- Helpers ------------------------------------------------------------
    def _query_source(self) -> str | None:
        q = self.path.split("?", 1)[1] if "?" in self.path else ""
        for kv in q.split("&"):
            if kv.startswith("source="):
                return unquote(kv[len("source="):])
        return None

    def _err500(self, where: str, exc: BaseException) -> None:
        """Log the real cause, tell the client only that it failed (RM-150).

        Every 5xx here used to answer ``{"error": str(e)}``. LEDGER 1177
        classed that as hardening rather than an Error-Handling breach - :8889
        is a machine-local JSON API, not a coach UI or a dashboard panel, so
        the CLAUDE.md rule about user-facing error strings does not bind it -
        and filed it here rather than changing it on the way past. It is still
        a free disclosure of module paths, filesystem layout and exception
        internals to anything that can reach the port, so it is closed now.

        Redaction must not become suppression: the detail is not dropped, it
        moves to ``logs/moon_vision_server.log``, which is the channel that
        survives ``pythonw`` (LEDGER 1183).
        """
        # `where` often carries the request target, and str(exc) can quote
        # it: scrubbed so a request cannot inject a forged log line.
        log.error("%s: %s: %s", scrub_log(where), type(exc).__name__,
                  scrub_log(str(exc)))
        self._j(500, {"error": "internal error"})

    def _j(self, code: int, obj: dict) -> None:
        try:
            b = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass  # client closed connection early - harmless

    def log_message(self, fmt: str, *a: object) -> None:
        # RM-321: an override loses the stdlib's control-character escaping;
        # scrub the formatted record and name the peer.
        log.debug("HTTP %s %s", self.address_string(), scrub_log(fmt % a))
