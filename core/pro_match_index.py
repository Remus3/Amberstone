"""Recover the set of stored matches the operator played WITH a pro.

The original plan for this was a Riot API fan-out: resolve every pro Riot ID to
a puuid, page each pro's Match-V5 id list, and intersect with the operator's.
That is unnecessary. `data/rewind_history.db` already stores
`participants.riot_id_game_name` + `riot_id_tagline` for 29418 of 30592
participant rows, so the recovery is a local read-only SQL join costing zero
API calls. Those counts are the measurement (its scratch spec was never tracked).

The pro roster lives in an .xlsx on the operator's Desktop. Neither openpyxl nor
pandas is installed on the Python314 interpreter, so the sheet is parsed with
stdlib zipfile + ElementTree against the two parts that matter:
`xl/sharedStrings.xml` and `xl/worksheets/sheet1.xml`.

Read-only by construction: the DB is opened `mode=ro` via URI, and the path is
percent-encoded into that URI so a `?`, `#` or `%` in it is part of the FILE
NAME, never URI syntax (a raw `?mode=rwc` suffix used to replace `mode=ro` and
create a file). This module never writes.

Contracts (s144 true-audit cycle 470, S144-T-1746..1750):
  * Riot IDs match caselessly (`str.casefold`, not SQLite's ASCII-only
    `lower()`), trimmed, and never on a blank game name or tagline.
  * `same_team` is True only when the operator's team in that match is KNOWN
    (one non-NULL team across the operator's rows) and equals the pro's
    non-NULL team. A NULL on either side, or an operator seen on two teams in
    one match, reads False.
  * A malformed workbook is a `ValueError` naming what is wrong (a missing
    sheet, a bad shared-string index, an out-of-order or out-of-range cell
    reference, a DOCTYPE, a part larger than `_MAX_PART_BYTES`, XML that does
    not parse); a file that is not a zip is `zipfile.BadZipFile`. Cells are placed by their column reference, so a sparse row
    keeps each value in its own column.
  * `describe_matches` takes an iterable of str ids (a bare str is a
    `TypeError`) and binds them in chunks, so any number of ids works.

Unwired: no runtime module imports this one (measured 2026-11-06; only the
tests/test_pro_match_index*.py files do). tests/test_stale_prose_claims_s144p227.py
re-checks that line against the import graph, so wiring the module makes it
fail until the line is dropped.
"""

from __future__ import annotations

import re
import sqlite3
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, Optional

from core import operator_identity

_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_SHEET_PART = "xl/worksheets/sheet1.xml"
_SHARED_PART = "xl/sharedStrings.xml"

# A roster sheet is a few KB. The cap bounds a decompression bomb: a part is
# never read past it, whatever its zip header claims.
_MAX_PART_BYTES = 16 * 1024 * 1024
# Excel's last column is XFD (16384); a reference past it is not a real cell.
_MAX_COLUMN = 16384
_CELL_REF = re.compile(r"([A-Z]{1,3})([1-9][0-9]*)")
# A real .xlsx part never carries a DTD. Refusing one closes the entity-
# expansion class whatever the bundled expat does. OOXML parts are UTF-8 or
# UTF-16, so the marker is checked in all three encodings.
_DTD_MARKERS = tuple(
    word.encode(codec)
    for word in ("<!DOCTYPE", "<!ENTITY")
    for codec in ("utf-8", "utf-16-le", "utf-16-be")
)
# Well under SQLite's bound-parameter limit (999 before 3.32, 32766 after).
_SQL_CHUNK = 500

# Operator-local spreadsheet, resolved under THIS account's home rather than
# baked in: a path naming another account's home silently does not exist, and
# the caller then reads it as "no roster" instead of "wrong account".
DEFAULT_ROSTER_PATH = (
    Path.home() / "Desktop" / "Challenger" / "Played with Pro List.xlsx"
)

# The operator's accounts share one game name across their taglines, so the
# join keys on the game name alone. Read from config, never baked in: the name
# is personal, and a hardcoded one silently joins on nobody on any other
# install. See core/operator_identity.py.
OPERATOR_GAME_NAME = operator_identity.game_name()


def _read_part(z: zipfile.ZipFile, name: str, *, required: bool) -> Optional[ET.Element]:
    """Parse one zip part, bounded in size and refusing a DTD."""
    try:
        info = z.getinfo(name)
    except KeyError:
        if required:
            raise ValueError(f"xlsx has no {name} part") from None
        return None
    if info.file_size > _MAX_PART_BYTES:
        raise ValueError(f"xlsx part {name} is larger than {_MAX_PART_BYTES} bytes")
    # zipfile never yields more than the header's file_size and checks the
    # CRC at the end (a lying header is zipfile.BadZipFile), so the check
    # above bounds the read; the explicit limit is a belt on top of it.
    with z.open(info) as fh:
        data = fh.read(_MAX_PART_BYTES)
    if any(marker in data for marker in _DTD_MARKERS):
        raise ValueError(f"xlsx part {name} carries a DOCTYPE or ENTITY declaration")
    try:
        return ET.fromstring(data)
    except ET.ParseError as exc:
        raise ValueError(f"xlsx part {name} is not well-formed XML: {exc}") from exc


