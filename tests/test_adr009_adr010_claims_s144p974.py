"""S144-P-974 - the endpoint, deferral and level-seam claims in ADR-009 and ADR-010 are pinned against the tree.

``docs/adr/README.md`` sends every session to the ADRs before it re-litigates a choice. Read against the tree
(2026-11-14), ADR-010 misdescribed three things and ADR-009 left two facts out:

  * ADR-010 quoted ``compute_augment_stats(augment_or_id, *, mode=...)``. The real signature is
    ``(augments, snapshot)``.
  * ADR-010 said the formula evaluator has no level concept and "gains a level parameter" at PBE-confirm time.
    ``StatContext.level_index`` already exists; what does not pass a level is ``compute_augment_stats``.
  * ADR-009 asked CLAUDE.md to name ``league_record``; it does not. The boundary lives in the ADR, the route
    docstring and a BACKLOG research entry.

Pinned here, every fact read from the tree and never from the record: each ADR carries the dated Update and
keeps its original body; the route's strong set, include groups and error codes; the ADR-016 amendment; no
tracked source file imports ``league_record``; the real ``compute_augment_stats`` signature; the evaluator's
``level_index``; the empty ``STAT_GRANT_CALC_KEYS``; the str-keyed overlay registry; and the absence of the
pre-26.09 seam (no ``data_values_by_level``, no leveling test file, no Crafting Round in the coaches).

Not pinned (named so a gap is not read as covered): ADR-009's row-count, latency and payload-size figures, the
ARAM / KIWI empty-ribbon behaviour, and whether any patch has shipped the Arena Level-Up schema.
"""
from __future__ import annotations

import inspect
import re
import subprocess

from tests._repo_walk import REPO_ROOT

_ADR9 = "docs/adr/ADR-009-replay-events-cleanroom.md"
_ADR10 = "docs/adr/ADR-010-arena-s2-augment-leveling.md"
_ROUTE = "dashboard/routes_replay_events.py"
_STRONG = ("CHAMPION_KILL", "BUILDING_KILL", "ELITE_MONSTER_KILL", "TURRET_PLATE_DESTROYED")


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _update(text: str) -> str:
    m = re.search(r"^## Update 2026-11-14", text, re.M)
    return text[m.start():] if m else ""


def _tracked() -> list[str]:
    out = subprocess.run(["git", "ls-files"], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
    return out.stdout.splitlines()


def test_both_adrs_carry_the_dated_update_and_keep_the_original():
    for rel, kept in ((_ADR9, "## Decision"), (_ADR10, "## Out of scope")):
        text = _read(rel)
        upd = _update(text)
        assert upd, f"{rel} must carry a '## Update 2026-11-14' section"
        assert "S144-P-974" in upd
        assert "test_adr009_adr010_claims_s144p974.py" in upd
        head = text.split("## Update 2026-11-14", 1)[0]
        assert kept in head, "the original body stays as history; the Update corrects it"
    assert "augment_or_id" in _read(_ADR10).split("## Update 2026-11-14", 1)[0]


def test_route_strong_set_and_include_groups_are_the_ones_adr009_names():
    from dashboard import routes_replay_events as r

    assert tuple(r._STRONG_TYPES) == _STRONG
    assert r._event_types_for(frozenset()) == _STRONG
    assert set(r._ITEM_TYPES) <= set(r._event_types_for(frozenset({"items"})))
    assert set(r._SKILL_TYPES) <= set(r._event_types_for(frozenset({"skills"})))
    assert set(r._WARD_TYPES) <= set(r._event_types_for(frozenset({"wards"})))
    assert r._event_types_for(frozenset({"all"})) is None
    upd = _update(_read(_ADR9))
    for name in _STRONG:
        assert name in upd, name


def test_route_reads_timeline_events_and_names_its_error_codes():
    src = _read(_ROUTE)
    assert "FROM timeline_events" in src
    assert re.search(r"^\s+404 - match not in matches table", src, re.M)
    assert re.search(r"^\s+503 - rewind_history\.db not present", src, re.M)
    upd = _update(_read(_ADR9))
    assert "503" in upd and "404" in upd


def test_adr016_amends_adr009_and_league_record_is_never_imported():
    assert "Amends ADR-009" in _read("docs/adr/ADR-016-local-match-recording.md")
    assert "ADR-016" in _update(_read(_ADR9))
    assert "league_record" in _read(_ROUTE), "the route docstring carries the cleanroom boundary"
    assert "league_record" in _read("BACKLOG.md"), "the BACKLOG research entry carries the boundary"
    for rel in _tracked():
        if not rel.endswith(".py") or rel.startswith(("tests/", "docs/_archive/")):
            continue
        for line in _read(rel).splitlines():
            assert not re.match(r"\s*(import|from)\s+league_record\b", line), (rel, line)


def test_compute_augment_stats_signature_is_augments_and_snapshot():
    from agents.daemon_slayer import augments as aug

    params = list(inspect.signature(aug.compute_augment_stats).parameters)
    assert params == ["augments", "snapshot"], params
    upd = _update(_read(_ADR10))
    assert "compute_augment_stats(augments, snapshot)" in upd


def test_the_evaluator_has_a_level_axis_but_compute_augment_stats_never_passes_one():
    from agents.daemon_slayer import augment_formula_eval as ev
    from agents.daemon_slayer import augments as aug

    assert ev.StatContext().level_index == 0
    src = inspect.getsource(aug.compute_augment_stats)
    assert "StatContext" not in src and "level_index" not in src
    assert "level_index" not in aug.__dict__
    assert "StatContext.level_index" in _update(_read(_ADR10))


def test_registries_are_as_the_update_says():
    from agents.daemon_slayer import augment_formula_eval as ev
    from agents.daemon_slayer import augments as aug

    assert ev.STAT_GRANT_CALC_KEYS == {}
    assert aug._AUGMENT_STAT_OVERLAYS and all(isinstance(k, str) for k in aug._AUGMENT_STAT_OVERLAYS)


def test_the_pre_26_09_seam_is_still_unbuilt():
    from agents.daemon_slayer import augments as aug

    assert "data_values_by_level" not in inspect.getsource(aug)
    assert "levels" not in aug.Augment.__dataclass_fields__
    assert not (REPO_ROOT / "tests" / "test_arena_s2_augment_leveling.py").exists()
    for rel in _tracked():
        if rel.startswith(("coaches/", "modes/")) and rel.endswith(".py"):
            assert "crafting round" not in _read(rel).lower(), rel
