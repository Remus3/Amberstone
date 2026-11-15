"""True-audit (s144) of web/js/lib/overlay_priority.js - the overlay S0 arbiter.

right_now.js renderRightNow runs signalFromState -> selectPrimary ->
shouldPulse on every envelope and stamps data-s0-cue / data-s0-tier /
data-s0-pulse on #right-now; overlay_pulse.js glows the overlay panes off that
stamp and combat_mode.js sheds panes off the same selection. The findings:

- S144-T-1819: the combat-band test indexed a plain object literal, so an
  inherited key ("constructor", "toString", "__proto__", ...) read as a combat
  band and a low hp_pct then derived the lethal cue (priority 100, pulse) on a
  band that is not a fight.
- S144-T-1820: the exported PRIORITY / BAND_TIER tables were mutable, and
  selectPrimary read PRIORITY live, so one consumer's write re-ranked the S0
  ladder for every other consumer.
- S144-T-1821: shouldPulse fired on ANY cue change into an eligible cue, so a
  de-escalation (lethal -> urgent_headline, lethal -> choices) pulsed although
  the lower cue's predicate had held all along. The spec (RC2 overlay
  condensation spec section 5) pulses only on an into-EMERGENCY edge, an
  escalation, or a one-shot cross. tools/gated_g413_pulse_ration.py mirrors
  shouldPulse; the parity test below pins the two together.
- S144-T-1822: shouldPulse trusted the caller's sel.tier, so a sel naming an
  unknown or ambient cue with tier "emergency" pulsed, and an inherited-key
  prevCue was not read as "no previous cue".

Each test drives node on the real module (one process per test). A missing
node is a failure, not a skip: a gate that excuses itself reports green over
zero coverage.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PRIORITY_JS = ROOT / "web" / "js" / "lib" / "overlay_priority.js"
NODE = shutil.which("node")

from tools import gated_g413_pulse_ration as grader

CUES = ("lethal", "objective_steal", "urgent_headline", "choices", "spike",
        "fight", "good", "none")

# A selectPrimary input that yields each cue.
CUE_STATE = {
    "lethal": {"band": "fight", "lethal": True},
    "objective_steal": {"band": "fight", "objectiveStealNow": True},
    "urgent_headline": {"band": "urgent"},
    "choices": {"band": "fight", "hasChoices": True},
    "spike": {"band": "fight", "spikeCrossed": True},
    "fight": {"band": "fight"},
    "good": {"band": "good"},
    "none": {"band": "empty"},
}

INHERITED_KEYS = ("constructor", "toString", "__proto__", "hasOwnProperty",
                  "valueOf", "isPrototypeOf")


def _node(body: str):
    assert NODE is not None, "node is not on PATH; overlay_priority.js cannot be exercised"
    program = (
        "const m = require(" + json.dumps(PRIORITY_JS.as_posix()) + ");\n"
        "const { selectPrimary, shouldPulse, signalFromState, BAND_TIER, PRIORITY } = m;\n"
        "const out = (() => {\n" + body + "\n})();\n"
        "process.stdout.write(JSON.stringify(out));\n"
    )
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    proc = subprocess.run(
        [NODE, "-e", program],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
        creationflags=flags,
    )
    assert proc.returncode == 0, f"node rc={proc.returncode}\n{proc.stderr}"
    return json.loads(proc.stdout)


# ---- S144-T-1819: an inherited key is not a combat band ------------------------

def test_inherited_key_band_never_derives_lethal() -> None:
    got = _node(
        "const bands = " + json.dumps(list(INHERITED_KEYS)) + ";\n"
        "return bands.map((b) => {\n"
        "  const sig = signalFromState({ hp_pct: 10 }, b);\n"
        "  return [b, sig.lethal, selectPrimary(sig).cue];\n"
        "});"
    )
    for band, lethal, cue in got:
        assert lethal is False, f"band {band!r} derived lethal"
        assert cue == "none", f"band {band!r} won S0 as {cue!r}"


def test_real_combat_bands_still_derive_lethal() -> None:
    got = _node(
        "return ['fight', 'urgent', 'good', 'empty'].map("
        "(b) => signalFromState({ hp_pct: 10 }, b).lethal);"
    )
    assert got == [True, True, False, False]


# ---- S144-T-1820: the exported tables are frozen ------------------------------

def test_exported_tables_are_frozen() -> None:
    got = _node("return [Object.isFrozen(PRIORITY), Object.isFrozen(BAND_TIER)];")
    assert got == [True, True]


def test_consumer_write_cannot_rerank_the_ladder() -> None:
    got = _node(
        "try { PRIORITY.lethal = 1; } catch (_e) { /* strict-mode TypeError */ }\n"
        "try { BAND_TIER.urgent = 'ambient'; } catch (_e) { /* ditto */ }\n"
        "const sel = selectPrimary({ band: 'fight', lethal: true });\n"
        "return [sel.priority, sel.tier, BAND_TIER.urgent];"
    )
    assert got == [100, "emergency", "emergency"]


def test_returned_selection_is_a_fresh_object() -> None:
    got = _node(
        "const a = selectPrimary({ band: 'good' });\n"
        "a.priority = 999; a.cue = 'lethal';\n"
        "const b = selectPrimary({ band: 'good' });\n"
        "return [b.cue, b.priority];"
    )
    assert got == ["good", 40]


# ---- S144-T-1821: a de-escalation never pulses -------------------------------

@pytest.mark.parametrize(
    ("prev", "cue"),
    [
        ("lethal", "urgent_headline"),
        ("lethal", "objective_steal"),
        ("objective_steal", "urgent_headline"),
        ("lethal", "choices"),
        ("objective_steal", "choices"),
        ("urgent_headline", "choices"),
    ],
)
def test_deescalation_never_pulses(prev: str, cue: str) -> None:
    got = _node(
        "return shouldPulse(" + json.dumps(prev) + ", selectPrimary("
        + json.dumps(CUE_STATE[cue]) + "));"
    )
    assert got is False


@pytest.mark.parametrize(
    ("prev", "cue"),
    [
        ("none", "lethal"),
        ("fight", "lethal"),
        ("urgent_headline", "lethal"),
        ("objective_steal", "lethal"),
        ("urgent_headline", "objective_steal"),
        ("choices", "urgent_headline"),
        ("good", "urgent_headline"),
        ("fight", "choices"),
        ("spike", "choices"),
        ("none", "spike"),
        # spike_crossed is a one-tick signal: a spike cue is always a fresh
        # cross, even right after a higher cue.
        ("lethal", "spike"),
        ("choices", "spike"),
    ],
)
def test_entry_escalation_and_one_shot_still_pulse(prev: str, cue: str) -> None:
    got = _node(
        "return shouldPulse(" + json.dumps(prev) + ", selectPrimary("
        + json.dumps(CUE_STATE[cue]) + "));"
    )
    assert got is True


def test_sustained_cue_never_pulses() -> None:
    got = _node(
        "const cues = " + json.dumps(CUE_STATE) + ";\n"
        "return Object.keys(cues).map((c) => shouldPulse(c, selectPrimary(cues[c])));"
    )
    assert got == [False] * len(CUE_STATE)


def test_grader_mirror_matches_should_pulse_on_every_pair() -> None:
    prevs = [*CUES, "bogus", "constructor", ""]
    got = _node(
        "const cues = " + json.dumps(CUE_STATE) + ";\n"
        "const prevs = " + json.dumps(prevs) + ";\n"
        "const rows = [];\n"
        "for (const p of prevs) for (const c of Object.keys(cues)) {\n"
        "  rows.push([p, c, shouldPulse(p, selectPrimary(cues[c]))]);\n"
        "}\n"
        "return rows;"
    )
    assert len(got) == len(prevs) * len(CUES)
    mismatches = [(p, c, js) for p, c, js in got if grader.expected_pulse(p, c) is not js]
    assert mismatches == []


# ---- S144-T-1822: shouldPulse reads the tier from the cue ----------------------

def test_spoofed_tier_on_a_non_emergency_cue_never_pulses() -> None:
    got = _node(
        "return [\n"
        "  shouldPulse('none', { cue: 'good', tier: 'emergency', priority: 40 }),\n"
        "  shouldPulse('none', { cue: 'fight', tier: 'emergency', priority: 60 }),\n"
        "  shouldPulse('none', { cue: 'bogus', tier: 'emergency', priority: 999 }),\n"
        "  shouldPulse('none', { cue: 'constructor', tier: 'emergency' }),\n"
        "  shouldPulse('none', { cue: 'toString', tier: 'urgent' }),\n"
        "];"
    )
    assert got == [False, False, False, False, False]


def test_non_object_selection_never_pulses() -> None:
    got = _node(
        "return [null, undefined, 'lethal', 7, true, []].map("
        "(s) => shouldPulse('none', s));"
    )
    assert got == [False] * 6


def test_inherited_or_junk_prev_cue_reads_as_no_previous_cue() -> None:
    got = _node(
        "const lethal = selectPrimary({ band: 'fight', lethal: true });\n"
        "return ['constructor', '__proto__', 'toString', null, undefined, 42, {}]"
        ".map((p) => shouldPulse(p, lethal));"
    )
    assert got == [True] * 7
