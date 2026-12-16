# arch: RM-641 recording sidecar summary + allow-listed video stream with HTTP Range | section=dashboard | frozen=no
"""RM-641 (directive X-41, ADR-016 "Serving") - local match recordings on :8888.

GET /api/recordings/<id>
    Summary of the RM-637 sidecar ``data/recordings/<gameId>.json`` for the
    S5 Replay video lane: game_time_offset_s, bookmarks, death_count, status,
    owner, has_video, video_url. NEVER the file path.

GET /api/recordings/<id>/video
    The recording itself, with HTTP Range (200 full, 206 partial, 416
    unsatisfiable).

<id> is either the recorder's own sidecar name (the Live Client gameId,
core/obs_recorder.py _safe_match_id) or a Match-V5 id as the Replay view
uses it ("NA1_<gameId>"); the platform prefix is dropped to find the sidecar.

Binding rules (ADR-016 "Serving"; the dashboard is loopback-only since the
2026-12-08 operator order, but recordings carry other players' voices, so the
rules stay as defence in depth):
  * A file is served ONLY when a sidecar names it (``obs_output_path``, which
    the recorder writes for RC-owned recordings only) AND that sidecar says
    ``owner == "rc"`` - the route holds the recorder's rule itself rather than
    trusting every sidecar to obey it. The client never sends a path, so a
    path that no sidecar names is unreachable by construction. No folder
    glob, no "recordings folder" is assumed.
  * The named path must be absolute, a regular file with a video extension,
    name no NTFS alternate data stream (no ":" past the drive), contain NO
    symlink or junction anywhere in its chain, and resolve by
    os.path.realpath to itself (which also catches mount points and any other
    reparse point). The sidecar file itself must not be a link and is read
    only up to MAX_SIDECAR_BYTES.
  * The opened handle must be the file the checks saw (os.path.samestat
    against the check-time stat) and still a regular file, so a swap between
    the check and the open is refused rather than streamed.
  * The summary carries scalars only: a list or object where a scalar field
    belongs reads as null, so no nested sidecar value reaches the reply.
  * Behind the existing auth: the RC_DASH_TOKEN / X-RC-Token gate of
    dashboard/_handler.py (inert while the env var is unset, exactly as for
    the control endpoints).

Behaviour observed in external reference E; re-implemented clean-room.
"""
from __future__ import annotations

import hmac
import json
import logging
import math
import os
import re
import stat
import sys

from dashboard._context import APP_DIR as _APP_DIR
from dashboard._dispatch import prefix

log = logging.getLogger("rc.web_dashboard")

RECORDINGS_DIR = _APP_DIR / "data" / "recordings"

_PREFIX = "/api/recordings/"
# Same character class as core/obs_recorder.py _SAFE_ID, bounded like it.
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_PLATFORM_RE = re.compile(r"^[A-Za-z]{2,5}[0-9]?_([0-9]+)$")

_VIDEO_TYPES = {".mp4": "video/mp4", ".m4v": "video/mp4",
                ".webm": "video/webm", ".mkv": "video/x-matroska",
                ".mov": "video/quicktime"}

# Our own: 256 KiB per write keeps a 6 GB file streaming without holding more
# than one buffer per request in memory.
_CHUNK = 256 * 1024

# s144 true-audit F3: the longest one socket write may block. This handler
# carries no class-level timeout (dashboard/_handler.py _read_body_deadlined
# says why), so a client that stops reading - a paused <video>, a dead tab -
# used to hold its thread and the open recording forever. A <video> element
# re-requests with Range when it resumes, so dropping a stalled one is safe.
_WRITE_STALL_S = 60.0

UNSATISFIABLE = "unsatisfiable"

# s144 second true-audit G5: a sidecar is a few KB (one bookmark per event);
# anything past this is not one the recorder wrote, and is not parsed.
MAX_SIDECAR_BYTES = 4 * 1024 * 1024

# re.ASCII: a str-pattern \d also matches non-ASCII decimal digits (and int()
# accepts them); the Range grammar is ASCII.
_BYTES_RE = re.compile(r"^\s*bytes\s*=\s*(.*)$", re.IGNORECASE | re.ASCII)
_SPEC_RE = re.compile(r"^\s*(\d*)\s*-\s*(\d*)\s*$", re.ASCII)
# s144 true-audit F1: int() refuses a digit run past sys.int_info's str limit
# (4300) with ValueError, which surfaced as a 500. 18 significant digits is
# beyond any file size, so a longer value is "past the end" without parsing.
_MAX_DIGITS = 18


