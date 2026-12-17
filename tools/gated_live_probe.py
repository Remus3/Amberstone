# arch: one-shot live-game evidence probe for the gated-drain lane | section=tools | frozen=no
"""gated_live_probe.py - dump the evidence-contract facts for the CURRENT game.

Lane 9 (Headless-Gated) re-derives the same handful of live facts at the top of
every in-game drain pass of ``docs/LIVE_GAME_GATED_SYNC.md``: what mode is up,
which gate that maps to, the real comp, whether the vision frame is fresh,
whether the Haiku coach is credit-paused, and which serving surfaces actually
carry the value a row wants. Doing that by hand mid-game burns the scarce
in-game minutes the whole lane exists to spend well. This tool answers all of it
in ONE command so the in-game pass is copy-paste, not a re-derivation.

It is READ-ONLY: it GETs the local HTTPS dashboard and the vision relay and
prints. It never writes, never restarts, never touches the engine, and never
ticks a row - closing a row still needs recorded live evidence per the four-part
evidence contract in the doc. This only tells you what THIS game can prove.

WHAT IT REPORTS (the evidence-contract inputs, section 3 of the lane skill):
  - mode_key + the in-game verdict (mode_key in the live set AND liveclient
    non-empty), and the GATE that mode maps to.
  - champion / level / game_time / game_id, and the real ally + enemy comps.
  - coach_source and the deterministic coach fields (action / immediate /
    fight_rule / risk), plus a Haiku-credit-paused flag lifted from the
    friendly degraded-mode string (never the raw API error - Error Handling
    rule) so a blocked-by-credits session is called plainly.
  - vision health: /latest-frame byte count and /latest-liveclient presence. A
    zero-byte frame BLOCKS every pixel / OCR / augment-render row this session.
  - serving-surface probes: whether /api/state carries a cc-* panel (the G3-11
    close path) and any st-* / adaptation fields (the G7-04 census), so the
    SUBSTITUTION trap is visible - a value the engine computes but no live
    surface serves is NOT drainable by playing.
  - minimap dot count + zoi presence.

USAGE
    python tools/gated_live_probe.py            # human markdown to stdout
    python tools/gated_live_probe.py --json      # machine-readable JSON
    python tools/gated_live_probe.py --base URL  # non-default dashboard base

Fail-soft: any probe that cannot reach its endpoint, or gets a body of the
wrong shape, yields a null section and a noted reason, never an exception.
Non-zero exit means "could not read RC's state" (RC down, no game host, or a
/api/state body that is not a JSON object), which is itself a useful answer.
Exit 2 is argparse refusing a --base / --relay that is not an http(s) URL.

The vision-relay token is sent ONLY to the --relay base, never to --base: the
dashboard's /api/state needs no token, and --base may name another host
(s144 true-audit, S144-T-1810). Every body is read with a byte cap and every
nested payload is scanned to a bounded depth, so a hostile or broken endpoint
yields a noted error rather than unbounded memory or a RecursionError.
"""
from __future__ import annotations

import argparse
import json
import ssl
import sys
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.loopback_http import open_local

_DASH_BASE = "https://127.0.0.1:8888"
# The vision server on :8889 is plain HTTP and token-gated - NOT https.
# This was `https://` and sent no token, so every vision probe failed at the
# TLS layer (or 401'd over http) and the tool reported `frame_dead=True`
# unconditionally. That false negative reached
# `docs/LIVE_GAME_GATED_SYNC.md` as a PRECONDITION and blocked G3-13.
# Measured 2026-08-02 mid-game: this method returned 0 bytes while an
# authenticated HTTP GET to the same endpoint returned 243396 bytes aged
# 0.9s. Ground truth for both facts is `_VISION_SERVER` and
# `_capture_screen` in modes/shared_vision.py. Pinned by tests/test_gated_live_probe_relay_auth.py.
_RELAY_BASE = "http://127.0.0.1:8889"


_SENTINEL = object()


