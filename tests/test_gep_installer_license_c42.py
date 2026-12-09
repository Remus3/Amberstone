"""s185 C42: the rc-gep installer license page is derived from the site pages.

Overwolf requires the installer to show the Terms of Use and the Privacy
Policy for acceptance, in the approved wording of site/terms.html and
site/privacy.html. tools/build_installer_license.py (target rc-gep; s185
C44 folded the C42 generator into the C38 one) derives
rc-gep/legal/installer-license.txt from them; these tests fail when:
  - the checked-in file drifts from the generator's output (a site edit
    without a regenerate, or a hand edit of the file);
  - the file's words differ from the pages' words (checked by a second,
    independent regex extraction, not the generator's parser);
  - the file is not ASCII + LF, or rc-gep/package.json stops pointing its
    NSIS license at it.
"""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOL = REPO_ROOT / "tools" / "build_installer_license.py"
LICENSE = REPO_ROOT / "rc-gep" / "legal" / "installer-license.txt"
PKG = REPO_ROOT / "rc-gep" / "package.json"
PAGES = (REPO_ROOT / "site" / "terms.html", REPO_ROOT / "site" / "privacy.html")
REGEN = "run python tools/build_installer_license.py --target rc-gep"


def _load_tool():
    spec = importlib.util.spec_from_file_location("build_installer_license", TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def tool():
    return _load_tool()


# --- independent word extraction (regex, not html.parser) -------------------


def _page_words(page_html: str) -> list[str]:
    m = re.search(r"<main\b[^>]*>(.*?)</main>", page_html, re.S)
    assert m, "no <main> in page"
    body = m.group(1)
    # Drop the in-page contents list: one <div class="toc"> holding no div.
    body, n = re.subn(r'<div class="toc"[^>]*>.*?</div>', " ", body, flags=re.S)
    assert n == 1, f"expected one toc block, found {n}"
    body = re.sub(r"<[^>]+>", " ", body)
    return body.split()


def _license_words(text: str) -> list[str]:
    text = text.replace("\r", "")
    # Remove the generator's own formatting: page rules, heading underlines,
    # list bullets and the (url) after an absolute link.
    text = re.sub(r"^[=\-]{3,}$", " ", text, flags=re.M)
    text = re.sub(r"^\s*- ", " ", text, flags=re.M)
    text = re.sub(r" \(https?://[^)\s]+\)", "", text)
    return text.split()


def _strip_punct_gap(words: list[str]) -> list[str]:
    # The regex strip leaves "Policy</a>." as "Policy ." ; rejoin a lone
    # punctuation token onto the word before it so both sides compare equal.
    out: list[str] = []
    for w in words:
        if out and re.fullmatch(r"[.,;:)]+", w):
            out[-1] += w
        else:
            out.append(w)
    return out


# --- tests ------------------------------------------------------------------


def test_checked_in_license_matches_generator(tool):
    assert tool.TARGETS["rc-gep"].output == LICENSE.relative_to(REPO_ROOT).as_posix()
    assert LICENSE.exists(), REGEN
    assert LICENSE.read_bytes() == tool.render("rc-gep").encode("ascii"), (
        "rc-gep/legal/installer-license.txt drifted from site/terms.html + "
        "site/privacy.html: " + REGEN
    )


def test_check_mode_reports_up_to_date(tool):
    assert tool.main(["--check", "--target", "rc-gep"]) == 0


def test_license_words_equal_site_words():
    text = LICENSE.read_text(encoding="ascii")
    want: list[str] = []
    for page in PAGES:
        want += _page_words(page.read_text(encoding="utf-8"))
    have = _license_words(text)
    assert _strip_punct_gap(have) == _strip_punct_gap(want)
    # Anchor: an empty extraction would compare equal too.
    assert len(want) > 1000
    for phrase in ("Terms of Service and End-User License Agreement", "Privacy Policy", "Overwolf's privacy policy"):
        assert phrase in text


def test_word_check_catches_a_changed_word():
    # Positive control for the independent check: one changed word fails it.
    text = LICENSE.read_text(encoding="ascii")
    want: list[str] = []
    for page in PAGES:
        want += _page_words(page.read_text(encoding="utf-8"))
    mutated = text.replace("non-exclusive", "exclusive", 1)
    assert mutated != text
    assert _strip_punct_gap(_license_words(mutated)) != _strip_punct_gap(want)


def test_generator_follows_a_site_edit(tool, tmp_path):
    # A changed sentence in a page changes the output: drift is detectable.
    src = PAGES[0].read_text(encoding="utf-8")
    edited = tmp_path / "terms.html"
    edited.write_bytes(src.replace("non-transferable", "transferable", 1).encode("utf-8"))
    assert tool.render("rc-gep", (edited, PAGES[1])) != tool.render("rc-gep")


def test_both_pages_present_in_order():
    text = LICENSE.read_text(encoding="ascii")
    terms = text.index("Terms of Service and End-User License Agreement\n=")
    privacy = text.index("Privacy Policy\n=")
    assert terms < privacy
    # Page chrome and the contents list stay out.
    assert "Skip to main content" not in text
    assert "Get Amberstone" not in text
    assert "Contents" not in text.split("\n")


def test_license_is_ascii_lf():
    raw = LICENSE.read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    assert raw.endswith(b"\n") and not raw.endswith(b"\n\n")


def test_package_json_nsis_license_points_at_the_file(tool):
    build = json.loads(PKG.read_text(encoding="utf-8"))["build"]
    lic = build["nsis"]["license"]
    assert lic == tool.TARGETS["rc-gep"].nsis_license
    assert tool.TARGETS["rc-gep"].builder_config == PKG.relative_to(REPO_ROOT).as_posix()
    assert lic.endswith(".txt")
    assert (PKG.parent / lic).resolve() == LICENSE.resolve()
    # The license is an installer resource, never shipped inside the app.
    files = build["files"]
    assert not any(f.startswith("legal") for f in files if not f.startswith("!"))
    # Not a oneClick installer: the assisted installer shows the license page.
    assert build["nsis"]["oneClick"] is False
