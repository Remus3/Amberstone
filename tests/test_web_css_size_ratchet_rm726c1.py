r"""RM-726 (c1): a shrink-only size ratchet over every tracked web stylesheet.

Row (BACKLOG RM-726 (c), re-probed 2026-11-08): "no panel CSS over 60 KB".
docs/WEB_CSS_SPLIT_PLAN.md plans the cut of header.css and
champ_select_view.css, and tests/test_web_css_split_plan_rm726.py caps the
PIECES that plan produces. Nothing capped a whole FILE, so a stylesheet could
grow past the row's cap with no test noticing: last_match.css first went over
at 61,538 bytes on 2026-11-06 and the plan did not know, and header.css grew
27 KB after the plan was written.

This file is that ratchet (acceptance (c1)):

- a tracked stylesheet over 61,440 bytes (60 KB) fails unless BASELINE lists
  it;
- a listed stylesheet fails once it grows past its baseline: raising a number
  is a visible diff in the same commit, which is the point;
- a listed stylesheet that fell to the cap or under fails until its row is
  dropped, so the table only shrinks;
- the plan either carries the file as a split source or names it as not yet
  planned, so its "every other file is under 60 KB" claim cannot go stale
  again;
- the enumeration cannot be empty and the table must hold the files
  measured when it was written.

It covers web/css as a whole, not only web/css/panels/: overlay.css is over
the cap too and sat outside the row's wording. Splitting a file is the plan's
job (RM-726 (c2), (c3)); when a slice lands and a file drops under the cap its
row is removed here.

Baselines are bytes, measured 2026-12-03 with `git ls-files` + `stat`; raised at the lane/repo landing (s180) to the merged-tree sizes because the uiux lane had grown all four before the ratchet existed on main.
S144-U-700 and S144-U-703 lowered champ_select_view.css (dead rules dropped);
S144-U-705 lowered it again (four "?" tone / line-height rules folded into one). S144-U-701
raised overlay.css to the lane/uiux size: S144-U-662 / -697 / -698 grew it
on that branch before the ratchet reached it (the s180 case again).
S144-U-755 raised it again: S144-U-742 / -744 / -748 had grown it on
lane/uiux past the S144-U-701 row without raising it (70381 at the lane
tip), and the U-755 buff / nerf triangle ink adds 452 bytes.
S144-U-760 raised header.css: S144-U-758 / -759 had grown it on lane/uiux
past its row without raising it (185466 at the lane tip), and the U-760
operator-hidden-pill rule adds 522 bytes.
S144-U-763 raised overlay.css (70833 at the lane tip): the launcher menu
rows and sliders draw the inset system focus ring, 364 bytes.
S144-U-764 raised it again: the launcher icon becomes the menu's keyboard
button (it fills the square, and draws an opaque field and the inset system
ring when focused), 395 bytes.
S144-U-783 raised header.css and last_match.css to the lane tip, the s180
case again: S144-U-775 grew header.css 326 bytes (the display: contents
rule for the Lobby Mains tabpanel wrapper) and S144-U-780 took 229 back
(the Replay main un-hide retired), 186085 net; S144-U-771 grew
last_match.css 364 bytes (the display: contents rule for the Post Game
Review tablist wrapper). None of the three raised its row.
S144-U-784 raised champ_select_view.css 361 bytes (117303): the visually
hidden word that names a no-icon summoner spell slot in the build row.
S144-U-786 raised champ_select_view.css 250 bytes (117553): the
span.csv-build-spell-swap wrapper rule that carries the adaptive-summoner
swap badge, since the img it used to sit on draws no ::after.
S144-U-785 (a) raised overlay.css 30 bytes (71622) and header.css 120
bytes (186205): the top-level coaching grid is keyed on its
.coaching-grid class instead of the `main` type selector (3 overlay
selectors, 12 per-view hide selectors), so it can stop being a <main>.
S144-U-816 raised last_match.css 405 bytes (70535): the two-column TFT
Post Game Review Lobby from 1440 px wide, so rows 7-8 no longer sit under
the footer at the 1920x920 baseline.
S144-U-797 raised header.css 400 bytes (186605): two YOUR MAINS rules
(row padding-block 2px, OVERALL gap 0) so four real rows fit #view-lobby
at 1920x920 instead of scrolling it 21 px, and a .lv-mc-copy
:focus-visible ring (the UA ring read 1.46:1 on the arcane row).
S144-U-801 raised header.css 1863 bytes (188468): an above-840px block
that brings a filled My Top 8 row from 39 to 30 px (chevrons side by
side, 20 px row buttons) so eight filled rows stop scrolling #view-lobby
70 px at 1920x920, with full-pitch, 42 px wide, non-overlapping hit bands.
S144-U-802 raised header.css 71 bytes (188539): the Lobby row action
glyphs (promote, kick, invite, remove, search add) read at the 16 px
floor (font-size var(--fs-xs), was 14px) in the same boxes.
S144-U-803 raised header.css 296 bytes (188835): a MY TOP 8 name reads
at weight 800 (was 400, the lightest text in its row), the same weight
as a PARTY name.
S144-U-804 raised header.css 1397 bytes (190232): MY TOP 8 games, role
and rank tracks never shrink under their content, and the row takes the
two-line layout when the list itself is under 640 px (a container query:
two Lobby columns at 1440x900 and under clipped ranks, games and names).
S144-U-806 raised header.css 1109 bytes (191341): at 840 px and under a
MY TOP 8 row's invite, up, down and remove bands tile the line (26 px box
plus half the 8 px gap) and the chevrons sit 2 px apart, so no band or
glyph takes a pixel of a neighbour's visible box.
S144-U-814 raised header.css 127 bytes (191468): a Lobby MAINS row with no
last match (every served PARTY MAINS card) reads its "-" RECENT result in
--text-dim, like the "-" KDA beside it, not the inherited --text.
S144-U-817 raised header.css 618 bytes (192086): a History card's content
scrolls in a .history-card-body, so the card never clips or scrolls its
corner brackets and the ALL GAMES card is no unnamed Tab stop.
S144-U-878 raised champ_select_view.css 597 bytes (118150): a build row
badge grows to its label (never cut) and the keystone name keeps its
column when the icon fails to load.
S144-U-881 raised header.css 624 bytes (192710): the MY TOP 8 up / down
chevrons draw the row's 2 px --accent focus ring (the UA ring read
1.46-1.67:1 on the arcane row), inset at 840 px and under where the
stacked chevrons sit 2 px apart.
S144-U-884 raised overlay.css and last_match.css to the lane tip, the
s180 case again: S144-U-822 grew overlay.css 488 bytes (72110; the overlay
ARAM grid's max-height reads var(--ovx-roomh, 320px), the room above the
bottom-row cues, instead of a 320 px scroll box) and S144-U-824 grew
last_match.css 189 bytes (70724; .lm-bench-part nowrap, so the Damage
benchmark line breaks between its two groups, never mid-phrase). Neither
raised its row.
S144-U-933 raised overlay.css 833 bytes (72943): under
prefers-reduced-motion the overlay change-pulse holds the keyframe's peak
cyan ring instead of running in 0.01 ms (the RC2 D2 replace-not-kill rule).
S144-U-955 raised header.css 249 bytes (192959): the Lobby copy buttons'
is-copy-failed rule (--bad), painted when the clipboard refuses a write
instead of the --good "copied" mark they used to show regardless.
S144-U-956 raised header.css 92 bytes (193051): the Lobby copy outcome
line (#view-lobby .lv-copy-say) joins the visually hidden spoken-line
rule, so a screen reader hears "Copied ..." or "Not copied ...".
S144-U-957 raised last_match.css 464 bytes (71188): the Post Game Review
hero champion name's clip box reaches 0.15em under its last line
(padding-bottom, given back by an equal negative margin), so the bottoms
of g / y / p are no longer cut off.
S144-U-958 raised champ_select_view.css 896 bytes (119046): the build row
keystone strip takes the badge's 200 px (it had stayed 130 px, so "Grasp
of the Undying" lost its third line and "Stormraider's" was cut sideways)
and the name's 2-line clip box reaches 0.15em under its second line.
S144-U-966 raised champ_select_view.css 25 bytes (119071), header.css 50
bytes (193101) and last_match.css 25 bytes (71213): each empty-state
sigil rule adds `content: "\2756" / "";` (CSS alt text) after its plain
content, so the sigil is drawn but a screen reader never reads it.
S144-U-967 raised header.css 58 bytes (193159) and last_match.css 165
bytes (71378): each win / loss triangle rule adds CSS alt text after its
plain content (`/ ""` beside a VICTORY / DEFEAT word, `/ "Win "` or
`/ "Loss "` where the triangle is the only non-hue result cue), so a
screen reader reads a word or nothing, never the glyph name.
S144-U-968 raised champ_select_view.css 148 bytes (119219): the enemy
win-rate slot triangles add CSS alt text after their plain content
(`/ "Favoured "` or `/ "Unfavoured "`, the slot's only words being a
percent), so a screen reader reads the band, never the glyph name.
S144-U-969 raised champ_select_view.css 526 bytes (119745): the enemy
win-rate slot is followed by a visually hidden sibling
(.csv-enemy-wr-sr, a 1px clipped absolute box plus its comment) that
speaks whose record the percent is, the wins / losses and the window,
which before lived only in the slot's title.
"""
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLAN = ROOT / "docs" / "WEB_CSS_SPLIT_PLAN.md"

