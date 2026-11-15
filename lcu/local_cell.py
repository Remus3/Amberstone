"""The champ-select local cell as a cell index, or None (S144-Q-290).

`session.get("localPlayerCellId", -1)` followed by `cellId == my_cell`
made the -1 "no local cell" default - and a real -1 from a spectator or
pre-assignment session - match any myTeam row or action that ALSO carried
-1, so RC read a stranger's spells and champion as the operator's and
`lock_pick` could lock an action that was never the operator's. A null or
absent local cell matched a row without a cellId the same way.

One resolver for the Python readers; the browser twin is
web/js/lib/local_cell.js (S144-T-1714). A cell index is a non-negative
int. Some LCU builds emit cells as JSON strings (s155), so an ASCII digit
string is read as its int; a bool, a float, a negative or any other shape
is "no cell" and must never be compared with `==`.
"""
from __future__ import annotations

from typing import Optional


def cell_index(value) -> Optional[int]:
    """`value` as a champ-select cell index (an int >= 0), else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, str) and value.isascii() and value.isdigit():
        return int(value)
    return None


def local_cell(session) -> Optional[int]:
    """The session's `localPlayerCellId` as a cell index, else None."""
    if not isinstance(session, dict):
        return None
    return cell_index(session.get("localPlayerCellId"))
