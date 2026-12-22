"""
tests/snapshot_panels/conftest.py
Mock HTTP server + Playwright browser fixtures for panel snapshot tests.

Architecture:
  _MockServer: ThreadingHTTPServer that serves web/ static files and intercepts
  /api/* with fixture-driven responses. /api/state-stream sends an SSE envelope
  (health + state) so panels render immediately without waiting for the HTTP
  fallback (which kicks in only after 4 s).
"""
import asyncio
import base64
import contextlib
import functools
import gc
import json
import os
import socket
import sys
import threading
import time
import weakref
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

import pytest

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    # RM-1657: the docs-guards job selects the modules here that read a tracked doc
    # and does not install a browser. A collection error here killed that whole job
    # (run 42003344148); now only a test that asks for pw_browser skips.
    sync_playwright = None

from tests._repo_walk import REPO_ROOT as _REPO_ROOT
from tests._repo_walk import tracked_relpaths
from tests.snapshot_panels._webfont_stub import OfflineWebfontBrowser

WEB_DIR = Path(__file__).parent.parent.parent / "web"
FIXTURE_DIR = Path(__file__).parent / "fixtures"

# Deterministic /api/personal-build response for the champ-select fixtures
# (my_champion = 222 / Jinx). The compute_personal_build dict shape (no `ok`
# field); positive + negative lifts exercise both bar/lift signs. Lets the
# champ-select view tests render the personal best-build card headlessly.
_PERSONAL_BUILD_FIXTURE = {
    "champion": "Jinx", "champion_id": 222, "mode": "aram",
    "games": 42, "win_rate": 0.52, "baseline_win_rate": 0.52,
    "confidence": "ok",
    "items": [
        {"item_id": 3031, "name": "Infinity Edge", "games": 30, "wins": 19,
         "win_rate": 0.633, "adj_win_rate": 0.60, "lift": 0.08,
         "is_boots": False},
        {"item_id": 6672, "name": "Kraken Slayer", "games": 24, "wins": 15,
         "win_rate": 0.625, "adj_win_rate": 0.585, "lift": 0.065,
         "is_boots": False},
        {"item_id": 3094, "name": "Rapid Firecannon", "games": 18, "wins": 10,
         "win_rate": 0.556, "adj_win_rate": 0.54, "lift": 0.02,
         "is_boots": False},
        {"item_id": 3006, "name": "Berserker's Greaves", "games": 35,
         "wins": 18, "win_rate": 0.514, "adj_win_rate": 0.515, "lift": -0.005,
         "is_boots": True},
        {"item_id": 3036, "name": "Lord Dominik's Regards", "games": 12,
         "wins": 5, "win_rate": 0.417, "adj_win_rate": 0.475, "lift": -0.045,
         "is_boots": False},
    ],
    "most_common_build": [3031, 6672, 3094, 3006],
    "source": "rewind_history.db",
}

# Deterministic /api/cs-archetype-pick response for the champ-select fixtures
# (my_champion = 222 / Jinx -> carry). Lets the read-only combat-style archetype
# chip (R89) render headlessly on the My Pick card. Shape mirrors
# dashboard.routes_archetype._serve_archetype_get: {ok, champion, pick{...},
# archetypes}; the chip reads pick.primary.
_ARCHETYPE_PICK_FIXTURE = {
    "ok": True,
    "champion": "Jinx",
    "pick": {"primary": "carry", "secondary": "", "source": "default"},
    "archetypes": ["carry", "bruiser", "tank", "mage", "assassin", "enchanter"],
}


