"""RETIRED: the phone push (Y-45 / RM-568). Operator order 2026-12-08.

RC is single-machine and loopback-only. The phone push published to a
self-hosted push server that was reachable only over a private overlay
network; with that network removed from RC the push had no transport, so it
was RETIRED, not merely switched off. Nothing in this module opens a socket,
builds a request or reads a push config: ``core/operator_notify.default_chain``
is now the desktop toast plus the jsonl floor, both on this machine, and the
push config template is gone.

What remains is ``sweep_refusal``, a pure text check (no network) that the
sibling-name sweep tests still drive as a consumer of the sweep's loaded name
list. ``RETIRED_DETAIL`` is the one reason string a caller may show.

Guarded by tests/test_operator_push.py (no network I/O, nothing to arm) and
tests/test_loopback_only_runtime_literals_s185c16.py.
"""
from __future__ import annotations

from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]

RETIRED = True
RETIRED_DETAIL = "phone push retired 2026-12-08: RC is single-machine and loopback-only"


_SWEEP_MOD = None


def _sweep_module():
    global _SWEEP_MOD
    if _SWEEP_MOD is None:
        from tools import sibling_name_sweep  # noqa: PLC0415 - lazy, heavy
        _SWEEP_MOD = sibling_name_sweep
    return _SWEEP_MOD


def sweep_refusal(text: str, root: Path | None = None) -> str | None:
    """Run the sibling-name sweep (both arms) over outgoing text.

    Fails CLOSED: a sweep that cannot load, is DEGRADED (needle arm inert) or
    FAULT refuses, as does any finding. Never prints the matched literal.
    """
    try:
        s = _sweep_module()
        cfg = s.load_config(root=root if root is not None else _ROOT)
        if cfg.mode != s.MODE_ARMED:
            return f"sibling-name sweep {cfg.mode}: refused (needle arm not armed)"
        needles = s.build_needles(cfg)
        s.assert_non_vacuous(needles)
        found = s.scan_text(needles, cfg.codes, text, path="push", source="push")
        found += s.structural_findings(text, path="push", source="push", slot_names=cfg.names)
    except Exception as exc:  # noqa: BLE001 - fail closed, never raise
        return f"sibling-name sweep could not run ({type(exc).__name__}): refused"
    if found:
        return f"sibling-name sweep: {len(found)} finding(s), refused"
    return None
