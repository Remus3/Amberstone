"""S144-U-883: the ARAM Active Match mock never coaches a Summoner's Rift objective.

The ?ui_mock=1&mode=aram Active Match fixture (web/data/ui_mock/active_match_aram.json)
carried coach.objective "First Mountain Soul team wins - track at 14:30", painted
on the CALL pane as the OBJECTIVE line. Howling Abyss has no dragons, so no soul,
no drake, no Baron and no Herald: no ARAM coach can say it, and a fixture that
does is the "impossible value" the lane doc forbids (it shows a line the real
page never shows). The objective is now one of the lines the deterministic ARAM
coach itself emits (core/aram_deterministic_coach.py _safe_objective), so the
value is rooted in the producer.

Pinned here:
- every ARAM-mode mock (the web/data/ui_mock fixtures whose mode is aram, the
  Mayhem one included, and the snapshot fixtures tests/snapshot_panels/fixtures/
  aram*.json) carries no SR objective term in any coach string; the scan is
  anchored (both web mocks and both snapshot fixtures are read) and a positive
  control reads the SR mock's own objective as an SR term;
- the ARAM mock's objective is one of the deterministic coach's objective lines;
- rendered headless at the 1920x1080 baseline, the ARAM and Mayhem Active Match
  CALL panes paint an OBJECTIVE line and no SR objective term anywhere in it.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
UI_MOCK = ROOT / "web" / "data" / "ui_mock"
SNAP_FIXTURES = Path(__file__).parent / "fixtures"

# SR-only objectives. "souls" alone is not one (Senna's passive collects Mist
# souls), so a soul only counts with an elemental / dragon name in front of it.
# Word boundaries keep item names such as Riftmaker out.
SR_OBJECTIVE = re.compile(
    r"\b(?:mountain|ocean|infernal|cloud|hextech|chemtech|elder|dragon)\s+soul\b"
    r"|\b(?:drakes?|dragons?|baron|herald|void\s+grubs|grubs|atakhan|elder)\b"
    r"|\bsummoner'?s\s+rift\b",
    re.IGNORECASE,
)


def _coach_strings(obj, path="coach"):
    """Every string inside a coach block, as (json path, text)."""
    if isinstance(obj, dict):
        for key, val in obj.items():
            yield from _coach_strings(val, f"{path}.{key}")
    elif isinstance(obj, list):
        for i, val in enumerate(obj):
            yield from _coach_strings(val, f"{path}[{i}]")
    elif isinstance(obj, str):
        yield path, obj


def _aram_mocks() -> list[Path]:
    found = []
    for path in sorted(UI_MOCK.glob("active_match_*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("mode") == "aram":
            found.append(path)
    found.extend(sorted(SNAP_FIXTURES.glob("aram*.json")))
    return found


def _coach_of(path: Path):
    data = json.loads(path.read_text(encoding="utf-8"))
    return data.get("coach")


def test_the_scan_reads_every_aram_mock():
    names = {p.name for p in _aram_mocks()}
    for expected in (
        "active_match_aram.json",
        "active_match_aram_mayhem.json",
        "aram.json",
        "aram_served.json",
    ):
        assert expected in names, f"{expected} not scanned; scanned {sorted(names)}"
    for path in _aram_mocks():
        assert isinstance(_coach_of(path), dict), f"{path.name} has no coach block"


def test_positive_control_the_sr_mock_objective_is_an_sr_term():
    objective = _coach_of(UI_MOCK / "active_match_sr.json")["objective"]
    assert SR_OBJECTIVE.search(objective), objective
    assert SR_OBJECTIVE.search("First Mountain Soul team wins - track at 14:30")
    # Not SR terms: Senna's souls and an item name.
    assert not SR_OBJECTIVE.search("Stay back and farm souls - poke with Q")
    assert not SR_OBJECTIVE.search("Riftmaker spike - all in")


@pytest.mark.parametrize("path", _aram_mocks(), ids=lambda p: p.name)
def test_no_aram_mock_coaches_an_sr_objective(path):
    hits = [f"{where}: {text!r}" for where, text in _coach_strings(_coach_of(path)) if SR_OBJECTIVE.search(text)]
    assert not hits, f"{path.name} coaches an SR objective: {hits}"


def test_the_aram_mock_objective_is_a_deterministic_coach_line():
    from core import aram_deterministic_coach as adc

    lines = {adc._safe_objective(my, en) for my in (None, 0, 20, 100) for en in (None, 0, 20, 100)}
    lines.discard("")
    assert len(lines) == 6, sorted(lines)
    objective = _coach_of(UI_MOCK / "active_match_aram.json")["objective"]
    assert objective in lines, f"{objective!r} not one of {sorted(lines)}"


def _call_pane(pw_browser, mock_server, mode):
    from tests.snapshot_panels.conftest import _WS_STUB

    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport={"width": 1920, "height": 1080})
    try:
        page = ctx.new_page()
        page.add_init_script(_WS_STUB)
        page.goto(
            mock_server.url + f"/?ui_mock=1&mode={mode}#active-match",
            wait_until="domcontentloaded",
            timeout=15_000,
        )
        page.wait_for_function(
            "document.querySelector('#am-sub') && document.querySelector('#am-sub').dataset.amState === 'live'",
            timeout=10_000,
        )
        return page.evaluate(
            "() => { const b = document.querySelector('#am-call-body'); return b ? b.innerText : null; }"
        )
    finally:
        ctx.close()


@pytest.mark.parametrize("mode", ["aram", "mayhem"])
def test_rendered_call_pane_names_no_sr_objective(mode, mock_server, pw_browser):
    text = _call_pane(pw_browser, mock_server, mode)
    assert text, f"CALL pane empty (mode={mode})"
    assert "OBJECTIVE" in text.upper(), f"no OBJECTIVE line (mode={mode}): {text!r}"
    match = SR_OBJECTIVE.search(text)
    assert match is None, f"mode={mode} CALL pane says {match.group(0)!r}: {text!r}"
