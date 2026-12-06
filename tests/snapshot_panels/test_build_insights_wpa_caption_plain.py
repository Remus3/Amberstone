"""
tests/snapshot_panels/test_build_insights_wpa_caption_plain.py
S144-U-415 (s144 uiux): the four Build Insights WPA tab captions (Items,
Skills, Runes, Spells) say in words a player reads what the sample rules
do, and the Items caption no longer repeats the key.

WHY. MEASURED on the prior tree (/?ui_mock=1#build-insights, 1920x920, each
tab opened through its real tab button): the Skills, Runes and Spells
captions told the player "shrink + min_n are load-bearing" - two code
identifiers (core/smoothed_rates.py shrink, the /api/*-wpa min_n query
parameter) and a code-review idiom. Nothing on the page is called "shrink"
or "min_n": the control beside the tabs is labelled "Min games" / "Min
picks" / "Min buys" (build_insights.js _syncControls). The Items caption
said "Selection-bias-corrected ... Descriptive personal-corpus lens" and
"(Win Rate minus Expected WP)", which the S144-U-410 key right below it
already says, so Items said it twice.

What the two rules really do (read, not assumed): rows under the minimum
are dropped by the server (core/item_wpa.py and siblings: `n < min_n` is
gated out), and the takeaway rail ranks by wpa_shrunk = wpa * n / (n + 5)
(build_insights.js _shrunkScore), so a small sample ranks closer to zero
there; the table and the rail both print the raw value.

Fix (web/index.html captions): every caption says "rows with fewer <unit>
than <the control's own label> are hidden, and the takeaways rank a small
sample closer to zero", and Items says what it corrects for in words ("how far
ahead or behind the buyer's team was when each item was bought", across
"every player in your games") instead of the jargon and the duplicated
formula. No caption claims first-person scope ("you picked", "your own"):
the models count every participant of each stored match, so Runes and
Spells say "picked in your games" (cycle-413 verifier round 2).

Drive path: the test_build_insights_wpa_spoken recipe (each tab opened
through its real tab button), so the label read is the one the player sees
on that tab.

S144-U-416 (s144 uiux, cycle 414): the Skills, Runes and Spells captions
say what the number compares in words, and the Items caption's two rules
are two sentences. MEASURED on the prior tree (same drive path, 1920x920):
Skills, Runes and Spells opened with "the win-rate residual" (a statistics
term the page never defines - the S144-U-410 key defines WPA, not
"residual"), and Runes and Spells said "the baseline is the near-coinflip
start frame" (a code phrase: core/rune_wpa.py reads the expected win
chance at the EARLIEST timeline frame, ~0.5 for an even lobby). Items ran
"Not a meta win rate: rows with fewer buys ..." as one sentence, so the
colon read as if the min-buys rule explained why it is not a meta rate.
Fix: each of the three says "how much more or less often the <who>'s team
won than expected", and when the expected chance is read (Skills: when that
skill reached rank 5, core/skill_wpa.py; Runes / Spells: at the start of
the game, before which the choice was made); Items says "Not a meta win
rate." and starts the rules as their own sentence. No caption grows: each
keeps its prior-tree line count at 1920x920 and 920x1280 (Skills drops "the
ult is excluded - it has no max-order decision" for "the ult has no max
order" and the duplicate ", not the raw number" to stay at 3 / 4 lines).
"""
import re
import sys

import pytest

from tests.snapshot_panels.test_build_insights_wpa_spoken import _TABS, _open

_CAPTION_CLASS = {
    "items": "bi-caption",
    "skills": "bi-skill-caption",
    "runes": "bi-rune-caption",
    "spells": "bi-spell-caption",
}

# Code identifiers and reviewer idiom no player-facing caption may carry.
_JARGON = re.compile(
    r"shrink|min_n|load-bearing|selection-bias|personal-corpus"
    r"|residual|coin-?flip|start frame|baseline", re.I)

# A first-person scope claim is false: every WPA model counts every
# participant row of each stored match (core/item_wpa.py
# _participant_team_win, and the rune / skill / spell siblings read
# "FROM participants WHERE match_id=?"), not only the player's own.
_FIRST_PERSON = re.compile(r"\byou (bought|picked|maxed)\b|\byour own\b",
                           re.I)

_READ = """([key, cls]) => {
  const pane = document.getElementById('bi-pane-' + key);
  const cap = pane.querySelector('p.' + cls);
  const lbl = document.querySelector('.bi-controls label[for="bi-min-n"]');
  const row = pane.querySelector('tbody tr');
  const cr = cap.getBoundingClientRect();
  const rr = row.getBoundingClientRect();
  return {
    lines: Math.round(cr.height / parseFloat(getComputedStyle(cap).lineHeight)),
    text: cap.textContent.replace(/\\s+/g, ' ').trim(),
    label: lbl ? lbl.textContent.trim() : null,
    labelShown: !!(lbl && lbl.offsetParent),
    paneText: pane.textContent.replace(/\\s+/g, ' '),
    fs: parseFloat(getComputedStyle(cap).fontSize),
    capTop: cr.top, capBottom: cr.bottom,
    rowBottom: rr.bottom,
    vh: window.innerHeight,
    sw: document.documentElement.scrollWidth,
    vw: window.innerWidth,
  };
}"""


def _caption(mock_server, pw_browser, key, width=1920, height=920):
    ctx, page, errors = _open(mock_server, pw_browser, key=key, width=width,
                              height=height)
    try:
        r = page.evaluate(_READ, [key, _CAPTION_CLASS[key]])
    finally:
        page.close()
        ctx.close()
    return r, errors