CAP_BYTES = 60 * 1024

# Stylesheet (repo-relative, posix) -> its byte size when pinned. Only ever
# lower a number or drop a row; a higher number is a decision to be reviewed.
BASELINE = {
    "web/css/overlay.css": 72943,
    "web/css/panels/champ_select_view.css": 119745,
    "web/css/panels/header.css": 193159,
    "web/css/panels/last_match.css": 71378,
}

MIN_STYLESHEETS = 60  # 69 tracked when written; an empty walk cannot pass


def _tracked_stylesheets():
    out = subprocess.run(
        ["git", "ls-files", "-z", "--", "web/css"],
        cwd=ROOT, capture_output=True, check=True,
    ).stdout.decode("utf-8")
    return sorted(p for p in out.split("\0") if p.endswith(".css"))


def _sizes():
    return {rel: (ROOT / rel).stat().st_size for rel in _tracked_stylesheets()}


def _violations(sizes, baseline, cap):
    """Every way `sizes` breaks the ratchet, as readable messages."""
    bad = []
    for rel, n in sorted(sizes.items()):
        if n > cap and rel not in baseline:
            bad.append(
                f"{rel} is {n} bytes, over the {cap} cap, and has no BASELINE "
                "row: split it (docs/WEB_CSS_SPLIT_PLAN.md) or, if it must "
                "stay whole for now, add a row with this size and name the "
                "file in the plan"
            )
    for rel, base in sorted(baseline.items()):
        n = sizes.get(rel)
        if n is None:
            bad.append(f"BASELINE row {rel} is not a tracked stylesheet: drop it")
        elif n <= cap:
            bad.append(
                f"BASELINE row {rel} is {n} bytes, at or under the {cap} cap: "
                "drop the row so the table only shrinks"
            )
        elif n > base:
            bad.append(
                f"{rel} grew to {n} bytes, past its baseline {base}: shrink "
                "it, or raise the baseline in this commit with the reason"
            )
    return bad


