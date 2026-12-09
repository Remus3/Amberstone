"""s185: the Terms and Privacy pages are operator-approved final text, not drafts.

Operator approval (chat, 2026-12-08): "final Terms and Privacy text approved;".
This guard pins only that neither legal page carries a DRAFT banner, draft
wording in its title or description, or a noindex tag. It does not judge any
legal wording.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PAGES = [ROOT / "site" / "privacy.html", ROOT / "site" / "terms.html"]


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_legal_page_is_not_marked_draft(page):
    text = page.read_text(encoding="utf-8")
    assert len(text) > 1000
    assert 'class="banner"' not in text
    assert not re.search(r"\bdraft\b", text, re.IGNORECASE)


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_legal_page_is_indexable(page):
    text = page.read_text(encoding="utf-8")
    assert not re.search(r"noindex", text, re.IGNORECASE)


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_legal_page_carries_the_approval_date(page):
    text = page.read_text(encoding="utf-8")
    assert "Last updated: 2026-12-08." in text
