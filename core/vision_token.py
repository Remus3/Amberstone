r"""Vision-server bearer token resolver.

Resolution order (first hit wins):
  1. Env var ``RC_VISION_TOKEN``.
  2. File ``config/vision_token.txt`` (first line, stripped).

Either source must give 1..512 printable-ASCII characters; the file must be
UTF-8 / ASCII text without a BOM and at most 64 KiB (s144 cycle 632).

There is NO hardcoded fallback (the legacy default was retired by the
2026-04-28 audit, proposal 1.7): a missing token raises RuntimeError at
import time so a misconfigured deploy fails loud instead of silently
authenticating every request with a known constant.

## Rotation procedure

  1. Generate a new token:
     ``python -c "import secrets; print(secrets.token_hex(16))"``
  2. On Legion - write it to ``<repo>\config\vision_token.txt``
     (first line, no newline required) OR set ``RC_VISION_TOKEN`` env
     var for the supervisor process.
  3. For the Legion-local relay agents - either set ``RC_VISION_TOKEN``
     in their environment OR drop the same content at
     ``tools/vision_token.txt`` (the relay tools' built-in resolver
     looks in the same relative location next to their scripts).
  4. Restart the supervisor on Legion (``echo x > restart_trigger.txt``)
     + restart the Legion-local relay agents.
  5. **Kill the :8889 listener by PID.** Step 4 is NOT enough on its own -
     measured 2026-09-06, and it is the step that makes a rotation look
     done while :8889 still accepts the OLD token. ``vision_server/
     _config.py`` reads ``AUTH_TOKEN`` once at import, and the process
     serving :8889 is a DETACHED child (``moon_vision_server.py``, spawned
     by ``dashboard/server.py``) that SURVIVES a supervisor restart. The
     dashboard's "self-heal" is a one-shot ``connect_ex`` at startup, so on
     the next boot it finds :8889 already up and does nothing - the stale
     token then persists indefinitely. Find the owner with
     ``Get-NetTCPConnection -LocalPort 8889 -State Listen``, ``taskkill /F
     /PID <it>``, THEN write restart_trigger.txt again so the startup check
     misses the port and respawns it on the new token.
  6. Verify ``get_vision_token_source()`` returns ``"env"`` or
     ``"config"``, and prove it on the wire: the new token must return 200
     from ``GET http://127.0.0.1:8889/latest-lcu`` and the OLD one 401.
     Checking only the resolver proves the FILE changed, not the listener.

## The MCP coupling, which a rotation used to drag along

``tools/ds_matchdb_mcp_server.py`` ``_resolve_token`` ends its chain by
falling through to ``get_vision_token()``, so before 2026-09-06 rotating
the vision token silently re-credentialed the :8861 MCP server too. That
side-effect is on the record twice - ``docs/_archive/2026-05-16-doc-sync/
audit-notes.md`` FIX-022 hit it, separated the two, and the separation did
not survive. ``tools/mcp_token.txt`` now exists (gitignored) so the
fallback can never fire again. If you delete it, the coupling comes back.

Inspection: ``python -c "from core.vision_token import debug; debug()"``
prints the active source + first/last chars of the token so you can
confirm a rotation without exposing the secret in the terminal.
"""
from __future__ import annotations

import codecs
import logging
import os
from typing import Literal

from core.runtime_paths import state_path

logger = logging.getLogger("core.vision_token")

# AUDIT 2026-04-28 (proposal 1.7): legacy hardcoded fallback retired.
# Resolution is env var OR config file ONLY; absence raises RuntimeError
# so a misconfigured deploy fails loud at import time instead of silently
# authenticating every request with a known constant.
# WA9 (ADR-021 D7, s185 C45a): the token is per-install state, so it lives
# under the runtime-state root (core/runtime_paths.py): the checkout in dev,
# the per-user folder the service host provisions it into when packaged.
_CONFIG_PATH = state_path("config", "vision_token.txt")

# S144-T-2588 bounds: a token is 1.._MAX_TOKEN_CHARS printable-ASCII
# characters from either source; a config file over _MAX_CONFIG_BYTES is
# refused unread. S144-T-2590: a UTF-16 file opens with one of these BOMs.
_MAX_TOKEN_CHARS = 512
_MAX_CONFIG_BYTES = 64 * 1024
_UTF16_BOMS = (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)

TokenSource = Literal["env", "config"]


def _checked(tok: str, src: TokenSource) -> tuple[str, TokenSource]:
    """RM-241: refuse a token that is not legal as a bearer header value.

    ``env.strip()`` keeps INTERNAL newlines, and urllib refuses such a header
    with an exception whose text carries the raw value - which every caller
    that logs its exception then writes to ``logs/``. Rejecting at resolve
    time fails loud once, at startup, and the message names only the source
    and the offending character class (or the length), never the token.
    """
    # s144 true-audit cycle 632 (S144-T-2588): a token is also bounded at
    # _MAX_TOKEN_CHARS, the bound tools/liveclient_relay.py already refuses
    # past; an unbounded one was accepted here and refused there, so RC and
    # the relay disagreed on whether a token was configured at all.
    if not all(0x21 <= ord(c) <= 0x7E for c in tok):
        problem = "contains whitespace, control or non-ASCII characters"
    elif len(tok) > _MAX_TOKEN_CHARS:
        problem = (f"is {len(tok)} characters long, over the "
                   f"{_MAX_TOKEN_CHARS}-character limit,")
    else:
        return tok, src
    raise RuntimeError(
        f"vision_token: the {src} token {problem} and cannot be sent as a "
        "header value. Re-write it as a single printable-ASCII line.")


