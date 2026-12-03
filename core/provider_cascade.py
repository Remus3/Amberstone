# arch: multi-source provider cascade with provenance stamping | section=core | frozen=no
"""Ordered multi-source resolution with provenance stamping.

RC already has this shape by hand in several places: try a live source, fall
back to a static seed, expose a kill switch. The duo-synergy lane is exactly
that (live rows first, a dated static seed behind it). Every ad-hoc copy
re-decides the same four questions:

  - which source is tried first, and in what order do the rest follow
  - what counts as a failure worth cascading past
  - does an EMPTY answer count as an answer
  - how does the consumer learn which source actually served it

They do not all answer those the same way, which is how a panel ends up
showing seed data that looks live. This module answers them once.

The provenance stamp is the load-bearing part. RC's standing rule is that a
displayed metric carries where it came from, so the serving provider id is
attached to every result instead of being inferred.

Re-implemented (not vendored) from a reviewed MIT plugin's provider registry,
including its one genuinely good idea: within a provider, REQUIRED sub-sources
raise so the cascade moves on, while OPTIONAL sub-sources degrade to a default
so one nice-to-have outage does not discard an otherwise good answer. See
``optional`` at the bottom.

Deliberately NOT included: any aggregator scraping. This is the resolution
primitive only. What gets registered as a provider is a separate decision with
its own policy weight.

Unwired: no runtime module imports this one (measured 2026-11-06; only
tests/test_provider_cascade.py does), so the duo-synergy lane and the other
hand-rolled cascades above still carry their own copies.
tests/test_stale_prose_claims_s144p227.py re-checks that line against the
import graph, so wiring the module makes it fail until the line is dropped.

Contract, pinned by tests/test_provider_cascade_true_audit_s144.py:

  - Construction refuses a duplicate provider id, a blank or non-str id, a
    non-callable ``call``, an ``order`` naming an unknown or repeated id, and
    a bare string where a sequence is expected. Those are programming errors;
    letting them through made a bad ``call`` read as a provider outage.
  - ``order=None`` means registration order. An EMPTY order means every
    provider is switched off (the kill switch); a provider left out of
    ``order`` is never tried unless it is the explicit ``selected`` one.
  - A ``selected`` that is not a registered str id is ignored.
  - The stamp never mutates the provider's object: a dict result without a
    usable ``source`` is returned as a shallow copy (same type) carrying the
    serving id, so a shared seed constant is never rewritten under a reader.
"""

from __future__ import annotations

import copy
import logging
from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

_log = logging.getLogger(__name__)

# Upper bound on one ``attempted`` failure text. Provider faults can carry a
# whole response body; the record is a diagnostic, not a transcript.
MAX_ERROR_TEXT = 300


@dataclass(frozen=True)
class Provider:
    """One named source. ``call`` takes keyword args and returns a value."""

    id: str
    label: str
    call: Callable[..., Any]


@dataclass
class CascadeResult:
    """A resolved value plus how it was obtained."""

    value: Any
    source: str
    fell_back: bool = False
    attempted: list[tuple[str, str]] = field(default_factory=list)


class AllProvidersFailed(RuntimeError):
    """Every provider failed. Carries the first error as ``__cause__``.

    The message names provider ids only; the per-provider failure text lives
    in ``attempted`` so a caller decides what, if anything, to display.
    """

    def __init__(self, attempted: list[tuple[str, str]]):
        self.attempted = attempted
        tried = ", ".join(pid for pid, _ in attempted) or "none"
        super().__init__(f"all providers failed (tried: {tried})")


def _is_empty(value: Any) -> bool:
    """Absent, not merely falsey. 0 and False are legitimate values.

    Any sized collection with no items is empty (bytes, bytearray, deque,
    range, read-only mappings, memoryview and the builtins alike). A
    ``__len__`` that raises cannot prove absence, so the value counts.
    """
    if value is None:
        return True
    if isinstance(value, (Collection, memoryview)):
        try:
            return len(value) == 0
        except Exception:  # noqa: BLE001 - an unsized object is not empty
            return False
    return False


def _describe_error(exc: BaseException) -> str:
    """``Type: message``, bounded, and never raising on a hostile __str__."""
    name = type(exc).__name__
    try:
        detail = str(exc)
    except Exception:  # noqa: BLE001 - the record must not mask the fault
        detail = "<unprintable>"
    text = f"{name}: {detail}" if detail else name
    if len(text) > MAX_ERROR_TEXT:
        text = text[: MAX_ERROR_TEXT - 3] + "..."
    return text


