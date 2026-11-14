"""S144-R-48 - the live model prompts carry 7-bit ASCII only.

Four sites build three live model inputs, and each sent non-ASCII glyphs
(box-drawing banners, em dashes, arrows, bullets, comparison signs) to the
model through string escapes:

* ``SR_SYSTEM_PROMPT`` (coach_integration/_sr_prompt.py), the system prompt
  of CoachIntegration;
* ``_build_user_prompt`` (same file), whose walk-time string reaches the
  Objectives line of the SR user prompt;
* ``composition_advisor.comp_context_str``, whose lines reach the SR user
  prompt's COMPOSITION ANALYSIS block unchanged (prompt_sanitize keeps them);
* ``_EXTRACT_PROMPT`` (tft/tft_vision_reader.py), the TFT vision prompt.

Same-root sibling in the same file: ``ARAM_SYSTEM_PROMPT`` (no live reader
today, kept for legacy paths) carried the same banners and dashes.

The map follows RM-262: U+2550 runs to ``===``, U+2014 to `` - ``, U+2192 to
``->``, U+2022 bullets to ``- ``, U+2265 / U+2264 to ``>=`` / ``<=`` and
U+2717 to ``x``, keeping every section name and line break.

The walk reads string CONSTANTS in the AST, so a source file that spells a
glyph as a ``\\u`` escape (pure-ASCII bytes) is still caught.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

SITES = [
    ("coach_integration/_sr_prompt.py", "SR_SYSTEM_PROMPT"),
    ("coach_integration/_sr_prompt.py", "ARAM_SYSTEM_PROMPT"),
    ("coach_integration/_sr_prompt.py", "_build_user_prompt"),
    ("composition_advisor.py", "comp_context_str"),
    ("tft/tft_vision_reader.py", "_EXTRACT_PROMPT"),
]


def _top_level_node(rel: str, name: str) -> ast.AST:
    tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name == name:
                return node
        elif isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id == name:
                    return node
    raise AssertionError(f"{rel}: top-level {name} not found")


def _non_ascii(node: ast.AST) -> list[str]:
    out = []
    for sub in ast.walk(node):
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            out.extend(f"U+{ord(ch):04X}" for ch in sub.value if ord(ch) > 127)
    return out


def _string_count(node: ast.AST) -> int:
    return sum(
        1 for sub in ast.walk(node)
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str)
    )


@pytest.mark.parametrize(("rel", "name"), SITES)
def test_prompt_site_strings_are_ascii(rel: str, name: str) -> None:
    node = _top_level_node(rel, name)
    # Anchor: an empty walk would pass vacuously.
    assert _string_count(node) > 0, f"{rel}:{name} holds no string constant"
    bad = _non_ascii(node)
    assert not bad, f"{rel}:{name} sends {len(bad)} non-ASCII code points: {sorted(set(bad))}"


def test_walker_catches_an_escaped_glyph() -> None:
    """Positive control: a \\u escape in ASCII source is a non-ASCII constant."""
    src = 'X = "a \\u2550\\u2550 b \\u2014 c"\n'
    assert src.isascii()
    node = ast.parse(src).body[0]
    assert _non_ascii(node) == ["U+2550", "U+2550", "U+2014"]


def test_sr_system_prompt_keeps_its_sections() -> None:
    from coach_integration._sr_prompt import SR_SYSTEM_PROMPT

    for header in (
        "=== ABSOLUTE PRIORITY ORDER ===",
        "=== LANE TRADE RULES ===",
        "=== WAVE -> OBJECTIVE ===",
        "=== GANK THREAT & POSITIONING ===",
        "=== JUNGLE CAMPS ON PATH ===",
        "=== WARD TIMING (PRIORITY ORDER) ===",
        "=== BASE TIMING ===",
        "=== ENDING / SIDE WAVES ===",
    ):
        assert header in SR_SYSTEM_PROMPT, header
    assert "1. HP floor - never fight below 35%" in SR_SYSTEM_PROMPT
    assert "- 3+ enemies dead 45s+ -> force EVERYTHING: wave->camps->objective->structure" in SR_SYSTEM_PROMPT
    assert "you have >=2 of:" in SR_SYSTEM_PROMPT
    assert "take if <=20s off path" in SR_SYSTEM_PROMPT
    assert "\nOUTPUT FORMAT - follow exactly" in SR_SYSTEM_PROMPT
    assert "\nChoices: <REQUIRED" in SR_SYSTEM_PROMPT


def test_aram_system_prompt_keeps_its_sections() -> None:
    from coach_integration._sr_prompt import ARAM_SYSTEM_PROMPT

    for header in (
        "=== ARAM PRIORITY ORDER ===",
        "=== TRADE PHASES ===",
        "=== ARAM OBJECTIVE TIMING ===",
        "=== ABILITY PRIORITY ===",
        "=== ITEM / FOUNTAIN TIMING ===",
    ):
        assert header in ARAM_SYSTEM_PROMPT, header
    assert "1. HP - never go below 30% in poke phase" in ARAM_SYSTEM_PROMPT


def test_tft_extract_prompt_keeps_its_sections() -> None:
    from tft.tft_vision_reader import _EXTRACT_PROMPT

    for header in (
        "=== READ IN THIS ORDER ===",
        "=== CRITICAL RULES ===",
        "=== OUTPUT FORMAT ===",
    ):
        assert header in _EXTRACT_PROMPT, header
