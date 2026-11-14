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
"""
import re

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
    r"shrink|min_n|load-bearing|selection-bias|personal-corpus", re.I)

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
    assert f"rows with fewer {unit} than {label} are hidden" in r["text"], (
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
