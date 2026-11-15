"""s144 true-audit of tools/lane_doc_sections.py (S144-T-1722..1728).

The tool's contract (its docstring): every section stays reachable, a section
added to a doc is read rather than lost, and a named section missing from a doc
exits 2 so the worker reads the whole doc. Each test below is a way a doc edit
used to LOSE text silently, or a way the tool failed outside its exit-2 contract.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import lane_doc_sections as lds  # noqa: E402

LANE = "ds"


def _sections(*extra: str, skip: tuple[str, ...] = ()) -> str:
    nums = [n for n in list(lds.MAP[LANE]["must"]) + list(lds.MAP[LANE]["on_demand"])
            if n not in skip]
    return "".join(f"### {n}. Title {n}\nbody {n}\n" for n in nums) + "".join(extra)


def _doc(tmp_path: Path, text: str | bytes) -> Path:
    doc = tmp_path / "tools" / f"headless-{LANE}.md"
    doc.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(text, bytes):
        doc.write_bytes(text)
    else:
        doc.write_bytes(text.encode("utf-8"))
    return doc


# S144-T-1722: a repeated section number overwrote the earlier section.
def test_duplicate_section_number_refuses_instead_of_dropping_one(tmp_path):
    _doc(tmp_path, _sections("### 4. Second four\nlost floor text\n"))
    with pytest.raises(lds.MapError, match="duplicate"):
        lds.must_read(LANE, root=tmp_path)
    with pytest.raises(lds.MapError, match="duplicate"):
        lds.one_section(LANE, "4", root=tmp_path)


# S144-T-1723: "### 4.1 Detail" was read as a second section 4.
def test_dotted_subsection_heading_stays_inside_its_parent(tmp_path):
    text = _sections().replace("body 4\n", "body 4\n### 4.1 Detail\nsub floor text\n")
    _doc(tmp_path, text)
    _pre, sections = lds.split_doc(text)
    assert "sub floor text" in sections["4"]
    assert "body 4" in sections["4"]
    assert "sub floor text" in lds.must_read(LANE, root=tmp_path)


# S144-T-1724: a numbered heading quoted inside a code fence split the doc.
def test_heading_inside_a_code_fence_is_not_a_section(tmp_path):
    fenced = "body 1\n```\n### 9. quoted example\n```\nafter the fence floor text\n"
    text = _sections().replace("body 1\n", fenced)
    _doc(tmp_path, text)
    _pre, sections = lds.split_doc(text)
    assert "after the fence floor text" in sections["1"]
    assert sections["9"].startswith("### 9. Title 9")
    out = lds.must_read(LANE, root=tmp_path)
    assert "after the fence floor text" in out
    assert "body 9" not in out


def test_tilde_fence_and_longer_backtick_fence_are_honoured(tmp_path):
    fenced = ("body 1\n~~~\n### 9. a\n~~~\n````\n```\n### 9. b\n````\n"
              "tail floor text\n")
    text = _sections().replace("body 1\n", fenced)
    _pre, sections = lds.split_doc(text)
    assert "tail floor text" in sections["1"]
    assert "body 9" in sections["9"]


def test_unclosed_fence_hides_later_sections_and_fails_closed(tmp_path):
    text = _sections().replace("body 2\n", "body 2\n```\nnever closed\n")
    _doc(tmp_path, text)
    with pytest.raises(lds.MapError):
        lds.must_read(LANE, root=tmp_path)


# S144-T-1725: prose glued to a banner (no blank line) was dropped with it.
def test_prose_glued_to_a_banner_is_kept():
    pre = ("> **SUBAGENT-FIRST (a).** one\n> 1. two\nYou are lane 6, mandate text.\n\n"
           "> **RACE GUARDS (c).** four\n")
    out = lds.strip_preamble(pre)
    assert "mandate text" in out
    assert "SUBAGENT-FIRST" not in out and "RACE GUARDS" not in out and "> 1. two" not in out


# S144-T-1726: a BOM or an empty frontmatter defeated the frontmatter strip.
def test_bom_frontmatter_is_stripped(tmp_path):
    body = "---\ndescription: x\n---\n\nYou are lane 6.\n\n" + _sections()
    _doc(tmp_path, b"\xef\xbb\xbf" + body.encode("utf-8"))
    out = lds.must_read(LANE, root=tmp_path)
    assert "description" not in out
    assert "You are lane 6." in out
    assert chr(0xFEFF) not in out


def test_bom_before_a_first_line_heading_does_not_hide_section_one(tmp_path):
    _doc(tmp_path, b"\xef\xbb\xbf" + _sections().encode("utf-8"))
    assert lds.one_section(LANE, "1", root=tmp_path) == "### 1. Title 1\nbody 1\n"
    assert "body 1" in lds.must_read(LANE, root=tmp_path)


def test_strip_preamble_ignores_a_bom_on_a_string():
    out = lds.strip_preamble("\ufeff---\ndescription: x\n---\n\nYou are lane 6.\n")
    assert out == "You are lane 6.\n"


def test_empty_frontmatter_keeps_the_mandate():
    pre = "---\n---\n\nYou are lane 6.\n\n---\n\nmore preamble\n"
    out = lds.strip_preamble(pre)
    assert "You are lane 6." in out and "more preamble" in out


# S144-T-1727: an unreadable doc was a traceback (exit 1), not the exit-2 refusal.
def test_non_utf8_doc_is_a_map_error_and_cli_exits_2(tmp_path, monkeypatch, capsys):
    _doc(tmp_path, _sections().encode("utf-8") + b"\xff\xfe bad\n")
    with pytest.raises(lds.MapError, match="unreadable"):
        lds.must_read(LANE, root=tmp_path)
    with pytest.raises(lds.MapError, match="unreadable"):
        lds.one_section(LANE, "1", root=tmp_path)
    monkeypatch.setattr(lds, "ROOT", tmp_path)
    assert lds.main([LANE]) == 2
    assert "whole lane doc" in capsys.readouterr().err


def test_cli_reads_the_module_root_at_call_time(tmp_path, monkeypatch, capsys):
    _doc(tmp_path, _sections())
    monkeypatch.setattr(lds, "ROOT", tmp_path)
    assert lds.main([LANE, "--section", "4"]) == 0
    assert capsys.readouterr().out == "### 4. Title 4\nbody 4\n"


# S144-T-1728: an empty --section printed the whole pre-flight read with exit 0,
# and an unmapped lane reached a path built from the raw name.
def test_empty_section_argument_refuses(tmp_path, monkeypatch, capsys):
    _doc(tmp_path, _sections())
    monkeypatch.setattr(lds, "ROOT", tmp_path)
    assert lds.main([LANE, "--section", ""]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "whole lane doc" in captured.err


@pytest.mark.parametrize("lane", ["../../etc", "upgrade", "", "ds/../ds"])
def test_unmapped_lane_is_a_map_error_not_a_path(tmp_path, lane):
    with pytest.raises(lds.MapError, match="no section map"):
        lds.doc_path(lane, tmp_path)
    with pytest.raises(lds.MapError, match="no section map"):
        lds.one_section(lane, "1", root=tmp_path)
    with pytest.raises(lds.MapError, match="no section map"):
        lds.must_read(lane, root=tmp_path)


def test_real_docs_unchanged_by_the_hardening():
    """Every real lane doc still splits into exactly its mapped sections."""
    for lane in sorted(lds.MAP):
        text = lds.doc_path(lane).read_text(encoding="utf-8")
        _pre, sections = lds.split_doc(text)
        known = set(lds.MAP[lane]["must"]) | set(lds.MAP[lane]["on_demand"])
        assert set(sections) == known, lane
        assert sum(len(b) for b in sections.values()) > 1000, lane