def _has_source(value: dict) -> bool:
    """A provider-set attribution: a non-blank ``source``. None is not one."""
    src = value.get("source")
    if src is None:
        return False
    return not (isinstance(src, str) and not src.strip())


def _validated_providers(providers: Sequence[Provider]) -> dict[str, Provider]:
    if isinstance(providers, (str, bytes)):
        raise TypeError("providers must be a sequence of Provider, not a string")
    registry: dict[str, Provider] = {}
    for entry in providers:
        if not isinstance(entry, Provider):
            raise TypeError(f"providers must be Provider instances, got {type(entry).__name__}")
        if not isinstance(entry.id, str) or not entry.id.strip():
            raise ValueError(f"provider id must be a non-blank str, got {entry.id!r}")
        if not callable(entry.call):
            raise TypeError(f"provider {entry.id!r}: call must be callable")
        if entry.id in registry:
            raise ValueError(f"duplicate provider id {entry.id!r}")
        registry[entry.id] = entry
    return registry


def _validated_order(order: Sequence[str], registry: dict[str, Provider]) -> list[str]:
    if isinstance(order, (str, bytes)):
        raise TypeError("order must be a sequence of provider ids, not a string")
    resolved: list[str] = []
    for pid in order:
        if not isinstance(pid, str) or pid not in registry:
            raise ValueError(f"order names an unknown provider id {pid!r}")
        if pid in resolved:
            raise ValueError(f"order names provider id {pid!r} twice (duplicate)")
        resolved.append(pid)
    return resolved


class ProviderCascade:
    """Resolve through providers in order, stamping the winner."""

    def __init__(
        self,
        providers: Sequence[Provider],
        order: Sequence[str] | None = None,
        accept_empty: bool = False,
    ) -> None:
        self._providers = _validated_providers(providers)
        if order is None:
            self._order = list(self._providers)
        else:
            self._order = _validated_order(order, self._providers)
        self._accept_empty = accept_empty

    def _resolution_order(self, selected: object) -> list[str]:
        """Selected first, then the declared order with it removed.

        A selection that is not a registered str id (junk out of a settings
        file included) is ignored, never raised on.
        """
        if isinstance(selected, str) and selected in self._providers:
            return [selected, *(pid for pid in self._order if pid != selected)]
        return list(self._order)

    def resolve(self, selected: str | None = None, **kwargs: Any) -> CascadeResult:
        """First provider to answer wins. Raises AllProvidersFailed if none do."""
        attempted: list[tuple[str, str]] = []
        first_error: BaseException | None = None

        for index, provider_id in enumerate(self._resolution_order(selected)):
            provider = self._providers[provider_id]
            try:
                value = provider.call(**kwargs)
            except Exception as exc:  # noqa: BLE001 - any fault cascades
                text = _describe_error(exc)
                attempted.append((provider_id, text))
                if first_error is None:
                    first_error = exc
                _log.info("provider %s failed: %s", provider_id, text)
                continue

            if not self._accept_empty and _is_empty(value):
                attempted.append((provider_id, "empty result"))
                continue

            if index > 0:
                _log.info("provider fallback: served by %s", provider_id)
            # Stamp a COPY, never the provider's own object (it may be a
            # shared seed constant another thread is reading), and never
            # overwrite a source the provider set itself - an inner
            # cascade's attribution is more specific.
            if isinstance(value, dict) and not _has_source(value):
                value = copy.copy(value)
                value["source"] = provider_id
            return CascadeResult(
                value=value,
                source=provider_id,
                fell_back=index > 0,
                attempted=attempted,
            )

        error = AllProvidersFailed(attempted)
        if first_error is not None:
            raise error from first_error
        raise error

    def resolve_or_none(self, selected: str | None = None, **kwargs: Any):
        """``resolve`` for callers that would rather have None than an except."""
        try:
            return self.resolve(selected=selected, **kwargs)
        except AllProvidersFailed:
            return None


def optional(call: Callable[[], Any], default: Any = None) -> Any:
    """Run a nice-to-have sub-source, degrading to ``default`` on any fault.

    Use inside a provider for data that improves an answer but must not
    discard it. Required sub-sources should be called directly so their
    failure propagates and the cascade moves to the next provider. Only
    ``Exception`` degrades; KeyboardInterrupt and SystemExit still raise.
    """
    try:
        return call()
    except Exception as exc:  # noqa: BLE001 - optional by contract
        _log.debug("optional sub-source failed (%s); using default", _describe_error(exc))
        return default
