"""
tests/snapshot_panels/test_queue_names_one_source_s144u901.py
S144-U-901 (s144 uiux): one queue-name source for champ select, the Replay
list and the Active Match idle line.

THE DEFECT. MEASURED on the prior tree (source read + headless render):
three hand-kept queue tables named the same queue three ways.
  - web/js/panels/champ_select.js _CSV_QUEUE_NAMES labelled queue 900 "URF"
    and had no row for 1900 (painted "queue 1900") nor for the ARAM Mayhem
    variants 2401 / 2403 / 2405 / 2410 / 2450 (painted "queue 2401"), while
    core/queue_modes.py names 900 ARURF and 1900 URF pick and maps the whole
    Mayhem set to ARAM (RM-140).
  - web/js/panels/dev.js _replayQueueLabel named 900 ARURF and 1900 URF but
    420 "Ranked Solo" (champ select: "Ranked Solo/Duo"), and had no row for
    1020 / 1300 / 1400 or the Mayhem variants ("queue 1020").
  - web/js/lib/mode_words.js FOLDED_QUEUE_WORDS carried its own words.

THE FIX. web/js/lib/queue_names.js holds the one table (QUEUE_NAMES) and
queueLabel(q); champ select and the Replay list paint queueLabel, and
FOLDED_QUEUE_WORDS takes its words from QUEUE_NAMES (upper-cased).

WHAT IS MEASURED: the table against core/queue_modes.py (every Rift / ARAM /
Arena queue RC maps is named; every named queue is one RC maps, or Nexus
Blitz, which RC names only in game); the folded words against the table;
no local queue table left in the two panels; the painted champ-select
sub-line and Replay queue labels for the queues that used to differ.
"""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from core.queue_modes import QUEUE_ID_TO_MODE_KEY
from tests.snapshot_panels._route_match import on_path
from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parents[2]
LIB = ROOT / "web" / "js" / "lib"
PANELS = ROOT / "web" / "js" / "panels"

# Nexus Blitz has no pre-game mode in core/queue_modes.py (RC names it only
# once it reads the game as "brawl"), so it is the one named queue the
# mapping does not carry.
_NAMED_UNMAPPED = {1300}
_MAYHEM_SET = (2400, 2401, 2403, 2405, 2410, 2450)


def _node_json(module: str, expr: str):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not on PATH")
    url = (LIB / module).as_uri()
    script = (f"import({json.dumps(url)}).then((m) => "
              f"process.stdout.write(JSON.stringify({expr})))")
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    proc = subprocess.run([node, "--input-type=module", "-e", script],
                          capture_output=True, text=True, timeout=60,
                          check=False, creationflags=flags)
    assert proc.returncode == 0, proc.stderr[-2000:]
    return json.loads(proc.stdout)


@pytest.fixture(scope="module")
def names():
    raw = _node_json("queue_names.js", "m.QUEUE_NAMES")
    return {int(q): w for q, w in raw.items()}


def test_every_mapped_league_queue_is_named(names):
    league = [q for q, m in QUEUE_ID_TO_MODE_KEY.items()
              if m in ("sr", "aram", "arena")]
    # Anchor: an empty mapping would make the loop vacuous.
    assert len(league) >= 20, league
    missing = [q for q in league if not names.get(q)]
    assert not missing, missing


def test_every_named_queue_is_a_league_queue_rc_maps(names):
    assert names, names
    for q in names:
        if q in _NAMED_UNMAPPED:
            assert q not in QUEUE_ID_TO_MODE_KEY, q
            continue
        assert QUEUE_ID_TO_MODE_KEY.get(q) in ("sr", "aram", "arena"), q


def test_names_are_plain_ascii_words(names):
    for q, w in names.items():
        assert isinstance(w, str) and w.strip() == w and w, (q, w)
        assert w.isascii(), (q, w)
        assert not w.startswith("queue "), (q, w)


def test_the_queues_that_used_to_differ(names):
    assert names[900] == "ARURF"
    assert names[1900] == "URF"
    assert names[420] == "Ranked Solo/Duo"
    assert names[920] == "Poro King"
    assert names[1020] == "One for All"
    assert names[1300] == "Nexus Blitz"
    assert names[1400] == "Ultimate Spellbook"
    for q in _MAYHEM_SET:
        assert QUEUE_ID_TO_MODE_KEY[q] == "aram", q
        assert names[q] == "ARAM Mayhem", q


def test_queue_label_fallbacks():
    got = _node_json(
        "queue_names.js",
        "[m.queueLabel(900), m.queueLabel('1900'), m.queueLabel(4242),"
        " m.queueLabel(0), m.queueLabel(null), m.queueLabel(undefined),"
        " m.queueLabel('x'), m.queueLabel(-5), m.queueLabel(1.5),"
        " m.queueLabel('constructor'), m.queueLabel(true)]")
    assert got == ["ARURF", "URF", "queue 4242", "", "", "", "", "", "", "",
                   ""], got


def test_folded_queue_words_come_from_the_table(names):
    table = _node_json("mode_words.js", "m.FOLDED_QUEUE_WORDS")
    count = 0
    for mode, rows in table.items():
        for q, w in rows.items():
            assert w == names[int(q)].upper(), (mode, q, w)
            count += 1
    assert count >= 15, table