@pytest.mark.parametrize("key", list(_TABS))
def test_the_caption_carries_no_code_jargon(mock_server, pw_browser, key):
    r, errors = _caption(mock_server, pw_browser, key)
    assert not _JARGON.search(r["text"]), r["text"]
    assert not _FIRST_PERSON.search(r["text"]), r["text"]
    assert r["text"].isascii(), r["text"]
    assert not errors, errors[:3]


@pytest.mark.parametrize("key", list(_TABS))
def test_the_caption_names_the_control_the_player_sees(mock_server,
                                                       pw_browser, key):
    r, errors = _caption(mock_server, pw_browser, key)
    label = r["label"]
    assert r["labelShown"] and label and label.startswith("Min "), r
    unit = label[len("Min "):]
    # The minimum rule, keyed to the visible control's own label.
    # The rule may open its own sentence ("Rows ..." on Items, S144-U-416).
    assert re.search(rf"[Rr]ows with fewer {re.escape(unit)} than "
                     rf"{re.escape(label)} are hidden", r["text"]), (
        label, r["text"])
    # The shrink rule, in words, and where it applies: it ranks the
    # takeaways; the numbers shown stay raw, so the words say "rank".
    assert "the takeaways rank a small sample closer to zero" in r["text"], (
        r["text"])
    assert "trust rows by the sample bar" in r["text"], r["text"]
    assert not errors, errors[:3]


def test_the_items_pane_states_the_formula_once(mock_server, pw_browser):
    r, errors = _caption(mock_server, pw_browser, "items")
    # The S144-U-410 key says it; the caption no longer repeats it.
    assert r["paneText"].count("Win Rate minus Expected WP") == 1, r
    assert "Win Rate minus Expected WP" not in r["text"], r["text"]
    # The baseline in words, with its true scope: the buyer's team, every
    # player (core/item_wpa.py: expected WP = the purchasing participant's
    # team win probability at the purchase frame).
    assert ("across every player in your games, corrected for how far "
            "ahead or behind the buyer's team was when each item was "
            "bought") in r["text"], r["text"]
    assert not errors, errors[:3]


# S144-U-416: what each pre-game / skill-max number compares, in words,
# and when the expected chance is read (core/skill_wpa.py: the frame the
# basic reached rank 5; core/rune_wpa.py and core/summoner_spell_wpa.py:
# the earliest timeline frame, before which the choice was made).
_COMPARES = {
    "skills": ("how much more or less often the maxer's team won than "
               "expected when that skill reached rank 5"),
    "runes": ("how much more or less often the picker's team won than "
              "expected. A rune is picked before the game, so the expected "
              "chance is read at its start, when most games are close to "
              "even"),
    "spells": ("how much more or less often the picker's team won than "
               "expected. A spell is picked before the game, so the "
               "expected chance is read at its start, when most games are "
               "close to even"),
}


@pytest.mark.parametrize("key", list(_COMPARES))
def test_the_caption_says_what_the_number_compares(mock_server, pw_browser,
                                                    key):
    r, errors = _caption(mock_server, pw_browser, key)
    assert _COMPARES[key] in r["text"], r["text"]
    assert not errors, errors[:3]


def test_the_items_caption_gives_each_rule_its_own_sentence(mock_server,
                                                            pw_browser):
    r, errors = _caption(mock_server, pw_browser, "items")
    assert "Not a meta win rate. Rows with fewer buys" in r["text"], (
        r["text"])
    assert "win rate:" not in r["text"], r["text"]
    assert not errors, errors[:3]


# S144-U-416: the plain-words captions are no taller than the prior tree's
# (measured on the prior tree, headless Chromium, line box height over the
# computed line-height): {key: (lines at 1920x920, lines at 920x1280)}.
_MAX_LINES = {"items": (3, 3), "skills": (3, 4), "runes": (4, 6),
              "spells": (4, 6)}
# The prior tree was measured on Windows, so the caps are a text-width fact
# of that host (as in test_build_insights_chart_tabs_narrow). On the hosted
# Linux runner the body face falls back past Lato / Segoe UI / Roboto to a
# wider sans and the items caption at 920x1280 wraps to 4 lines (CI runs
# 47227339630, 47227470619, 47295330423, 47497669412; every other cell held).
# Off Windows that one measured cell gets its measured count, no more.
_MAX_LINES_OFF_WINDOWS = {("items", 1): 4}


@pytest.mark.parametrize("size", [0, 1], ids=["desktop", "companion"])
@pytest.mark.parametrize("key", list(_TABS))
def test_the_caption_is_no_taller_than_before(mock_server, pw_browser, key,
                                              size):
    w, h = [(1920, 920), (920, 1280)][size]
    r, errors = _caption(mock_server, pw_browser, key, w, h)
    cap = _MAX_LINES[key][size]
    if sys.platform != "win32":
        cap = _MAX_LINES_OFF_WINDOWS.get((key, size), cap)
    assert 1 <= r["lines"] <= cap, (r["lines"], r["text"])
    assert not errors, errors[:3]


@pytest.mark.parametrize("size", [(1920, 920), (920, 1280)],
                         ids=["desktop", "companion"])
@pytest.mark.parametrize("key", list(_TABS))
def test_the_caption_keeps_the_table_above_the_fold(mock_server, pw_browser,
                                                    key, size):
    r, errors = _caption(mock_server, pw_browser, key, *size)
    assert r["fs"] >= 16, r
    assert 0 <= r["capTop"] < r["capBottom"] <= r["vh"], r
    # The first table row is still on screen at the 1920x920 baseline and
    # at the 920x1280 companion width.
    assert r["rowBottom"] <= r["vh"], r
    assert r["sw"] <= r["vw"], r
    assert not errors, errors[:3]
