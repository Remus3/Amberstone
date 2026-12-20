"""gated_g704_st_census.py - G7-04 census: which ADAPTATION ``st-*`` rows can surface live.

G7-04 (docs/LIVE_GAME_GATED_SYNC.md GATE 7, from RM-30 / ROADMAP item 281)
asks which of the ~88 ``st-*`` STATS rows of the ADAPTATION panel surface in a
live game and which stay post-game-only. ``web/js/panels/right_now.js``
``renderStats(p)`` paints them from ``p`` = ``/api/state`` ``coach`` (the
mode's coaching file plus the blank-filling merges in
``dashboard/_state_builder.py``: the ``liveclient_summary`` keys and the
``dashboard/_adaptation_latch.py`` ``cs_at_10`` / ``csd_at_15`` latch), then
``_hideEmptyStatRows`` hides every row whose text is "", "-" or "- / -".

Three read-only views, none of which ticks the row:
  rows     the static map, parsed from ``renderStats``: st id -> payload keys,
           checked against the ``id="st-*"`` set of ``web/index.html``.
  db       the recorded history: ``data/match_metrics.db`` (main checkout by
           default, opened ``?mode=ro``). ``core.match_metrics.Recorder``
           ``_PAYLOAD_METRIC_MAP`` mirrors the renderStats reads, and the live
           streamer (``core.live_metrics`` -> ``record_state_snapshot``) records
           every mapped key the COACH-WRITTEN dict carries, skipping None / ""
           / "-". A match is LIVE-STREAMED iff it holds a ``hp_pct`` row (the
           streamer records it on every snapshot; the one-shot post-game
           retrofill never wrote it). Per key: live-streamed matches carrying
           a value under the recorder's metric name. ``other_matches_same_name``
           counts the other matches under that SAME name only - the retrofill
           wrote several keys under other names, so it is no post-game census
           and the text view does not print it. BLIND SPOT: the
           streamer reads the coach file BEFORE the state builder's merges, so
           ``liveclient_summary`` keys (``level``, ``kill_participation_pct``)
           and the latch keys reach the screen without ever showing here.
  state    one ``/api/state`` sample (``--live`` = one GET of
           https://127.0.0.1:8888/api/state, or ``--state FILE``): per row SENT
           iff any of its keys renders non-empty text under JS ``String()``
           rules, DASH otherwise; the two level-breakdown rows read
           PLACEHOLDER when ``xp_to_next`` is absent, because
           ``_levelBreakdowns`` then returns "at level" and the row is NOT
           hidden.

PREDICATE (stated in docs/LIVE_GAME_GATED_SYNC.md G7-04 before any game): a row
SURFACES LIVE in a mode iff a ``state`` sample taken in that mode with
``liveclient.game_time_s`` >= 900 (SR) or >= 600 (any other mode) grades it
SENT AND the operator's companion dashboard shows that row with that value.
SENT alone is the compute half (the envelope carried a value); whether the
panel PAINTED it is the glance - the overlay hides the whole ADAPTATION panel
(``web/css/overlay.css`` ``main > .panel``), so the surface is the companion
dashboard at desktop width only.

READ-ONLY: it reads two source files, one sqlite store opened ``?mode=ro`` and
at most one local GET; it writes nothing, sends no LCU request and prints no
game id, match id, puuid or Riot ID (the db view prints counts only).

USAGE (from the repo root or a worktree)
    python tools/gated_g704_st_census.py               (rows + db)
    python tools/gated_g704_st_census.py --live        (rows + db + one live sample)
    python tools/gated_g704_st_census.py --state FILE  (grade a saved /api/state)
    add --json for one JSON object, --data-root DIR to read DIR/data/match_metrics.db
Exit 0 = done (a state view: in game); 1 = state view but no game in the
sample; 2 = the store is absent or unreadable, the source parse failed, or a
state view got no sample (``state: NO SAMPLE`` and why; nothing is graded).
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import ssl
import sys
import urllib.request
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tools.gated_frame_readback import main_checkout  # noqa: E402
from tools.hand_saved_text import read_hand_saved

JS_REL = Path("web") / "js" / "panels" / "right_now.js"
HTML_REL = Path("web") / "index.html"
DB_REL = Path("data") / "match_metrics.db"
STATE_URL = "https://127.0.0.1:8888/api/state"
TIMEOUT_S = 5.0
LIVE_MARKER = "hp_pct"
EMPTY_TEXT = frozenset({"", "-", "- / -"})  # right_now.js _STAT_EMPTY
IN_GAME_MODES = frozenset({"sr", "aram", "arena", "brawl", "tft"})
# _levelBreakdowns(xpNeeded) returns "at level" for a null xp, so these two rows
# paint a non-empty placeholder whenever xp_to_next is absent (pinned by test).
PLACEHOLDER_ROWS = frozenset({"st-level-lane", "st-level-jungle"})
# renderStats paints st-level only when p.level != null (else "-"), whatever
# xp_to_next holds (pinned by test).
GATE_KEY = {"st-level": "level"}

_SSL = ssl.create_default_context()
_SSL.check_hostname = False
_SSL.verify_mode = ssl.CERT_NONE  # :8888 is mkcert self-signed (every local RC probe)

_SETV = re.compile(r'setv\(\s*"(st-[\w-]+)"\s*,')
_PKEY = re.compile(r"\bp\.(\w+)")


def _strip_line_comments(text: str) -> str:
    return "\n".join(line.split("//", 1)[0] for line in text.splitlines())


def _render_stats_body(js_text: str) -> str:
    start = js_text.index("function renderStats(p)")
    end = js_text.index("_hideEmptyStatRows();", start)
    return _strip_line_comments(js_text[start:end])


def stat_rows(js_text: str) -> dict[str, list[str]]:
    """st id -> sorted payload keys, parsed from ``renderStats``.

    Keys come from the ``p.<key>`` reads inside the setv call; a call without
    one (a composite row painted from a local) takes the reads between the
    previous setv call and this one; failing that, the local named first in
    the call is resolved through its ``const`` / ``let`` line.
    """
    body = _render_stats_body(js_text)
    rows: dict[str, set[str]] = {}
    prev_end = 0
    for m in _SETV.finditer(body):
        stmt_end = body.find(";", m.end())
        args = body[m.end():stmt_end if stmt_end != -1 else len(body)]
        keys = set(_PKEY.findall(args))
        if not keys:
            keys = set(_PKEY.findall(body[prev_end:m.start()]))
        if not keys:
            ident = re.match(r"\s*([A-Za-z_]\w*)", args)
            if ident:
                name = re.escape(ident.group(1))
                decl = re.search(r"\b(?:const|let)\s+" + name + r"\s*=([^;]*);", body)
                if decl:
                    keys = set(_PKEY.findall(decl.group(1)))
        rows.setdefault(m.group(1), set()).update(keys)
        prev_end = stmt_end if stmt_end != -1 else m.end()
    return {k: sorted(v) for k, v in rows.items()}


def html_stat_ids(html_text: str) -> set[str]:
    return set(re.findall(r'id="(st-[\w-]+)"', html_text))


def metric_map() -> dict[str, str]:
    """payload key -> recorder metric key (``Recorder._PAYLOAD_METRIC_MAP``)."""
    from core.match_metrics import Recorder
    return {k: v[0] for k, v in Recorder._PAYLOAD_METRIC_MAP.items()}


def _connect_ro(db: Path) -> sqlite3.Connection:
    return sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)


def db_census(db: Path, keys: list[str], mmap: dict[str, str]) -> dict | None:
    """Per payload key: live-streamed and other matches that recorded a value."""
    if not db.is_file():
        return None
    con = _connect_ro(db)
    try:
        marker = mmap.get(LIVE_MARKER, LIVE_MARKER)
        live_sql = "SELECT DISTINCT match_id FROM match_metrics WHERE metric_key = ?"
        total, first, last = con.execute(
            "SELECT COUNT(DISTINCT match_id), MIN(recorded_at_wall_time), MAX(recorded_at_wall_time) "
            "FROM match_metrics WHERE metric_key = ?", (marker,)).fetchone()
        wanted = sorted({mmap[k] for k in keys if k in mmap})
        counts: dict[str, tuple[int, int]] = {}
        if wanted:
            marks = ",".join("?" * len(wanted))
            sql = (
                "SELECT metric_key,"
                f" COUNT(DISTINCT CASE WHEN match_id IN ({live_sql}) THEN match_id END),"
                f" COUNT(DISTINCT CASE WHEN match_id NOT IN ({live_sql}) THEN match_id END)"
                f" FROM match_metrics WHERE metric_key IN ({marks}) GROUP BY metric_key"
            )
            for mkey, live_n, other_n in con.execute(sql, (marker, marker, *wanted)):
                counts[mkey] = (int(live_n), int(other_n))
    finally:
        con.close()
    per_key = {}
    for k in keys:
        mkey = mmap.get(k)
        live_n, other_n = counts.get(mkey, (0, 0)) if mkey else (0, 0)
        per_key[k] = {"metric": mkey, "live_matches": live_n, "other_matches_same_name": other_n}
    return {"live_streamed_matches": int(total or 0), "first": first, "last": last,
            "unmapped": sorted(k for k in keys if k not in mmap), "keys": per_key}


def js_string(v: Any) -> str | None:
    """The text ``setv`` paints for ``v`` (None for null / undefined)."""
    if v is None:
        return None
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, (int, float, str)):
        return str(v)
    if isinstance(v, list):
        return ",".join(js_string(x) or "" for x in v)
    if isinstance(v, dict):
        return "[object Object]"
    return str(v)


def sent(v: Any) -> bool:
    text = js_string(v)
    return text is not None and text.strip() not in EMPTY_TEXT


def grade_state(state: Any, rows: dict[str, list[str]]) -> dict:
    st = state if isinstance(state, dict) else {}
    raw = st.get("coach")
    coach = raw if isinstance(raw, dict) else st  # main.js: coachPayload = st.coach || st
    lc = st.get("liveclient")
    gt = lc.get("game_time_s") if isinstance(lc, dict) else None
    in_game = st.get("mode_key") in IN_GAME_MODES and bool(lc)
    verdicts = {}
    for sid, keys in sorted(rows.items()):
        gate = GATE_KEY.get(sid)
        if gate is not None:
            is_sent = coach.get(gate) is not None
        else:
            is_sent = any(sent(coach.get(k)) for k in keys)
        if is_sent:
            verdicts[sid] = "SENT"
        elif sid in PLACEHOLDER_ROWS:
            verdicts[sid] = "PLACEHOLDER"
        else:
            verdicts[sid] = "DASH"
    return {"in_game": in_game, "mode_key": st.get("mode_key"), "game_time_s": gt,
            "sent": sorted(s for s, v in verdicts.items() if v == "SENT"),
            "placeholder": sorted(s for s, v in verdicts.items() if v == "PLACEHOLDER"),
            "dash_count": sum(1 for v in verdicts.values() if v == "DASH"),
            "rows": verdicts}


def fetch_state(url: str = STATE_URL) -> dict | None:
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT_S, context=_SSL) as r:
            body = json.loads(r.read().decode("utf-8", "replace"))
    except (OSError, ValueError):
        return None
    return body if isinstance(body, dict) else None


def read_state(path: str) -> tuple[dict | None, str]:
    """Return the saved ``/api/state`` object, or None and why it is no sample."""
    try:
        body = json.loads(read_hand_saved(Path(path)))
    except (OSError, ValueError, RecursionError) as exc:
        return None, type(exc).__name__
    return (body, "") if isinstance(body, dict) else (None, "not a JSON object")


def census(root: Path = _ROOT) -> dict:
    rows = stat_rows((root / JS_REL).read_text(encoding="utf-8"))
    html_ids = html_stat_ids((root / HTML_REL).read_text(encoding="utf-8"))
    return {"rows": rows, "row_count": len(rows),
            "keys": sorted({k for ks in rows.values() for k in ks}),
            "html_only": sorted(html_ids - set(rows)), "js_only": sorted(set(rows) - html_ids)}


def render(out: dict) -> str:
    c = out["census"]
    lines = [f"rows: {c['row_count']} st-* rows, {len(c['keys'])} payload keys;"
             f" html_only {c['html_only'] or 'none'}; js_only {c['js_only'] or 'none'}"]
    db = out.get("db")
    if db is None:
        lines.append("db: ABSENT")
    else:
        lines.append(f"db: {db['live_streamed_matches']} live-streamed matches"
                     f" ({db['first']} .. {db['last']}); unmapped keys {db['unmapped'] or 'none'}")
        live = sorted(k for k, v in db["keys"].items() if v["live_matches"])
        lines.append(f"db: keys with a live-streamed value: {live or 'none'}")
    if "state_error" in out:
        lines.append(f"state: NO SAMPLE - {out['state_error']}")
    g = out.get("state")
    if g is not None:
        lines.append(f"state: in_game {g['in_game']} mode {g['mode_key']} game_time_s {g['game_time_s']}")
        lines.append(f"state: SENT {g['sent']}; PLACEHOLDER {g['placeholder']}; DASH {g['dash_count']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data-root", help="read DATA_ROOT/data/match_metrics.db (default: the main checkout)")
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--live", action="store_true", help="grade one GET of /api/state")
    src.add_argument("--state", help="grade a saved /api/state JSON file")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        c = census()
    except (OSError, ValueError) as exc:
        print(f"source parse failed: {exc}", file=sys.stderr)
        return 2
    root = Path(a.data_root) if a.data_root else (main_checkout(_ROOT) or _ROOT)
    try:
        db = db_census(root / DB_REL, c["keys"], metric_map())
    except sqlite3.Error as exc:
        print(f"store unreadable: {exc}", file=sys.stderr)
        db = None
    out: dict = {"census": c, "db": db}
    rc = 0 if db is not None else 2
    if a.live or a.state:
        st, why = read_state(a.state) if a.state else (fetch_state(), "no /api/state answer")
        if st is None:
            out["state_error"] = why
            rc = 2
        else:
            out["state"] = grade_state(st, c["rows"])
            if rc == 0 and not out["state"]["in_game"]:
                rc = 1
    print(json.dumps(out, indent=1, sort_keys=True) if a.json else render(out))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