# Deterministic /api/draft-elo response for the B-OVL-4 chip tests. Shape
# mirrors dashboard/routes_draft_elo.py's success payload (the `?breakdown=1`
# form the frontend always requests), trimmed to the keys draft_elo.js reads:
# ok / predicted_wr / team_score / sample{min_solo,min_pair} / top_contributions.
#
# Deliberately a BAD band with a LOW sample density (predicted_wr 0.38 < the
# 0.42 red threshold; min_solo 4 < 10) so one payload exercises BOTH colour
# lanes the overlay must re-map: `.de-wr.de-band-red` and `.de-sample-low`.
#
# OPT-IN, not a default: store["draft_elo"] starts as None and the route then
# answers {"ok": false}, which is exactly what an unstubbed /api/* returned
# before this existed. A test that wants a populated chip calls
# mock_server.set_draft_elo(DRAFT_ELO_BAD_BAND) and resets it afterwards, so
# every other snapshot page keeps rendering the empty chip it always did.
# S144-U-840: deterministic /api/health/all answer. Shape mirrors
# dashboard/routes_state.py _serve_health_all: one key per block it writes
# (test_health_dot_real_rollup_s144u840.py pins the key set against that
# source), each block in the shape its own probe answers - rc = a trimmed
# ops/runtime/health.json, vision = vision /health, daemon_slayer = DS /health
# plus the route's "alive", the informational counters at zero. A healthy
# green, so an unrouted page paints the footer dot as a real answer would,
# never the Y-13 "not measured" ring. Before this the route answered the
# /api/health shape. A test that wants another verdict routes the path
# itself. Values are synthetic (RM-906).
HEALTH_ALL_ROLLUP = {
    "rc": {"alive": True, "pid": 9999, "mode": "client", "has_game": False,
           "last_reload_ok": True, "booting": False,
           "updated_at": "2026-01-01T00:00:00+00:00"},
    "vision": {"alive": True, "model": "vision-model", "api_key_ok": True,
               "uptime_s": 1800, "workers": 4},
    "daemon_slayer": {"status": "ok", "engine_version": "1.2.3",
                      "patch": "16.1.1", "champions": 172, "items": 1234,
                      "alive": True},
    "supervisor": {"pid": 9998, "run_id": "abcdef0123456",
                   "locked_at": "2026-01-01T00:00:00+00:00",
                   "oslock_present": True},
    "rc_version": "9.8.7",
    "cost": {"banner": "ok", "today_usd": 0.42},
    "agent6": {"last_outcomes": [], "status": "green"},
    "rc_fatal": {"count": 0, "last_at": None, "recent": []},
    "rc_fatal_recent": False,
    "rc_fatal_age_s": None,
    "coaching_data_lock": {"file_lock_failures": 0,
                           "file_lock_release_failures": 0,
                           "thread_lock_timeouts": 0,
                           "degradation_episodes": 0},
    "liveclient_subresource_failures": {},
    "obs_keep_warm_grab_failures": {"no_reply": 0, "source_missing": 0,
                                    "request_failed": 0, "bad_payload": 0},
    "rc_heartbeat_age_s": 1.0,
    "rc_stale": False,
    "why": [],
    "status": "green",
}

DRAFT_ELO_BAD_BAND = {
    "ok": True,
    "ally": {"champs": [24, 64, 103, 22, 412], "total": -21.0},
    "enemy": {"champs": [122, 121, 157, 51, 555], "total": 21.0},
    "team_score": -42.0,
    "predicted_wr": 0.38,
    "sample": {"min_solo": 4, "min_pair": 1, "min_matchup": 0},
    "queue_ids": [420],
    "top_contributions": [
        {"kind": "enemy-pair", "a": 122, "b": 121, "delta": -18.0, "n": 7},
        {"kind": "matchup", "a": 24, "b": 122, "delta": -13.0, "n": 5},
        {"kind": "ally-pair", "a": 22, "b": 412, "delta": 6.0, "n": 9},
    ],
}

# Same shape, a GOOD band with a HIGH sample density - the control case the
# bad-band assertions are read against (green must stay green in both shells).
DRAFT_ELO_GOOD_BAND = {
    "ok": True,
    "ally": {"champs": [24, 64, 103, 22, 412], "total": 33.0},
    "enemy": {"champs": [122, 121, 157, 51, 555], "total": -22.0},
    "team_score": 55.0,
    "predicted_wr": 0.63,
    "sample": {"min_solo": 44, "min_pair": 12, "min_matchup": 6},
    "queue_ids": [420],
    "top_contributions": [
        {"kind": "ally-pair", "a": 22, "b": 412, "delta": 21.0, "n": 31},
        {"kind": "matchup", "a": 24, "b": 122, "delta": 12.0, "n": 18},
        {"kind": "enemy-pair", "a": 121, "b": 157, "delta": -4.0, "n": 12},
    ],
}


# RM-2041 (s154): the icon stand-in. The champion / item / rune / spell /
# profile / map icons under /data/ddragon/ and /icons/ live in the gitignored
# DDragon mirror (and the dashboard's own icon routes), so on the CI runner and
# in any fresh checkout this server answered them 404. Each <img> then hid
# itself in its onerror handler, after first retrying the public ddragon CDN,
# at an unknown time; in between, Chromium laid the broken image out as its alt
# text. CI run 42427673121 caught an 80 px alt box past the ARAM my-pick card
# at 480 (test_champ_select_narrow_reflow) where run 42427610342 on the same
# sha did not, and one Active Match module made 87 icon 404s and 80 CDN
# requests per run. A missing icon file is answered with this 1x1 PNG, so every
# icon is drawn at its authored size, its onerror never fires, and no request
# leaves the box. Every ddragon CDN URL in web/js is such an onerror fallback.
# A file that exists (the mirror on a dev box) is still served as itself.
# A directory with tracked files (web/icons/positions/, web/icons/lobby/) is
# never stood in for: a tracked icon that goes missing still answers 404, so
# the page's own handling (and any test that reads the icon) sees it. The
# untracked /icons/ trees the pages ask for are champions/, spells/, runes/,
# items/ and aram_items/ (the dashboard serves them from the mirror).
_ICON_STAND_IN = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk"
    "YPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")
