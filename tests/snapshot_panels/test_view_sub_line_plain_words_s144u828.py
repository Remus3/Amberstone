"""
tests/snapshot_panels/test_view_sub_line_plain_words_s144u828.py
S144-U-828 (s144 uiux): every view head's sub-line says what the view is
for in words a player reads, never a data-file path or a code phrase.

THE DEFECT. MEASURED headless under /?ui_mock=1#<view> at 1920x920 on the
prior tree, the painted .view-section-sub of the three views whose sub-line
is static text in web/index.html read:
  - User Builds: "SR Draft Theatre - operator-curated additive builds
    (data/daemon_slayer/user_builds.json)" - a server file path, an internal
    feature name the page never shows ("SR Draft Theatre"), and a design
    word ("additive"). It is also stale: the builds are offered in the
    Champ Select chooser for every mode, not only SR
    (dashboard/routes_loadout.py "for EVERY champ-select mode");
  - Replay: "Scrub through past matches (rewind_history.db)" - a database
    file name;
  - Build Insights: "Selection-bias-corrected item + skill + rune + spell
    performance over your match history" - the statistics term S144-U-415
    already took out of the Items caption, and "+" for "and".
The User Builds path was also the one unbreakable token that made the
sub-line run past its view at narrow widths (test_view_head_narrow_wrap).

THE FIX (web/index.html sub-lines only):
  - User Builds: "Your saved builds, offered in the Champ Select build
    chooser below its own builds" (the chooser's own label is "Build
    chooser"; user rows are appended after the curated rows);
  - Replay: "Scrub through past matches";
  - Build Insights: "How items, skills, runes and spells did in your games,
    against the win chance expected at the time" (each tab's caption says
    when that time is: the buy, rank 5, the start of the game).

WHAT IS MEASURED (headless Chromium, the painted text of each view's
.view-section-sub, never a grep of index.html):
  - no view's sub-line carries a file name, a path or a code phrase;
  - the three static sub-lines read exactly the new words;
  - each sub-line keeps one line at 1920x920.
"""
import re

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_view_head_narrow_wrap import _SETTLE, _VIEWS

# Anchor: an empty view list would make every per-view check vacuous.
assert len(_VIEWS) >= 11 and "user-builds" in _VIEWS, _VIEWS

_EXPECTED = {
    "user-builds": ("Your saved builds, offered in the Champ Select build"
                    " chooser below its own builds"),
    "replay": "Scrub through past matches",
    "build-insights": ("How items, skills, runes and spells did in your"
                       " games, against the win chance expected at the"
                       " time"),
}

# A file name or path, or a code / design phrase no player-facing sub-line
# may carry.
_FILE = re.compile(r"\.(json|db|py|js|txt|csv)\b|\b(data|dashboard|"
                   r"coaches|web)/|_[a-z]+_", re.I)
_JARGON = re.compile(r"theatre|operator-curated|additive|selection-bias"
                     r"|corrected|\bcorpus\b|\s\+\s", re.I)

_READ = """() => {
  const sec = Array.from(document.querySelectorAll("section.view-section"))
    .find((s) => getComputedStyle(s).display !== "none");
  if (!sec) return null;
  const e = sec.querySelector(".view-section-sub");
  if (!e || getComputedStyle(e).display === "none") return {sec: sec.id};
  const lh = parseFloat(getComputedStyle(e).lineHeight);
  return {sec: sec.id, text: e.textContent.replace(/\\s+/g, " ").trim(),
          lines: Math.round(e.getBoundingClientRect().height / lh)};
}"""


@pytest.fixture(scope="module")
def subs(mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    got: dict[str, dict] = {}
    try:
        for view in _VIEWS:
            page.goto(mock_server.url + "/?ui_mock=1#" + view,
                      wait_until="domcontentloaded", timeout=15_000)
            page.wait_for_function(
                f"document.body.dataset.view === '{view}'", timeout=10_000)
            page.evaluate(_SETTLE)
            got[view] = page.evaluate(_READ)
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    return got


def test_every_view_opened(subs):
    assert set(subs) == set(_VIEWS)
    for view, got in subs.items():
        assert got and got["sec"] == "view-" + view, (view, got)
    # Anchor: the three static sub-lines are painted, so the word checks
    # below read real text.
    for view in _EXPECTED:
        assert subs[view].get("text"), (view, subs[view])


@pytest.mark.parametrize("view", _VIEWS)
def test_sub_line_names_no_file_or_code_phrase(subs, view):
    text = subs[view].get("text") or ""
    assert not _FILE.search(text), (view, text)
    assert not _JARGON.search(text), (view, text)


@pytest.mark.parametrize("view", sorted(_EXPECTED))
def test_static_sub_line_reads_the_plain_words(subs, view):
    assert subs[view]["text"] == _EXPECTED[view], subs[view]
    assert subs[view]["lines"] == 1, subs[view]
