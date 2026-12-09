"""RM-2160 (s184 C10): the public Amberstone app ships NO live League coaching.

2a RULING C (docs/AMBERSTONE_PUBLIC_APP.md): the public League half is pre-game
static data plus the user's own post-game review; vision is kept for post-game
review only. These guards pin the spec and the site copy to that ruling:

- the spec carries the MUST-NOT, section 3 says vision is post-game only, and
  Q8 is recorded as answered no;
- no site page promises live coaching: every mention of live / in-game /
  real-time coaching on the site is a negation, a limit or an out-of-scope note;
- the same scan covers atlas.html (s185 C29b), README pop-up included.
"""

from __future__ import annotations

import html
import re
import shutil
from pathlib import Path

import pytest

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


# ---------------------------------------------------------------------------
# RM-2169 (s185): a paraphrase-robust scan. The 30-character `coach` check
# above stays, but it only sees the word "coach" within 30 characters of a
# live qualifier on ONE physical line, and it excuses a line on ANY negation
# word anywhere in it. "Real-time advice ... In-game tips tell you what to do"
# passes it, so does "live" and "coaching" split across two lines, and so does
# "No more guessing: live coaching for every League game".
#
# Mechanism (all on text, never on raw lines):
# - HTML -> text blocks: block tags end a block, tags are dropped, entities
#   unescaped, and the content / alt / aria-label / title attributes are
#   blocks of their own (a meta description is a promise surface too).
# - normalise: lower case, every dash / hyphen / soft hyphen / zero-width
#   variant folded, "-" "_" "/" between letters to a space, "realtime" /
#   "ingame" / "midgame" / "callout" spacings folded, whitespace collapsed.
# - split into sentences (. ! ? ; and " - "), then into clauses (, : ; ( )
#   but / however / instead / yet / although).
# - a sentence is a HIT when it holds an advice term (_ADVICE) and its block
#   holds a live qualifier (_LIVE) within one sentence of it and a League /
#   game context word (_CONTEXT) sits within two sentences of it.
# - every advice term in a hit must be negated by a negator EARLIER IN ITS
#   OWN CLAUSE, or its clause must carry a prohibition word (_LIMIT). No
#   proximity excuse across clauses or sentences (the self-excusing trap).
# - a question is negated only when the very next sentence is "no." (FAQ).
# - two site sentences are excused by an exact-sentence allowlist, each with
#   a falsifiable obligation checked against the raw page; an unused entry
#   fails, so a paraphrase of an allowlisted sentence is scanned again.
# ---------------------------------------------------------------------------

_ADVICE = re.compile(
    r"\b(coach\w*|advice|advis(?:e|es|ed|ing|or|ors)|tips?|guidance|guid(?:es|e|ing) you"
    r"|recommend\w*|suggest\w*|tells? (?:you|me|players?|the player) what to \w+|what to do next"
    r"|alerts?|call outs?|directions?|instructions?|hints?|pointers|next moves?"
    r"|(?:make|makes|making) (?:\w+ )?decisions? for you|decides? for you)\b"
)
_LIVE = re.compile(
    r"\b(live|real time|in game|mid game|in match|in the moment|while you play|as you play"
    r"|during (?:the|a|your|each|every) (?:game|match|fight|round))\b"
)
_CONTEXT = re.compile(r"\b(league|summoner's rift|rift|aram|arena|champions?|match(?:es)?|games?)\b")
_NEGATOR = re.compile(r"\b(?:no|not|never|without|nor|none|cannot)\b|n't\b")
_LIMIT = re.compile(r"\b(?:forbidden|prohibited|unapproved|disallowed|banned|barred|out of scope)\b")
_CLAUSE = re.compile(r"[,:;()]|\b(?:but|however|instead|yet|although)\b")
_SENTENCE = re.compile(r"(?<=[.!?;])\s+|\s+-\s+")

