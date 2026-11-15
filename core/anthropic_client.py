"""core/anthropic_client.py - tracked Anthropic client construction shim.

Defense-in-depth vs the recurring "new coach forgot to wire telemetry" gap.
3rd cost-trace audit (2026-04-29 gap A, gap B, 2026-05-23) caught 11
untracked `messages.create` call sites. Even after wiring all 11, a future
caller may add a 12th. This shim lets any caller use a single import
(`from core.anthropic_client import tracked_anthropic`) and get
auto-recording for free.

Usage:

    from core.anthropic_client import tracked_anthropic
    client = tracked_anthropic(api_key, purpose="aram_coach")
    resp = client.messages.create(model="claude-haiku-4-5-20251001",
                                  max_tokens=400,
                                  messages=[...])
    # resp is byte-equivalent to the raw anthropic.Anthropic response;
    # the cost ledger has been updated as a side-effect.

The shim returns the real `anthropic.Anthropic` instance with
`messages.create` rebound to a wrapper that records the response. All
other client methods + attributes pass through unchanged.

Best-effort: a telemetry hiccup must not break the caller. Recording
failures are swallowed; the raw response is still returned. Exceptions
raised by the underlying `messages.create` propagate unchanged (we do
NOT eat real API errors).

Sites that need PER-CALL purpose labels (e.g. vision_server records
vision_relay vs coach_relay from the same client) should call
`core.cost_tracker.record_anthropic_response(resp, model=..., purpose=...)`
directly after `messages.create` instead of constructing through this
shim - or pass a different `purpose=` per construction.

Construction refuses, with TypeError / ValueError and never echoing the key
(S144-T-1759..1760): an api_key that is not a str, is blank, or carries any
character outside printable ASCII 0x21-0x7E (whitespace, a trailing newline
from a key file, a control or non-ASCII character) - api_key=None in
particular would make the SDK fall back to ambient credentials (the
ANTHROPIC_API_KEY environment variable or a credentials file), a different
key than the caller named, with no error; a purpose that is not a non-blank
str; a default_model that is not a str.

Not recorded (S144-T-1762): a `stream=True` call returns a Stream that
carries no usage, so booking it would add a zero-token phantom call; the
caller records the final message itself. Only `client.messages.create` is
wrapped - `messages.stream`, `client.beta.*` and a `with_options()` copy
are not.

Unwired: no runtime module constructs a client through this shim (measured
2026-11-06; only tests import it). The shipped call sites record through
`core.cost_tracker.record_anthropic_response` directly.
tests/test_test_only_modules_baseline_s144p233.py pins that state, so wiring
the shim makes it fail until this paragraph and its baseline row are dropped.
"""
from __future__ import annotations

import functools
import logging
from typing import Any

_log = logging.getLogger("rc.anthropic_client")


def _check_api_key(api_key: object) -> str:
    """Return api_key if it is a well-formed key string, else raise.

    The messages name the defect only; the value never enters an exception,
    because exception text reaches logs.
    """
    if not isinstance(api_key, str):
        msg = f"tracked_anthropic: api_key must be a str, got {type(api_key).__name__}"
        raise TypeError(msg)
    if not api_key:
        msg = "tracked_anthropic: api_key is empty"
        raise ValueError(msg)
    if not all(0x21 <= ord(ch) <= 0x7E for ch in api_key):
        msg = ("tracked_anthropic: api_key carries whitespace, a control or a "
               "non-ASCII character (value withheld)")
        raise ValueError(msg)
    return api_key


def _check_purpose(purpose: object) -> str:
    if not isinstance(purpose, str):
        msg = f"tracked_anthropic: purpose must be a str, got {type(purpose).__name__}"
        raise TypeError(msg)
    if not purpose.strip():
        msg = "tracked_anthropic: purpose is blank"
        raise ValueError(msg)
    return purpose


def tracked_anthropic(
    api_key: str,
    *,
    purpose: str,
    default_model: str = "",
) -> Any:
    """Return an `anthropic.Anthropic` client whose `messages.create`
    auto-records to `core.cost_tracker`.

    Parameters
    ----------
    api_key : str
        Anthropic API key. Passed through to `anthropic.Anthropic(api_key=...)`.
    purpose : str
        Cost-ledger purpose label (e.g. "aram_coach"). Recorded into
        `by_purpose[<purpose>]` in `data/spend/YYYY-MM-DD.json`.
    default_model : str
        Fallback model name if `messages.create(model=...)` is omitted at
        the call site AND the response object has no `.model` attribute.
        Empty string by default (relies on the response). Order: the
        requested model, then the served `resp.model`, then this.

    Returns
    -------
    anthropic.Anthropic
        Real client with `messages.create` shimmed to record after a
        successful response.

    Raises
    ------
    TypeError, ValueError
        On a malformed api_key, purpose or default_model (module docstring);
        raised before the SDK client is built.

    """
    _check_api_key(api_key)
    _check_purpose(purpose)
    if not isinstance(default_model, str):
        msg = ("tracked_anthropic: default_model must be a str, got "
               f"{type(default_model).__name__}")
        raise TypeError(msg)

    import anthropic  # imported lazily so tests can monkeypatch
    client = anthropic.Anthropic(api_key=api_key, base_url="https://api.anthropic.com")
    original_create = client.messages.create

    @functools.wraps(original_create)
    def wrapped_create(*args: Any, **kwargs: Any) -> Any:
        resp = original_create(*args, **kwargs)
        if kwargs.get("stream"):
            # A Stream carries no usage; booking it would add a zero-token
            # phantom call (S144-T-1762).
            return resp
        try:
            from core.cost_tracker import record_anthropic_response
            served = getattr(resp, "model", "")
            if not isinstance(served, str):
                served = ""
            mdl = kwargs.get("model") or served or default_model
            record_anthropic_response(resp, model=mdl, purpose=purpose)
        except Exception as exc:  # noqa: BLE001
            _log.debug("tracked_anthropic record swallowed: %s", exc)
        return resp

    # Rebind the bound method. The Anthropic SDK exposes `client.messages`
    # as a Resource instance whose `.create` is a normal method on its
    # class; binding the attribute on the instance overrides the class
    # method for this client only.
    client.messages.create = wrapped_create  # type: ignore[assignment]
    return client
