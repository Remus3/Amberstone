"""GET /api/aram-balance - per-champion ARAM balance modifiers.

Surfaces the seven Riot ARAM modifiers RC already loads into the DS
snapshot but never displays:

  aramDamageDealt / aramDamageTaken / aramHealing / aramShielding /
  aramTenacity / aramAttackSpeed   (MULTIPLIERS, neutral = 1.0)
  aramAbilityHaste                 (ADDITIVE FLAT, neutral = 0)

Only NON-NEUTRAL fields are emitted per champion; fully-neutral champs
are omitted entirely (see core.aram_balance_context.balance_grid_map).
The consumer is web/js/panels/aram_balance.js.

Replies (true-audit s144 S144-T-755,
tests/test_routes_aram_balance_true_audit_s144.py):

  200 {"ok": true, "patch": "16.22.1", "champions": {"Aatrox":
       {"aramDamageDealt": 1.05}, ...}}
      ``patch`` is data/daemon_slayer/current.txt read BOM-tolerant and
      kept only when it is a canonical ASCII patch (``16.22`` or
      ``16.22.1``); anything else (several lines, a path, markup,
      non-ASCII digits, an oversized file) is "" and the grid is still
      served.
  503 {"ok": false, "error": "aram-balance unavailable - see logs"}
      The grid is EMPTY. core.aram_balance_context degrades to an empty
      map on any read failure, and the panel renders a champion missing
      from a resolved map as the positive claim "no ARAM changes", so an
      empty grid is answered as unavailable (the panel shows its failure
      state and retries) rather than as "nothing changed". Every live
      patch carries non-neutral champions (132 on 16.22.1).
      core.aram_balance_context retries a failed load after a short
      backoff, so the 503 heals without an RC restart; the warning here
      is logged once per empty streak.
  500 {"ok": false, "error": "aram-balance failed - see logs"}
      Any other failure (RM-835: a fixed line, never exception text;
      dashboard._errors.send_error logs the cause scrubbed).

Nothing is memoized here (S144-Q-236): every request reads the grid
(core.aram_balance_context rebuilds it when current.txt names another
patch) and the patch label. While a rebuild for a new patch fails, the
core keeps serving the old grid and the label already names the new
patch; the core retries after its backoff.

The reply is written OUTSIDE the catch-all: a failure while writing it
(the client went away) propagates to the dispatcher, which closes the
connection, instead of a second status line being written onto the same
response.
"""
from __future__ import annotations

import json
import logging
import re
import threading
from pathlib import Path

from dashboard._dispatch import equals
from dashboard._errors import send_error

log = logging.getLogger("rc.web_dashboard")

_DS_DIR = Path(__file__).resolve().parent.parent / "data" / "daemon_slayer"

# A canonical patch: ASCII digits only (a bare \d would also take
# Arabic-Indic / fullwidth digits), major.minor with an optional build.
_PATCH_RE = re.compile(r"[0-9]{1,3}\.[0-9]{1,3}(?:\.[0-9]{1,4})?")
# current.txt holds one short token; a larger file is not a patch.
_PATCH_READ_CAP = 64

_UNAVAILABLE = "aram-balance unavailable - see logs"
_FAILED = "aram-balance failed - see logs"

# Guards the empty-grid log-once flag; the route memoizes nothing else.
_LOCK = threading.Lock()
_EMPTY_LOGGED = False


def _read_patch() -> str:
    """The canonical patch from current.txt, or "" when it cannot be read
    or is not a canonical ASCII patch. Never raises; logs the failure
    class only, never the file's content."""
    try:
        with (_DS_DIR / "current.txt").open("rb") as fh:
            raw = fh.read(_PATCH_READ_CAP + 1)
    except OSError as exc:
        log.warning("aram-balance: current.txt unreadable (%s)",
                    type(exc).__name__)
        return ""
    if len(raw) > _PATCH_READ_CAP:
        log.warning("aram-balance: current.txt is not a patch (oversized)")
        return ""
    try:
        # utf-8-sig: a PowerShell 5.1 -Encoding UTF8 write leaves a BOM.
        text = raw.decode("utf-8-sig").strip()
    except UnicodeDecodeError:
        log.warning("aram-balance: current.txt is not UTF-8")
        return ""
    if not _PATCH_RE.fullmatch(text):
        log.warning("aram-balance: current.txt is not a canonical patch")
        return ""
    return text


def _get_grid():
    """(patch, champions map), read on every request (S144-Q-236): the
    grid follows a patch flip in core.aram_balance_context, and the label
    is current.txt as read for this reply. Nothing is memoized here."""
    from core.aram_balance_context import balance_grid_map

    grid = balance_grid_map()
    return _read_patch(), grid


def _reset_caches() -> None:
    """Test-only: re-arm the empty-grid warning."""
    global _EMPTY_LOGGED
    with _LOCK:
        _EMPTY_LOGGED = False


def _log_empty_once() -> None:
    """Warn once per empty-grid streak; _grid_served ends the streak."""
    global _EMPTY_LOGGED
    with _LOCK:
        if _EMPTY_LOGGED:
            return
        _EMPTY_LOGGED = True
    log.warning("aram-balance: the balance grid is empty (the ARAM data did "
                "not load - see the aram_balance_context warning); "
                "answering 503 until it does")


def _grid_served() -> None:
    """A non-empty grid ends an empty streak, so a later one warns again."""
    global _EMPTY_LOGGED
    with _LOCK:
        _EMPTY_LOGGED = False


def _serve_aram_balance(h) -> None:
    """GET /api/aram-balance -> {ok, patch, champions}."""
    try:
        patch, grid = _get_grid()
        if grid:
            _grid_served()
            status = 200
            payload = {"ok": True, "patch": patch, "champions": grid}
        else:
            _log_empty_once()
            status = 503
            payload = {"ok": False, "error": _UNAVAILABLE}
        # allow_nan=False: a bare NaN / Infinity token is not JSON and the
        # browser's parser rejects the whole reply.
        body = json.dumps(payload, allow_nan=False).encode("utf-8")
    except Exception as exc:  # noqa: BLE001
        # RM-835: a fixed line, never str(exc); send_error logs the cause
        # once, scrubbed, with its type name and the traceback. A failure
        # to write this reply propagates to the dispatcher.
        send_error(h, exc, public_msg=_FAILED, fields={"ok": False},
                   log_traceback=True)
        return
    h._send(status, body, "application/json")


GET_ROUTES = [
    (equals("/api/aram-balance"), _serve_aram_balance),
]

POST_ROUTES: list = []