_ICON_PREFIXES = ("/data/ddragon/", "/icons/")
_ICON_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".gif")
_WEB_ROOT = WEB_DIR.resolve()
_WEB_ROOT_STR = os.path.normpath(str(_WEB_ROOT))


@functools.lru_cache(maxsize=1)
def _tracked_web_dirs():
    """The directories under web/ that hold a file in the git index, or None
    when git cannot say (then every existing directory counts as tracked)."""
    tracked = tracked_relpaths()
    if tracked is None:
        return None
    return frozenset((_REPO_ROOT / rel).resolve().parent
                     for rel in tracked if rel.startswith("web/"))


def _in_tracked_dir(full: str) -> bool:
    """`full` is an already normpath-contained string under _WEB_ROOT_STR."""
    # CodeQL py/path-injection (#103-#105) recognises only the os.path
    # normpath + startswith(root + sep) string shape, so the probes stay on
    # os.path; each PTH directive below names that reason.
    parent = os.path.dirname(full)  # noqa: PTH120 - CodeQL sanitizer shape
    dirs = _tracked_web_dirs()
    if dirs is None:
        return os.path.isdir(parent)  # noqa: PTH112 - CodeQL sanitizer shape
    return Path(parent) in dirs


def _is_missing_icon(path: str) -> bool:
    """True for an icon image path under _ICON_PREFIXES whose file is not
    under web/ and whose directory holds no tracked file. A path that climbs
    out of web/ is left to the static handler, which refuses it."""
    if not path.startswith(_ICON_PREFIXES):
        return False
    if not path.lower().endswith(_ICON_SUFFIXES):
        return False
    full = os.path.normpath(os.path.join(_WEB_ROOT_STR, unquote(path).lstrip("/")))  # noqa: PTH118 - CodeQL sanitizer shape
    if not full.startswith(_WEB_ROOT_STR + os.sep):
        return False
    if os.path.isfile(full):  # noqa: PTH113 - CodeQL sanitizer shape
        return False
    return not _in_tracked_dir(full)


