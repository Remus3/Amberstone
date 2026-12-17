"""Pin the Replay list's game word to the stored game mode when the queue
table has no row.

tests/snapshot_panels/test_replay_queue_game_mode_s144u918.py
S144-U-918 (s144 uiux). web/js/panels/dev.js painted every Replay list row
and the picked match's meta line with web/js/lib/queue_names.js queueLabel, read
from the queue id alone: a queue the table does not name read "queue <id>"
and queue 0 read nothing. MEASURED 2026-12-16 in data/rewind_history.db
(SELECT queue_id, game_mode, count(*) FROM matches GROUP BY 1, 2): 5 stored
games on queue 740 with game mode URF (map 11, patch 15.4), 1 custom game
on queue 0 with game mode ARAM and 1 Practice Tool game on queue 3140 with
game mode PRACTICETOOL - the list painted "queue 740", "" and "queue 3140",
although core/replay_history.py list_matches and match_detail serve each
row's game_mode beside its queue id.

Ruling pinned here (web/js/lib/queue_names.js matchQueueLabel):
  - the queue table's name wins whenever it has one (a 2405 game reads
    ARAM Mayhem whatever its stored mode says);
  - else the stored game mode names the game, with the words the queue
    table already holds (URF, ARAM, Arena, ARAM Mayhem, One for All, ...)
    plus "Practice Tool"; CLASSIC has no word (it is every Rift queue);
  - queue 0 is Riot's custom-game queue: "Custom" plus the mode word when
    there is one;
  - else "queue <id>" for a real id, and "" for no id, as before.

Driven from the ?ui_mock=1 Replay fixture with each row's queue id and game
mode rewritten, so only the game identity moves.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_replay_list_table_names_s144u776 import (
    _DRAFT, _DRAFT_EVENTS, _MATCHES, _pick)

ROOT = Path(__file__).resolve().parents[2]
LIB = ROOT / "web" / "js" / "lib"
DEV = ROOT / "web" / "js" / "panels" / "dev.js"


def _node_json(expr: str):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not on PATH")
    url = (LIB / "queue_names.js").as_uri()
    script = (f"import({json.dumps(url)}).then((m) => "
              f"process.stdout.write(JSON.stringify({expr})))")
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    proc = subprocess.run([node, "--input-type=module", "-e", script],
                          capture_output=True, text=True, timeout=60,
                          check=False, creationflags=flags)
    assert proc.returncode == 0, proc.stderr[-2000:]
    return json.loads(proc.stdout)


# (queue_id, game_mode, painted word)
_LABEL_CASES = (
    (740, "URF", "URF"),                    # measured: 5 stored games
    (3140, "PRACTICETOOL", "Practice Tool"),  # measured: 1 stored game
    (0, "ARAM", "Custom ARAM"),             # measured: 1 stored game
    ("0", "CHERRY", "Custom Arena"),
    (0, "CLASSIC", "Custom"),
    (0, "", "Custom"),
    (0, None, "Custom"),
    (2405, "ARAM", "ARAM Mayhem"),          # the queue table wins
    (420, "URF", "Ranked Solo/Duo"),
    (9999, " kiwi ", "ARAM Mayhem"),        # trimmed, case-insensitive
    (9999, "ONEFORALL", "One for All"),
    (9999, "NEXUSBLITZ", "Nexus Blitz"),
    (9999, "ULTBOOK", "Ultimate Spellbook"),
    (9999, "ARURF", "ARURF"),
    (9999, "SWIFTPLAY", "Swiftplay"),
    (9999, "CLASSIC", "queue 9999"),        # CLASSIC names no one queue
    (9999, "", "queue 9999"),
    (9999, "constructor", "queue 9999"),    # no inherited key is a word
    (9999, 5, "queue 9999"),
    (None, "URF", "URF"),
    (None, None, ""),
    (-5, "", ""),
)


@pytest.fixture(scope="module")
def labels():
    args = json.dumps([[q, gm] for q, gm, _w in _LABEL_CASES])
    return _node_json(f"{args}.map(([q, gm]) => m.matchQueueLabel(q, gm))")


@pytest.mark.parametrize("i", range(len(_LABEL_CASES)),
                         ids=lambda i: f"{_LABEL_CASES[i][0]}-{_LABEL_CASES[i][1]}")
def test_match_queue_label(labels, i):
    q, gm, want = _LABEL_CASES[i]
    assert labels[i] == want, (q, gm, labels[i])


def test_game_mode_words_are_the_queue_tables_words():
    got = _node_json("[m.GAME_MODE_WORDS, m.QUEUE_NAMES]")
    words, names = got
    assert len(words) >= 9, words
    table = set(names.values())
    for mode, word in words.items():
        assert mode == mode.upper() and mode.isascii(), mode
        assert word.isascii() and word.strip() == word and word, (mode, word)
        if mode != "PRACTICETOOL":
            assert word in table, (mode, word)
    assert "CLASSIC" not in words


def test_the_replay_view_paints_match_queue_label():
    src = DEV.read_text(encoding="utf-8")
    assert len(re.findall(r"_replayQueueLabel\(\w+\.queue_id, \w+\.game_mode\)",
                          src)) == 2, "list row and meta line"
    assert "_replayQueueLabel = matchQueueLabel" in src


# --- painted --------------------------------------------------------------

# web/data/ui_mock/replay.json rows, rewritten in list order.
_ROWS_A = ((740, "URF"), (3140, "PRACTICETOOL"), (0, "ARAM"), (420, "CLASSIC"))
_WANT_A = ["URF", "Practice Tool", "Custom ARAM", "Ranked Solo/Duo"]
_ROWS_B = ((4242, ""), (0, ""), (None, None), (2405, "ARAM"))
_WANT_B = ["queue 4242", "Custom", "", "ARAM Mayhem"]

_QUEUE_READ = """() => Array.from(document.querySelectorAll(
  '#replay-match-list .replay-match-queue')).map((e) => {
    const btn = e.closest('button') || e.parentElement;
    return {text: e.textContent.trim(),
            overflow: btn.scrollWidth > btn.clientWidth + 1};
  })"""


def _open_as(pw_browser, mock_server, rows, viewport):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport=viewport)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))

    def _rewrite(route):
        resp = route.fetch()
        data = json.loads(resp.text())
        assert len(data["matches"]) == _MATCHES == len(rows)
        for m, (q, gm) in zip(data["matches"], rows):
            m["queue_id"] = q
            m["game_mode"] = gm
        route.fulfill(response=resp, body=json.dumps(data),
                      headers={**resp.headers,
                               "content-type": "application/json"})

    page.route("**/data/ui_mock/replay.json", _rewrite)
    page.goto(mock_server.url + "/?ui_mock=1#replay",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_selector("#replay-match-list .replay-match-row",
                           timeout=10_000)
    return ctx, page, errors


@pytest.mark.parametrize("viewport", [{"width": 1920, "height": 920},
                                      {"width": 923, "height": 1280}],
                         ids=["1920", "923"])
@pytest.mark.parametrize(("rows", "want"), [(_ROWS_A, _WANT_A), (_ROWS_B, _WANT_B)],
                         ids=["named-by-mode", "fallbacks"])
def test_replay_list_names_the_game(pw_browser, mock_server, viewport,
                                    rows, want):
    ctx, page, errors = _open_as(pw_browser, mock_server, rows, viewport)
    try:
        got = page.evaluate(_QUEUE_READ)
        assert [r["text"] for r in got] == want, got
        assert not [r for r in got if r["overflow"]], got
        assert not errors, f"page errors: {errors}"
    finally:
        ctx.close()


def test_picked_match_meta_names_the_game(pw_browser, mock_server):
    ctx, page, errors = _open_as(pw_browser, mock_server, _ROWS_A,
                                 {"width": 1920, "height": 920})
    try:
        _pick(page, _DRAFT, _DRAFT_EVENTS)
        meta = page.evaluate(
            "() => document.getElementById('replay-meta').textContent.trim()")
        parts = meta.split(" - ")
        assert len(parts) >= 4, meta
        assert parts[1] == "URF", meta
        assert "queue 740" not in meta, meta
        assert not errors, f"page errors: {errors}"
    finally:
        ctx.close()
