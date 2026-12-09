"""RM-2165: the Riot Games legal disclaimer, one text on every surface.

Riot's developer policy (https://developer.riotgames.com/policies/general,
"LAST UPDATED: MAY 29, 2025", fetched 2026-12-08) says a product "must post
the following legal boilerplate to your product in a location that is readily
visible to players", and gives the text with a "[Your product]" placeholder.
docs/AMBERSTONE_PUBLIC_APP.md section 5 records it with the product name
filled in; that section is the single source this module reads.

Surfaces pinned to it (section 2a RM-2165 acceptance: the RC dashboard and
the shell carried none, the site and the rc-gep window already did):
  - the RC dashboard, web/index.html: the Settings view ABOUT card,
    `#riot-disclaimer` (the footer is one nowrap row of --hit-min height,
    so a four-line legal paragraph cannot sit in it without growing the bar
    on every view; Settings is a scrolling view of its own);
  - rc-shell: src/legal.js RIOT_DISCLAIMER (the "About Amberstone" menu item
    of src/main.js shows it) and src/starting.html `#riot-disclaimer`;
  - the public site: every `p.disclaimer` under site/;
  - the rc-gep window: renderer/app.js RIOT_DISCLAIMER.
"""
from __future__ import annotations

import html
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = ROOT / "docs" / "AMBERSTONE_PUBLIC_APP.md"
PRODUCT = "Amberstone"

# Riot's template as published (see the module docstring), placeholder kept.
RIOT_TEMPLATE = (
    "[Your product] isn't endorsed by Riot Games and doesn't reflect the views "
    "or opinions of Riot Games or anyone officially involved in producing or "
    "managing Riot Games properties. Riot Games, and all associated properties "
    "are trademarks or registered trademarks of Riot Games, Inc."
)


def _norm(text: str) -> str:
    return " ".join(html.unescape(text).split())


def _section5() -> str:
    text = SPEC.read_text(encoding="utf-8")
    m = re.search(r"^## 5\. Riot mandatory disclaimer \(verbatim\)\n(.*?)^## ", text, re.S | re.M)
    assert m, "docs/AMBERSTONE_PUBLIC_APP.md lost its section 5 heading"
    return _norm(m.group(1))


def _js_const(path: Path, name: str) -> str:
    src = path.read_text(encoding="utf-8")
    m = re.search(name + r'\s*=\s*((?:\s*"[^"\n]*"\s*\+?)+);', src)
    assert m, f"{path.relative_to(ROOT).as_posix()}: no {name} string constant"
    return _norm("".join(re.findall(r'"([^"\n]*)"', m.group(1))))


def _by_id(path: Path, elem_id: str) -> str:
    src = path.read_text(encoding="utf-8")
    m = re.search(r'<p\b[^>]*\bid="' + elem_id + r'"[^>]*>(.*?)</p>', src, re.S)
    assert m, f"{path.relative_to(ROOT).as_posix()}: no <p id=\"{elem_id}\">"
    return _norm(re.sub(r"<[^>]+>", "", m.group(1)))


def test_section5_is_riots_template_with_the_product_name() -> None:
    assert _section5() == RIOT_TEMPLATE.replace("[Your product]", PRODUCT)


def test_dashboard_settings_about_card_carries_the_text() -> None:
    page = ROOT / "web" / "index.html"
    assert _by_id(page, "riot-disclaimer") == _section5()
    src = page.read_text(encoding="utf-8")
    settings = src[src.index('<section id="view-settings"'):]
    settings = settings[: settings.index("</section>")]
    assert 'id="riot-disclaimer"' in settings, "the disclaimer must live in the Settings view"
    assert src.count('id="riot-disclaimer"') == 1


def test_shell_legal_module_carries_the_text() -> None:
    assert _js_const(ROOT / "rc-shell" / "src" / "legal.js", "RIOT_DISCLAIMER") == _section5()


def test_shell_starting_page_carries_the_text() -> None:
    assert _by_id(ROOT / "rc-shell" / "src" / "starting.html", "riot-disclaimer") == _section5()


def test_shell_menu_offers_about_with_the_legal_module() -> None:
    main = (ROOT / "rc-shell" / "src" / "main.js").read_text(encoding="utf-8")
    assert 'require("./legal")' in main
    assert 'label: "About Amberstone"' in main
    assert "dialog.showMessageBox" in main and "legal.aboutDialogOptions(" in main


def test_public_site_pages_carry_the_same_text() -> None:
    pages = sorted((ROOT / "site").glob("*.html"))
    assert len(pages) >= 8, "site/ page set shrank; re-check the RM-2155 footer"
    want = _section5()
    for page in pages:
        found = re.findall(r'<p class="disclaimer">(.*?)</p>', page.read_text(encoding="utf-8"), re.S)
        assert [_norm(f) for f in found] == [want], page.name


def test_rc_gep_window_carries_the_same_text() -> None:
    got = _js_const(ROOT / "rc-gep" / "renderer" / "app.js", "RIOT_DISCLAIMER")
    assert got == _section5()
