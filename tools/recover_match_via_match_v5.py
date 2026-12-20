"""Item 211 recovery: re-attach a missing lcu_match_detail to a specific
match_history.db row by fetching the Match-V5 detail via Riot's web API.

Use when an orphan row exists (row written by performance_tracker; LCU
ingest never landed) AND the operator wants the items + post-game data
visible on Home Recent-5 / Post Game Review.

Per ADR-006 the Riot Web API is permitted for post-game enrichment.
Personal-tier key required at API-Key-Riot.txt.

Flow:
  1. Resolve current puuid via Account-V1 (DB rows may carry stale rotated
     PUUIDs - matches.tracked_puuid is NOT a reliable source).
  2. List matches by puuid within --window-min minutes of the row's
     db.timestamp (default +/- 30 min).
  3. Filter to the target champion (matches db.champion).
  4. Fetch full Match-V5 detail; synthesize an LCU-shaped blob with
     participantIdentities + participants[] (teamId, stats) + teams[].
  5. POST /api/last-match/ingest. The new gameId-keyed ingest logic
     attaches the blob to the right row via timestamp window fallback.

Synth blob is marked _source = "match_v5_recovery_item211" so downstream
consumers can distinguish recovered-from-API rows from LCU-live ingests.

s144 true-audit (S144-T-2318..2324). Every failure is a one-line message and
a non-zero exit, never a traceback:
  * the row read opens the database READ-ONLY through a ``file:`` URI built
    by ``Path.as_uri`` (a mistyped ``--db`` used to be CREATED as an empty
    file, then raised "no such table"; a '#' or '%' in the path stays part
    of the file name);
  * a row timestamp in any ISO shape parses; junk is a message;
  * the Match-V5 body is bytes RC did not author: a junk item id, number or
    envelope degrades to 0 / skipped instead of raising, and gameDuration
    follows Riot's documented unit rule (seconds when gameEndTimestamp is
    present, milliseconds when it is absent) instead of a > 100_000 guess
    that read a short legacy game as hours;
  * an unreachable dashboard is status 0, a response body is read bounded
    and decoded with replacement;
  * ``--dashboard`` must be an ``https://host[:port]`` root (the POST uses
    the no-verify loopback TLS context, so a ``file:`` / plain-http / userinfo
    URL is refused at parse time) and ``--window-min`` is 1.._WINDOW_MAX_MIN.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import http.client
import json
import sqlite3
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:  # run as `python tools/<this>.py`: core/ is a sibling of tools/
    sys.path.insert(0, str(_ROOT))

from core.tls_policy import client_context_noverify  # noqa: E402  (after the path guard above)

_DB = _ROOT / "data" / "match_history.db"
_DASH = "https://127.0.0.1:8888"

# A Match-V5 id / count is an int64 at most (SQLite INTEGER); the ingest
# route's own coercer caps it the same way.
_INT64_MAX = 2**63 - 1
# Riot: gameDuration is milliseconds before patch 11.20 (no gameEndTimestamp
# in the payload) and seconds after it.
_MS_PER_S = 1000
# The ingest reply is a small JSON object; anything past this is cut.
_BODY_CAP = 4096
_WINDOW_MIN_MIN = 1
_WINDOW_MAX_MIN = 1440
_ROW_TS_FORMAT = "%Y-%m-%d %H:%M:%S"
# "YYYY-MM-DD" then " " or "T": the date / time separator position.
_ISO_SEP_AT = 10


def _row_info(db: Path, row_id: int) -> tuple[str, str, str]:
    """Returns (timestamp, mode, champion) for row_id."""
    uri = Path(db).absolute().as_uri() + "?mode=ro"
    try:
        c = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as exc:
        sys.exit(f"cannot open {db} read-only ({type(exc).__name__}) - check --db")
    try:
        r = c.execute(
            "SELECT timestamp, mode, champion FROM matches WHERE id = ?",
            (row_id,),
        ).fetchone()
    except sqlite3.Error as exc:
        sys.exit(f"cannot read row {row_id} from {db} ({type(exc).__name__}: {exc}) - is it a match_history.db?")
    finally:
        c.close()
    if not r:
        sys.exit(f"row id {row_id} not in {db}")
    return r[0], r[1], r[2]


def _iso_or_none(text: str) -> _dt.datetime | None:
    """Parse an ISO date-time with a time part, or return None."""
    if text[_ISO_SEP_AT:_ISO_SEP_AT + 1] not in {" ", "T"}:
        return None
    try:
        return _dt.datetime.fromisoformat(text)
    except ValueError:
        return None


def _row_unix_s(ts: object) -> int:
    """Turn a matches.timestamp into unix seconds, or exit with a message."""
    when = None
    if isinstance(ts, str):
        text = ts.strip()
        try:
            when = _dt.datetime.strptime(text, _ROW_TS_FORMAT)
        except ValueError:
            when = _iso_or_none(text)
    if when is not None:
        try:
            return int(when.timestamp())
        except (OverflowError, OSError, ValueError):
            when = None
    sys.exit(f"row timestamp {ts!r} is not a date-time - cannot build the search window")


def _as_count(value: object) -> int:
    """Return a Match-V5 number as a non-negative int64, else 0 (never raises)."""
    if isinstance(value, bool):
        return 0
    if isinstance(value, float):
        if not value.is_integer():  # False for NaN and +/-inf too
            return 0
        value = int(value)
    elif isinstance(value, str):
        text = value.strip()
        if not text or len(text) > 19 or not text.isascii() or not text.isdigit():  # int64 is 19 digits
            return 0
        value = int(text)
    if not isinstance(value, int) or value < 0 or value > _INT64_MAX:
        return 0
    return value


def _participants(detail: object) -> list[dict]:
    """Return the dict participants of a Match-V5 detail; [] for any junk shape."""
    info = detail.get("info") if isinstance(detail, dict) else None
    rows = info.get("participants") if isinstance(info, dict) else None
    if not isinstance(rows, list):
        return []
    return [p for p in rows if isinstance(p, dict)]


def _champion_name(p: dict) -> str:
    """Return a participant's stripped championName, or "" when it is not a string."""
    name = p.get("championName")
    return name.strip() if isinstance(name, str) else ""