def _make_handler(store: dict, closing: threading.Event) -> type:
    """Return an HTTP handler class bound to the shared fixture store.

    `closing` is set by `_MockServer.stop()`; it ends the SSE hold early.
    """

    class _Handler(SimpleHTTPRequestHandler):
        # HTTP/1.1 keep-alive is the at-scale flake fix - but ONLY on Windows,
        # and this platform scoping is load-bearing (do not make it
        # unconditional). The default HTTP/1.0 closes the TCP connection after
        # EVERY request, so each page boot (index.html + main.js + ~15 ES module
        # / CSS / JSON fetches plus champion/item PNGs) churns dozens of ephemeral
        # ports into TIME_WAIT. Across ~274 pages that is thousands of sockets
        # stuck in TIME_WAIT (~120 s on Windows), exhausting the ~16k Windows
        # dynamic-port pool partway through the suite; a fresh page's fetches then
        # stall and time out before its render lands (the non-deterministic
        # 5/10/27-failure local flake). Keep-alive lets each context reuse one
        # persistent connection (~274 sockets total). Linux does NOT have this
        # flake (larger ephemeral range + TIME_WAIT recycling), so it stays on
        # HTTP/1.0: on the Linux CI runner keep-alive instead STALLS the render
        # tests - the gitignored ddragon image mirror is absent so champion/item
        # PNGs 404, and a 404 send_error on a persistent connection raises
        # BrokenPipe and wedges the small keep-alive connection pool, leaving
        # panels half-rendered (spike_markers / ds_relscore / overlay_combat /
        # header_single_row / player_gpi timed out, CI run 28159713805). The flake
        # is Windows-only, so the fix is too; CI keeps the proven HTTP/1.0 path.
        protocol_version = "HTTP/1.1" if sys.platform == "win32" else "HTTP/1.0"

        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(WEB_DIR), **kwargs)

        def log_message(self, *_):  # silence access log during tests
            pass

        def do_POST(self):  # noqa: N802
            # Consume body to keep connection clean, return empty JSON.
            length = int(self.headers.get("Content-Length", 0))
            if length:
                self.rfile.read(length)
            self._send_json({})

        def do_GET(self):  # noqa: N802
            p = self.path.split("?")[0]
            if p == "/api/state-stream":
                self._send_sse()
            elif p == "/api/state":
                self._send_json(store["data"])
            elif p == "/api/health/all":
                # S144-U-840: the rollup shape, not the /api/health one.
                self._send_json(HEALTH_ALL_ROLLUP)
            elif p == "/api/health":
                mode = store["data"].get("mode_key", "client")
                self._send_json({
                    "alive": True, "pid": 9999, "mode": mode,
                    "has_game": mode != "client",
                    "aram_mode": mode == "aram",
                    "arena_mode": mode == "arena",
                    "brawl_mode": mode == "brawl",
                    "tft_mode": mode == "tft",
                    "last_reload_ok": True,
                })
            elif p == "/api/personal-build":
                self._send_json(_PERSONAL_BUILD_FIXTURE)
            elif p == "/api/cs-archetype-pick":
                self._send_json(_ARCHETYPE_PICK_FIXTURE)
            elif p == "/api/draft-elo":
                # Opt-in stub (see DRAFT_ELO_BAD_BAND). Unset -> the not-ok
                # answer the generic /api/ fallthrough used to give, so the
                # chip renders its empty state exactly as before.
                self._send_json(
                    store.get("draft_elo") or {"ok": False, "error": "no fixture"}
                )
            elif p.startswith("/api/"):
                self._send_json({})
            elif _is_missing_icon(p):
                self._send_icon_stand_in()
            else:
                super().do_GET()

        def _send_icon_stand_in(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(_ICON_STAND_IN)))
            self.end_headers()
            try:
                self.wfile.write(_ICON_STAND_IN)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def _send_json(self, obj: object) -> None:
            body = json.dumps(obj).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def _send_sse(self) -> None:
            """Stream a StateResponse SSE event so panels render immediately.

            main.js setupStateStream() expects raw StateResponse JSON
            (mode_key + coach), NOT the WS envelope format (type/mode/payload).
            Send one event with the full fixture dict, then hold the connection
            open so EventSource treats it as a live stream rather than a
            buffered one-shot response.

            The hold is a bounded 15 s wait (the long-proven behavior). Two
            earlier iterations tried to release the held thread promptly - a
            generation-gated close and a heartbeat-disconnect close - and BOTH
            raced the page render on the Linux CI runner (the stream closed or
            churned mid-render and 4-5 render tests timed out). So nothing
            releases it mid-session: the wait ends early ONLY when
            `_MockServer.stop()` sets `closing` at session teardown, after every
            page is done (RM-1023: a plain sleep left one handler thread per
            page alive after the session).
            """
            event_data = json.dumps(store["data"])
            body = f"data: {event_data}\n\n".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            # SSE is an unbounded stream (no Content-Length) so it cannot be a
            # reusable keep-alive connection - mark it close. This matters only on
            # the Windows HTTP/1.1 keep-alive path (it stops the server trying to
            # reuse a streaming socket); on the HTTP/1.0 default it is a harmless
            # no-op (HTTP/1.0 closes after every response anyway).
            self.send_header("Connection", "close")
            self.close_connection = True
            self.end_headers()
            try:
                self.wfile.write(body)
                self.wfile.flush()
                # Hold open so the browser's EventSource processes the event as a
                # stream rather than a buffered one-shot response.
                closing.wait(15)
            except (BrokenPipeError, ConnectionResetError):
                pass

    return _Handler


def _cancel_blocked_io(sock: socket.socket) -> None:
    """Cancel I/O another thread has pending on `sock` (Windows only;
    elsewhere `shutdown()` already wakes a blocked recv)."""
    if sys.platform != "win32":
        return
    import ctypes
    cancel = ctypes.WinDLL("kernel32").CancelIoEx
    cancel.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    cancel.restype = ctypes.c_int
    try:
        cancel(ctypes.c_void_p(sock.fileno()), None)
    except (OSError, ValueError):
        pass  # already closed: nothing is pending on it