def _relay_token() -> str:
    """Canonical vision-relay token (env -> config file -> legacy default).

    Fail-soft by contract (see module docstring: "never an exception"). Run as
    `python tools/gated_live_probe.py` the repo root is NOT on sys.path, so the
    `core.vision_token` import raises ModuleNotFoundError - which crashed the
    tool once already. Put the repo root on the path, and if the import still
    fails return "" so the caller simply sends no header and reports a reachable
    error instead of dying.
    """
    try:
        from core.vision_token import get_vision_token
    except ModuleNotFoundError:
        root = str(Path(__file__).resolve().parent.parent)
        if root not in sys.path:
            sys.path.insert(0, root)
        try:
            from core.vision_token import get_vision_token
        except Exception:  # noqa: BLE001 - fail-soft probe
            return ""
    except Exception:  # noqa: BLE001 - fail-soft probe
        return ""
    try:
        return get_vision_token() or ""
    except Exception:  # noqa: BLE001 - fail-soft probe
        return ""
_TIMEOUT = 3.0

# Byte cap on every response body. A real /latest-frame JSON envelope is a few
# hundred KB (243396 bytes measured 2026-08-02); /api/state is far smaller.
_MAX_BYTES = 32 * 1024 * 1024

# Depth cap for the serving-surface key scan. Real /api/state keys of interest
# sit within a handful of levels; this only stops a pathological payload from
# raising RecursionError (measured: depth 2000 raised on the old scan).
_MAX_SCAN_DEPTH = 32

# The dashboard cert is mkcert self-signed; skip verification like every other
# local RC probe (rc_facts.py, live_flip_watcher.py).
_SSL = ssl.create_default_context()
_SSL.check_hostname = False
_SSL.verify_mode = ssl.CERT_NONE

# game-monitor / lane-skill gate: these mode_keys are "in a game" when liveclient
# is also non-empty. Anything else (client, null) is lobby/idle.
_IN_GAME_MODES = {"sr", "arena", "aram", "tft", "brawl"}

# mode_key -> the gate section its live rows live under.
_MODE_TO_GATE = {
    "sr": "GATE 2 (practice) / GATE 4 (matchmade)",
    "aram": "GATE 3 (ARAM Mayhem q2400 KIWI)",
    "arena": "GATE 5 (Arena/Cherry q1750)",
    "tft": "(no dedicated gate)",
    "brawl": "(brawl retired from champ-select)",
    "client": "GATE 1 (lobby/champ-select)",
}


def _request(url: str, token: str | None) -> urllib.request.Request:
    """Build the GET. The :8889 relay endpoints are token-gated (401 without)."""
    headers = {"X-RC-Token": token} if token else {}
    return urllib.request.Request(url, headers=headers)


class _BodyTooLargeError(ValueError):
    """A response body exceeded ``_MAX_BYTES``."""


def _read_capped(url: str, token: str | None) -> bytes:
    """GET ``url`` and return its body, refusing one over ``_MAX_BYTES``."""
    with open_local(_request(url, token), timeout=_TIMEOUT, context=_SSL) as r:
        body = r.read(_MAX_BYTES + 1)
    if len(body) > _MAX_BYTES:
        raise _BodyTooLargeError(f"body over {_MAX_BYTES} bytes")
    return body


def _get_json(url: str, token: str | None = _SENTINEL) -> tuple[object, str | None]:
    """Parsed JSON body (any JSON type; callers check the shape) or a noted error.

    The default token is the vision-relay one, so a caller reaching the
    DASHBOARD must pass ``token=None`` explicitly (S144-T-1810).
    """
    if token is _SENTINEL:
        token = _relay_token()
    try:
        return json.loads(_read_capped(url, token).decode("utf-8")), None
    except Exception as exc:  # noqa: BLE001 - fail-soft probe
        return None, f"{type(exc).__name__}: {exc}"


def _get_nbytes(url: str, token: str | None = _SENTINEL) -> tuple[int | None, str | None]:
    if token is _SENTINEL:
        token = _relay_token()
    try:
        return len(_read_capped(url, token)), None
    except Exception as exc:  # noqa: BLE001 - fail-soft probe
        return None, f"{type(exc).__name__}: {exc}"