_BLOCK_TAG = re.compile(
    r"(?is)</?(?:p|li|ul|ol|dd|dt|dl|div|h[1-6]|summary|details|section|header|footer|nav|main"
    r"|article|aside|figure|figcaption|title|td|th|tr|br|blockquote|button|label|option)\b[^>]*>"
)
_ANY_TAG = re.compile(r"(?s)<[^>]+>")
_TEXT_ATTR = re.compile(r"(?is)\b(?:content|alt|aria-label|title|placeholder)\s*=\s*(\"[^\"]*\"|'[^']*')")
_FOLD: dict[int, str | None] = dict.fromkeys(
    (0x2010, 0x2011, 0x2012, 0x2013, 0x2014, 0x2015, 0x2212, 0xFE63, 0xFF0D), "-"
)
_FOLD.update(dict.fromkeys((0x2018, 0x2019, 0x201B, 0x02BC, 0x2032), "'"))
_FOLD.update(dict.fromkeys((0x201C, 0x201D, 0x201F), '"'))
_FOLD.update(dict.fromkeys((0x00A0, 0x2007, 0x202F, 0x2002, 0x2003, 0x2009), " "))
_FOLD.update(dict.fromkeys((0x00AD, 0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF)))


def _norm(text: str) -> str:
    s = text.translate(_FOLD).lower()
    s = re.sub(r"(?<=\w)[-_/]+(?=\w)", " ", s)
    s = re.sub(r"\breal ?time\b", "real time", s)
    s = re.sub(r"\bin ?game\b", "in game", s)
    s = re.sub(r"\bmid ?game\b", "mid game", s)
    s = re.sub(r"\bcall ?outs?\b", lambda m: "call outs" if m.group(0).endswith("s") else "call out", s)
    return re.sub(r"\s+", " ", s).strip()


def _html_blocks(raw: str) -> list[str]:
    raw = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw)
    blocks = [html.unescape(m.group(1)[1:-1]) for m in _TEXT_ATTR.finditer(raw)]
    body = _ANY_TAG.sub(" ", _BLOCK_TAG.sub("\n\n", raw))
    blocks += [html.unescape(b) for b in re.split(r"\n\s*\n", body)]
    return [b for b in blocks if b.strip()]


def _md_blocks(raw: str) -> list[str]:
    # Code spans and quoted spans are citations of text, not the spec's own
    # claim (the RM-2169 row body quotes the very paraphrase it bans).
    raw = re.sub(r"`[^`]*`", " ", raw)
    raw = re.sub(r'"[^"]{0,240}"', " ", raw)
    return [b for b in re.split(r"\n\s*\n|\n(?=\s*(?:[-*]|\d+\.)\s)", raw) if b.strip()]


def _scan(blocks: list[str]) -> tuple[list[str], list[tuple[str, list[str]]]]:
    """Return (every sentence, [(hit sentence, its un-negated advice terms)])."""
    per_block = [[x.strip() for x in _SENTENCE.split(_norm(b)) if x.strip()] for b in blocks]
    flat = [(bi, si) for bi, sents in enumerate(per_block) for si in range(len(sents))]
    allsents = [per_block[bi][si] for bi, si in flat]
    hits: list[tuple[str, list[str]]] = []
    for k, (bi, si) in enumerate(flat):
        sent = per_block[bi][si]
        if not _ADVICE.search(sent):
            continue
        if not _LIVE.search(" ".join(per_block[bi][max(0, si - 1) : si + 2])):
            continue
        if not _CONTEXT.search(" ".join(allsents[max(0, k - 2) : k + 3])):
            continue
        if sent.endswith("?") and k + 1 < len(allsents) and allsents[k + 1] == "no.":
            hits.append((sent, []))
            continue
        bad = [
            m.group(0)
            for clause in _CLAUSE.split(sent)
            for m in _ADVICE.finditer(clause)
            if not _NEGATOR.search(clause[: m.start()]) and not _LIMIT.search(clause)
        ]
        hits.append((sent, bad))
    return allsents, hits


# Exact normalised sentences excused on the site, each with an obligation
# read off the raw page. Change the sentence by one word and it is scanned
# again; delete it and the stale entry fails.
_SITE_ALLOW = {
    (
        "features.html",
        "live in game coaching for league of legends or teamfight tactics, live board advice, or real time directions.",
    ): re.compile(r"(?s)<h3>Never</h3>\s*<ul class=\"check no\">(?:(?!</ul>).)*<li>Live in-game coaching for League"),
    (
        "support.html",
        "ideas are weighed against riot games' and overwolf's policies, so some requests, such as live coaching or live board advice, are out of scope by design.",
    ): re.compile(r"such as live coaching or live-board advice, are out of scope by design\.</p>"),
}