def _rich_text(elem: ET.Element) -> str:
    """Text of a shared-string `si` or an inline `is`: its `t`, or its runs' `t`.

    Phonetic guide runs (`rPh`) are NOT part of the cell value, so this reads
    only a direct `t` child and the `t` inside each `r` run.
    """
    parts: list[str] = []
    for child in elem:
        if child.tag == _NS + "t":
            parts.append(child.text or "")
        elif child.tag == _NS + "r":
            run = child.find(_NS + "t")
            if run is not None:
                parts.append(run.text or "")
    return "".join(parts)


def _column_index(ref: str) -> int:
    """Zero-based column of an A1-style reference ("C2" -> 2)."""
    match = _CELL_REF.fullmatch(ref)
    if match is None:
        raise ValueError(f"xlsx cell reference {ref!r} is not a valid A1 reference")
    col = 0
    for letter in match.group(1):
        col = col * 26 + (ord(letter) - ord("A") + 1)
    if col > _MAX_COLUMN:
        raise ValueError(f"xlsx cell reference {ref!r} is past the last column")
    return col - 1


def _cell_text(cell: ET.Element, shared: list[str]) -> str:
    kind = cell.get("t")
    if kind == "inlineStr":
        inline = cell.find(_NS + "is")
        return "" if inline is None else _rich_text(inline)
    value = cell.find(_NS + "v")
    if value is None or value.text is None:
        return ""
    if kind != "s":
        return value.text
    raw = value.text.strip()
    if not (raw.isascii() and raw.isdigit()) or int(raw) >= len(shared):
        ref = cell.get("r", "?")
        raise ValueError(f"xlsx cell {ref} names shared string {raw!r}, which does not exist")
    return shared[int(raw)]


def _sheet_rows(xlsx_path: Path) -> list[list[str]]:
    """Return sheet1 as a list of row-cell-string lists (stdlib only).

    Excel omits empty cells, so each cell goes to the column its `r`
    reference names and the gap is filled with "". A cell without a
    reference takes the next column.
    """
    with zipfile.ZipFile(xlsx_path) as z:
        sst = _read_part(z, _SHARED_PART, required=False)
        sheet = _read_part(z, _SHEET_PART, required=True)
    shared = [] if sst is None else [_rich_text(si) for si in sst.iter(_NS + "si")]
    rows: list[list[str]] = []
    for row in sheet.iter(_NS + "row"):
        cells: list[str] = []
        for cell in row.findall(_NS + "c"):
            ref = cell.get("r")
            col = len(cells) if ref is None else _column_index(ref)
            if col < len(cells):
                raise ValueError(f"xlsx cell {ref} is out of column order in its row")
            cells.extend([""] * (col - len(cells)))
            cells.append(_cell_text(cell, shared))
        rows.append(cells)
    return rows


def load_pro_roster(xlsx_path: Optional[Path] = None) -> list[dict]:
    """Parse the pro list into roster dicts.

    Sheet header is `NA Summoner | Role / Team | Pro Name`. Rows without a
    full Riot ID in column 0 (a non-blank game name, `#`, a non-blank tagline)
    are skipped - the sheet carries trailing blank rows (90 raw rows, 30
    populated as of 2026-07-20). Whitespace around either half is trimmed, so
    `riot_id` is always `<game_name>#<tagline>`.
    """
    path = Path(xlsx_path) if xlsx_path is not None else DEFAULT_ROSTER_PATH
    roster: list[dict] = []
    for cells in _sheet_rows(path)[1:]:
        if not cells:
            continue
        game_name, sep, tagline = cells[0].strip().partition("#")
        game_name, tagline = game_name.strip(), tagline.strip()
        if not sep or not game_name or not tagline:
            continue
        roster.append(
            {
                "riot_id": f"{game_name}#{tagline}",
                "game_name": game_name,
                "tagline": tagline,
                "role_team": cells[1].strip() if len(cells) > 1 else "",
                "pro_name": cells[2].strip() if len(cells) > 2 else "",
            }
        )
    return roster


def _ro_uri(db_path: str | Path) -> str:
    """Read-only SQLite URI for a FILE path: `?`, `#`, `%` stay in the name."""
    quoted = urllib.parse.quote(Path(db_path).as_posix(), safe="/:")
    return f"file:{quoted}?mode=ro"