def _digits_key(d: str) -> tuple[int, str]:
    """Order two ASCII digit runs by value without converting them."""
    t = d.lstrip("0") or "0"
    return (len(t), t)


def _dec(d: str) -> int | None:
    """The value of an ASCII digit run, or None when it exceeds any size."""
    t = d.lstrip("0") or "0"
    return int(t) if len(t) <= _MAX_DIGITS else None


def parse_range(header, size: int):
    """Parse a Range header against a file of ``size`` bytes.

    Returns None (serve the full body: no header, a unit we do not support, a
    syntactically invalid spec, or a multi-range we choose not to serve - RFC
    9110 lets a server ignore Range), UNSATISFIABLE (answer 416), or an
    inclusive (start, end) pair clamped to the file.
    """
    if not header or not isinstance(header, str):
        return None
    m = _BYTES_RE.match(header)
    if not m:
        return None
    spec = m.group(1)
    if "," in spec:
        return None
    s = _SPEC_RE.match(spec)
    if not s:
        return None
    a, b = s.group(1), s.group(2)
    if a == "" and b == "":
        return None
    if a == "":
        n = _dec(b)
        if n == 0 or size <= 0:
            return UNSATISFIABLE
        if n is None or n >= size:
            return (0, size - 1)
        return (size - n, size - 1)
    if b != "" and _digits_key(b) < _digits_key(a):
        return None
    start = _dec(a)
    if start is None or start >= size:
        return UNSATISFIABLE
    end = _dec(b) if b != "" else None
    if end is None or end >= size:
        end = size - 1
    return (start, end)


def _sidecar_name(raw_id: str):
    if not _ID_RE.match(raw_id or ""):
        return None
    m = _PLATFORM_RE.match(raw_id)
    return m.group(1) if m else raw_id


def _is_link(p: str) -> bool:
    if os.path.islink(p):
        return True
    isj = getattr(os.path, "isjunction", None)
    return bool(isj and isj(p))


def _long_path(p: str) -> str:
    """Expand 8.3 short names on Windows (GetLongPathNameW does not follow
    reparse points), so a short-name spelling is not mistaken for a link."""
    if sys.platform != "win32":
        return p
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(32768)
        n = ctypes.windll.kernel32.GetLongPathNameW(p, buf, len(buf))
        return buf.value if 0 < n < len(buf) else p
    except Exception:  # noqa: BLE001 - fall back to the strict comparison
        return p


def _same(a: str, b: str) -> bool:
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


def resolve_recording_path(raw) -> str | None:
    """The servable real path for a sidecar's ``obs_output_path``, or None."""
    found = _resolve(raw)
    return found[0] if found else None


def _shape_ok(raw: object) -> bool:
    """Say whether ``raw`` is an absolute, stream-free video path string."""
    if not isinstance(raw, str) or not raw or "\x00" in raw:
        return False
    if not os.path.isabs(raw):
        return False
    # G1: "notes.txt:x.mp4" names an alternate data stream of notes.txt. Its
    # extension reads as .mp4 and realpath / stat accept it, so a colon past
    # the drive is refused outright (no real recording path carries one).
    if ":" in os.path.splitdrive(raw)[1]:
        return False
    return os.path.splitext(raw)[1].lower() in _VIDEO_TYPES


def _resolve(raw: object) -> tuple[str, os.stat_result] | None:
    """Return (real path, its check-time lstat) when servable, else None."""
    if not _shape_ok(raw):
        return None
    absp = os.path.abspath(raw)
    cur = absp
    while True:
        if _is_link(cur):
            return None
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    real = os.path.realpath(absp)
    if not _same(real, absp) and not _same(real, _long_path(absp)):
        return None
    try:
        st = os.stat(real, follow_symlinks=False)
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode):
        return None
    return real, st


def _servable(data: dict) -> tuple[str, os.stat_result] | None:
    """Return the sidecar's recording when RC owns it and _resolve passes (G4)."""
    if data.get("owner") != "rc":
        return None
    return _resolve(data.get("obs_output_path"))