class _TrackedHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer that remembers its handler threads.

    Its handler threads are daemons, and socketserver only tracks
    non-daemon threads for `server_close()` to join, so without this list
    `stop()` has nothing to join (RM-1023).

    It also remembers each accepted connection until its handler closes
    it, so `stop()` can end the ones still open: a handler parked on an
    idle keep-alive connection has no read timeout and would otherwise
    outlive `stop()` (RM-1025).
    """

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.handler_threads: list[threading.Thread] = []
        self._threads_lock = threading.Lock()
        self._open_requests: set[socket.socket] = set()
        self._ending = False

    def process_request(self, request, client_address) -> None:
        t = threading.Thread(target=self.process_request_thread,
                             args=(request, client_address), daemon=True)
        with self._threads_lock:
            self.handler_threads = [
                h for h in self.handler_threads if h.is_alive()]
            self.handler_threads.append(t)
            self._open_requests.add(request)
        t.start()

    def shutdown_request(self, request) -> None:
        # Forget the connection BEFORE it is closed, under the lock, so
        # end_open_requests() never touches a closed (reusable) socket.
        with self._threads_lock:
            self._open_requests.discard(request)
        super().shutdown_request(request)

    def end_open_requests(self) -> None:
        """Shut down every accepted connection still open, so a handler
        blocked reading its next request returns.

        On Windows `shutdown()` alone does NOT wake a recv another thread
        is blocked in (measured: a parked handler stayed alive until the
        peer closed). Cancelling the pending I/O after the shutdown does:
        the retried recv then fails with WSAESHUTDOWN (40/40 measured).
        The handle stays open, so no other socket can reuse it; the
        handler closes it as usual."""
        with self._threads_lock:
            self._ending = True
            for request in self._open_requests:
                try:
                    request.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass  # the peer already went away
                _cancel_blocked_io(request)

    def handle_error(self, request, client_address) -> None:
        # A connection end_open_requests() cut fails its read with an
        # OSError by design; that is not worth a traceback on stderr.
        if self._ending and isinstance(sys.exception(), OSError):
            return
        super().handle_error(request, client_address)


class _MockServer:
    # Budget for joining handler threads at stop(); a released SSE hold and
    # a keep-alive connection stop() shut down both end in well under a
    # second.
    STOP_JOIN_S = 5.0

    def __init__(self) -> None:
        self._store: dict = {"data": {}, "draft_elo": None}
        self._server: _TrackedHTTPServer | None = None
        self._closing = threading.Event()
        # The serve_forever thread, so a test can tell this server's handler
        # threads (it starts them) from another server's (RM-1029).
        self.serve_thread: threading.Thread | None = None
        self.url: str = ""

    def set_fixture(self, name: str) -> None:
        path = FIXTURE_DIR / f"{name}.json"
        self._store["data"] = json.loads(path.read_text(encoding="utf-8"))

    def set_draft_elo(self, payload: dict | None) -> None:
        """Arm (or clear) the /api/draft-elo stub. None restores the not-ok
        answer, which is what every page that does not opt in still sees."""
        self._store["draft_elo"] = payload

    def reset_store(self) -> None:
        """Back to the store a fresh server starts with. In place: the
        request handler holds this very dict (_make_handler)."""
        self._store.clear()
        self._store.update({"data": {}, "draft_elo": None})

    def start(self) -> None:
        handler_cls = _make_handler(self._store, self._closing)
        self._server = _TrackedHTTPServer(("127.0.0.1", 0), handler_cls)
        port = self._server.server_address[1]
        self.url = f"http://127.0.0.1:{port}"
        t = threading.Thread(target=self._server.serve_forever, daemon=True)
        self.serve_thread = t
        t.start()

    def stop(self) -> None:
        """Stop serving, release every held SSE handler, end every idle
        keep-alive connection (RM-1025), join the handler threads and
        close the listening socket (RM-1023). Nothing here runs while
        the session renders, so the HTTP/1.0 / 1.1 split is untouched."""
        if not self._server:
            return
        self._closing.set()
        self._server.shutdown()
        self._server.end_open_requests()
        self._server.server_close()
        deadline = time.monotonic() + self.STOP_JOIN_S
        with self._server._threads_lock:
            threads = list(self._server.handler_threads)
        for t in threads:
            t.join(max(0.0, deadline - time.monotonic()))


_LIVE_MOCK_SERVERS: list = []


@pytest.fixture(scope="session")
def mock_server():
    srv = _MockServer()
    srv.start()
    _LIVE_MOCK_SERVERS.append(srv)
    try:
        yield srv
    finally:
        _LIVE_MOCK_SERVERS.remove(srv)
        srv.stop()


def reset_mock_stores() -> None:
    for srv in _LIVE_MOCK_SERVERS:
        srv.reset_store()


# RM-2132: the session-scoped mock server's store outlived the module that
# set it. test_overlay_tft_view._open leaves a live TFT state behind, and a
# later module that navigates without setting the store rendered that state
# instead of its own (s180: the pgr last-match tabs stayed hidden; fixed then
# only in its two victims, 953bdb8549). Every module now starts from the
# store a fresh server has - exactly what it sees when its file runs alone -
# so no module can read another's state, whatever order xdist deals them in.
# Module scope, not function: several modules set the store once in a
# module-scoped fixture for all their tests, and an autouse fixture is set up
# before the other fixtures of its scope. It does not request mock_server, so
# a module without a browser test never starts the server.
@pytest.fixture(scope="module", autouse=True)
def _mock_store_starts_clean():
    reset_mock_stores()


_WS_STUB = """
// Prevent the dashboard's WebSocket from connecting to the real supervisor
// (:8891) during snapshot tests.  The WS would deliver live game state from
// the host machine and override the fixture, causing non-deterministic
// body[data-mode] and flaky is_visible() failures.
// Stub fires onclose immediately so the reconnect loop backs off without
// ever sending a message.
//
// The browser logs only the first 250 resources of a page, and the dashboard
// now loads about that many, so a later fetch was missing from the log a test
// counts fetches in (getEntriesByType('resource')). Room for all of them.
performance.setResourceTimingBufferSize(2000);
(function () {
    const _Orig = window.WebSocket;
    window.WebSocket = function FakeWS(url) {
        this.readyState = 0; // CONNECTING
        this.onopen    = null;
        this.onclose   = null;
        this.onerror   = null;
        this.onmessage = null;
        const self = this;
        setTimeout(function () {
            self.readyState = 3; // CLOSED
            if (self.onclose) self.onclose({ code: 1006, reason: "stubbed" });
        }, 20);
    };
    window.WebSocket.prototype.send  = function () {};
    window.WebSocket.prototype.close = function () {};
    // Expose CLOSING/CLOSED constants so main.js guard checks work.
    window.WebSocket.CONNECTING = 0;
    window.WebSocket.OPEN       = 1;
    window.WebSocket.CLOSING    = 2;
    window.WebSocket.CLOSED     = 3;
})();
"""

# RM-2228 / RM-2229: the live champ-select loop re-renders on its own clock
# (every rc:champion-tags-ready / rc:lol-descriptions-ready / fetch landing
# calls _csvScheduleRender, web/js/panels/champ_select.js), and a render
# replaces the card innerHTML or hides a card whose cached payload is gone. A
# test that paints a card by hand and reads it in a LATER call, or that holds
# an element handle across a Playwright wait, loses to that re-render on a
# slow shard (hosted CI shard 5 and 6, runs 50428306504 / 50463537810) while
# it passes on a quiet dev box. This starts the same re-render at a fixed
# rate so a test can prove it survives the race instead of hoping to win it.
LIVE_RERENDER_CHURN_JS = """(period) => {
  if (window.__rcChurn) clearInterval(window.__rcChurn);
  window.__rcChurn = setInterval(() => document.dispatchEvent(
    new CustomEvent('rc:champion-tags-ready')), period);
}"""

STOP_LIVE_RERENDER_CHURN_JS = """() => {
  if (window.__rcChurn) clearInterval(window.__rcChurn);
  window.__rcChurn = 0;
}"""


def element_screenshot(page, selector, path):
    """Screenshot the element `selector` matches NOW, holding no element handle.

    Locator.screenshot resolves the element once, then waits for it to be
    stable (two equal frames); a live re-render that replaces the element in
    that window raises "Element is not attached to the DOM" (RM-2229), and a
    retry loses the same race again while the re-render keeps going (measured:
    five re-queries all failed under a 20 ms re-render). One evaluate scrolls
    the element in and reads its box, and the shot clips the page to that box,
    so no handle outlives the call and a replaced element is shot as the
    replacement.
    """
    box = page.evaluate(
        """(sel) => {
          const el = document.querySelector(sel);
          el.scrollIntoView({block: 'center', inline: 'center'});
          const r = el.getBoundingClientRect();
          return {x: r.x, y: r.y, width: r.width, height: r.height};
        }""", selector)
    page.screenshot(path=str(path), clip=box)


# RM-1974c: Playwright's sync API keeps its own event loop as the main
# thread's asyncio running-loop marker between calls
# (playwright/_impl/_sync_base.py:114 re-sets it after every call) and needs it
# there: on Python 3.14 each task step on that loop checks the marker, so with
# it cleared or swapped the next sync call never completes and the worker waits
# on the driver pipe until --timeout kills it. pw_browser records the loop; the
# setup hook below (RM-2030) turns a marker that an earlier test in this worker
# changed into an immediate, named failure of the next browser test instead of
# a hang (with --max-worker-restart=0 one hang ends the whole run). It puts
# Playwright's own loop back first - the same write _sync_base.py:114 makes
# after every call - because without that the session teardown's b.close()
# still hangs (measured: 9 fast errors, then a hang at teardown). This is the
# one marker write tests/test_asyncio_isolation_guard.py allows.
_PW_SESSION: dict = {"loop": None, "impl": None}


# RM-2132: on Python 3.14, asyncio.wait() records the calling task in each
# awaited future's `_asyncio_awaited_by` set and discards it only from the
# futures that COMPLETE while it waits (Lib/asyncio/tasks.py `_wait`: the
# discard sits in `_on_completion`; the `finally` removes the done callback
# but never the awaited-by entry). A future that stays pending for the whole
# session therefore keeps every finished waiter. Playwright 1.59 waited every
# API call on {transport.on_error_future, reply} (`inner_send`), and each
# waiting Task carried `__pw_stack__`, the inspect.stack(0) of the whole
# Python stack with every frame's locals. Measured: 854 finished Tasks and 48k
# FrameInfo held after 6 snapshot modules; per-worker RSS grew without bound
# across the session browser's life. Python 3.12 (the CI runner) has no
# awaited-by tracking, which is why only local runs grew.
#
# Playwright 1.66 restructured that path (a call now waits through
# playwright/_impl/channel_owner.py `_wrap_api_call` -> isomorphic/
# manual_promise.py `LongStandingScope._race`, whose waiter futures are
# per-call; `__pw_stack__` is gone; the transport is no longer reachable from
# the Browser's impl, so the old `impl._connection._transport` read found
# nothing and the count read a vacuous 0). The sink is therefore NOT named any
# more: the measurement is internals-free. A "sink" is any still-pending
# Future of the session loop, and a "finished waiter" is a done task in its
# `_asyncio_awaited_by` set, found by walking the live objects. Whatever
# future a Playwright release (or this test process) leaves as the sink, it is
# seen, and the release hooks below drop what it holds.
def pending_futures(loop) -> list:
    """Every still-pending Future (Tasks included) of `loop`, found by walking
    gc's objects: Future and Task are C types that gc tracks."""
    if loop is None:
        return []
    found = []
    for obj in gc.get_objects():
        if not isinstance(obj, asyncio.Future) or obj.done():
            continue
        try:
            if obj.get_loop() is loop:
                found.append(obj)
        except RuntimeError:
            continue
    return found