def _is_cc_key(key: str) -> bool:
    """Match cc-panel keys (cc, cc_blended, cc_conditional, foo_cc) without the
    'auto_accept' / 'account' / 'access' false positives that a naive substring
    test hits."""
    k = str(key).lower()
    return k == "cc" or k.startswith("cc_") or k.endswith("_cc") or "_cc_" in k


def _scan_keys(obj: object, pred, path: str = "", _depth: int = 0) -> list[str]:
    """Paths of every dict key matching ``pred``; lists are sampled (first 3).

    Stops descending past ``_MAX_SCAN_DEPTH`` so a pathological payload cannot
    raise RecursionError (S144-T-1812).
    """
    hits: list[str] = []
    if _depth > _MAX_SCAN_DEPTH:
        return hits
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = f"{path}/{k}"
            if pred(k):
                hits.append(p)
            hits.extend(_scan_keys(v, pred, p, _depth + 1))
    elif isinstance(obj, list):
        for i, v in enumerate(obj[:3]):
            hits.extend(_scan_keys(v, pred, f"{path}[{i}]", _depth + 1))
    return hits


def _is_adapt_key(key: str) -> bool:
    k = str(key).lower()
    return k.startswith(("st_", "st-")) or "adapt" in k


def _json_kind(value: object) -> str:
    """JSON type name of a parsed value (bool before int: bool is an int)."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    return "object" if isinstance(value, dict) else type(value).__name__


def collect(dash_base: str, relay_base: str) -> dict:
    dash_base = dash_base.rstrip("/")
    relay_base = relay_base.rstrip("/")
    # The dashboard gets NO token: the relay secret is for --relay only.
    state, state_err = _get_json(f"{dash_base}/api/state", token=None)
    if state_err is None and not isinstance(state, dict):
        state_err = f"/api/state body is not a JSON object (got JSON {_json_kind(state)})"
        state = None
    frame_bytes, frame_err = _get_nbytes(f"{relay_base}/latest-frame")
    relay, relay_err = _get_json(f"{relay_base}/latest-liveclient")
    # vision_server/_http.py serves /latest-liveclient as 404 unless the
    # snapshot carries `data`, so a 200 without it is not a present relay.
    relay_present = isinstance(relay, dict) and bool(relay.get("data"))

    out: dict = {
        "reachable": state is not None,
        "state_error": state_err,
        "vision": {
            "frame_bytes": frame_bytes,
            "frame_error": frame_err,
            "frame_dead": (frame_bytes == 0) or (frame_bytes is None),
            "relay_present": relay_present,
            "relay_error": relay_err,
        },
    }
    if state is None:
        out["in_game"] = False
        return out

    lc = state.get("liveclient")
    lc = lc if isinstance(lc, dict) else {}
    coach = state.get("coach")
    coach = coach if isinstance(coach, dict) else {}
    mode_key = state.get("mode_key")
    # isinstance first: a list / dict mode_key is unhashable for the set test.
    in_game = isinstance(mode_key, str) and mode_key in _IN_GAME_MODES and len(lc) > 0
    dots = state.get("minimap_dots")

    immediate = str(coach.get("immediate") or "")
    # degraded-mode string is friendly by design (Error Handling rule); never a
    # raw API error. Detect the paused/credits phrasing, not a raw 4xx.
    credit_paused = ("paused" in immediate.lower()) or ("add api credits" in immediate.lower())

    out.update(
        {
            "in_game": in_game,
            "mode_key": mode_key,
            "gate": _MODE_TO_GATE.get(str(mode_key), "(unmapped mode_key)"),
            "champion": lc.get("champion"),
            "level": lc.get("level"),
            "game_time": lc.get("game_time"),
            "game_time_s": lc.get("game_time_s"),
            "game_id": lc.get("game_id"),
            "game_mode": lc.get("game_mode"),
            "ally_team": lc.get("ally_team"),
            "enemy_team": lc.get("enemy_team"),
            "coach_source": state.get("coach_source"),
            "coach": {
                "action": coach.get("action"),
                "immediate": coach.get("immediate"),
                "fight_rule": coach.get("fight_rule"),
                "risk": coach.get("risk"),
            },
            "haiku_credit_paused": credit_paused,
            "serving_surfaces": {
                "cc_panel_in_state": _scan_keys(state, _is_cc_key),
                "adapt_fields_in_state": _scan_keys(state, _is_adapt_key),
            },
            "minimap_dot_count": len(dots) if isinstance(dots, list) else 0,
            "zoi_present": bool(state.get("zoi")),
        }
    )
    return out


def _render(facts: dict) -> str:
    lines: list[str] = ["# gated_live_probe"]
    if not facts.get("reachable"):
        lines.append(f"RC UNREACHABLE: {facts.get('state_error')}")
        return "\n".join(lines)

    ig = facts.get("in_game")
    lines.append(f"IN-GAME: {ig}  mode_key={facts.get('mode_key')!r}  gate={facts.get('gate')}")
    if not ig:
        lines.append("Not in a game (PREP half - the drain half does not run).")
        return "\n".join(lines)

    lines.append(
        f"champ={facts.get('champion')} L{facts.get('level')} "
        f"t={facts.get('game_time')} game_mode={facts.get('game_mode')!r} game_id={facts.get('game_id')!r}"
    )
    lines.append(f"ally  = {facts.get('ally_team')}")
    lines.append(f"enemy = {facts.get('enemy_team')}")
    c = facts.get("coach") or {}
    lines.append(f"coach_source={facts.get('coach_source')!r}  haiku_credit_paused={facts.get('haiku_credit_paused')}")
    lines.append(f"  action    = {c.get('action')!r}")
    lines.append(f"  immediate = {c.get('immediate')!r}")
    lines.append(f"  fight_rule= {c.get('fight_rule')!r}")
    lines.append(f"  risk      = {c.get('risk')!r}")

    v = facts.get("vision") or {}
    dead = " (DEAD - blocks every pixel/OCR/augment row this session)" if v.get("frame_dead") else ""
    lines.append(f"vision frame_bytes={v.get('frame_bytes')}{dead}  relay_present={v.get('relay_present')}")

    ss = facts.get("serving_surfaces") or {}
    cc = ss.get("cc_panel_in_state") or []
    lines.append(f"cc_panel_in_state={cc or 'NONE (G3-11 game-path inert; close needs the panel wired)'}")
    lines.append(f"adapt_fields_in_state={ss.get('adapt_fields_in_state') or 'NONE (G7-04: post-game-only this mode)'}")
    lines.append(f"minimap_dots={facts.get('minimap_dot_count')}  zoi_present={facts.get('zoi_present')}")
    return "\n".join(lines)


def _http_base(value: str) -> str:
    """argparse type: an http(s) URL with a host. urlopen would otherwise also
    honour file:// (a local file read) and friends (S144-T-1814)."""
    parts = urllib.parse.urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise argparse.ArgumentTypeError(f"not an http(s) base URL: {value!r}")
    return value.rstrip("/")