def _game_duration_s(info: dict) -> int:
    """Return gameDuration in seconds: Riot sends seconds when gameEndTimestamp
    is present, milliseconds in older payloads (before patch 11.20)."""
    raw = _as_count(info.get("gameDuration"))
    if "gameEndTimestamp" in info:
        return raw
    return raw // _MS_PER_S


# Match-V5 objective -> the LCU team keys (first, kills). "firstDargon" is the
# LCU's own spelling; None = the LCU sends no such key.
_LCU_OBJECTIVE_KEYS = {
    "champion": ("firstBlood", None),
    "tower": ("firstTower", "towerKills"),
    "baron": ("firstBaron", "baronKills"),
    "dragon": ("firstDargon", "dragonKills"),
    "inhibitor": ("firstInhibitor", "inhibitorKills"),
    "riftHerald": (None, "riftHeraldKills"),
    "horde": (None, "hordeKills"),
}


def _synth_lcu_teams(info: dict) -> list[dict]:
    """Return info.teams as LCU team rows, without any row it cannot fill."""
    rows = info.get("teams")
    out = []
    for team in rows if isinstance(rows, list) else []:
        if not isinstance(team, dict) or not _as_count(team.get("teamId")):
            continue
        objectives = team.get("objectives")
        if not isinstance(objectives, dict) or not objectives:
            continue
        bans = team.get("bans")
        row = {
            "teamId": team["teamId"],
            "win": "Win" if team.get("win") is True else "Fail",
            "bans": bans if isinstance(bans, list) else [],
        }
        for name, (first_key, kills_key) in _LCU_OBJECTIVE_KEYS.items():
            taken = objectives.get(name)
            if not isinstance(taken, dict):
                taken = {}
            if first_key:
                row[first_key] = taken.get("first") is True
            if kills_key:
                row[kills_key] = _as_count(taken.get("kills"))
        out.append(row)
    return out