def _finished_waiters_of(fut) -> list:
    return [t for t in (fut._asyncio_awaited_by or ()) if t.done()]


def finished_waiters_by_sink(loop) -> dict:
    """{pending Future of `loop`: [finished tasks it still lists as waiters]}.

    Empty on an interpreter without awaited-by tracking, and for a None loop."""
    if not hasattr(asyncio.Future, "_asyncio_awaited_by"):
        return {}
    found: dict = {}
    for fut in pending_futures(loop):
        done = _finished_waiters_of(fut)
        if done:
            found[fut] = done
    return found


def release_finished_waiters(loop, sinks=None) -> int:
    """Drop every FINISHED task from the awaited-by set of each pending future
    of `loop` (the bookkeeping asyncio.wait forgot); returns how many. A
    pending task is never touched, and the set is introspection-only
    bookkeeping, so Playwright's own behaviour is unchanged. `sinks` limits
    the pass to those futures (no walk of the live objects)."""
    discard = getattr(asyncio.futures, "future_discard_from_awaited_by", None)
    if discard is None:
        return 0
    if sinks is None:
        sinks = pending_futures(loop)
    released = 0
    for fut in list(sinks):
        if fut.done():
            continue
        done = _finished_waiters_of(fut)
        for t in done:
            discard(fut, t)
        released += len(done)
    return released


