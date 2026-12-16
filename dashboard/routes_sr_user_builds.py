"""SR user-curated builds CRUD routes (Phase 8 step 3).

  GET    /api/sr-draft/user-builds?champion=Tristana
       -> 200 {"champion": "...", "builds": [...]}

  POST   /api/sr-draft/user-builds
       body: {"champion": "Tristana", "build": {label, items, runes, ...}}
       -> 200 {"ok": true, "id": "<8hex>"}
       -> 400 if champion or build.label missing, or if action /
          champion / id is sent as a non-string ("<field>: must be a string");
          a store rejection is the store's own RC-authored 400 text
       -> 404 if an update / delete names an id the champion does not hold

  DELETE /api/sr-draft/user-builds?champion=Tristana&id=abc123ef
       (sent as POST with cmd:"delete" since the dashboard handler
        only routes GET/POST today - single endpoint, action-keyed)

To stay consistent with the existing dashboard handler shape (only
GET + POST in `_dispatch`), the destructive ops live as POST sub-actions:
  {"action": "list",   "champion": "..."}            (also via GET ?champion=)
  {"action": "add",    "champion": "...", "build": {...}}
  {"action": "update", "champion": "...", "id": "...", "patch": {...}}
  {"action": "delete", "champion": "...", "id": "..."}

Defaults to `add` when `action` is missing on POST and a `build` key
is present (any value but JSON null) - keeps the simplest case ergonomic.

A champion name longer than the store's MAX_CHAMPION_LEN is the store's own
fixed 400 on every path (no such name can be stored), and a list reply is
strict JSON: a non-finite float in a hand-edited store is served as null.

An `update` takes its fields from `patch`; `build` is read only when `patch`
is absent or JSON null. A present `patch` that is not a non-empty object is
the `id + patch required` 400 - it never falls back to `build`.
"""
import json
import logging
import math
from typing import Any
from urllib.parse import parse_qs, urlparse

from dashboard._dispatch import equals
from dashboard._errors import send_error

log = logging.getLogger("rc.web_dashboard")

# The generic line the rest of the dashboard uses for a scrubbed failure -
# kept identical to dashboard/_errors.GENERIC_ERROR so the UI never shows two
# dialects of "it broke".
_GENERIC_BAD_REQUEST = "invalid request - see logs"
# The unknown-action 400 (RM-1376): fixed text, never the caller's token.
_UNKNOWN_ACTION = "action: must be list, add, update or delete"


def _text_field(payload: dict, field: str) -> str | None:
    """Read a string body field WITHOUT assuming the client sent a string.

    RM-1377: the handler read `(payload.get(k) or "").strip()`, so a
    truthy non-string (`{"action": 5}`) raised AttributeError and the
    blanket handler answered 500 for a client error. An absent key or JSON
    null is "not sent" and yields "" (the caller's default / "required"
    branch answers it); any other non-string yields None, which the caller
    answers with `_send_not_a_string`.
    """
    raw = payload.get(field)
    if raw is None:
        return ""
    if not isinstance(raw, str):
        return None
    return raw.strip()


def _send_not_a_string(h, field: str) -> None:
    """The fixed 400 for a non-string field: names the server-chosen field,
    never the caller's value, and logs nothing (a client error, not a
    server fault)."""
    h._send(400, json.dumps({"error": f"{field}: must be a string"}).encode(),
            "application/json")


def _send_validation_error(h, exc: Exception, context: str) -> None:
    """400 with an RC-authored message, never the raw exception text.

    `coaches.sr_user_builds.BuildValidationError` is the store's contract for
    "this rejection is safe to show the caller". Everything else is scrubbed:
    a bare ValueError can carry a path, a module name or a secret-shaped
    fragment, which is the class RM-134 closed for the 500 path.

    S144-T-2256: the untrusted case logged its raw text uncapped here. It now
    goes through `send_error`, whose one log line is scrubbed and capped
    (S144-T-779); the route line keeps the context and the type only. The
    reply body is unchanged: `{"error": "invalid request - see logs"}`.
    """
    from coaches.sr_user_builds import BuildValidationError

    if isinstance(exc, BuildValidationError):
        log.warning("%s: %s: %s", context, type(exc).__name__,
                    exc.public_message)
        h._send(400, json.dumps({"error": exc.public_message}).encode(),
                "application/json")
        return
    log.warning("%s: %s", context, type(exc).__name__)
    send_error(h, exc, 400, public_msg=_GENERIC_BAD_REQUEST)


