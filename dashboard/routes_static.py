"""Static-asset routes: HTML/css/js, manifest, icons, agent files.

Slice 2C (2026-05-01): handlers carved out of web_dashboard._Handler.
Each route receives the BaseHTTPRequestHandler as its only argument
and uses `h._send(code, body, ctype)` to write the response. Module-
level GET_ROUTES is consumed by `dashboard._dispatch`.

One reply per request (S144-T-3387): each route works out its answer first and
sends it once, outside any try. A send that fails goes to the handler's
`_guarded_dispatch`; it is never logged as a route fault or answered twice.
"""
import logging
from collections.abc import Callable
from pathlib import Path
from urllib.parse import parse_qs

from core.distribution import is_distribution
from dashboard._context import APP_DIR
from dashboard._dispatch import equals, prefix
from dashboard._static import (
    icon_svg_bytes,
    inject_asset_hash,
    inject_distribution_flag,
    legacy_index_html,
    manifest_bytes,
    resolve_safe_icon,
)

log = logging.getLogger("rc.web_dashboard")

# (status, body, content type)
_Answer = tuple[int, bytes, str]

_HTML = "text/html; charset=utf-8"
_NOT_FOUND: _Answer = (404, b"not found", "text/plain")
_ICON_FAILED: _Answer = (500, b"icon_serve_failed", "text/plain")


def _reply(h: object, label: str, failed: _Answer,
           answer: Callable[..., _Answer], *args: object) -> None:
    """Send `answer(*args)` once; a fault in it is logged and sends `failed`."""
    try:
        reply = answer(*args)
    except Exception as exc:  # noqa: BLE001
        log.warning("%s: %s", label, exc)
        reply = failed
    h._send(*reply)


def _target_path(h, prefix_str: str = "") -> str:
    """The request target with its query string cut off, then `prefix_str`.

    The /icons/* and /agent/* handlers used to slice the RAW target, so a
    cache-buster (`?v=3`) became part of the file name and an existing file
    answered 404 (true-audit s144 F1); `_serve_web_asset` already cut it.
    """
    return h.path.split("?", 1)[0][len(prefix_str):]


def _wants_legacy(path: str) -> bool:
    # The `ui` query PARAMETER only. A substring test over the whole target
    # let `/?xui=legacy`, `/?next=ui=legacy` and `/?ui=legacy2` pick the
    # legacy page too (true-audit s144 F4).
    query = path.split("?", 1)[1] if "?" in path else ""
    return "legacy" in parse_qs(query).get("ui", [])


def _new_index(*, distribution: bool) -> bytes:
    # AUDIT 2026-04-28 (proposal 3.1): replace the manual ?v=YYYYMMDDNN
    # cache-bust query with a content hash. Computed once per request from
    # CSS/JS mtimes - same signal /api/ui-version uses, so reload behaviour
    # is consistent. No human has to bump a counter.
    page = inject_asset_hash((APP_DIR / "web" / "index.html").read_bytes())
    # RM-2164: a distributed build (core/distribution.py) hides the
    # power-spike surfaces; the page learns it from this attribute.
    return inject_distribution_flag(page) if distribution else page


def _serve_index(h) -> None:
    # 2026-04-23: serve the new modern UI from web/ by default; keep
    # the legacy inline dashboard reachable at ?ui=legacy in case the
    # new one misbehaves during a live match.
    # The legacy page has a "Power spikes" button and no RM-2164 gate, so a
    # distributed build never serves it: not on request, not as a fallback.
    distribution = is_distribution()
    body = None
    if distribution or not _wants_legacy(h.path):
        try:
            body = _new_index(distribution=distribution)
        except Exception as exc:  # noqa: BLE001
            log.warning("web/index.html serve failed, %s: %s",
                        "no fallback in a distributed build" if distribution
                        else "falling back to legacy", exc)
    if body is None and distribution:
        h._send(500, b"The dashboard page could not be loaded. Reload to try again.",
                "text/plain")
        return
    h._send(200, legacy_index_html() if body is None else body, _HTML)


def _index_matcher(path: str) -> bool:
    return (path in ("/", "/index.html")
            or path.startswith(("/?", "/index.html?")))


_WEB_CTYPES = {
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    # .html so the /mock/ design mockups RENDER in the browser instead of
    # downloading as octet-stream (OQ3 static overlay-widget mockup set).
    ".html": _HTML,
}


def _web_asset(rel: str) -> _Answer:
    # Serve static assets from web/. Defense: reject any ".." segment or
    # null byte, then confirm the resolved path is genuinely under web/.
    # AUDIT 2026-06-12 (P2-W1-dash-A): a backslash ".." (e.g.
    # /css/..\..\web_dashboard.py) escaped the old "/"-split ".." filter
    # AND satisfied the str.startswith(web_root) check (a sibling path
    # like web_dashboard.py string-prefix-matches ".../web"), leaking
    # source files to non-browser clients. Fix: normalize backslashes in
    # the ".." filter and replace the prefix check with Path.relative_to,
    # which also rejects absolute-path injection. Browsers normalize "\"
    # to "/" so this is non-browser-client hardening (defense in depth).
    if "\x00" in rel or ".." in rel.replace("\\", "/").split("/"):
        return 400, b'{"error":"bad path"}', "application/json"
    missing = (404, b'{"error":"not found"}', "application/json")
    web_root = (APP_DIR / "web").resolve()
    abs_path = (web_root / rel).resolve()
    try:
        abs_path.relative_to(web_root)
    except ValueError:
        return missing
    if not abs_path.is_file():
        return missing
    ctype = _WEB_CTYPES.get(abs_path.suffix.lower(), "application/octet-stream")
    return 200, abs_path.read_bytes(), ctype


