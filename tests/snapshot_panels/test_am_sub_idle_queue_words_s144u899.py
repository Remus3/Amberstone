"""
tests/snapshot_panels/test_am_sub_idle_queue_words_s144u899.py
S144-U-899 (s144 uiux): between games, the Active Match sub-line names an
ARAM Mayhem / Poro King / ARURF / URF / One for All / Ultimate Spellbook /
Nexus Blitz queue by its own name, never plain "ARAM", "SR" or "BRAWL".

THE DEFECT. MEASURED headless on the prior tree (/#active-match, 1920x920,
the mock server's /api/state set per case). Before a game the dashboard mode
is derived from the LCU queue id (dashboard/_state_builder.py
_preflip_mode_from_lcu over core/queue_modes.py QUEUE_ID_TO_MODE_KEY), which
FOLDS: 920 Poro King and the 2400 Mayhem set into "aram", 900 / 1020 / 1400
/ 1900 into "sr". amIdleSubLine (web/js/panels/active_match.js) printed only
that mode word, so an ARAM Mayhem lobby read "ARAM - In the lobby - ...", a
One for All queue "SR - In queue - ...", and after a game RC routes to its
own "brawl" an Ultimate Spellbook game read "BRAWL - Game over - ...", while
the live line names the same game from its gameMode (S144-U-892 / 894).

THE FIX. web/js/lib/mode_words.js foldedQueueWord(mode, queueId) names the
game only where that queue folds into that mode, with the words the live
line uses; lcuQueueId(lcu) reads champ select's queue id first, then a
non-custom lobby's (the pre-flip's own order). main.js threads it to
renderActiveMatch as ctx.queueId; amIdleSubLine takes it third.

WHAT IS MEASURED: the painted #am-sub text for each served (mode_key, lcu)
pair, controls included (an unfolded queue, a custom lobby, no mode); and
the table's ids against core/queue_modes.py, so a queue re-mapped there
cannot leave a word naming a game under the wrong mode.
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from core.queue_modes import QUEUE_ID_TO_MODE_KEY, mode_key_from_queue_id
from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parents[2]

_WAIT = "waiting for in-game data"
_NEXT = "waiting for the next game"

# (served mode_key, served lcu block, painted line)
_CASES = (
    ("aram", {"phase": "Lobby", "lobby": {"queue_id": 2400, "is_custom": False}},
     "ARAM MAYHEM - In the lobby - " + _WAIT),
    ("sr", {"phase": "Matchmaking", "lobby": {"queue_id": 1020}},
     "ONE FOR ALL - In queue - " + _WAIT),
    ("aram", {"phase": "ReadyCheck", "lobby": {"queue_id": 920}},
     "PORO KING - Match found - " + _WAIT),
    # champ select's id wins over the lobby's (the pre-flip's own order)
    ("sr", {"phase": "ChampSelect", "champ_select": {"queue_id": 1900},
            "lobby": {"queue_id": 420}},
     "URF - Champ select - " + _WAIT),
    ("brawl", {"phase": "EndOfGame", "lobby": {"queue_id": 1400}},
     "ULTIMATE SPELLBOOK - Game over - " + _NEXT),
    # controls: an unfolded queue, a custom lobby, no game mode
    ("sr", {"phase": "Lobby", "lobby": {"queue_id": 420}},
     "SR - In the lobby - " + _WAIT),
    ("aram", {"phase": "Lobby", "lobby": {"queue_id": 2400, "is_custom": True}},
     "ARAM - In the lobby - " + _WAIT),
    ("client", {"phase": "Lobby", "lobby": {"queue_id": 2400}},
     "In the lobby - " + _WAIT),
)

# Anchor: an empty case list would make every check below vacuous.
assert len(_CASES) >= 8

# The section a served ChampSelect / Lobby phase routes away from is shown
# for the measure only, so the one-line check reads a laid-out line.
_READ = """() => {
  const e = document.getElementById("am-sub");
  if (!e) return null;
  const sec = document.getElementById("view-active-match");
  const wasHidden = sec.hidden;
  const prevDisplay = sec.style.display;
  sec.hidden = false;
  if (getComputedStyle(sec).display === "none") sec.style.display = "block";
  const lh = parseFloat(getComputedStyle(e).lineHeight);
  const r = e.getBoundingClientRect();
  const out = {text: e.textContent.replace(/\\s+/g, " ").trim(),
               lines: Math.round(r.height / lh),
               overflow: e.scrollWidth > e.clientWidth + 1};
  sec.hidden = wasHidden;
  sec.style.display = prevDisplay;
  return out;
}"""


@pytest.fixture(scope="module")
def painted(mock_server, pw_browser):
    got = {}
    errors: list[str] = []
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    try:
        for i, (mode_key, lcu, want) in enumerate(_CASES):
            mock_server._store["data"] = {"mode_key": mode_key, "coach": {},
                                          "lcu": lcu}
            page = ctx.new_page()
            page.add_init_script(_WS_STUB)
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(mock_server.url + "/#active-match",
                      wait_until="domcontentloaded", timeout=15_000)
            page.wait_for_function("!!document.body.dataset.view",
                                   timeout=10_000)
            try:
                page.wait_for_function(
                    "(document.getElementById('am-sub')?.textContent || '')"
                    f".trim() === {want!r}", timeout=6_000)
            except Exception:  # noqa: BLE001 - the read below reports it
                pass
            # A further state tick lands, so the settled line is the one read.
            page.wait_for_timeout(700)
            got[i] = page.evaluate(_READ)
            page.close()
    finally:
        ctx.close()
        mock_server._store["data"] = {}
    assert not errors, f"page errors: {errors[:3]}"
    return got


@pytest.mark.parametrize("i", range(len(_CASES)))
def test_idle_sub_line_names_a_folded_queue(painted, i):
    mode_key, lcu, want = _CASES[i]
    got = painted[i]
    assert got, (mode_key, lcu)
    assert got["text"] == want, (mode_key, lcu, got)
    # the longest word ("ULTIMATE SPELLBOOK") keeps the line whole at 1920
    assert got["lines"] == 1, got
    assert not got["overflow"], got
    assert got["text"].isascii(), got


def _table():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not on PATH")
    url = (ROOT / "web" / "js" / "lib" / "mode_words.js").as_uri()
    script = (f"import({json.dumps(url)}).then((m) => "
              "process.stdout.write(JSON.stringify(m.FOLDED_QUEUE_WORDS)))")
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    proc = subprocess.run([node, "--input-type=module", "-e", script],
                          capture_output=True, text=True, timeout=60,
                          check=False, creationflags=flags)
    assert proc.returncode == 0, proc.stderr[-2000:]
    return {m: {int(q): w for q, w in rows.items()}
            for m, rows in json.loads(proc.stdout).items()}


def test_every_pre_game_queue_word_sits_under_the_mode_rc_derives():
    table = _table()
    assert set(table) == {"sr", "aram", "brawl"}, table
    for mode in ("sr", "aram"):
        assert table[mode], mode
        for q in table[mode]:
            assert mode_key_from_queue_id(q) == mode, (mode, q)


def test_every_in_game_queue_word_is_a_rotating_queue():
    table = _table()
    # In game RC routes the rotating queues to "brawl"; before it they are
    # "sr" (or unmapped, Nexus Blitz). Never ARAM / Arena / TFT queues.
    assert table["brawl"], table
    for q in table["brawl"]:
        assert mode_key_from_queue_id(q) in ("sr", None), q
    assert set(table["sr"]) <= set(table["brawl"]), table
    for q, w in table["sr"].items():
        assert table["brawl"][q] == w, q


def test_every_mapped_mayhem_queue_is_named():
    # The 2400 set QUEUE_ID_TO_MODE_KEY maps to "aram" (core/queue_modes.py,
    # RM-140) all read ARAM MAYHEM, so a variant id is not left as "ARAM".
    table = _table()
    mayhem = [q for q, m in QUEUE_ID_TO_MODE_KEY.items()
              if m == "aram" and 2400 <= q < 2500]
    assert len(mayhem) >= 2, mayhem
    for q in mayhem:
        assert table["aram"].get(q) == "ARAM MAYHEM", q