def _plan_text():
    return PLAN.read_text(encoding="utf-8")


def _plan_sources(text):
    return set(re.findall(r"^- File: `([^`]+)`", text, re.MULTILINE))


def test_the_walk_is_not_empty_and_the_table_holds_what_was_measured():
    sizes = _sizes()
    assert len(sizes) >= MIN_STYLESHEETS, (
        f"only {len(sizes)} tracked stylesheets under web/css; the walk broke"
    )
    for rel in (
        "web/css/panels/header.css",
        "web/css/panels/champ_select_view.css",
        "web/css/panels/last_match.css",
    ):
        assert rel in BASELINE, f"the measured over-cap file {rel} has no row"


def test_no_stylesheet_is_over_the_cap_without_a_baseline_row_or_past_it():
    bad = _violations(_sizes(), BASELINE, CAP_BYTES)
    assert not bad, "\n".join(bad)


def test_the_plan_names_every_over_cap_stylesheet():
    text = _plan_text()
    sources = _plan_sources(text)
    missing = []
    for rel in sorted(BASELINE):
        if rel in sources:
            continue
        if f"`{rel}`" not in text:
            missing.append(rel)
    assert not missing, (
        "docs/WEB_CSS_SPLIT_PLAN.md neither plans a split of nor names these "
        f"over-cap stylesheets (in backticks): {missing}"
    )


def test_the_plan_no_longer_claims_every_other_panel_file_is_under_the_cap():
    text = _plan_text()
    assert "Every other file under `web/css/panels/` is under 60 KB" not in text, (
        "the plan's size claim was false once last_match.css passed 60 KB"
    )


def test_a_plan_source_over_the_cap_has_a_baseline_row():
    for rel in _plan_sources(_plan_text()):
        n = (ROOT / rel).stat().st_size
        if n > CAP_BYTES:
            assert rel in BASELINE, f"plan source {rel} ({n} bytes) has no row"


# -- positive controls: the rule itself, on synthetic sizes -----------------

CAP = 100


def test_control_new_over_cap_file_without_row_fails():
    assert _violations({"a.css": 101}, {}, CAP)


def test_control_file_at_the_cap_passes_without_a_row():
    assert not _violations({"a.css": 100}, {}, CAP)


def test_control_listed_file_at_or_below_baseline_passes():
    assert not _violations({"a.css": 150}, {"a.css": 150}, CAP)
    assert not _violations({"a.css": 120}, {"a.css": 150}, CAP)


def test_control_listed_file_past_baseline_fails():
    bad = _violations({"a.css": 151}, {"a.css": 150}, CAP)
    assert bad and "past its baseline" in bad[0]


def test_control_listed_file_that_fell_to_the_cap_must_drop_its_row():
    bad = _violations({"a.css": 100}, {"a.css": 150}, CAP)
    assert bad and "drop the row" in bad[0]


def test_control_listed_file_that_is_gone_must_drop_its_row():
    bad = _violations({}, {"a.css": 150}, CAP)
    assert bad and "not a tracked stylesheet" in bad[0]


def test_control_ascii_and_lf():
    raw = Path(__file__).read_bytes()
    assert b"\r" not in raw
    raw.decode("ascii")
