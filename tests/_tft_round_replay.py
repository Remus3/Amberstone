"""A synthetic TFT game as the client's two files show it (RM-2241 tests).

The TIMING follows two recorded games (2026-10-25, kept out of git): a
placeholder rewrite at the opening carousel, one rewrite as each combat starts,
one more 25-40 s later when a player goes out, no rewrite for a carousel. Every
name, id, HP and board below is invented.
"""
from __future__ import annotations

import datetime
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

T0 = 1_792_929_600.0  # 2026-10-25 12:00:00 UTC
LOCAL_ID = 900_002
LOCAL_ROW = 2
UNITS = ("DA_18_Shen", "DA_18_Yorick", "DA_18_Xayah")
_LOG_BODY = ("TFT: [Client] TFTPerformanceSubsystem_21: Scheduled phase garbage collection - "
             "time since last GC start: [18.7] / Phase[ETFTPhaseType::{}]")


@dataclass
class Step:
    """One rewrite of the per-round file."""

    length: int  # the game clock it carries
    doc: dict
    round_seq: int
    elimination: bool = False


@dataclass
class Game:
    """The rewrites and log lines of one game, and what a full record holds."""

    zero: float  # epoch of game clock 0
    steps: list = field(default_factory=list)
    log: list = field(default_factory=list)  # (game clock, phase)
    local_hp: list = field(default_factory=list)  # as each round's combat began

    @property
    def rounds(self) -> int:
        return self.steps[-1].round_seq

    def log_bytes(self, until: float = 1e9) -> bytes:
        """The log as it stands at game clock `until`."""
        return "".join(_log_line(self.zero + at, phase)
                       for at, phase in self.log if at <= until).encode("ascii")


def _log_line(ts: float, phase: str) -> str:
    t = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc)
    return f"[{t:%Y.%m.%d-%H.%M.%S}:{t.microsecond // 1000:03d}][  1]" + _LOG_BODY.format(phase) + "\r\n"


def _doc(game_id: int, length: int, hp: list, out: list, ids: list) -> dict:
    live = sorted((i for i in range(8) if hp[i] > 0), key=lambda i: (-hp[i], i))
    rank = {i: n for n, i in enumerate(live, 1)}
    rank.update({i: 8 - n for n, i in enumerate(out)})
    players = [{
        "health": hp[i], "ffaStanding": rank.get(i, -1), "augments": [], "isInteractable": True,
        "playerId": ids[i], "PUUID": "", "riotIdGameName": f"Synthetic{ids[i]}",
        "riotIdTagLine": "SYN", "summonerName": "",
        "boardPieces": [{"championName": u, "starLevel": 1, "itemNames": [], "price": 2}
                        for u in UNITS[:1 + i % 3]] if rank else [],
    } for i in range(8)]
    return {"gameId": game_id, "gameMode": "TFT", "queueId": 1100, "queueType": "RANKED_TFT",
            "statsBlock": {"gameLengthSeconds": length, "setCoreName": "TFTSet19",
                           "players": players}}


def make_game(game_id: int = 5_000_000_777, zero: float = T0, *, ids: list | None = None) -> Game:
    """A whole game: the opening, then combats until one player is left. Player
    i loses 5 + i HP a round, the local player (row 2) 7, so rows 7..1 go out."""
    ids = ids or [LOCAL_ID if i == LOCAL_ROW else 800_000 + i for i in range(8)]
    g, hp, out, seq = Game(zero), [100] * 8, [], 1
    g.steps.append(Step(43, _doc(game_id, 43, [-1] * 8, [], ids), 1))
    g.local_hp.append(None)
    g.log.append((57, "DraftDeparture"))
    clock = 65
    while len(out) < 7:
        seq += 1
        g.steps.append(Step(clock, _doc(game_id, clock, hp, out, ids), seq))
        g.local_hp.append(max(hp[LOCAL_ROW], 0))
        g.log.append((clock - 0.1, "PlanningDeparture"))
        lost = [i for i in range(7, -1, -1) if hp[i] > 0 and hp[i] - 5 - i <= 0]
        hp = [h if h <= 0 else h - 5 - i for i, h in enumerate(hp)]
        if lost:
            out = out + lost
            if len(out) == 8:  # the last one standing never loses
                out.pop()
                hp[0] = 1
            g.steps.append(Step(clock + 30, _doc(game_id, clock + 30, hp, out, ids), seq, True))
        g.log.append((clock + 32, "CombatDeparture"))
        if seq % 6 == 5:  # a carousel: longer, and nothing is written for it
            g.log.append((clock + 70, "DraftDeparture"))
            clock += 40
        clock += 50 if seq % 6 == 0 else 66
    return g


def make_short_round(gap: int, *, out_after: int | None = None) -> Game:
    """Five combats; a player goes out in the third (row 7), and the fourth
    begins only `gap` s after it. The elimination rewrite is included when
    `out_after` says how many seconds into the third combat it lands."""
    ids = [LOCAL_ID if i == LOCAL_ROW else 800_000 + i for i in range(8)]
    g, full = Game(T0), [90, 80, 70, 60, 50, 40, 30, 5]
    g.log.append((57, "DraftDeparture"))
    left = [*full[:7], -3]
    clocks = [100, 166, 166 + gap, 232 + gap]
    for seq, (clock, hp) in enumerate(zip(clocks, [full, full, left, left], strict=True), 2):
        out = [7] if hp is left else []
        g.steps.append(Step(clock, _doc(5_000_000_779, clock, hp, out, ids), seq))
        g.local_hp.append(70)
        g.log.append((clock - 0.1, "PlanningDeparture"))
        if seq == 3 and out_after is not None:
            at = clock + out_after
            g.steps.append(Step(at, _doc(5_000_000_779, at, left, [7], ids), seq, True))
        end = out_after or min(gap - 18, 32)
        g.log.append((clock + (end if seq == 3 else 32) - 0.3, "CombatDeparture"))
    return g


def put(path: Path, doc: dict, mtime: float) -> None:
    """Replace the per-round file the way a finished rewrite looks."""
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(json.dumps(doc).encode("ascii"))
    tmp.replace(path)
    os.utime(path, (mtime, mtime))