def _emit(text: str) -> None:
    """Print without dying on a stdout codec that cannot encode the payload.

    A legacy-codepage console or pipe (cp1252) raised UnicodeEncodeError on any
    non-encodable string RC served (S144-T-1813); backslash-escape instead.
    """
    enc = getattr(sys.stdout, "encoding", None) or "ascii"
    try:
        text.encode(enc)
    except LookupError:
        text = text.encode("ascii", "backslashreplace").decode("ascii")
    except UnicodeEncodeError:
        text = text.encode(enc, "backslashreplace").decode(enc)
    print(text)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="one-shot live-game evidence probe for the gated-drain lane")
    ap.add_argument("--json", action="store_true", help="machine-readable JSON instead of markdown")
    ap.add_argument("--base", default=_DASH_BASE, type=_http_base,
                    help="dashboard base URL (default %(default)s)")
    ap.add_argument("--relay", default=_RELAY_BASE, type=_http_base,
                    help="vision relay base URL (default %(default)s)")
    args = ap.parse_args(argv)

    facts = collect(args.base, args.relay)
    if args.json:
        _emit(json.dumps(facts, indent=2))
    else:
        _emit(_render(facts))
    return 0 if facts.get("reachable") else 1


if __name__ == "__main__":
    sys.exit(main())