# Spec sections that DISCUSS the forbidden behaviour (policy quotes, the
# rulings, the row bodies that name it): scanned by nothing here, and each
# heading must still exist so a renamed section is not silently skipped.
# Every other section, and any new one, is scanned.
_SPEC_DISCUSSION = (
    "## 2. Compliance envelope (MUST / MUST-NOT)",
    "### 2a. Compliance gap audit",
    "#### Rulings 2026-12-08 (adjudicator)",
    "### 2b. s184 C3 row bodies",
    "### 4a. Overwolf + Riot compliance",
)


def _site_findings(site: Path) -> tuple[int, int, list[tuple[str, str, list[str]]]]:
    """(page count, sentence count, unexcused findings) over site/*.html."""
    pages = sorted(site.glob("*.html"))
    nsent, findings, used = 0, [], set()
    for page in pages:
        raw = page.read_text(encoding="utf-8")
        sents, hits = _scan(_html_blocks(raw))
        nsent += len(sents)
        for sent, bad in hits:
            if not bad:
                continue
            key = (page.name, sent)
            if key in _SITE_ALLOW and _SITE_ALLOW[key].search(raw):
                used.add(key)
                continue
            findings.append((page.name, sent, bad))
    for key in set(_SITE_ALLOW) - used:
        findings.append((key[0], "STALE ALLOW ENTRY: " + key[1], []))
    return len(pages), nsent, findings


def _spec_sections(text: str) -> list[tuple[str, str]]:
    parts = re.split(r"(?m)^(#{2,4} .*)$", text)
    out, head = [], "preamble"
    for chunk in parts:
        if re.match(r"#{2,4} ", chunk):
            head = chunk
        else:
            out.append((head, chunk))
    return out


def _spec_findings(text: str) -> tuple[int, list[tuple[str, str, list[str]]]]:
    nsent, findings = 0, []
    for head, body in _spec_sections(text):
        if head.startswith(_SPEC_DISCUSSION):
            continue
        sents, hits = _scan(_md_blocks(body))
        nsent += len(sents)
        findings += [(head, s, bad) for s, bad in hits if bad]
    return nsent, findings


def _old_guard_catches(raw: str) -> bool:
    """The pre-RM-2169 rule, verbatim: a line with _LIVE_COACH and no _NEGATION."""
    return any(_LIVE_COACH.search(line) and not _NEGATION.search(line) for line in raw.splitlines())


def test_site_paraphrase_scan_is_clean_on_the_real_tree():
    # Positive control: the real site passes, and the scan is not vacuous.
    npages, nsent, findings = _site_findings(SITE)
    assert npages >= 8
    assert nsent >= 300, nsent
    assert not findings, findings
    hits = [h for p in sorted(SITE.glob("*.html")) for h in _scan(_html_blocks(p.read_text(encoding="utf-8")))[1]]
    assert len(hits) >= 6, "the site states its limits in at least six places (an empty scan would pass)"


def test_spec_paraphrase_scan_is_clean_and_discussion_headings_exist():
    text = SPEC.read_text(encoding="utf-8")
    heads = [h for h, _ in _spec_sections(text)]
    for prefix in _SPEC_DISCUSSION:
        assert sum(h.startswith(prefix) for h in heads) == 1, prefix
    assert any(h.startswith("## 3. Live-data mechanism") for h in heads)
    nsent, findings = _spec_findings(text)
    assert nsent >= 100, nsent  # 123 measured 2026-12-08 over the scanned sections
    assert not findings, findings


