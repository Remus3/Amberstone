"""core/distribution.py - is this install a DISTRIBUTED (public) build? (RM-2163 / RM-2164).

docs/AMBERSTONE_PUBLIC_APP.md section 2a RULINGS D and E: a build that leaves
the operator's own machine drops the in-game opponent scouting and shows no
power-spike surface. `tools/build_portable.py --distribution` writes the marker
file below at the bundle root; the operator's own checkout has none, so the
personal tool is unchanged. `RC_DISTRIBUTION=1` forces the mode on for a dry
run or a test (it never forces it off a marked bundle).

Stdlib only: the packaged builder and the dashboard server both import it.
"""
from __future__ import annotations

import os
from pathlib import Path

MARKER_NAME = "DISTRIBUTION_BUILD"
ENV_FLAG = "RC_DISTRIBUTION"
_TRUE = ("1", "true", "yes", "on")
_PROJECT_ROOT = Path(__file__).resolve().parent.parent


def is_distribution(root: Path | None = None) -> bool:
    """Return True when the install at `root` (default: this checkout) is a distributed build.

    That means an entry exists at the marker name, or RC_DISTRIBUTION is truthy.
    """
    base = Path(root) if root is not None else _PROJECT_ROOT
    if _marker_present(base.joinpath(MARKER_NAME)):
        return True
    return os.environ.get(ENV_FLAG, "").strip().lower() in _TRUE


def _marker_present(marker: Path) -> bool:
    """Return True unless the marker is cleanly absent - the gate fails CLOSED."""
    # S144-T-2691: this is a security gate (no local Anthropic key, no Riot API,
    # no remote LCU control, no auto-accept), so only a clean "not found" reads
    # as the personal tool. Any entry at the name (a file, a directory, a
    # dangling link) or a probe that cannot answer (access denied, I/O error)
    # reads as a distributed build. HEAD's Path.is_file() read all of those as
    # personal.
    try:
        os.lstat(marker)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except (OSError, ValueError):
        return True
    return True


# RM-2168: the RM-2164 gate (web/js/lib/distribution.js) is client-only, so a
# distributed build nulls the power-spike keys SERVER-side too, at any depth,
# before serialisation: dashboard/_state_builder.py build_state (HTTP /api/state
# and SSE) and agents/agent2_backend/file_ingest.py (WS /push). The keys stay on
# the envelope as a permanent null (the B2 / B4 precedent), and the level / item
# spike callouts (core/event_callouts.py) are dropped from any list.
SPIKE_KEYS = ("powerspike_status", "next_spike", "power_spike_map", "spike_crossed")
SPIKE_CALLOUT_KINDS = ("level_spike", "item_spike")


def blank_spike_keys(payload: object, *, distribution: bool | None = None) -> object:
    """Return a copy of `payload` with every power-spike value nulled in a distributed build."""
    if distribution is None:
        distribution = is_distribution()
    if not distribution:
        return payload
    return _blank(payload)


def _blank(node: object) -> object:
    """Null the spike keys and drop spike callouts in a fresh copy of `node`."""
    if isinstance(node, dict):
        return {k: None if k in SPIKE_KEYS else _blank(v) for k, v in node.items()}
    if isinstance(node, (list, tuple)):
        return [_blank(v) for v in node if not _is_spike_callout(v)]
    return node


def _is_spike_callout(node: object) -> bool:
    """Return True for a level / item power-spike callout row."""
    return isinstance(node, dict) and node.get("kind") in SPIKE_CALLOUT_KINDS