def load_sidecar(raw_id: str):
    """(status, sidecar-dict-or-None, sidecar_name) for a request id."""
    name = _sidecar_name(raw_id)
    if name is None:
        return 400, None, None
    p = RECORDINGS_DIR / f"{name}.json"
    sp = str(p)
    if not os.path.isfile(sp) or _is_link(sp):
        return 404, None, name
    try:
        with p.open("rb") as fh:
            raw = fh.read(MAX_SIDECAR_BYTES + 1)
        if len(raw) > MAX_SIDECAR_BYTES:
            return 404, None, name
        # G5: json.loads raises RecursionError (not ValueError) on deep
        # nesting; uncaught, it was a 500 from the route's catch-all.
        data = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        return 404, None, name
    if not isinstance(data, dict):
        return 404, None, name
    return 200, data, name


def _auth_ok(h) -> bool:
    token = os.environ.get("RC_DASH_TOKEN", "").strip()
    if not token:
        return True
    got = ""
    try:
        got = (h.headers.get("X-RC-Token") or "").strip()
    except Exception:  # noqa: BLE001
        got = ""
    return hmac.compare_digest(got.encode("utf-8", "surrogatepass"),
                               token.encode("utf-8", "surrogatepass"))


def _strict(v):
    """``v`` with every non-finite float replaced by None (s144 F4).

    json.loads accepts NaN / Infinity in a sidecar and json.dumps would echo
    them, but neither is JSON: the browser's JSON.parse rejects the reply.
    """
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    if isinstance(v, dict):
        return {k: _strict(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_strict(x) for x in v]
    return v


def _json(h, code: int, body: dict) -> None:
    raw = json.dumps(_strict(body), allow_nan=False).encode("utf-8")
    h._send(code, raw, "application/json")


def _scalar(v: object) -> object:
    """Return ``v`` when it is a JSON scalar (finite if a float), else None (G5).

    A nested list / object in a scalar field used to pass straight through:
    deep enough, _strict's recursion over it raised RecursionError (a 500),
    and any value at all - a path included - reached the reply.
    """
    if v is None or isinstance(v, (str, bool, int)):
        return v
    if isinstance(v, float) and math.isfinite(v):
        return v
    return None


def _summary(data: dict, name: str) -> dict:
    servable = _servable(data) is not None
    bms = data.get("bookmarks") if isinstance(data.get("bookmarks"), list) else []
    keep = ("event_id", "name", "game_time", "video_time", "provisional", "own_death")
    return {
        "ok": True,
        "match_id": name,
        "status": _scalar(data.get("status")),
        "owner": _scalar(data.get("owner")),
        "game_time_offset_s": _scalar(data.get("game_time_offset_s")),
        "start_game_time_s": _scalar(data.get("start_game_time_s")),
        "death_count": _scalar(data.get("death_count")),
        "bookmarks": [{k: _scalar(b.get(k)) for k in keep if k in b}
                      for b in bms if isinstance(b, dict)],
        "has_video": servable,
        "video_url": f"{_PREFIX}{name}/video" if servable else None,
    }


class _RefusedError(Exception):
    # The recording cannot be opened; carries the JSON status only.

    def __init__(self, code: int) -> None:
        super().__init__(code)
        self.code = code


# status -> the error the reply names: fixed text, never read off the exception.
_REFUSALS = {404: "no_video", 503: "video_unavailable"}


def _open_checked(real: str, checked: os.stat_result) -> int:
    """Open ``real`` for streaming and return the fd, or raise _RefusedError.

    G2: the path was checked by name and is opened by name again, so the
    handle is held to the identity the check saw - a file swapped in between
    (os.replace onto the name, a link planted on it) is a different file and
    is refused, never streamed. G3: a file that vanished in between is 404
    no_video and a locked one (OBS still writing, a sharing violation) is
    503 video_unavailable, not a generic 500 with a traceback.

    Raises:
        _RefusedError: the file vanished, is locked or is a different file.

    """
    try:
        fd = os.open(real, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    except FileNotFoundError:
        raise _RefusedError(404) from None
    except OSError as exc:
        log.warning("api/recordings: video open failed: %s errno=%s",
                    type(exc).__name__, exc.errno)
        raise _RefusedError(503) from None
    try:
        now = os.fstat(fd)
    except OSError:
        now = None
    if now is None or not stat.S_ISREG(now.st_mode) or not os.path.samestat(now, checked):
        os.close(fd)
        log.warning("api/recordings: video changed between check and open")
        raise _RefusedError(404)
    return fd


def _stream(h, real: str, checked: os.stat_result) -> None:
    ctype = _VIDEO_TYPES[os.path.splitext(real)[1].lower()]
    try:
        fd = _open_checked(real, checked)
    except _RefusedError as r:
        _json(h, r.code, {"ok": False, "error": _REFUSALS[r.code]})
        return
    with open(fd, "rb") as fh:  # takes ownership of fd (closefd)
        size = os.fstat(fh.fileno()).st_size
        rng = parse_range(h.headers.get("Range"), size)
        if rng == UNSATISFIABLE:
            h.send_response(416)
            h.send_header("Content-Range", f"bytes */{size}")
            h.send_header("Content-Length", "0")
            h.send_header("Accept-Ranges", "bytes")
            h.send_header("Cache-Control", "no-store")
            h.end_headers()
            return
        if rng is None:
            start, end, code = 0, size - 1, 200
        else:
            (start, end), code = rng, 206
        length = max(0, end - start + 1)
        h.send_response(code)
        h.send_header("Content-Type", ctype)
        h.send_header("Content-Length", str(length))
        h.send_header("Accept-Ranges", "bytes")
        h.send_header("Cache-Control", "no-store")
        if code == 206:
            h.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        h.end_headers()
        # The status line and headers are on the wire from here on: a failure
        # must end the connection, never reach _serve_recordings' catch-all,
        # whose JSON 500 would land INSIDE the body (s144 F2).
        try:
            left = _copy_body(h, fh, start, length)
        except Exception:  # headers already sent; see above
            log.warning("api/recordings: stream aborted", exc_info=True)
            h.close_connection = True
            return
        if left > 0:
            # Short body (client gone, or the file shrank under its fstat):
            # never let the connection be reused after a Content-Length lie.
            h.close_connection = True


def _copy_body(h, fh, start: int, length: int) -> int:
    """Copy ``length`` bytes from ``start``; return the bytes NOT sent.

    Each write is bounded by _WRITE_STALL_S on the socket when the handler
    has one, and the socket's prior timeout is restored afterwards (s144 F3).
    """
    sock = getattr(h, "connection", None)
    arm = callable(getattr(sock, "settimeout", None))
    prior = None
    if arm:
        try:
            prior = sock.gettimeout()
            sock.settimeout(_WRITE_STALL_S)
        except OSError:
            arm = False
    try:
        fh.seek(start)
        left = length
        while left > 0:
            chunk = fh.read(min(_CHUNK, left))
            if not chunk:
                break
            try:
                h.wfile.write(chunk)
            except OSError:
                # client went away mid-seek (normal for <video>) or stalled
                # past _WRITE_STALL_S (TimeoutError is an OSError)
                return left
            left -= len(chunk)
        return left
    finally:
        if arm:
            try:
                sock.settimeout(prior)
            except OSError:
                pass


def _serve_recordings(h) -> None:
    try:
        rest = h.path.split("?", 1)[0][len(_PREFIX):]
        parts = rest.split("/")
        if len(parts) == 1:
            want_video = False
        elif len(parts) == 2 and parts[1] == "video":
            want_video = True
        else:
            _json(h, 404, {"ok": False, "error": "not_found"})
            return
        if not _auth_ok(h):
            _json(h, 401, {"error": "unauthorized"})
            return
        code, data, name = load_sidecar(parts[0])
        if code != 200:
            err = "bad_id" if code == 400 else "no_recording"
            _json(h, code, {"ok": False, "error": err})
            return
        if not want_video:
            _json(h, 200, _summary(data, name))
            return
        found = _servable(data)
        if found is None:
            _json(h, 404, {"ok": False, "error": "no_video"})
            return
        _stream(h, *found)
    except Exception as exc:  # never leak a path in a reply
        # The traceback goes to the local log only (s144 F5); the reply below
        # stays generic.
        log.warning("api/recordings: %s", type(exc).__name__, exc_info=True)
        try:
            _json(h, 500, {"ok": False, "error": "internal error - see logs"})
        except Exception:  # noqa: BLE001
            pass


GET_ROUTES = [
    (prefix(_PREFIX), _serve_recordings),
]

POST_ROUTES: list = []