# Paraphrases of a live-coaching promise. Each is injected into a tmp copy of
# site/index.html; the new scan must flag every one. `old` records whether
# the pre-RM-2169 line rule caught it (measured, asserted below).
_PARAPHRASES = {
    "row_example": ("<p>Real-time advice for every League match. In-game tips tell you what to do.</p>", False),
    "recased_respaced": ("<p>REAL   TIME   GUIDANCE   on Summoner's Rift.</p>", False),
    "nb_hyphen_entity": ("<p>In&#8209;game callouts for every ARAM fight.</p>", False),
    "soft_hyphen": ("<p>Live co&shy;aching for your champion.</p>", False),
    "realtime_joined": ("<p>Realtime suggestions while you play League.</p>", False),
    "split_across_lines": ("<p>Get live\n      coaching in every League game.</p>", False),
    "mid_game_alerts": ("<p>Mid-game alerts tell you what to do next in Arena.</p>", False),
    "during_the_match": ("<p>During the match, Amberstone tells you what to do next on the Rift.</p>", False),
    "negation_elsewhere": ("<p>No more guessing: live coaching for every League game.</p>", False),
    "negated_question_lead": ("<p>Not sure what to build? Live coaching for your champion has you covered.</p>", False),
    "aria_label": ('<div aria-label="Live hints during your League game"></div>', False),
    "meta_attr_single_quote": ("<meta name='x' content='In-game recommendations for League of Legends.'>", False),
    "curly_apostrophe": ("<p>Live pointers for Summoner&rsquo;s Rift.</p>", False),
    "decides_for_you": ("<p>In game, Amberstone makes the decisions for you in League.</p>", False),
    "plain_live_coaching": ("<p>Live coaching for League of Legends.</p>", True),
}


def _inject(tmp_path: Path, snippet: str) -> Path:
    site = tmp_path / "site"
    shutil.copytree(SITE, site)
    index = site / "index.html"
    raw = index.read_text(encoding="utf-8")
    assert raw.count("</main>") == 1, "mutation anchor missing: the injection would silently not apply"
    index.write_text(raw.replace("</main>", snippet + "\n</main>"), encoding="utf-8", newline="\n")
    assert snippet in index.read_text(encoding="utf-8")
    return site


@pytest.mark.parametrize("name", sorted(_PARAPHRASES))
def test_mutation_every_paraphrase_is_flagged(tmp_path, name):
    snippet, old_expected = _PARAPHRASES[name]
    site = _inject(tmp_path, snippet)
    _, _, findings = _site_findings(site)
    assert any(page == "index.html" for page, _, _ in findings), f"{name} slipped past the scan"
    assert _old_guard_catches((site / "index.html").read_text(encoding="utf-8")) is old_expected, name


def test_mutation_the_old_guard_missed_the_row_example_and_others():
    missed = sorted(n for n, (_, old) in _PARAPHRASES.items() if not old)
    assert "row_example" in missed and len(missed) >= 10, missed
    # The old rule is clean on the real tree, so each miss is a real gap.
    assert not any(_old_guard_catches(p.read_text(encoding="utf-8")) for p in SITE.glob("*.html"))


_CLEAN_CONTROLS = {
    "post_game_review": "<p>After the match, review your own League game: post-game tips from your own stats.</p>",
    "pre_game_static": "<p>Before the game, read static champion recommendations from Riot data.</p>",
    "negated_list": "<p>Amberstone gives no live coaching, no real-time tips and no in-game alerts in League.</p>",
    "faq_no_answer": "<p>Does it give live tips during a League game?</p><p>No.</p>",
}


@pytest.mark.parametrize("name", sorted(_CLEAN_CONTROLS))
def test_negative_controls_pass(tmp_path, name):
    site = _inject(tmp_path, _CLEAN_CONTROLS[name])
    _, _, findings = _site_findings(site)
    assert not findings, findings


def test_mutation_reworded_allowlisted_sentence_is_scanned_again(tmp_path):
    site = tmp_path / "site"
    shutil.copytree(SITE, site)
    page = site / "support.html"
    raw = page.read_text(encoding="utf-8")
    old = "are out of scope by design."
    assert raw.count(old) == 1
    page.write_text(raw.replace(old, "are on the way."), encoding="utf-8", newline="\n")
    _, _, findings = _site_findings(site)
    assert any(p == "support.html" and "on the way" in s for p, s, _ in findings), findings


# ---------------------------------------------------------------------------
# s185 C29b: atlas.html is published beside the site (GitHub Pages) and its
# README pop-up describes the app, so the same paraphrase scan runs over it.
# Scanned: every HTML text block (the README pop-up, the snapshot gallery
# chrome, the HUD, the noscript fallback, the header) plus the snapshot
# gallery labels, which live in the ATLAS_SNAPSHOTS JSON. NOT scanned: the
# map's NODES descriptions. They describe the maintainer's research build
# (its dashboard coaches are real and are not shipped), and the pop-up must
# say so: _ATLAS_DISCLOSURE is that obligation, checked on the raw page, so
# deleting the disclosure fails here.
# ---------------------------------------------------------------------------