def _identity_key(value: object) -> Optional[str]:
    """Caseless, trimmed key for one half of a Riot ID; None when unusable."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text.casefold() if text else None


def _team(value: object) -> Optional[int]:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def find_pro_matches(
    db_path: str | Path,
    roster: Iterable[Mapping],
    same_team_only: bool = True,
) -> dict[str, list[dict]]:
    """Map match_id -> the pros in that match, joined locally.

    With ``same_team_only`` (the default) a match is returned only when the pro
    shared the operator's ``team_id`` - "played WITH", not "played against".
    The flag selects which matches are RETURNED; it never changes what
    ``same_team`` MEANS. Every emitted row carries the real answer, so the two
    modes agree on any match they both return.

    Never joins on puuid: `participants.puuid` holds two distinct values per
    operator tagline because the API key rotated, and a fresh API puuid will
    not match a stored one. The Riot ID is the durable identity.

    ``roster`` is an iterable of mappings; any other row is a TypeError, and
    a row without a usable game name and tagline is skipped. Rows come out in roster
    order, then table order.
    """
    wanted: list[tuple[Mapping, tuple[str, str]]] = []
    for pro in roster:
        if not isinstance(pro, Mapping):
            raise TypeError(f"roster row must be a dict, not {type(pro).__name__}")
        name = _identity_key(pro.get("game_name"))
        tag = _identity_key(pro.get("tagline"))
        if name is not None and tag is not None:
            wanted.append((pro, (name, tag)))

    operator_key = _identity_key(OPERATOR_GAME_NAME)
    hits: dict[tuple[str, str], list[tuple[str, Optional[int]]]] = {
        key: [] for _, key in wanted
    }
    # Loaded in BOTH modes on purpose. `same_team` is emitted on every
    # returned row, so populating this only under `same_team_only` would
    # leave it empty in the other mode and pin the flag to False on matches
    # the pro genuinely shared (RM-356).
    operator_teams: dict[str, set[int]] = {}
    conn = sqlite3.connect(_ro_uri(db_path), uri=True)
    try:
        # One scan, matched in Python: SQLite's lower() folds ASCII only, so a
        # SQL-side caseless join misses a non-ASCII Riot ID in another case.
        rows = conn.execute(
            "SELECT match_id, team_id, riot_id_game_name, riot_id_tagline "
            "FROM participants"
        )
        for match_id, team_id, game_name, tagline in rows:
            name = _identity_key(game_name)
            if not isinstance(match_id, str) or name is None:
                continue
            team = _team(team_id)
            if name == operator_key:
                known = operator_teams.setdefault(match_id, set())
                if team is not None:
                    known.add(team)
            tag = _identity_key(tagline)
            if tag is not None and (name, tag) in hits:
                hits[(name, tag)].append((match_id, team))
    finally:
        conn.close()

    found: dict[str, list[dict]] = {}
    for pro, key in wanted:
        for match_id, team in hits[key]:
            teams = operator_teams.get(match_id, set())
            # `teams` never holds None, so a NULL pro team can never equal it.
            same_team = teams == {team}
            if same_team_only and not same_team:
                continue
            found.setdefault(match_id, []).append(
                {
                    "pro_name": pro.get("pro_name", ""),
                    "role_team": pro.get("role_team", ""),
                    "riot_id": pro.get("riot_id", ""),
                    "same_team": same_team,
                }
            )
    return found


def describe_matches(
    db_path: str | Path,
    match_ids: Iterable[str],
) -> dict[str, dict[str, Any]]:
    """Return per-match metadata for the recovered ids (ingestion evidence).

    ``match_ids`` is any iterable of str ids except a bare str / bytes (which
    would read one id per character): TypeError. Duplicates are read once;
    no ids returns {} without opening the DB.
    """
    if isinstance(match_ids, (str, bytes, bytearray)) or not isinstance(match_ids, Iterable):
        raise TypeError("match_ids must be an iterable of str match ids, not one string")
    ids = list(dict.fromkeys(match_ids))
    for match_id in ids:
        if not isinstance(match_id, str):
            raise TypeError(f"match id must be a str, not {type(match_id).__name__}")
    if not ids:
        return {}
    out: dict[str, dict[str, Any]] = {}
    conn = sqlite3.connect(_ro_uri(db_path), uri=True)
    try:
        for start in range(0, len(ids), _SQL_CHUNK):
            chunk = ids[start:start + _SQL_CHUNK]
            placeholders = ",".join("?" * len(chunk))
            rows = conn.execute(
                "SELECT match_id, queue_id, patch, game_creation_ts, "
                "has_stats, has_timeline FROM matches "
                f"WHERE match_id IN ({placeholders})",
                tuple(chunk),
            )
            for r in rows:
                out[r[0]] = {
                    "queue_id": r[1],
                    "patch": r[2],
                    "game_creation_ts": r[3],
                    "has_stats": r[4],
                    "has_timeline": r[5],
                }
    finally:
        conn.close()
    return out