def _serve_web_asset(h) -> None:
    rel = _target_path(h).lstrip("/")
    _reply(h, f"static serve {rel}",
           (500, b'{"error":"static_serve_failed"}', "application/json"),
           _web_asset, rel)


def _serve_manifest(h) -> None:
    h._send(200, manifest_bytes(), "application/manifest+json")


def _serve_icon(h) -> None:
    h._send(200, icon_svg_bytes(), "image/svg+xml")


def _icon(root: Path, rel: str) -> _Answer:
    path = resolve_safe_icon(root, rel)
    if path is None:
        return _NOT_FOUND
    return 200, path.read_bytes(), "image/png"


def _make_icon_handler(subdir: str) -> Callable[[object], None]:
    """Build a handler that serves PNGs from data/icons/<subdir>/."""
    root = APP_DIR / "data" / "icons" / subdir

    def _handler(h: object) -> None:
        _reply(h, f"icons/{subdir}", _ICON_FAILED,
               _icon, root, _target_path(h, f"/icons/{subdir}/"))
    return _handler


# /icons/items/* lives under data/icons/aram_items/ (legacy name) - see
# the slug-naming convention in web/legacy_index.html itemSlug.
def _serve_icon_items_route(h) -> None:
    _reply(h, "icons/items", _ICON_FAILED, _icon,
           APP_DIR / "data" / "icons" / "aram_items",
           _target_path(h, "/icons/items/"))


_AGENT_ALLOWED = {
    "screen_agent.py", "liveclient_relay.py",
    "lcu_agent.py",
    "hotkey_listener.py",
    "rc_rootCA.pem",
    "diagnose.md",
    "caveman.md",
    "phase_watcher.py",
    "phase_watcher_install.ps1",
}


# Bounded read for an agent file - same defensive pattern as the MCP
# `tool_read_file` fix from cycle 2. The largest allowlisted file is under
# 100 KB (a test pins every one under the cap). A file OVER the cap is
# refused, never served truncated: the old `read(cap)` answered 200 with the
# first 4 MiB, a broken script presented as a whole one (true-audit s144 F3).
_AGENT_FILE_CAP = 1 << 22


_AGENT_CTYPES = {
    ".md": "text/markdown; charset=utf-8",
    ".pem": "application/x-pem-file",
    ".ps1": "text/plain; charset=utf-8",
    ".py": "text/x-python; charset=utf-8",
}


def _agent_file(name: str) -> _Answer:
    # Strict allowlist: only files in tools/, no path traversal.
    if name not in _AGENT_ALLOWED:
        return _NOT_FOUND
    path = APP_DIR / "tools" / name
    try:
        with path.open("rb") as _f:
            body = _f.read(_AGENT_FILE_CAP + 1)
    except FileNotFoundError:
        # Allowlisted but absent on this host (rc_rootCA.pem is gitignored,
        # so a fresh clone or a worktree has none): a plain 404, not a 500
        # plus a WARNING line any client could farm (true-audit s144 F2).
        return _NOT_FOUND
    if len(body) > _AGENT_FILE_CAP:
        log.warning("agent serve %s: over the %d-byte cap, refused",
                    name, _AGENT_FILE_CAP)
        return 500, b"agent_file_too_large", "text/plain"
    return 200, body, _AGENT_CTYPES[path.suffix]


def _serve_agent_file(h) -> None:
    # Serve agent files (e.g. screen_agent.py) for Legion agent deploy.
    name = _target_path(h, "/agent/")
    _reply(h, f"agent serve {name}", (500, b"agent_read_failed", "text/plain"),
           _agent_file, name)


# -- route table ------------------------------------------------------

GET_ROUTES = [
    (_index_matcher,                            _serve_index),
    (prefix("/css/"),                           _serve_web_asset),
    (prefix("/js/"),                            _serve_web_asset),
    (prefix("/data/"),                          _serve_web_asset),
    # /mock/ serves the web/mock/ static design mockups (OQ3 objective-gauge
    # overlay-widget variant set). Same _serve_web_asset guard (".." + null-byte
    # + relative_to containment); .html renders as text/html (ctype map above).
    (prefix("/mock/"),                          _serve_web_asset),
    # /ops.html - the between-game ops panels (ADDENDUM A concepts 3/4/5).
    # Deliberately its own page rather than cards on index.html: that view is
    # the in-game surface, and these are read between games.
    (equals("/ops.html"),                       _serve_web_asset),
    (equals("/manifest.json"),                  _serve_manifest),
    (equals("/icon.svg"),                       _serve_icon),
    (prefix("/icons/champions/"),               _make_icon_handler("champions")),
    (prefix("/icons/maps/"),                    _make_icon_handler("maps")),
    (prefix("/icons/spells/"),                  _make_icon_handler("spells")),
    (prefix("/icons/runes/"),                   _make_icon_handler("runes")),
    (prefix("/icons/items/"),                   _serve_icon_items_route),
    (prefix("/icons/positions/"),               _serve_web_asset),
    (prefix("/icons/lobby/"),                   _serve_web_asset),
    (prefix("/agent/"),                         _serve_agent_file),
]

POST_ROUTES: list = []
