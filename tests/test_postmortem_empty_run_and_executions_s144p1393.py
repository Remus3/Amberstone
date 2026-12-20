"""The weekly death-pattern analyzer keeps a good report and counts real 1v1s.

S144-P-1393: a run that finds no deaths (an account change leaves only ids with
no stored matches) replaced the good report with an empty one and exited 0, so
the wrapper also bounced RC to load it.

S144-P-1394: a death with no champion killer (a tower, minions, a monster:
killer_id 0 in Match-V5) was counted as "Lost 1v1".
"""

from __future__ import annotations

import contextlib
import io
import json
import sqlite3
from typing import TYPE_CHECKING

import pytest

from scripts import postmortem_analyze as pm

if TYPE_CHECKING:
    from pathlib import Path

SELF = "PUUID-SELF"
EXIT_KEPT = 4


def _make_db(path: Path, killer_ids: list[int]) -> Path:
    """Write a one-match database: participant 1 dies once per killer id."""
    with contextlib.closing(sqlite3.connect(path)) as conn:
        conn.executescript("""
            CREATE TABLE matches (match_id TEXT, game_duration_s INTEGER);
            CREATE TABLE participants (
                match_id TEXT, participant_id INTEGER, team_id INTEGER, puuid TEXT,
                team_position TEXT, kills INTEGER, deaths INTEGER, assists INTEGER,
                total_minions_killed INTEGER, neutral_minions_killed INTEGER,
                vision_score INTEGER, total_damage_dealt_to_champs INTEGER);
            CREATE TABLE timeline_events (
                match_id TEXT, timestamp_ms INTEGER, event_type TEXT,
                killer_id INTEGER, victim_id INTEGER, assisting_ids_json TEXT);
            INSERT INTO matches VALUES ('NA1_TEST', 1800);
            INSERT INTO participants (match_id, participant_id, team_id, puuid, team_position)
                VALUES ('NA1_TEST', 1, 100, 'PUUID-SELF', ''), ('NA1_TEST', 6, 200, 'PUUID-ENEMY', '');
        """)
        conn.executemany(
            "INSERT INTO timeline_events VALUES ('NA1_TEST', ?, 'CHAMPION_KILL', ?, 1, '[]')",
            [((i + 1) * 200_000, killer) for i, killer in enumerate(killer_ids)],
        )
        conn.commit()
    return path


def _run(db: Path, out: Path, puuid: str) -> tuple[int, str]:
    """Run the analyzer and return its exit code and its stderr text."""
    err = io.StringIO()
    argv = ["--db", str(db), "--output", str(out), "--puuid", puuid,
            "--recaps", str(out.parent / "no_recaps.jsonl")]
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
        return pm.main(argv), err.getvalue()


@pytest.mark.parametrize("stored", [b'{"total_deaths": 27921, "top3": ["late_throw"]}\n', b"{half a repo"])
def test_a_run_with_no_deaths_keeps_the_stored_report(tmp_path: Path, stored: bytes) -> None:
    out = tmp_path / "death_patterns.json"
    out.write_bytes(stored)
    code, err = _run(_make_db(tmp_path / "h.db", [6]), out, "PUUID-NEW-ACCOUNT")
    assert (code, out.read_bytes()) == (EXIT_KEPT, stored)
    assert "no deaths" in err
    assert out.name in err


def test_a_run_with_no_deaths_still_writes_a_first_report(tmp_path: Path) -> None:
    out = tmp_path / "death_patterns.json"
    code, _err = _run(_make_db(tmp_path / "h.db", [6]), out, "PUUID-NEW-ACCOUNT")
    assert (code, json.loads(out.read_bytes())["total_deaths"]) == (0, 0)


def test_a_run_with_deaths_replaces_the_stored_report(tmp_path: Path) -> None:
    out = tmp_path / "death_patterns.json"
    out.write_bytes(b'{"total_deaths": 27921}\n')
    code, _err = _run(_make_db(tmp_path / "h.db", [6]), out, SELF)
    assert (code, json.loads(out.read_bytes())["total_deaths"]) == (0, 1)


def test_only_a_death_to_a_champion_is_a_lost_1v1(tmp_path: Path) -> None:
    # 6 is the enemy champion, 0 is a tower or minions, 1 is the victim itself.
    out = tmp_path / "death_patterns.json"
    _run(_make_db(tmp_path / "h.db", [6, 0, 1]), out, SELF)
    report = json.loads(out.read_bytes())
    counts = {key: row["count"] for key, row in report["patterns"].items()}
    assert report["total_deaths"] == 3
    assert counts["solo_1v1_loss"] == 1
    # The other patterns still see every death.
    assert counts["solo_pickoff"] == 3