_LOCAL_TABLE = re.compile(r"\b(?:900|1900|2400)\s*:\s*[\"']")


@pytest.mark.parametrize("panel", ["champ_select.js", "dev.js"])
def test_no_local_queue_table_in_the_panels(panel):
    src = (PANELS / panel).read_text(encoding="utf-8")
    assert not _LOCAL_TABLE.search(src), panel
    assert "from '../lib/queue_names.js'" in src or \
        'from "../lib/queue_names.js"' in src, panel


# --- painted --------------------------------------------------------------

_CS_CASES = (
    # S144-U-904: "SR DRAFT" only for a draft queue (420); a rotating or
    # unknown queue reads "SR".
    (1900, False, "SR . URF"),
    (900, False, "SR . ARURF"),
    (2401, True, "ARAM . ARAM Mayhem"),
    (420, False, "SR DRAFT . Ranked Solo/Duo"),
    (4242, False, "SR . queue 4242"),
)


def _cs_env(queue_id, is_aram):
    return {"mode_key": "client", "coach": {}, "lcu": {
        "phase": "ChampSelect",
        "champ_select": {
            "queue_id": queue_id, "is_aram": is_aram, "my_champion": 103,
            "my_team": [{"championId": c} for c in (103, 266, 84, 22, 12)],
            "their_team": [{"championId": c} for c in (32, 34, 1, 523, 136)],
            "bench": [],
        },
    }}


@pytest.fixture(scope="module")
def cs_painted(mock_server, pw_browser):
    got = {}
    errors: list[str] = []
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    try:
        for queue_id, is_aram, want in _CS_CASES:
            mock_server._store["data"] = _cs_env(queue_id, is_aram)
            page = ctx.new_page()
            page.add_init_script(_WS_STUB)
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(mock_server.url + "/#champ-select",
                      wait_until="domcontentloaded", timeout=15_000)
            try:
                page.wait_for_function(
                    "(document.getElementById('csv-sub')?.textContent || '')"
                    f".trim() === {want!r}", timeout=8_000)
            except Exception:  # noqa: BLE001 - the read below reports it
                pass
            got[queue_id] = page.evaluate(
                "() => (document.getElementById('csv-sub')?.textContent"
                " || '').replace(/\\s+/g, ' ').trim()")
            page.close()
    finally:
        ctx.close()
        mock_server._store["data"] = {}
    assert not errors, f"page errors: {errors[:3]}"
    return got


@pytest.mark.parametrize("case", _CS_CASES, ids=lambda c: str(c[0]))
def test_champ_select_sub_line_names_the_queue(cs_painted, case):
    queue_id, _aram, want = case
    assert cs_painted[queue_id] == want, (queue_id, cs_painted[queue_id])


_REPLAY_QUEUES = (400, 420, 900, 1900, 1020, 1300, 1400, 2401, 4242)


def _replay_list():
    rows = []
    for i, q in enumerate(_REPLAY_QUEUES):
        rows.append({
            "match_id": f"MOCK_Q{q}", "queue_id": q, "duration_s": 1200 + i,
            "patch": "16.10", "game_creation_ts": 1684022400000 + i * 60_000,
            "tracked": {"champion_name": "Jinx", "champion_id": 222,
                        "win": i % 2 == 0},
        })
    return {"matches": rows}


_QUEUE_READ = """() => Array.from(document.querySelectorAll(
  '.replay-match-queue')).map((e) => {
    const btn = e.closest('button') || e.parentElement;
    return {text: e.textContent.trim(),
            overflow: btn.scrollWidth > btn.clientWidth + 1};
  })"""


@pytest.fixture(scope="module")
def replay_painted(mock_server, pw_browser):
    body = json.dumps(_replay_list())
    errors: list[str] = []
    got = {}
    mock_server._store["data"] = {}
    for width, height in ((1920, 920), (923, 1280)):
        ctx = pw_browser.new_context(
            ignore_https_errors=True,
            viewport={"width": width, "height": height})
        ctx.route(on_path("/api/replay/matches"),
                  lambda route: route.fulfill(
                      status=200, content_type="application/json",
                      body=body))
        page = ctx.new_page()
        page.add_init_script(_WS_STUB)
        page.on("pageerror", lambda err: errors.append(str(err)))
        try:
            page.goto(mock_server.url + "/#replay",
                      wait_until="domcontentloaded", timeout=15_000)
            page.wait_for_function(
                "() => document.querySelectorAll('.replay-match-queue')"
                f".length === {len(_REPLAY_QUEUES)}", timeout=10_000)
            got[width] = page.evaluate(_QUEUE_READ)
        finally:
            page.close()
            ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    return got


@pytest.mark.parametrize("width", [1920, 923])
def test_replay_list_names_each_queue(replay_painted, width):
    rows = replay_painted[width]
    want = ["Normal Draft", "Ranked Solo/Duo", "ARURF", "URF", "One for All",
            "Nexus Blitz", "Ultimate Spellbook", "ARAM Mayhem", "queue 4242"]
    assert [r["text"] for r in rows] == want, rows
    assert not [r for r in rows if r["overflow"]], rows