def _config_size() -> int | None:
    # The config file's size, or None when it is not there; any other stat
    # error propagates. s144 true-audit cycle 632 (S144-T-2587): the probe was
    # ``Path.exists()``, i.e. ``os.path.exists``, which reads EVERY stat error
    # as "absent", so a file the process could not stat raised "no token
    # configured ... write a token to <path>" and advised overwriting a token
    # that may be live. Only a missing file or a missing / non-directory
    # parent is "absent" now.
    try:
        return _CONFIG_PATH.stat().st_size
    except (FileNotFoundError, NotADirectoryError):
        return None


def _resolve() -> tuple[str, TokenSource]:
    env = os.environ.get("RC_VISION_TOKEN")
    if env and env.strip():
        return _checked(env.strip(), "env")
    # s144 true-audit: a file that EXISTS but is empty, unreadable or not
    # UTF-8 used to raise IndexError (empty file) or "no token configured"
    # (false - a file is there). Name what is wrong with it; never its content
    # and never the decode error, whose text quotes a byte of the token.
    problem = ""
    try:
        size = _config_size()
        # S144-T-2588: a token file holds one short line; an oversize one is
        # refused before it is read, by its size only.
        lines = (None if size is None or size > _MAX_CONFIG_BYTES
                 else _CONFIG_PATH.read_text(encoding="utf-8").splitlines())
    # RM-291A: UnicodeDecodeError is a ValueError, not an OSError.
    except UnicodeDecodeError as exc:
        # S144-T-2590: name UTF-16 (PowerShell 5.1 ``>`` / Out-File) so the
        # file is not re-written with the same command. Only the BOM is
        # inspected; no byte of the file reaches the message.
        utf16 = exc.object[:2] in _UTF16_BOMS
        problem = ("is not UTF-8 text" + (
            " (it is UTF-16, which PowerShell 5.1 '>' and Out-File write)"
            if utf16 else "") + "; re-write it as one printable-ASCII line")
    except OSError as exc:
        problem = f"could not be read ({type(exc).__name__})"
    else:
        if size is not None and lines is None:
            problem = f"is too large ({size} bytes, over {_MAX_CONFIG_BYTES} bytes)"
        elif lines is not None:
            first_line = lines[0].strip() if lines else ""
            if first_line:
                return _checked(first_line, "config")
            problem = "is empty" if not lines else "is unusable: its first line is empty"
    if problem:
        raise RuntimeError(
            f"vision_token: the config file {_CONFIG_PATH} {problem}. Set "
            "RC_VISION_TOKEN env var OR write the token on its first line. "
            "See module docstring for rotation procedure.") from None
    raise RuntimeError(
        "vision_token: no token configured. Set RC_VISION_TOKEN env var "
        f"OR write a token to {_CONFIG_PATH}. See module docstring for "
        "rotation procedure."
    )


def get_vision_token() -> str:
    """Return the active token. See module docstring for resolution order."""
    return _resolve()[0]


def get_vision_token_source() -> TokenSource:
    """Return which source produced the active token: ``env`` or
    ``config``. Ops can call this to confirm a rotation took effect
    without logging the token itself."""
    return _resolve()[1]


def debug() -> None:
    """Print the active source + first/last 4 chars of the token. Never
    prints the full secret - safe for copy-paste troubleshooting.

    s144 true-audit: the line used to go only to ``logger.info``, so the
    documented ``python -c`` call printed nothing (no handler, WARNING root);
    it is printed AND logged now. And first4...last4 was shown from 8 chars
    up - all of an 8-char token. It needs 32 chars now (the rotation recipe's
    ``token_hex(16)``), so at most a quarter of the token is ever shown.
    """
    tok, src = _resolve()
    if len(tok) >= _DEBUG_REVEAL_MIN_LEN:
        masked = f"{tok[:4]}...{tok[-4:]}"
    else:
        masked = "(short)"
    line = f"vision_token source={src} token={masked} len={len(tok)}"
    logger.info("%s", line)
    print(line)


_DEBUG_REVEAL_MIN_LEN = 32


# Log resolution source once at import time so operators see it in the
# supervisor log without having to probe. A missing token raises here -
# allow that to propagate so a misconfigured deploy fails loud.
# s144 true-audit cycle 632 (S144-T-2589): ONE resolution feeds both the log
# line and VISION_TOKEN. Two reads let a rewrite between them log one source
# and bind another's token, or raise after logging success.
_IMPORT_TOKEN, _IMPORT_SOURCE = _resolve()
logger.info("vision_token: resolved from %s", _IMPORT_SOURCE)

# Module-level constant for sites that can't call a function at import time.
VISION_TOKEN = _IMPORT_TOKEN
del _IMPORT_TOKEN
