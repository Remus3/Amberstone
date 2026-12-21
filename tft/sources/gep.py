# arch: Overwolf GEP companion events - allowlist, tft_hud values, capped journal | section=tft | frozen=no
"""The TFT events the rc-gep companion forwards (S144-R-121, ADR-020)."""
# rc-gep scrubs every event (``rc-gep/src/scrub.js``) and posts it to
# ``/api/tft/gep``. This module is RC's side of that: it applies the same rules
# again, because the port is open to any local process, then does two things with
# what is left.
#
# - ``receive`` puts stage, level, gold and own HP on ``/api/state`` ``tft_hud``
#   (``tft/hud/publish.py``), ahead of the screen reads.
# - It appends the event to a size-capped log, ``data/tft/gep_events.jsonl``
#   under the state root.
#
# What is kept: an info update whose ``<feature>.<key>`` is in ``INFO_KEYS`` (the
# companion's ``INFO_MAP``, pinned by ``tests/test_routes_tft_gep.py``), and of a
# game event its name only, since nothing reads more. So no opponent roster and no
# augment passes, and secret-named fields are redacted at any depth.
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

from core.jsonl_append import append_lines
from core.runtime_paths import state_path
from tft.hud.publish import HUD, HUD_STALE_S

INFO_KEYS = frozenset({
    "me.gold", "me.xp", "me.level", "me.health",
    "board.board_pieces", "bench.bench_pieces", "store.shop_pieces",
    "match_info.round_type", "match_info.round_outcome",
    "carousel.carousel", "end_game.tft_end_game_stats",
})
GAME_IDS = frozenset({28164, 28162})  # TFT, TFT PBE (rc-gep TFT_GAME_IDS)
JOURNAL_MAX_BYTES = 5 * 1024 * 1024  # the companion's own spool cap

_SCALARS = {"me.gold": "gold", "me.level": "level", "me.health": "hp"}
_REDACTED = "[REDACTED]"
_MAX_DEPTH = 64
_SECRET_EXACT = frozenset({"key", "auth", "authorization", "pid", "pw"})
_SECRET_RE = re.compile(
    r"token|jwt|puuid|password|secret|encryption|credential|api[_-]?key|(?:^|_)port$")
_journal_lock = threading.Lock()


def _scrub_text(value: str, depth: int) -> str:
    """Return a string value scrubbed: GEP sends most of them as JSON text."""
    if not value.lstrip().startswith(("{", "[")):
        return value
    try:
        inner = json.loads(value)
    except RecursionError:
        return _REDACTED
    except ValueError:
        return value  # not JSON: no reader can find a field in it
    clean = _scrub(inner, depth)
    return value if clean == inner else json.dumps(clean)


def _scrub(value: object, depth: int = 0) -> object:
    """Copy ``value`` without augment keys and with secrets redacted, as scrub.js does."""
    if isinstance(value, str):
        return _scrub_text(value, depth)
    if not isinstance(value, (dict, list)):
        return value
    if depth >= _MAX_DEPTH:
        return _REDACTED
    if isinstance(value, list):
        return [_scrub(item, depth + 1) for item in value]
    out = {}
    for key, item in value.items():
        low = str(key).lower()
        if "augment" in low or low.startswith("god_"):
            continue
        secret = low in _SECRET_EXACT or _SECRET_RE.search(low)
        out[key] = _REDACTED if secret else _scrub(item, depth + 1)
    return out


def clean_envelope(body: dict) -> dict | None:
    """Return the envelope RC keeps, or None when nothing in it is allowed."""
    event, game_id = body.get("event"), body.get("gameId")
    if not isinstance(event, dict) or not isinstance(game_id, int) or game_id not in GAME_IDS:
        return None
    ts = body.get("ts")
    if isinstance(ts, bool) or not isinstance(ts, (int, float)):
        ts = None
    out = {"type": body.get("type"), "gameId": game_id, "ts": ts}
    if out["type"] == "new-info-update":
        feature, key = event.get("feature"), event.get("key")
        if f"{feature}.{key}" not in INFO_KEYS:
            return None
        return {**out, "event": {"feature": feature, "key": key, "value": _scrub(event.get("value"))}}
    if out["type"] == "new-game-event" and isinstance(event.get("name"), str):
        return {**out, "event": {"name": event["name"][:64]}}
    return None


def _decoded(value: object) -> object:
    """Return a GEP value as data: JSON text or already decoded, 50.0 as 50."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (ValueError, RecursionError):
            return value.strip()
    return int(value) if isinstance(value, float) and value.is_integer() else value


def hud_values(envelope: dict) -> dict[str, object]:
    """Return the ``tft_hud`` fields one kept envelope carries, usually none."""
    event = envelope["event"]
    name, value = f"{event.get('feature')}.{event.get('key')}", _decoded(event.get("value"))
    if name in _SCALARS:
        return {_SCALARS[name]: value}
    if name == "me.xp" and isinstance(value, dict):
        return {"level": _decoded(value.get("level"))}
    if name == "match_info.round_type" and isinstance(value, dict):
        return {"stage": value.get("stage")}
    return {}


def journal_path() -> Path:
    """Return the event log's path under the state root."""
    return state_path("data", "tft", "gep_events.jsonl")


def _journal(envelope: dict) -> None:
    """Append one event, dropping the oldest whole lines at the cap. Raises OSError."""
    line = json.dumps(envelope, separators=(",", ":")) + "\n"
    path = journal_path()
    with _journal_lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        size = path.stat().st_size if path.is_file() else 0
        if size + len(line) > JOURNAL_MAX_BYTES:
            # Down to half, so a full log is not rewritten on every event.
            tail = path.read_bytes()[-(JOURNAL_MAX_BYTES // 2):]
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(tail[tail.find(b"\n") + 1:])
            tmp.replace(path)
        append_lines(path, line)


def receive(body: dict) -> bool:
    """Take one forwarded event; return False when nothing in it is allowed."""
    # An event older than HUD_STALE_S (a replayed spool) is logged and not shown.
    envelope = clean_envelope(body)
    if envelope is None:
        return False
    if envelope["ts"] is not None:
        captured_at = envelope["ts"] / 1000.0
        if time.time() - captured_at <= HUD_STALE_S:
            HUD.publish_event(hud_values(envelope), captured_at=captured_at)
    _journal(envelope)
    return True