# S144-T-2254: `add` refuses a champion name longer than the store's
# MAX_CHAMPION_LEN, so no such champion is ever stored, but GET and the
# list / update / delete actions accepted one and GET / list echoed the whole
# caller-sent name back in a 200. Every path now answers the text `add`
# already used, and the caller's name is never echoed. The cap is passed in
# by the caller, which already imports from the store lazily.
def _champion_too_long(h: Any, champion: str, max_len: int) -> bool:
    """Send the store's fixed 400 for an over-long name; True when sent."""
    if len(champion) <= max_len:
        return False
    h._send(400, json.dumps(
        {"error": f"champion name too long (max {max_len})"}).encode(),
        "application/json")
    return True


# S144-T-2253: json.loads accepts NaN / Infinity in a hand-edited
# user_builds.json and list_for returns records as stored, so json.dumps
# echoed them as bare NaN / Infinity tokens - not JSON, so the panel's
# JSON.parse rejected the whole reply and every build for the champion
# vanished. Only the reply is cleaned; a read never rewrites the store.
def _finite(value: object) -> object:
    """Return value with every non-finite float replaced by None."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {k: _finite(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_finite(v) for v in value]
    return value


# S144-T-2663: `update` chose its patch by TRUTHINESS
# (`payload.get("patch") or payload.get("build")`), the class S144-T-2255
# closed for the default action. A present but falsy patch ({} / [] / 0 /
# "" / false) was replaced by `build`, so `{"patch": {}, "build": {...}}`
# rewrote the stored build from `build` and answered 200. Presence decides
# now; `build` stays the fallback when `patch` is absent or JSON null.
def _update_patch(payload: dict) -> object:
    """Return the `patch` value when sent (not JSON null), else `build`."""
    patch = payload.get("patch")
    return payload.get("build") if patch is None else patch


def _send_builds(h: Any, champion: str, builds: list) -> None:
    """Send the 200 list reply as strict JSON (allow_nan=False)."""
    body = {"champion": champion, "builds": _finite(builds)}
    h._send(200, json.dumps(body, allow_nan=False).encode(),
            "application/json")


def _serve_user_builds_get(h) -> None:
    try:
        from coaches.sr_user_builds import MAX_CHAMPION_LEN, list_for
        qs = parse_qs(urlparse(h.path).query)
        champion = (qs.get("champion") or [""])[0].strip()
        if not champion:
            h._send(400, b'{"error":"champion query param required"}',
                    "application/json")
            return
        if _champion_too_long(h, champion, MAX_CHAMPION_LEN):
            return
        _send_builds(h, champion, list_for(champion))
    except Exception as exc:  # noqa: BLE001
        # Lane 8 cycle 22: route the 500 through the shared RM-134 helper
        # rather than re-spelling its message here, so this module joins the
        # family the scrub guard actually parametrizes. S144-T-2256: this
        # line logged the raw cause uncapped next to send_error's scrubbed,
        # capped one; it now carries the route and the type only.
        log.warning("api/sr-draft/user-builds GET: %s", type(exc).__name__)
        send_error(h, exc)


def _serve_user_builds_post(h, payload) -> None:
    try:
        from coaches.sr_user_builds import (
            MAX_CHAMPION_LEN,
            add,
            delete,
            list_for,
            update,
        )
        # AUDIT 2026-08-30 (lane 8 cycle 22, W3): this went straight to
        # payload.get(), so a JSON list, string, number or null raised
        # AttributeError and the blanket handler below answered 500 - a server
        # error for what is plainly a client one, plus a log line per request.
        # dashboard/routes_coach.py `_pick_view` already guards its body this way.
        if not isinstance(payload, dict):
            h._send(400, b'{"error":"JSON object body required"}',
                    "application/json")
            return
        action = _text_field(payload, "action")
        if action is None:
            _send_not_a_string(h, "action")
            return
        action = action.lower()
        # Default action: if a build is included, treat as add.
        # S144-T-2255: "included" is PRESENCE (any value but JSON null), as
        # the module docstring says. This tested truthiness, so a build of
        # {} / [] / 0 / "" was answered as a 200 list - a save the client
        # sent read back as a successful read. It now gets add's own 400.
        if not action:
            action = "add" if payload.get("build") is not None else "list"
        champion = _text_field(payload, "champion")
        if champion is None:
            _send_not_a_string(h, "champion")
            return
        if not champion:
            h._send(400, b'{"error":"champion required"}', "application/json")
            return
        if _champion_too_long(h, champion, MAX_CHAMPION_LEN):
            return

        if action == "list":
            _send_builds(h, champion, list_for(champion))
            return

        if action == "add":
            build = payload.get("build")
            if not isinstance(build, dict):
                h._send(400, b'{"error":"build object required"}', "application/json")
                return
            try:
                new_id = add(champion, build)
            except ValueError as exc:
                # AUDIT 2026-08-30 (lane 8 cycle 22, W4): this was
                # json.dumps({"error": str(exc)}) - the un-scrubbed shape
                # RM-134 / dashboard/_errors.py exists to end. Only a
                # BuildValidationError carries an RC-authored message that is
                # safe to return verbatim; any other ValueError is treated as
                # untrusted and scrubbed, with the cause logged.
                _send_validation_error(h, exc, "api/sr-draft/user-builds add")
                return
            h._send(200, json.dumps({"ok": True, "id": new_id}).encode(),
                    "application/json")
            return

        if action == "update":
            build_id = _text_field(payload, "id")
            if build_id is None:
                _send_not_a_string(h, "id")
                return
            patch    = _update_patch(payload)
            if not build_id or not isinstance(patch, dict) or not patch:
                h._send(400, b'{"error":"id + patch required"}', "application/json")
                return
            try:
                ok = update(champion, build_id, patch)
            except ValueError as exc:
                # S144-R-31 (a3): a blank or non-string patch label is the
                # same RC-authored 400 the add branch answers.
                _send_validation_error(h, exc, "api/sr-draft/user-builds update")
                return
            if not ok:
                h._send(404, b'{"error":"build not found"}', "application/json")
                return
            h._send(200, json.dumps({"ok": True}).encode(), "application/json")
            return

        if action == "delete":
            build_id = _text_field(payload, "id")
            if build_id is None:
                _send_not_a_string(h, "id")
                return
            if not build_id:
                h._send(400, b'{"error":"id required"}', "application/json")
                return
            ok = delete(champion, build_id)
            if not ok:
                h._send(404, b'{"error":"build not found"}', "application/json")
                return
            h._send(200, json.dumps({"ok": True}).encode(), "application/json")
            return

        # RM-1376: a fixed text naming the parameter and the allowed values.
        # The caller's token is never echoed (W5 only clipped it to 32 chars).
        h._send(400, json.dumps({"error": _UNKNOWN_ACTION}).encode(),
                "application/json")
    except Exception as exc:  # noqa: BLE001
        # S144-T-2256: route and type only; send_error logs the capped text.
        log.warning("api/sr-draft/user-builds POST: %s", type(exc).__name__)
        send_error(h, exc)


# -- route table ------------------------------------------------------

GET_ROUTES = [
    (equals("/api/sr-draft/user-builds"), _serve_user_builds_get),
]

POST_ROUTES = [
    (equals("/api/sr-draft/user-builds"), _serve_user_builds_post),
]
