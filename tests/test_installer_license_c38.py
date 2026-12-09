"""s185 C38 (ADR-021 D5): the installer license page text.

- rc-shell/installer/license.txt is exactly what tools/build_installer_license.py
  (target rc-shell; s185 C44 made it the one generator for both installers)
  renders from site/terms.html + site/privacy.html (drift guard);
- it is ASCII, LF only, no BOM, and names both public URLs;
- every h2 section of both pages reaches it, and the table of contents does not;
- electron-builder.yml points nsis.license at it EXPLICITLY (an auto-discovered
  license is rewritten in place with a BOM).
"""
from __future__ import annotations

import re
from pathlib import Path

from tools import build_installer_license as bil

ROOT = Path(__file__).resolve().parent.parent
SHELL = bil.TARGETS["rc-shell"]
LICENSE = ROOT / SHELL.output
BUILDER_YML = ROOT / SHELL.builder_config
LF, PRINTABLE_LO, PRINTABLE_HI = 10, 32, 126
MIN_SECTIONS = 10


def test_tracked_license_matches_the_generator() -> None:
    assert LICENSE.read_bytes() == bil.render("rc-shell", bil.default_sources(ROOT)).encode("ascii")


def test_license_is_ascii_lf_no_bom_with_both_urls() -> None:
    raw = LICENSE.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert b"\r" not in raw
    assert all(b == LF or PRINTABLE_LO <= b <= PRINTABLE_HI for b in raw)
    text = raw.decode("ascii")
    assert "https://amberstone.lol/terms.html" in text
    assert "https://amberstone.lol/privacy.html" in text


def test_every_section_of_both_pages_is_present_and_the_toc_is_not() -> None:
    text = LICENSE.read_text(encoding="ascii")
    for rel, _public in bil.SOURCES:
        html = (ROOT / rel).read_text(encoding="utf-8")
        main = html[html.index("<main"):html.index("</main>")]
        heads = re.findall(r"<h2[^>]*>([^<]+)</h2>", main)
        assert len(heads) >= MIN_SECTIONS, rel
        for h in heads:
            assert h.strip().upper() in text, (rel, h)
    assert "CONTENTS" not in text
    assert "- Acceptance of these terms" not in text, "a TOC entry leaked"


def test_links_render_with_their_absolute_target() -> None:
    site = "https://amberstone.lol/privacy.html"
    assert bil.link_suffix("privacy.html", "Privacy Policy") == f" ({site})"
    assert not bil.link_suffix("#ads", "ads")
    mail = "support@amberstone.lol"
    assert not bil.link_suffix("mailto:" + mail, mail)
    assert bil.link_suffix("https://example.org/x", "here") == " (https://example.org/x)"


def test_page_lines_skips_toc_and_keeps_blocks() -> None:
    html = (
        '<main><h1>T</h1><div class="toc"><ul><li>skip me</li></ul></div>'
        '<h2>Sec</h2><p>One <a href="terms.html">terms</a> line.</p>'
        "<ul><li>item</li></ul></main><footer><p>not me</p></footer>"
    )
    lines = bil.page_lines(html)
    joined = "\n".join(lines)
    assert "skip me" not in joined
    assert "not me" not in joined
    assert "SEC" in lines
    assert "One terms (https://amberstone.lol/terms.html) line." in lines
    assert "- item" in lines


def test_builder_points_at_the_license_explicitly() -> None:
    yml = BUILDER_YML.read_text(encoding="utf-8")
    assert SHELL.nsis_license == "installer/license.txt"
    assert (BUILDER_YML.parent / SHELL.nsis_license).resolve() == LICENSE.resolve()
    assert re.search(r"^\s+license:\s*installer/license\.txt\s*$", yml, re.MULTILINE)
    assert re.search(r"^\s+oneClick:\s*false\s*$", yml, re.MULTILINE), "license page needs it"


def test_check_mode_passes_on_the_tracked_tree() -> None:
    assert bil.main(["--check", "--target", "rc-shell"]) == 0
    assert bil.main(["--check"]) == 0  # both targets


def test_one_generator_for_both_installers() -> None:
    # s185 C44: the C42 rc-gep generator folded into this tool; no second copy.
    assert set(bil.TARGETS) == {"rc-shell", "rc-gep"}
    assert not (ROOT / "tools" / "gen_gep_installer_license.py").exists()