def _synth_lcu_detail(m5: dict, puuid: str) -> dict:
    info = m5.get("info") if isinstance(m5, dict) else None
    if not isinstance(info, dict):
        info = {}
    identities = []
    participants_out = []
    for p in _participants(m5):
        pid = p.get("participantId")
        identities.append(
            {"participantId": pid, "player": {"puuid": p.get("puuid")}}
        )
        stats = {f"item{i}": _as_count(p.get(f"item{i}")) for i in range(7)}
        for fld in (
            "championId", "teamId", "kills", "deaths", "assists",
            "win", "goldEarned", "totalDamageDealtToChampions",
            "totalMinionsKilled", "neutralMinionsKilled",
            "visionScore", "champLevel",
        ):
            stats[fld] = p.get(fld)
        participants_out.append({
            "participantId": pid,
            "championId": p.get("championId"),
            "teamId": p.get("teamId"),
            "stats": stats,
        })
    return {
        "gameId": info.get("gameId"),
        "gameCreation": _as_count(info.get("gameCreation")),
        "gameDuration": _game_duration_s(info),
        "gameMode": info.get("gameMode"),
        "queueId": info.get("queueId"),
        "mapId": info.get("mapId"),
        "participantIdentities": identities,
        "participants": participants_out,
        "teams": _synth_lcu_teams(info),
        "_source": "match_v5_recovery_item211",
        "_puuid_used": puuid,
    }


def _bounded_text(raw: bytes) -> str:
    """Decode a reply body with replacement, cut at _BODY_CAP bytes."""
    text = raw[:_BODY_CAP].decode("utf-8", errors="replace")
    if len(raw) > _BODY_CAP:
        text += " ...[truncated]"
    return text


def _post_ingest(puuid: str, detail: dict, dashboard: str) -> tuple[int, str]:
    body = json.dumps({"tracked_puuid": puuid, "match_detail": detail}).encode()
    req = urllib.request.Request(
        f"{dashboard}/api/last-match/ingest",
        data=body,
        headers={"Content-Type": "application/json"},
    )
    ctx = client_context_noverify()   # loopback mkcert dashboard; RM-752 floor
    try:
        with urllib.request.urlopen(req, context=ctx, timeout=15) as r:
            return (r.status, _bounded_text(r.read(_BODY_CAP + 1)))
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read(_BODY_CAP + 1)
        except (OSError, http.client.HTTPException):
            raw = b""
        return (exc.code, _bounded_text(raw))
    except (OSError, http.client.HTTPException) as exc:
        # URLError, a refused / reset connection and a timeout are all
        # OSError; a malformed status line is an HTTPException.
        return (0, f"dashboard unreachable: {type(exc).__name__}")


def find_by_champion(match_ids, puuid, champion, fetch):
    """First (match_id, detail) whose puuid-participant played `champion`
    (case-insensitive). `fetch` maps match_id -> detail dict or None."""
    want = champion.strip().lower() if isinstance(champion, str) else ""
    if not want:
        return None
    for mid in match_ids:
        d = fetch(mid)
        for p in _participants(d):
            if p.get("puuid") != puuid:
                continue
            if _champion_name(p).lower() == want:
                return (mid, d)
    return None


def verify_participant(detail, puuid):
    """Return the championName the puuid played in `detail`, or None if absent."""
    for p in _participants(detail):
        if p.get("puuid") == puuid:
            return _champion_name(p) or None
    return None


def _window_minutes(text: str) -> int:
    """Parse --window-min: whole minutes in _WINDOW_MIN_MIN.._WINDOW_MAX_MIN.

    Raises:
        argparse.ArgumentTypeError: the text is not one.

    """
    try:
        n = int(text)
    except ValueError:
        msg = f"not a whole number of minutes: {text!r}"
        raise argparse.ArgumentTypeError(msg) from None
    if not _WINDOW_MIN_MIN <= n <= _WINDOW_MAX_MIN:
        msg = f"must be {_WINDOW_MIN_MIN}..{_WINDOW_MAX_MIN} minutes, got {n}"
        raise argparse.ArgumentTypeError(msg)
    return n