def pw_finished_waiters() -> int:
    """How many FINISHED tasks the session browser's loop still lists as
    waiting on a pending future (0 when there is no session browser, or on an
    interpreter without awaited-by tracking). Always a full walk: this is the
    measurement, not the hook."""
    found = finished_waiters_by_sink(_PW_SESSION.get("loop"))
    return sum(len(v) for v in found.values())


# The release never walks: a walk once per test file cost about 3 s each on a
# worker of several GB (s202: about 75 percent of worker time). Every entry of
# an awaited-by set that asyncio's Python code makes (wait, gather, shield,
# TaskGroup, staggered) goes through `futures.future_add_to_awaited_by`, looked
# up on the module at each call, so recording its first argument names every
# possible sink as it becomes one, however and whenever it was created. (A
# plain `await fut` is recorded by the C task step, which also discards it when
# the task wakes, so it cannot leave a finished waiter.) The walk stays the
# independent measurement in pw_finished_waiters().
_PW_SINKS: "weakref.WeakSet" = weakref.WeakSet()


@contextlib.contextmanager
def _record_awaited_futures():
    """While open, every future this thread adds a waiter to is in _PW_SINKS
    (weakly). Playwright's sync API runs its loop on the calling thread.

    Only the outermost recorder empties the set: a nested one shares it with
    the session's, whose pending sinks must stay known to the release."""
    original = getattr(asyncio.futures, "future_add_to_awaited_by", None)
    if original is None:  # no awaited-by tracking: nothing can be held
        yield
        return
    thread = threading.get_ident()
    nested = getattr(original, "rc_recorder", False)

    def recording(fut, waiter, /):
        original(fut, waiter)
        if isinstance(fut, asyncio.Future) and threading.get_ident() == thread:
            _PW_SINKS.add(fut)

    recording.rc_recorder = True
    asyncio.futures.future_add_to_awaited_by = recording
    try:
        yield
    finally:
        asyncio.futures.future_add_to_awaited_by = original
        if not nested:
            _PW_SINKS.clear()


