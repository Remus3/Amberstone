"""The README is the public front page: it must read right to a stranger.

Operator order (chat, 2026-12-08): "github needs to be updated for outward
facing reading as well". The README was rewritten for the public Amberstone app
and its contract revised in `tools/sync-all-md.md` section 4. These guards pin
what that rewrite promised:

- the RM-2160 / RM-2169 no-live-League-coaching scan (2a RULING C) runs over the
  WHOLE README, developer half included, with no allowlist;
- the Riot disclaimer is the verbatim `docs/AMBERSTONE_PUBLIC_APP.md` section 5
  text;
- RC is loopback-only (operator order 2026-12-08, Tailscale removed), so no
  outward doc names Tailscale, a tailnet or MagicDNS;
- the outward half (above `## For developers`) carries no internal jargon and
  links the privacy policy, the terms and the security policy.

Each scan has a positive control, so an empty scan cannot pass.
"""
from __future__ import annotations

import re
from pathlib import Path

from tests.test_amberstone_no_live_league_coaching_rm2160 import _md_blocks, _scan
from tests.test_riot_disclaimer_surfaces_rm2165 import _norm as _ws_norm
from tests.test_riot_disclaimer_surfaces_rm2165 import _section5

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
OUTWARD_DOCS = (
    "README.md",
    ".github/SECURITY.md",
    ".github/CONTRIBUTING.md",
    ".github/CODE_OF_CONDUCT.md",
    ".github/PULL_REQUEST_TEMPLATE.md",
)
DEV_BOUNDARY = "\n## For developers\n"

_TAILNET = re.compile(r"(?i)tailscale|tailnet|magicdns|\.ts\.net\b")
# Internal vocabulary a stranger cannot parse: item ids, session ids, the
# ledger, the lane roster, the fleet kit and the MAIN tree.
_JARGON = re.compile(r"\bRM-\d+\b|\bs\d{3}\b|\bLEDGER\b|\blanes?\b|\bfleet\b|\bMAIN\b|\bsession \d+")


def _readme() -> str:
    return README.read_text(encoding="utf-8")


def _outward_half(text: str) -> str:
    assert DEV_BOUNDARY in text, "README lost its '## For developers' boundary"
    return text[: text.index(DEV_BOUNDARY)]


def _live_coaching_findings(text: str) -> tuple[int, list[tuple[str, list[str]]]]:
    sents, hits = _scan(_md_blocks(text))
    return len(sents), [(s, bad) for s, bad in hits if bad]


def test_readme_never_promises_live_league_coaching():
    nsent, findings = _live_coaching_findings(_readme())
    assert nsent >= 100, f"only {nsent} sentences scanned; the README parse went empty"
    assert not findings, findings


def test_live_coaching_scan_flags_a_paraphrase_and_passes_post_game_copy():
    _, bad = _live_coaching_findings(
        "Real-time advice for every League match. In-game tips tell you what to do.\n"
    )
    assert bad, "positive control: the scan must flag a live-advice paraphrase"
    _, ok = _live_coaching_findings(
        "After the match, review your own game and pick one thing to improve.\n"
    )
    assert not ok, ok


def test_readme_states_its_limits():
    _, hits = _scan(_md_blocks(_readme()))
    assert len(hits) >= 1, "the README must state the no-live-coaching limit somewhere"
    assert "No live coaching in League of Legends or Teamfight Tactics" in _readme()


def test_readme_carries_the_verbatim_riot_disclaimer():
    assert _section5() in _ws_norm(_readme())


def test_no_outward_doc_names_tailscale():
    hits = []
    for rel in OUTWARD_DOCS:
        for n, line in enumerate((ROOT / rel).read_text(encoding="utf-8").splitlines(), 1):
            if _TAILNET.search(line):
                hits.append(f"{rel}:{n}: {line.strip()[:100]}")
    assert not hits, hits
    assert _TAILNET.search("reach it over the tailnet"), "positive control"


def test_outward_half_has_no_internal_jargon():
    top = _outward_half(_readme())
    assert len(top) > 4000, "the outward half shrank to almost nothing"
    hits = sorted(set(m.group(0) for m in _JARGON.finditer(top)))
    assert not hits, f"internal jargon above '## For developers': {hits}"
    assert _JARGON.search("see RM-2160 and the s185 lane"), "positive control"


def test_outward_half_links_privacy_terms_and_security():
    top = _outward_half(_readme())
    for needle in (
        "https://amberstone.lol/privacy.html",
        "https://amberstone.lol/terms.html",
        "(./.github/SECURITY.md)",
        "127.0.0.1",
    ):
        assert needle in top, needle


def test_readme_is_ascii_and_lf():
    raw = README.read_bytes()
    assert raw.isascii() and b"\r" not in raw