def _dashboard_root(text: str) -> str:
    """Parse --dashboard: an https://host[:port] root with nothing else in it.

    Raises:
        argparse.ArgumentTypeError: the text is not one.

    """
    raw = text.strip()
    parts = urllib.parse.urlsplit(raw)
    try:
        _ = parts.port  # raises ValueError on a junk port
    except ValueError:
        msg = f"bad port in {raw!r}"
        raise argparse.ArgumentTypeError(msg) from None
    if (
        parts.scheme != "https" or not parts.hostname
        or "@" in parts.netloc or "\\" in raw or not raw.isascii()
        or parts.path.strip("/") or parts.query or parts.fragment
    ):
        msg = f"must be an https://host[:port] root (no user, path, query or fragment), got {raw!r}"
        raise argparse.ArgumentTypeError(msg)
    return f"https://{parts.netloc}"


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser()
    ap.add_argument("--row-id", type=int, required=True,
                    help="match_history.db row id whose ingest is missing")
    ap.add_argument("--riot-name", required=True,
                    help="operator's Riot ID game name (e.g. SamplePlayer)")
    ap.add_argument("--riot-tag", required=True,
                    help="operator's Riot ID tag (e.g. Trist)")
    ap.add_argument("--window-min", type=_window_minutes, default=30,
                    help="search +/- N minutes of row's db.timestamp "
                         f"(default 30, at most {_WINDOW_MAX_MIN})")
    ap.add_argument("--trust-lcu", default=None, metavar="CHAMP",
                    help="item-211 chain rows: db.champion is the WRONG "
                         "(previous game's) champ; match candidates against "
                         "this LCU-truth champion instead")
    ap.add_argument("--match-id", default=None, metavar="NA1_...",
                    help="skip the window search; fetch this Match-V5 id "
                         "directly (puuid participation still verified)")
    ap.add_argument("--db", type=Path, default=_DB)
    ap.add_argument("--dashboard", type=_dashboard_root, default=_DASH,
                    help=f"RC dashboard root (default {_DASH})")
    return ap


def main() -> int:
    args = build_parser().parse_args()

    ts_str, mode, champion = _row_info(args.db, args.row_id)
    print(f"[row {args.row_id}] ts={ts_str} mode={mode} champion={champion}")

    # Lazy import: Riot client lives in core/, requires API-Key-Riot.txt.
    from core.riot_api import (
        get_account_by_riot_id, get_recent_matches, get_match,
    )

    acct = get_account_by_riot_id(args.riot_name, args.riot_tag)
    puuid = acct.get("puuid") if isinstance(acct, dict) else None
    if not isinstance(puuid, str) or not puuid.strip():
        sys.exit("account lookup failed - check Riot ID + API key")
    print(f"[account] puuid={puuid[:30]}...")

    if args.match_id:
        m5 = get_match(args.match_id)
        if not m5:
            sys.exit(f"Match-V5 fetch failed for {args.match_id}")
        played = verify_participant(m5, puuid)
        if not played:
            sys.exit(f"puuid not a participant in {args.match_id} - refusing")
        print(f"[match] explicit {args.match_id}: puuid played {played} "
              f"(row db.champion={champion}); posting ingest...")
        mid = args.match_id
    else:
        # Chain rows (item 211): the row's db.champion is the PREVIOUS
        # game's champ, so the strict filter refuses; --trust-lcu supplies
        # the LCU-truth champion to match instead.
        want = args.trust_lcu or champion
        row_unix = _row_unix_s(ts_str)
        start = row_unix - args.window_min * 60
        end = row_unix + args.window_min * 60
        ids = get_recent_matches(puuid, count=20,
                                 start_time_unix_s=start, end_time_unix_s=end)
        if not ids:
            sys.exit(f"no Match-V5 ids in +/- {args.window_min}min of {ts_str}")
        print(f"[match-v5] {len(ids)} candidate(s): {ids}")

        chosen = find_by_champion(ids, puuid, want, get_match)
        if not chosen:
            sys.exit(f"no Match-V5 detail matched champion={want}"
                     + (" (--trust-lcu)" if args.trust_lcu else ""))
        mid, m5 = chosen
        print(f"[match] {mid} matches champion={want}; posting ingest...")

    detail = _synth_lcu_detail(m5, puuid)
    status, body = _post_ingest(puuid, detail, args.dashboard)
    print(f"[ingest] HTTP {status}  {body}")
    return 0 if status == 200 else 1


if __name__ == "__main__":
    raise SystemExit(main())
