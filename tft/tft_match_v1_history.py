"""Complete stored TFT games from Riot's TFT match API: level, gold, last round, traits."""
# S144-R-245. A game captured from the standalone client's end-of-game file has
# boards and placements but no level, gold left, last round, elimination time or
# traits. The League client's match history fills those in when League is opened;
# this command fills them in without it, from TFT-Match-V1.
#
#   python -m tft.tft_match_v1_history
#
# For each stored game with an end-of-game record and no history record: fetch
# that one match, check it is that game, store it beside the first record (the
# store is append-only and holds no player ids) and rate the game again.
#
# ADR-006: post-game only. Nothing is asked while a game is running, and nothing
# runs this by itself. The TFT key is read by core/riot_api.py (tft_key_scope).
# The outcome is kept in data/tft/match_v1_status.json under the state root
# (core/runtime_paths.py), so the review of a game still missing these values
# can say that Riot refused the key.
from __future__ import annotations

import json
import sys
import time
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import performance_tracker
from core import live_game_gate, operator_identity, polled_json, riot_api
from core.runtime_paths import state_path
from tft import setdata_infer, tft_placement

ROOT = Path(__file__).resolve().parent.parent
SOURCE_ROUTE = "tft-match-v1"
STATUS_FILE = ("data", "tft", "match_v1_status.json")
STORE_DIR = ("data", "tft_matches")
STATUSES = frozenset({"ok", "refused", "error", "no_key", "no_identity", "no_account"})


def status_path(root: str | Path | None = None) -> Path:
    """Return the file that keeps the outcome of the last run, under the state root."""
    return state_path(*STATUS_FILE) if root is None else Path(root).joinpath(*STATUS_FILE)


def _last_run(root: str | Path | None) -> dict:
    try:
        doc = json.loads(status_path(root).read_text(encoding="ascii"))
    except (OSError, ValueError, RecursionError):
        return {}
    return doc if isinstance(doc, dict) else {}


def last_status(root: str | Path | None = None) -> str:
    """Return the outcome of the last run, "" when there was none or it is unreadable."""
    status = _last_run(root).get("status")
    return status if isinstance(status, str) and status in STATUSES else ""


def last_refusal(root: str | Path | None = None) -> str:
    """Return what the last run's refusal proves: "account", "no_tft_access" or "unclear"."""
    # A 403 alone does not say why (core/riot_api.py), so a key is only called
    # short of TFT access when the same run saw it work on the account lookup.
    # An id from the cache, or a file without these words, proves nothing.
    run = _last_run(root)
    at = run.get("refused_endpoint")
    if at == "account_v1":
        return "account"
    vouched = run.get("account_lookup") == "ok" and run.get("match_lookup") == "refused"
    return "no_tft_access" if at == "tft_match_v1_detail" and vouched else "unclear"


def games_to_fill(store_dir: Path) -> list[int]:
    """Return the stored games that have no history record, newest first."""
    eog, history = tft_placement.SOURCE_EOG, tft_placement.SOURCE_HISTORY
    try:
        names = {p.name for p in store_dir.iterdir()}
    except OSError:
        return []
    ids = [int(gid) for gid, _, rest in (n.partition(".") for n in names)
           if rest == f"{eog}.json" and gid.isascii() and gid.isdigit()
           and f"{gid}.{history}.json" not in names]
    return sorted(ids, reverse=True)


def _local_puuid(info: dict, puuids: set, riot_ids: set) -> str | None:
    # The operator's id in this match. A match fetched under an older key names
    # its players by that key's ids, so the Riot ID is asked second.
    rows = [p for p in info.get("participants") or []
            if isinstance(p, dict) and isinstance(p.get("puuid"), str)]
    for p in rows:
        if p["puuid"] in puuids:
            return p["puuid"]
    for p in rows:
        name, tag = p.get("riotIdGameName"), p.get("riotIdTagline")
        if (isinstance(name, str) and isinstance(tag, str)
                and (name.casefold(), tag.casefold()) in riot_ids):
            return p["puuid"]
    return None


