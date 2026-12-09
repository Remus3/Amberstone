"""s185 C29c: the pinned-plan mockup keeps a 12px type floor, and the
home page feature heading states no tool count that can drift."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CSS = (ROOT / "site" / "style.css").read_text(encoding="utf-8")
INDEX = (ROOT / "site" / "index.html").read_text(encoding="utf-8")

NUMBER_WORDS = ("two", "three", "four", "five", "six")


def _pin_rules():
    rules = re.findall(r"(\.(?:pin|overlay-scene)[^{]*)\{([^}]*)\}", CSS)
    assert len(rules) >= 6, "pin mockup rules not found; the scan is vacuous"
    return rules


def test_every_pin_mockup_font_size_is_at_least_12px():
    sizes = []
    for selector, body in _pin_rules():
        for value in re.findall(r"font-size:\s*(\d+(?:\.\d+)?)px", body):
            sizes.append((selector.strip(), float(value)))
    assert sizes, "no px font-size found in the pin mockup rules"
    small = [(s, v) for s, v in sizes if v < 12]
    assert not small, f"pin mockup text under the 12px floor: {small}"


def test_pin_chip_and_units_override_the_smaller_global_sizes():
    selectors = {s.strip() for s, _ in _pin_rules()}
    assert ".pin .chip" in selectors
    assert ".pin .u" in selectors


def test_feature_heading_states_no_tool_count():
    m = re.search(r'<section id="features">.*?<h2>(.*?)</h2>', INDEX, re.S)
    assert m, "features section heading not found"
    heading = m.group(1).lower()
    assert not re.search(r"\d", heading)
    assert not any(re.search(rf"\b{w}\b", heading) for w in NUMBER_WORDS), heading
