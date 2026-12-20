"""Read the foreign Live Client JSON fields the mode coaches parse.

One home for the ARAM, Arena and Brawl parsers, so they cannot drift apart: a
wrong-typed field reads as absent instead of raising out of the poll tick, and
a game name shared by two tags never picks the operator by roster order
(S144-T-3308).
"""

from __future__ import annotations

from coaches._base_coach import finite
from core.enemy_aware_stats import active_player_rows, full_riot_id
from core.liveclient_coerce import as_list

# The active player's name keys, in the shared matcher's order.
_NAME_KEYS = ("summonerName", "riotIdGameName", "riotId")
# A score above this is junk, as in dashboard/_liveclient.py.
_MAX_COUNT = 10 ** 6


def dict_or_empty(value: object) -> dict:
    """Return *value* when it is a dict, else {} (a foreign Live Client field)."""
    return value if isinstance(value, dict) else {}


def dict_rows(value: object, field: str) -> list[dict]:
    """Return the dict entries of the list *value*, else [].

    An object-shaped list (``{"0": row}``, RM-602) is read as a list, as in the
    dashboard. *field* names it in the one warning that logs.
    """
    return [v for v in as_list(value, field) if isinstance(v, dict)]


def str_or(value: object, default: str) -> str:
    """Return a non-empty str *value*, else *default*."""
    return value if isinstance(value, str) and value else default


def count(value: object) -> int:
    """Return a real number in 0.._MAX_COUNT as an int, else 0."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    n = int(finite(value))
    return n if 0 <= n <= _MAX_COUNT else 0


def pct(cur: int, cap: int) -> int:
    """Return cur / cap as a percent clamped to 0..100 (cap 0 reads as 1)."""
    # Integer division: a true one raises OverflowError on a huge HP value.
    return max(0, min(100, 100 * cur // max(cap, 1)))


def item_names(row: dict) -> list[str]:
    """Return the non-empty str item names of one allPlayers row."""
    items = dict_rows(row.get("items"), "items")
    names = [str_or(it.get("displayName"), "") for it in items]
    return [name for name in names if name]


def operator_rows(raw: dict, all_p: list[dict]) -> list[dict]:
    """Return every row that can be the operator; more than one is ambiguous."""
    # The shared matcher puts the full Riot ID before the game name. The active
    # player's own championName, when present, settles a shared name, and stands
    # in for a name that matches nobody.
    ap = dict_or_empty(raw.get("activePlayer"))
    rows = active_player_rows({"activePlayer": ap, "allPlayers": all_p})
    if full_riot_id(ap):
        # A row whose own full ID is another player's is never a stand-in
        # (S144-T-3353, S144-T-3354).
        candidates = rows or [p for p in all_p if not full_riot_id(p)]
    else:
        # A tagless active name against rows that carry only "Name#TAG". The
        # shared matcher refuses that shape on purpose (RM-456).
        names = [str_or(ap.get(key), "") for key in _NAME_KEYS]
        name = next(filter(None, names), "")
        if name and not rows:
            prefix = f"{name}#".lower()
            rows = [p for p in all_p if full_riot_id(p).startswith(prefix)]
        candidates = rows or all_p
    champ = str_or(ap.get("championName"), "")
    if champ and len(rows) != 1:
        rows = [p for p in candidates if p.get("championName") == champ] or rows
    return rows


def only_text(rows: list[dict], key: str) -> str:
    """Return the one non-empty str *key* value all *rows* agree on, else ""."""
    values = {str_or(p.get(key), "") for p in rows}
    return values.pop() if len(values) == 1 else ""
