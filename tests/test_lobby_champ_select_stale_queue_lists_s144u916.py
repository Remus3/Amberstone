"""Pin the retirement of hand-kept queue-id knowledge that no code reads.

tests/test_lobby_champ_select_stale_queue_lists_s144u916.py
S144-U-916 (s144 uiux).

1. web/js/main.js held LV_QUEUE_TIPS, a per-queue tip table (450 / 2400 /
   400 / 420 / 440 / 1750). Its only reader, the #lv-tips block, went in the
   s162 Pre-Game Lobby v2 redesign (004ee514c8: "status text removed from the
   lobby card per operator"); web/index.html has no #lv-tips since. The table
   stayed as dead, hand-kept queue knowledge (ARAM Mayhem as 2400 only; a
   450 tip calling KIWI "ARAM"), the kind the s144 family-table units
   (S144-U-901..915) moved to lib/cs_adaptation.js CS_ADAPT_MODE and
   lib/queue_names.js. Ruling: delete it; a lobby tip surface, if ever
   wanted back, reads the queue tables, not a second list.
2. web/js/panels/champ_select.js prose still recited "ARAM (450/920/2400),
   Arena (1700/1710/1750)" beside code that, since S144-U-905, reads the
   family table (_csvQueueFamily). The comments now name the table, so a
   reader is not told the layout is a hand-kept subset.

Static source pins (no render: nothing on any page changes).
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAIN_JS = ROOT / "web" / "js" / "main.js"
CHAMP_SELECT_JS = ROOT / "web" / "js" / "panels" / "champ_select.js"
INDEX_HTML = ROOT / "web" / "index.html"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_sources_exist() -> None:
    for path in (MAIN_JS, CHAMP_SELECT_JS, INDEX_HTML):
        assert path.is_file(), path
        assert len(_read(path)) > 1000, path


def test_lobby_tip_surface_is_gone_from_the_page() -> None:
    # Precondition of the ruling: the table's mount is not on the page.
    assert 'id="lv-tips"' not in _read(INDEX_HTML)


def test_unread_lobby_queue_tip_table_is_removed() -> None:
    src = _read(MAIN_JS)
    assert "LV_QUEUE_TIPS" not in src
    assert "ARAM Mayhem rolls 2-3 champions per slot" not in src


def test_champ_select_prose_names_the_family_table() -> None:
    src = _read(CHAMP_SELECT_JS)
    stale = re.compile(r"ARAM \(450/920/2400\)")
    hits = [
        n for n, line in enumerate(src.splitlines(), 1) if stale.search(line)
    ]
    assert hits == [], hits
    # The two rewritten comments point at the table the code reads.
    assert src.count("CS_ADAPT_MODE") >= 6
    assert "_csvQueueFamily(cs)" in src
