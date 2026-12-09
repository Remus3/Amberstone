"""s185: the Amberstone privacy page carries Overwolf's required ow-electron disclosure.

Overwolf's console notice (2026-12-08) and its ow-electron installer guide
(dev.overwolf.com, "Overwolf Electron Installer") require every Overwolf Electron
app's Privacy Policy to include this statement, with the app name substituted and
"Overwolf's privacy policy" linked to https://www.overwolf.com/legal/privacy/.
The wording is Overwolf's: this guard pins it so a later legal-page edit cannot
drop or reword it. It does not judge any other privacy or terms wording.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRIVACY = ROOT / "site" / "privacy.html"

STATEMENT = (
    'Amberstone uses services provided by Overwolf Ltd. ("Overwolf"). '
    "Any information Overwolf processes in connection with those services is governed by "
)
OVERWOLF_PRIVACY_URL = "https://www.overwolf.com/legal/privacy/"
LINK = f'<a href="{OVERWOLF_PRIVACY_URL}">Overwolf\'s privacy policy</a>.'


def _text() -> str:
    return PRIVACY.read_text(encoding="utf-8")


def test_privacy_page_exists_and_is_nonempty():
    assert PRIVACY.is_file() and len(_text()) > 1000


def test_privacy_page_carries_the_exact_overwolf_statement_and_link():
    assert STATEMENT + LINK in _text()


def test_the_disclosure_appears_exactly_once():
    assert _text().count("uses services provided by Overwolf Ltd.") == 1


def test_the_link_is_the_overwolf_privacy_url_with_straight_quotes_only():
    text = _text()
    hrefs = re.findall(r'href="(https://www\.overwolf\.com/[^"]*)"', text)
    assert hrefs == [OVERWOLF_PRIVACY_URL]
    assert all(ord(c) < 128 for c in text)
