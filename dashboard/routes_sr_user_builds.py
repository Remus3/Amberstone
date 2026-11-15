"""SR user-curated builds CRUD routes (Phase 8 step 3).

  GET    /api/sr-draft/user-builds?champion=Tristana
       -> 200 {"champion": "...", "builds": [...]}

  POST   /api/sr-draft/user-builds
       body: {"champion": "Tristana", "build": {label, items, runes, ...}}
       -> 200 {"ok": true, "id": "<8hex>"}
       -> 400 if champion or build.label missing, or if action /
          champion / id is sent as a non-string ("<field>: must be a string")
       -> 422 if engine rejects shape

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
is present - keeps the simplest case ergonomic.
"""
import json
import logging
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
    """
    from coaches.sr_user_builds import BuildValidationError

    log.warning("%s: %s: %s", context, type(exc).__name__, exc)
    msg = exc.public_message if isinstance(exc, BuildValidationError) \
        else _GENERIC_BAD_REQUEST
    h._send(400, json.dumps({"error": msg}).encode(), "application/json")


def _serve_user_builds_get(h) -> None:
    try:
        from coaches.sr_user_builds import list_for
        qs = parse_qs(urlparse(h.path).query)
        champion = (qs.get("champion") or [""])[0].strip()
        if not champion:
            h._send(400, b'{"error":"champion query param required"}',
                    "application/json")
            return
        builds = list_for(champion)
        h._send(200, json.dumps({
            "champion": champion,
            "builds":   builds,
        }).encode(), "application/json")
    except Exception as exc:  # noqa: BLE001
        # Lane 8 cycle 22: route the 500 through the shared RM-134 helper
        # rather than re-spelling its message here, so this module joins the
        # family the scrub guard actually parametrizes.
        log.warning("api/sr-draft/user-builds GET: %s", exc)
        send_error(h, exc)


def _serve_user_builds_post(h, payload) -> None:
    try:
        from coaches.sr_user_builds import add, delete, list_for, update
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
        if not action:
            action = "add" if payload.get("build") else "list"
        champion = _text_field(payload, "champion")
        if champion is None:
            _send_not_a_string(h, "champion")
            return
        if not champion:
            h._send(400, b'{"error":"champion required"}', "application/json")
            return

        if action == "list":
            builds = list_for(champion)
            h._send(200, json.dumps({"champion": champion, "builds": builds}).encode(),
                    "application/json")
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
            patch    = payload.get("patch") or payload.get("build")
            if not build_id or not isinstance(patch, dict):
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
        log.warning("api/sr-draft/user-builds POST: %s", exc)
        send_error(h, exc)


# -- route table ------------------------------------------------------

GET_ROUTES = [
    (equals("/api/sr-draft/user-builds"), _serve_user_builds_get),
]

POST_ROUTES = [
    (equals("/api/sr-draft/user-builds"), _serve_user_builds_post),
]
