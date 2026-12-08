"""RM-2160 (s184 C10): the public Amberstone app ships NO live League coaching.

2a RULING C (docs/AMBERSTONE_PUBLIC_APP.md): the public League half is pre-game
static data plus the user's own post-game review; vision is kept for post-game
review only. These guards pin the spec and the site copy to that ruling:

- the spec carries the MUST-NOT, section 3 says vision is post-game only, and
  Q8 is recorded as answered no;
- no site page promises live coaching: every mention of live / in-game /
  real-time coaching on the site is a negation, a limit or an out-of-scope note.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = ROOT / "docs" / "AMBERSTONE_PUBLIC_APP.md"
SITE = ROOT / "site"

_LIVE_COACH = re.compile(r"(?i)\b(live|real-time|in-game)\b[^.<]{0,30}\bcoach")
# A mention is fine only when it is a limit: the line says "no", "never",
# "not", "such as ... out of scope" or sits in the "Never" list.
_NEGATION = re.compile(r"(?i)\b(no|never|not|out of scope|without)\b|<li>Live in-game coaching for League")


def _section3() -> str:
    text = SPEC.read_text(encoding="utf-8")
    start = text.index("## 3. Live-data mechanism")
    return text[start : text.index("## 4. External state", start)]


def test_spec_has_the_no_live_league_coaching_must_not():
    text = SPEC.read_text(encoding="utf-8")
    assert "No live in-game League coaching of any kind (2a RULING C, RM-2160)" in text


def test_spec_section3_keeps_vision_for_post_game_review_only():
    sec = _section3()
    assert "KEPT only for post-game review" in sec
    assert "NO live" in sec and "League coaching" in sec
    assert "Q8" in sec and "ANSWERED NO" in sec
    # The pre-ruling promise is gone from the live text of the section.
    assert "League Summoner's Rift / ARAM / Arena live coaching" not in sec


def test_spec_cutover_checklist_no_longer_keeps_vision_for_live_league_modes():
    text = SPEC.read_text(encoding="utf-8")
    assert "vision retained for PGR and League SR/ARAM/Arena" not in text
    assert "post-game review only (no live League surface; RULING C, RM-2160)" in text


def test_roadmap_rm2152_row_says_no_live_league_coaching():
    row = next(
        line for line in (ROOT / "ROADMAP.md").read_text(encoding="utf-8").splitlines() if "RM-2148..RM-2153" in line
    )
    assert "NO live in-game League coaching" in row
    assert "vision kept for PGR + League SR/ARAM/Arena" not in row


def test_site_never_promises_live_coaching():
    pages = sorted(SITE.glob("*.html"))
    assert len(pages) >= 8, pages
    mentions = 0
    for page in pages:
        for n, line in enumerate(page.read_text(encoding="utf-8").splitlines(), 1):
            if _LIVE_COACH.search(line):
                mentions += 1
                assert _NEGATION.search(line), f"{page.name}:{n} may promise live coaching: {line.strip()[:120]}"
    assert mentions >= 4, "the site must state the limit somewhere (empty scan would pass)"


def test_site_states_the_league_half_is_pre_game_and_post_game_only():
    faq = (SITE / "faq.html").read_text(encoding="utf-8")
    assert "For League of Legends it offers static reference data to read before a game" in faq
    index = (SITE / "index.html").read_text(encoding="utf-8")
    assert "No live coaching, in League of Legends or Teamfight Tactics" in index
