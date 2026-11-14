"""S144-P-972 - the roster, surface and deferral claims in ADR-007 are pinned against the tree.

``docs/adr/README.md`` sends every session to the ADRs before it re-litigates a choice. Read against the tree
(2026-11-14), ADR-007 (event-driven coaching pivot) said or implied five things that are no longer true:

  * "Five detectors shipped" with ``kill_diff_objective`` among them and wave-freeze / augment-fit / end-game
    triggers planned. The registry holds six, ``kill_diff_objective`` is a context key and not a detector, and the
    three planned triggers were never built.
  * ``#trigger-pill`` as the glanceable heartbeat surface. The pill was deleted with the header's second row; only
    the backend (``DecisionLoop.heartbeat``, ``read_heartbeat``, ``/api/decisions/heartbeat``) stayed.
  * The postmortem pipeline as "deferred to s170+". ``scripts/postmortem_analyze.py`` and
    ``core/death_patterns_loader.py`` exist and four coach prompts read the loader.
  * The mode coaches trimmed in favour of the detector. They still run their ``_DEBOUNCE_S`` narration loops.
  * ``tools/keybind_listener.py`` as part of the ship. It is optional and unscheduled.

Pinned here, every fact read from the tree and never from the record: the dated Update exists and names this
test; the registry set; the rate caps; the absent web surface and the kept backend; the postmortem files and the
four prompt consumers; the debounce constants; the listener's optional status.

Not pinned (named so a gap is not read as covered): ADR-007's token-spend arithmetic and its detector thresholds.
"""
from __future__ import annotations

import re
import subprocess

from tests._repo_walk import REPO_ROOT

_ADR = "docs/adr/ADR-007-event-coach-pivot.md"
_REGISTRY = {
    "detect_objective_contest_with_missing",
    "detect_low_hp_backable",
    "detect_lane_roam_window",
    "detect_postfight_objective",
    "detect_jungler_gank_likely",
    "detect_throwing_lead",
}
_NEVER_BUILT = ("wave_freeze", "augment_fit", "end_game", "kill_diff_objective")
_PROMPT_CONSUMERS = (
    "coach_integration/_sr_prompt.py",
    "coaches/aram_coach.py",
    "coaches/arena_coach.py",
    "coaches/brawl_coach.py",
)
_DEBOUNCE = {"coaches/aram_coach.py": "12.0", "coaches/arena_coach.py": "8.0", "coaches/brawl_coach.py": "7.0"}


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _update(text: str) -> str:
    m = re.search(r"^## Update 2026-11-14", text, re.M)
    return text[m.start():] if m else ""


def _tracked() -> list[str]:
    out = subprocess.run(["git", "ls-files"], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
    return out.stdout.splitlines()


def test_adr_carries_the_dated_update_and_keeps_the_original():
    text = _read(_ADR)
    upd = _update(text)
    assert upd, "ADR-007 must carry a '## Update 2026-11-14' section"
    assert "S144-P-972" in upd
    assert "test_adr007_claims_s144p972.py" in upd
    head = text.split("## Update 2026-11-14", 1)[0]
    assert "Five detectors shipped" in head, "the s169 body stays as history; the Update corrects it"
    assert "## Phase-1 ship" in head


def test_registry_is_exactly_the_six_the_update_names():
    from core import decision_detector as dd

    names = {fn.__name__ for fn in dd.DECISION_REGISTRY}
    assert names == _REGISTRY, f"ADR-007's Update names six detectors; the registry holds {sorted(names)}"
    upd = _update(_read(_ADR))
    for name in _REGISTRY:
        assert name in upd, name
    assert (dd._MAX_PER_GAME, dd._MIN_GAP_S) == (5, 30.0)
    assert "_MAX_PER_GAME = 5" in upd and "_MIN_GAP_S = 30.0" in upd


def test_planned_triggers_and_kill_diff_detector_are_not_registered():
    from core import decision_detector as dd

    blob = " ".join(fn.__name__ for fn in dd.DECISION_REGISTRY)
    for token in _NEVER_BUILT:
        assert token not in blob, f"{token} is now a detector: update ADR-007's Update"
    src = _read("core/decision_detector.py")
    assert "def detect_kill_diff" not in src
    assert '"kill_diff": diff' in src, "kill_diff stays a context key of the postfight detector"


def test_trigger_pill_surface_is_gone_and_the_backend_stays():
    tracked = _tracked()
    assert any(p.startswith("web/js/") for p in tracked), "an empty walk would pass vacuously"
    assert "web/js/panels/trigger_pill.js" not in tracked
    hits = []
    for rel in tracked:
        if rel.startswith("web/") and rel.endswith((".html", ".js", ".mjs")):
            text = _read(rel)
            if 'id="trigger-pill"' in text or "getElementById('trigger-pill')" in text:
                hits.append(rel)
    assert not hits, f"the pill is back in {hits}: update ADR-007's Update"
    from core import decision_detector as dd

    assert callable(getattr(dd.DecisionLoop, "heartbeat", None))
    assert callable(getattr(dd, "read_heartbeat", None))
    assert "def _serve_decisions_heartbeat" in _read("dashboard/routes_diag.py")
    assert "GET /api/decisions/heartbeat" in _read("dashboard/_handler.py")


def test_postmortem_pipeline_exists_and_four_prompts_read_it():
    assert (REPO_ROOT / "scripts" / "postmortem_analyze.py").is_file()
    assert "def personal_context_block" in _read("core/death_patterns_loader.py")
    for rel in _PROMPT_CONSUMERS:
        assert "personal_context_block()" in _read(rel), rel
    assert "data/coaching/death_patterns.json" in _read(".gitignore")
    assert "data/coaching/death_patterns.json" not in _tracked(), "the artifact is per-host, never tracked"


def test_prose_coaches_still_run_their_debounce_loops():
    for rel, value in _DEBOUNCE.items():
        assert re.search(rf"^\s+_DEBOUNCE_S\s*=\s*{re.escape(value)}\s*(#.*)?$", _read(rel), re.M), rel
    assert re.search(r"^\s+_DEBOUNCE_S:\s+float\s*=\s*8\.0", _read("coaches/_base_coach.py"), re.M)


def test_keybind_listener_is_optional_and_unscheduled():
    src = _read("tools/keybind_listener.py")
    assert "Status: optional and unscheduled" in src
    assert "/api/decisions/respond_active" in src
    arch = _read("docs/ARCHITECTURE.md")
    assert re.search(r"`keybind_listener\.py`\s*\|\s*OPTIONAL \(unscheduled\)", arch)


def test_probe_update_finder_positive_and_negative():
    assert _update("a\n## Update 2026-11-14 (x)\nbody").startswith("## Update 2026-11-14")
    assert _update("a\n## Update 2026-06-11 (x)\nbody") == ""
