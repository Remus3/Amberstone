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

    That means the marker exists, or RC_DISTRIBUTION is truthy.
    """
    base = Path(root) if root is not None else _PROJECT_ROOT
    if base.joinpath(MARKER_NAME).is_file():
        return True
    return os.environ.get(ENV_FLAG, "").strip().lower() in _TRUE