def pw_release_finished_waiters() -> int:
    """release_finished_waiters() for the session browser's loop, from the
    recorded futures only (no walk of the live objects)."""
    loop = _PW_SESSION.get("loop")
    if loop is None:
        return 0
    for fut in list(_PW_SINKS):
        if fut.done() or fut.get_loop() is not loop:
            _PW_SINKS.discard(fut)
    return release_finished_waiters(loop, _PW_SINKS)


# RM-2132: release after every setup (a module-scoped fixture or the session
# browser's own launch makes calls there) and after every teardown, so the
# finished Tasks of one test never outlive it.
# The scope is this folder, the only user of the session browser, and the
# FUNCTION NAMES are what keeps it so: for an item elsewhere pytest drops this
# conftest's hooks only where `hasattr(conftest, <hook name>)` holds (pluggy
# subset_hook_caller). A hook registered by `specname` under another name is
# not dropped and runs for every file of the worker, as the teardown one did
# until s202. The setup hook can use `specname` (a second def of that name
# would replace the RM-2030 marker check) only because that check carries the
# plain name. Pinned by test_pw_waiter_release_no_heap_walk_rm2132.py.
@pytest.hookimpl(hookwrapper=True, specname="pytest_runtest_setup")
def pytest_runtest_setup_rm2132_release(item):
    yield
    pw_release_finished_waiters()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_teardown(item, nextitem):
    yield
    pw_release_finished_waiters()


def pw_loop_marker_problem(current, expected) -> str | None:
    """None when Playwright's next sync call can complete, else why not.

    `current` is the main thread's running-loop marker, `expected` the loop
    pw_browser recorded (None before the session browser starts)."""
    if expected is None or current is expected:
        return None
    return (
        f"asyncio's main-thread running-loop marker is {current!r}, not the "
        f"session browser's loop {expected!r}: a test that ran earlier in this "
        "worker changed it, and Playwright's next sync call would hang until "
        "--timeout (RM-1974c). Find that test; drive its coroutine with "
        "tests._asyncio_isolation.run_coro instead of touching the marker.")


def pw_loop_marker_restore_or_fail() -> None:
    problem = pw_loop_marker_problem(
        asyncio.events._get_running_loop(), _PW_SESSION["loop"])
    if problem:
        # Restore before failing, so the rest of this worker's browser tests
        # and the session teardown run; this test still reports the change.
        asyncio.events._set_running_loop(_PW_SESSION["loop"])
        pytest.fail(problem, pytrace=False)


# RM-2030: the check was a function-scoped autouse fixture, and pytest sets up
# module- (and wider-) scoped fixtures first, so a module-scoped fixture that
# takes pw_browser (e.g. test_build_insights_chart_tabs_narrow.py `tab_at`)
# made its Playwright calls before it and still hung to --timeout. A tryfirst
# setup hook runs before ANY fixture of the item. `fixturenames` is the item's
# whole closure, so a browser reached through another fixture counts.
@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item):
    if "pw_browser" in getattr(item, "fixturenames", ()):
        pw_loop_marker_restore_or_fail()


@pytest.fixture(scope="session")
def pw_browser():
    if sync_playwright is None:
        # Only that one job may go without: anywhere else a missing playwright must
        # stay loud, not turn every browser test here into a green skip.
        if os.environ.get("GITHUB_JOB") != "md-guards":
            raise RuntimeError("playwright is not installed")
        pytest.skip("playwright is not installed in the docs-guards job")
    with _record_awaited_futures(), sync_playwright() as pw:
        b = pw.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        _PW_SESSION["loop"] = asyncio.events._get_running_loop()
        _PW_SESSION["impl"] = b._impl_obj
        try:
            # RM-1080: every context from this browser takes the Lato webfont
            # from the local stub, never Google Fonts (_webfont_stub.py).
            yield OfflineWebfontBrowser(b)
            b.close()
        finally:
            _PW_SESSION["loop"] = None
            _PW_SESSION["impl"] = None