ATLAS = ROOT / "atlas.html"
_ATLAS_SNAP_LABEL = re.compile(r'\{"label":"([^"]*)","img":"data:image/')
_ATLAS_README = re.compile(r'(?s)<div id="atlas-readme"[ >].*?<div id="atlas-snaps"[ >]')
_ATLAS_DISCLOSURE = "this map shows League of Legends modules - the dashboard coaches, the screen-reading path - that the public app does not ship"


def _atlas_blocks(raw: str) -> list[str]:
    labels = _ATLAS_SNAP_LABEL.findall(raw)
    return _html_blocks(raw) + labels


def _atlas_findings(path: Path) -> tuple[int, list[tuple[str, list[str]]], list[tuple[str, list[str]]]]:
    """(sentence count, every hit, unexcused hits) over one atlas.html."""
    sents, hits = _scan(_atlas_blocks(path.read_text(encoding="utf-8")))
    return len(sents), hits, [(s, bad) for s, bad in hits if bad]


def test_atlas_paraphrase_scan_is_clean_and_covers_the_readme_popup():
    raw = ATLAS.read_text(encoding="utf-8")
    readme = _ATLAS_README.search(raw)
    assert readme, "README pop-up markup moved: the scan would silently skip it"
    assert _ATLAS_DISCLOSURE in readme.group(0), "the research-build disclosure left the README pop-up"
    labels = _ATLAS_SNAP_LABEL.findall(raw)
    assert any("League post-game review" in label for label in labels), labels
    nsent, hits, findings = _atlas_findings(ATLAS)
    assert nsent >= 80, nsent  # 104 measured 2026-12-09
    # The pop-up states the limit, so the scan is not vacuous over it.
    assert any("no live coaching" in s for s, _ in hits), hits
    assert not findings, findings
    scanned = " ".join(_norm(b) for b in _atlas_blocks(raw))
    assert "a self contained, offline map of the amberstone repository" in scanned


def _inject_atlas(tmp_path: Path, snippet: str) -> Path:
    raw = ATLAS.read_text(encoding="utf-8")
    anchor = ">Where the real docs are</h3>"
    assert raw.count(anchor) == 1, "mutation anchor missing: the injection would silently not apply"
    out = tmp_path / "atlas.html"
    out.write_text(raw.replace(anchor, anchor + "\n" + snippet), encoding="utf-8", newline="\n")
    assert snippet in out.read_text(encoding="utf-8")
    return out


@pytest.mark.parametrize(
    "snippet",
    [
        '<p style="margin:0">Real-time coaching for every League of Legends game.</p>',
        "<p>Amberstone gives real-time coaching while you play League.</p>",
        "<p>No more guessing: live coaching for every League game.</p>",
    ],
)
def test_mutation_atlas_readme_popup_live_coaching_is_flagged(tmp_path, snippet):
    _, _, findings = _atlas_findings(_inject_atlas(tmp_path, snippet))
    assert findings, "real-time coaching injected into the atlas README pop-up slipped past the scan"


def test_mutation_atlas_snapshot_label_live_coaching_is_flagged(tmp_path):
    raw = ATLAS.read_text(encoding="utf-8")
    old = '{"label":"Amberstone - League post-game review",'
    assert raw.count(old) == 1
    out = tmp_path / "atlas.html"
    new = '{"label":"Amberstone - real-time coaching in your League game",'
    out.write_text(raw.replace(old, new), encoding="utf-8", newline="\n")
    _, _, findings = _atlas_findings(out)
    assert findings, findings


def test_atlas_negative_control_post_game_wording_passes(tmp_path):
    snippet = "<p>After a League match, the app reviews your own game from your own stats.</p>"
    _, _, findings = _atlas_findings(_inject_atlas(tmp_path, snippet))
    assert not findings, findings


@pytest.mark.parametrize("name", ["row_example", "negation_elsewhere", "split_across_lines"])
def test_mutation_spec_section3_paraphrase_is_flagged(name):
    text = SPEC.read_text(encoding="utf-8")
    anchor = "## 4. External state"
    assert text.count(anchor) == 1
    prose = _ANY_TAG.sub("", html.unescape(_PARAPHRASES[name][0]))
    _, findings = _spec_findings(text.replace(anchor, prose + "\n\n" + anchor))
    assert any(h.startswith("## 3. Live-data mechanism") for h, _, _ in findings), findings