def _record_of(match: object, game_id: int, puuids: set, riot_ids: set) -> dict | None:
    # The history record of a fetched match, or None when it is not this game or
    # none of its players is the operator.
    info = match.get("info") if isinstance(match, dict) else None
    if not isinstance(info, dict) or info.get("gameId") != game_id:
        return None
    if not isinstance(info.get("participants"), list):
        return None
    puuid = _local_puuid(info, puuids, riot_ids)
    record = tft_placement.parse_history_game({"json": info}, puuid) if puuid else None
    if record is None or record["game_id"] != game_id:
        return None
    return {**record, "source_route": SOURCE_ROUTE}


def _rate(root: Path, game_id: int, store_dir: Path) -> None:
    performance_tracker.rate_tft_game(root, game_id, store_dir=store_dir)


def _fill_all(games: list[int], seen: riot_api.OutcomeScope, riot: ModuleType,
              identity: ModuleType, store: Callable[[dict], None]) -> tuple[str, dict]:
    # Ask for each game in turn; return the run's status and its lookups. A refused key refuses
    # every later call too, so the first refusal ends the run. The lookups
    # say what each kind of lookup answered, for the status file of a refused run.
    platform = str(identity.platform()).upper()
    region = setdata_infer.regional_route(platform)
    accounts = [(n, t) for n, t in identity.accounts()]
    puuids = set()
    for name, tag in accounts:
        account = riot.get_account_by_riot_id(name, tag, region=region)
        if seen.refused:
            return "refused", {"account_lookup": "refused"}
        if isinstance(account, dict) and isinstance(account.get("puuid"), str):
            puuids.add(account["puuid"])
    if not puuids:
        return seen.status("no_account"), {}
    # Read before any game is asked for: a game's "ok" says nothing about this.
    asked = len(seen.outcomes)
    lookups = {"account_lookup": "ok" if "ok" in seen.outcomes else "from_cache"}
    riot_ids = {(n.casefold(), t.casefold()) for n, t in accounts}
    for game_id in games:
        match = riot.get_tft_match(f"{platform}_{game_id}", region=region)
        if seen.refused:
            lookups["match_lookup"] = "some_ok" if "ok" in seen.outcomes[asked:] else "refused"
            break
        record = _record_of(match, game_id, puuids, riot_ids)
        if record is not None:
            store(record)
    return seen.status("ok"), lookups


def fill(*, root: str | Path | None = None, riot: ModuleType | None = None,
         identity: ModuleType | None = None,
         rate: Callable[..., None] | None = None) -> dict:
    """Complete every stored game that lacks a history record; return counts."""
    # {"status", "wanted", "stored"}: `status` is "ok", "refused" (Riot refused
    # the key), "error" (another failed call), "no_key", "no_identity",
    # "no_account" or "live_game" (a game is running, nothing was asked).
    base = Path(root if root is not None else ROOT)
    store_dir = base.joinpath(*STORE_DIR)
    riot, identity, rate = riot or riot_api, identity or operator_identity, rate or _rate
    if live_game_gate.live_game_now():
        return {"status": "live_game", "wanted": 0, "stored": 0}
    games = games_to_fill(store_dir)
    out = {"status": "ok", "wanted": len(games), "stored": 0}
    if not games:
        return out

    def store(record: dict) -> None:
        if tft_placement.persist(record, store_dir=store_dir):
            out["stored"] += 1
            rate(base, record["game_id"], store_dir)

    lookups: dict = {}
    with riot.tft_key_scope() as has_key, riot.track_outcomes() as seen:
        if not has_key:
            out["status"] = "no_key"
        elif not identity.is_configured():
            out["status"] = "no_identity"
        else:
            out["status"], lookups = _fill_all(games, seen, riot, identity, store)
    path = status_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Which lookup was refused, and what the others answered, decide the fix
    # (last_refusal). Fixed words, no key text, no player and no game id.
    if seen.refused_by:
        out.update(lookups, refused_endpoint=seen.refused_by)
    kept = json.dumps({**out, "at_unix": int(time.time())})
    polled_json.atomic_write_bytes(path, kept.encode("ascii"))
    return out


def main() -> int:
    """Run the command: python -m tft.tft_match_v1_history."""
    out = fill()
    sys.stdout.write(json.dumps(out, sort_keys=True) + "\n")
    return 0 if out["status"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
