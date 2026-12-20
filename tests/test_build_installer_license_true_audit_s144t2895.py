"""True-audit pass on tools/build_installer_license.py (S144-T-2895..2899).

Each test pins one weakness the first audit found; the tracked outputs stay
byte-identical (tests/test_installer_license_c38.py and
tests/test_gep_installer_license_c42.py hold that drift guard).

- S144-T-2895: rc-shell rendered an installer license with NO Terms / Privacy
  text when a page lost its <main> (only the header and "Published at" lines),
  where rc-gep already refused.
- S144-T-2896: the parser dropped legal text silently - a block still open at
  </main> or end of input (HTML5 lets <p> and <li> omit their end tags), an <a>
  still open when its block ended (its text vanished and the next block's text
  was swallowed into it), and text sitting outside any block.
- S144-T-2897: rc-shell ignored <br>, running the words either side together.
- S144-T-2898: rc-shell's link_suffix put the site base in front of a
  root-relative ("/x" -> "...lol//x"), protocol-relative ("//host/x") or
  other-scheme ("tel:") href.
- S144-T-2899: a render error was a traceback with exit 1 - the same code
  --check uses for "stale" - and --target all wrote rc-shell before an rc-gep
  failure, leaving the two installer licenses out of step.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import build_installer_license as bil

ROOT = Path(__file__).resolve().parent.parent
GOOD = "<main><h1>Title</h1><p>Body text.</p></main>"


def _pages(tmp_path: Path, terms: str, privacy: str = GOOD) -> tuple[Path, Path]:
    site = tmp_path / "site"
    site.mkdir(parents=True, exist_ok=True)
    t, p = site / "terms.html", site / "privacy.html"
    t.write_bytes(terms.encode("utf-8"))
    p.write_bytes(privacy.encode("utf-8"))
    return t, p


# --- S144-T-2895 -------------------------------------------------------------


@pytest.mark.parametrize("page", ["<html><body><p>no main here</p></body></html>", "<main> </main>", ""])
def test_shell_refuses_a_page_with_no_legal_text(tmp_path: Path, page: str) -> None:
    with pytest.raises(ValueError, match="no <main> text"):
        bil.render_shell(_pages(tmp_path, page))


def test_shell_still_renders_good_pages(tmp_path: Path) -> None:
    text = bil.render_shell(_pages(tmp_path, GOOD))
    assert "TITLE" in text
    assert "Body text." in text


# --- S144-T-2896 -------------------------------------------------------------


def test_block_open_at_main_end_is_kept_and_flagged() -> None:
    parser = bil.parse_page("<main><h1>T</h1><p>last words</main>")
    assert ("p", [("text", "last words")]) in parser.blocks
    assert any("unclosed <p>" in p for p in parser.problems)


def test_block_open_at_end_of_input_is_kept_and_flagged() -> None:
    parser = bil.parse_page("<main><h1>T</h1><p>trailing words")
    assert ("p", [("text", "trailing words")]) in parser.blocks
    assert any("unclosed" in p for p in parser.problems)


def test_shell_keeps_text_of_an_unclosed_last_paragraph() -> None:
    lines = bil.page_lines("<main><h1>T</h1><p>final clause</main>")
    assert "final clause" in lines


def test_link_open_at_block_end_keeps_its_text_and_does_not_leak() -> None:
    parser = bil.parse_page('<main><p>see <a href="terms.html">the terms</p><p>next block</p></main>')
    first, second = parser.blocks[0], parser.blocks[1]
    assert ("link", "terms.html", "the terms") in first[1]
    assert second == ("p", [("text", "next block")])
    assert any("unclosed <a>" in p for p in parser.problems)


def test_link_opened_inside_an_open_link_keeps_both_texts() -> None:
    parser = bil.parse_page('<main><p><a href="a.html">first<a href="b.html">second</a></p></main>')
    segs = parser.blocks[0][1]
    assert ("link", "a.html", "first") in segs
    assert ("link", "b.html", "second") in segs
    assert any("before another <a>" in p for p in parser.problems)


def test_gep_refuses_an_unclosed_link() -> None:
    with pytest.raises(ValueError, match="unclosed <a>"):
        bil.page_blocks('<main><p>see <a href="terms.html">the terms</p></main>')


def test_text_outside_any_block_is_an_error_for_both_renderers(tmp_path: Path) -> None:
    page = "<main><h1>T</h1>You waive every claim.<p>Body.</p></main>"
    parser = bil.parse_page(page)
    assert any("text outside a block" in p for p in parser.problems)
    with pytest.raises(ValueError, match="text outside a block"):
        bil.render_shell(_pages(tmp_path, page))
    with pytest.raises(ValueError, match="text outside a block"):
        bil.page_blocks(page)


def test_whitespace_between_blocks_is_not_a_problem() -> None:
    parser = bil.parse_page("<main>\n  <h1>T</h1>\n  <p>Body.</p>\n</main>")
    assert parser.problems == []


def test_tracked_pages_parse_without_problems() -> None:
    for src in bil.default_sources(ROOT):
        assert bil.parse_page(src.read_text(encoding="utf-8")).problems == [], src.name


# --- S144-T-2897 -------------------------------------------------------------


def test_shell_br_separates_words() -> None:
    lines = bil.page_lines("<main><p>line one<br>line two</p></main>")
    assert "line one line two" in lines


# --- S144-T-2898 -------------------------------------------------------------


def test_link_suffix_root_relative_has_one_slash() -> None:
    assert bil.link_suffix("/faq.html", "FAQ") == " (https://amberstone.lol/faq.html)"


def test_link_suffix_protocol_relative_keeps_its_host() -> None:
    assert bil.link_suffix("//example.org/x", "here") == " (https://example.org/x)"


def test_link_suffix_other_scheme_is_not_site_prefixed() -> None:
    assert bil.link_suffix("tel:+15550100", "call") == " (tel:+15550100)"


def test_link_suffix_absolute_link_keeps_its_fragment() -> None:
    assert bil.link_suffix("https://example.org/x#part", "here") == " (https://example.org/x#part)"
    assert bil.link_suffix("tel:+15550100#ext", "call") == " (tel:+15550100#ext)"


def test_link_suffix_existing_contract_holds() -> None:
    assert bil.link_suffix("support.html#privacy", "support") == " (https://amberstone.lol/support.html)"
    assert bil.link_suffix("privacy.html", "Privacy Policy") == " (https://amberstone.lol/privacy.html)"
    assert not bil.link_suffix("#ads", "ads")
    assert not bil.link_suffix("mailto:a@example.org", "a@example.org")
    assert bil.link_suffix("mailto:a@example.org", "mail us") == " (a@example.org)"


# --- S144-T-2899 -------------------------------------------------------------


def _fake_repo(tmp_path: Path, terms: str) -> Path:
    _pages(tmp_path, terms)
    return tmp_path


def test_check_with_a_render_error_is_exit_2_one_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(bil, "_PROJECT_ROOT", _fake_repo(tmp_path, "<main><p>caf\u00e9</p></main>"))
    assert bil.main(["--check"]) == 2
    err = capsys.readouterr().err
    assert err.count("\n") == 1
    assert "Traceback" not in err


def test_missing_source_page_is_exit_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(bil, "_PROJECT_ROOT", tmp_path)
    assert bil.main(["--check"]) == 2
    assert bil.main([]) == 2
    assert capsys.readouterr().err.strip()
    assert not (tmp_path / "rc-shell").exists()


def test_all_targets_render_before_any_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    # rc-shell tolerates an unknown tag, rc-gep refuses it: nothing may be written.
    monkeypatch.setattr(bil, "_PROJECT_ROOT", _fake_repo(tmp_path, "<main><h1>T</h1><table></table><p>x</p></main>"))
    assert bil.main([]) == 2
    assert not (tmp_path / bil.TARGETS["rc-shell"].output).exists()
    assert not (tmp_path / bil.TARGETS["rc-gep"].output).exists()


def test_write_mode_writes_both_then_reports_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(bil, "_PROJECT_ROOT", _fake_repo(tmp_path, GOOD))
    assert bil.main([]) == 0
    for target in bil.TARGETS.values():
        assert (tmp_path / target.output).is_file()
    assert capsys.readouterr().out.count("written") == 2
    assert bil.main([]) == 0
    assert capsys.readouterr().out.count("unchanged") == 2
    assert bil.main(["--check"]) == 0


def test_check_stale_is_still_exit_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(bil, "_PROJECT_ROOT", _fake_repo(tmp_path, GOOD))
    assert bil.main(["--check"]) == 1  # outputs absent = stale, not an error
