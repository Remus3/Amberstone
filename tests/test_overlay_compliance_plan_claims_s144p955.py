"""S144-P-955 - the claims in ``docs/OVERLAY_COMPLIANCE_PLAN.md`` are pinned against the tree.

The page opened on "Status: PLAN ONLY. Nothing here is executed" for a plan whose B1, B2, B3, B5, B7 and B10 rows
are done, whose B4 is built through B4-e and whose rename (N1) has landed. Read against the tree (2026-11-14):

  * section 6c2 cited ``core/event_callouts.py:119`` / ``:126`` / ``:127`` and ``web/css/overlay.css:127`` by line
    (all moved) and quoted a "Plates fall 14:00" callout that no longer exists;
  * section 6b2.9 called ``docs/RENAME_SWEEP_AMBERSTONE.md`` "scoped, not executed" although its Tier 0 and Tier 1
    landed 2026-08-11;
  * N1 told the reader to rename ``docs/HEXCORE.html`` / ``docs/HEXCORE_offline.html``, deleted 2026-09-14;
  * B8 named ``screen_agent.py`` at the repo root; it lives at ``tools/screen_agent.py``;
  * section 6d's "trap" said ``agents/daemon_slayer/_per_spell_cc.py`` is EMPTY BY DESIGN at this engine version; the
    registry has been seeded since engine 1.30.0 and ``ability_dps`` re-exports the same dict object.

Pinned here, every value read from the code and never from the page:
  * the page carries no ``file:NNN`` line cite, no stale header, and a Status section naming this id and this file;
  * every backticked repo path resolves, except the named set the page says is deleted or absent on purpose
    (each of those is asserted ABSENT, so a revived file turns the test red);
  * the callout lines the page quotes are present, the plates line is gone;
  * the overlay CSS rule, the envelope suppression and the client gate exist;
  * the B5 / B7 / B10 / 6d symbols the rows name exist and the retired names do not;
  * the rename page's Status says Tier 0 executed; the wiki-consent facts of N9 hold;
  * the figures the page quotes from the tree (the 89-champion CC registry, the shell versions).
"""
from __future__ import annotations

import json
import re

from tests._repo_walk import REPO_ROOT

_DOC = "docs/OVERLAY_COMPLIANCE_PLAN.md"
_TEXT = (REPO_ROOT / _DOC).read_text(encoding="utf-8")
_SELF = "tests/test_overlay_compliance_plan_claims_s144p955.py"
_LINE_CITE = re.compile(r"[\w/.-]+\.(?:py|md|js|css|mjs|json|html):\d+")

# Named by the page as deleted (B1, B2, B3, B10, N1) or absent by design (N9's consent record): meant to be absent.
_ABSENT_ON_PURPOSE = {
    "agents/daemon_slayer/cooldown_watch.py",
    "core/summoner_cooldowns.py",
    "dashboard/_state_cooldowns.py",
    "dashboard/routes_cooldown_watch.py",
    "docs/HEXCORE.html",
    "docs/HEXCORE_offline.html",
    "ops/wiki_fetch_consent.json",
    "rc-shell/test/enemy_spells_tracker.test.js",
    "web/js/panels/cd_ledger.js",
    "web/js/panels/enemy_spells_timer.test.mjs",
    "web/js/panels/spike_cue.js",
}
_GLOBS = {"web/data/ui_mock/champ_select_*.json"}


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _status() -> str:
    m = re.search(r"^## Status \(.*?\)\n(.*?)^## 0\. ", _TEXT, re.S | re.M)
    assert m, "the page has lost its Status section"
    return " ".join(m.group(1).split())


def test_the_page_carries_no_line_cite_and_no_stale_header():
    hits = _LINE_CITE.findall(_TEXT)
    assert not hits, f"the page cites file:line (cite by symbol): {hits}"
    for old in ("`:107`", "`:109`"):
        assert old not in _TEXT, f"a bare line back-reference {old} is back"
    assert _TEXT.startswith("# Overlay Platform M submission compliance plan")
    opening = " ".join(_TEXT.split("## Status")[0].split())
    assert "PLAN ONLY" not in opening and "Nothing here is executed" not in opening


def test_the_status_section_names_this_id_and_its_pin():
    heading = re.search(r"^## Status \(.*?\)$", _TEXT, re.M)
    assert heading and "S144-P-955" in heading.group(0)
    assert _SELF in _status()
    assert (REPO_ROOT / _SELF).is_file()
    for done in ("B1", "B2", "B3", "B5", "B7", "B10"):
        assert re.search(rf"\b{done}\b", _status()), f"the Status does not say where {done} stands"
    assert "B4-f" in _status() and "B8" in _status() and "B9" in _status()


def test_every_backticked_repo_path_resolves_or_is_absent_on_purpose():
    paths = set(re.findall(r"`((?:[\w.-]+/)+[\w.*-]+\.(?:py|md|js|css|html|json|mjs|yml|ps1))`", _TEXT))
    assert len(paths) >= 40, f"path extraction went vacuous: {sorted(paths)}"
    missing = sorted(p for p in paths if p not in _GLOBS and p not in _ABSENT_ON_PURPOSE
                     and not (REPO_ROOT / p).is_file())
    assert not missing, f"the page names paths that do not exist: {missing}"
    for gone in _ABSENT_ON_PURPOSE:
        assert gone in paths, f"the page stopped naming {gone}: drop it from the allowance"
        assert not (REPO_ROOT / gone).exists(), f"{gone} is back: the page says it is gone"
    for pattern in _GLOBS:
        assert pattern in paths and list((REPO_ROOT / "web/data/ui_mock").glob("champ_select_*.json"))
    assert "`tools/screen_agent.py`" in _TEXT and (REPO_ROOT / "tools/screen_agent.py").is_file()
    assert not (REPO_ROOT / "screen_agent.py").exists(), "a root screen_agent.py is back: the B8 row names tools/"


def test_the_quoted_spike_lines_exist_and_the_plates_line_is_gone():
    ev = _read("core/event_callouts.py")
    for line in ("Your lvl-6 spike - look for all-in", "1-item spike - fight on cooldowns up",
                 "2-item spike - force fights now", "Drake spawns 5:00 - set up vision"):
        assert line in ev, line
        assert line in " ".join(_TEXT.split()), f"the page stopped quoting {line!r}"
    assert "Plates fall 14:00" not in ev, "the plates callout is back: fix section 6c2"
    # A quote of the gone line is history only when the page says so beside it.
    flat = " ".join(_TEXT.split())
    assert "Plates fall 14:00" in flat
    for m in re.finditer(r"Plates fall 14:00", flat):
        near = flat[m.start():m.start() + 200]
        assert "since removed" in near, "the page quotes the plates callout as if it still fired"
    assert "plates" in _status().lower()


def test_the_overlay_css_rule_and_the_envelope_suppression_exist():
    css = _read("web/css/overlay.css")
    assert ('body[data-shell="overlay"] #right-now .panel-body > '
            '*:not(#rn-lead):not(#rn-choices):not(#rn-callouts)') in css
    from dashboard import _state_builder as sb

    assert callable(sb.suppress_live_envelope)
    assert set(sb.LIVE_SUPPRESSED_ENVELOPE_FIELDS) == {"callouts", "lead_projection"}
    assert "directivesAllowed" in _read("web/js/panels/callouts.js")
    assert "suppress_live_envelope" in _TEXT and "web/js/panels/callouts.js" in _TEXT


def test_b5_and_b7_symbols_the_rows_name_exist():
    assert "def _obfuscated_name(" in _read("lcu/champ_select_shape.py")
    assert "_obfuscated_name" in _TEXT
    from core import game_snapshot as gs

    assert callable(gs.is_forbidden_game_mode)
    assert gs.is_forbidden_game_mode("BRAWL") and gs.is_forbidden_game_mode("BRAWL_RANKED")
    assert not gs.is_forbidden_game_mode("URF")
    from core.coach_registry import MODE_COACH_MAP

    assert gs.MODE_UNSUPPORTED not in MODE_COACH_MAP, "a coach loads for MODE_UNSUPPORTED: the B7 row is false"
    for sym in ("FORBIDDEN_GAME_MODES", "is_forbidden_game_mode()", "MODE_UNSUPPORTED"):
        assert sym in _TEXT, sym


def test_b10_and_the_cc_threat_rebuild_are_what_section_6d_says():
    lp = _read("core/laning_scenario_precompute.py")
    for new in ("def cc_threat_cell(", "def cc_threat_verdict(", "def _my_ult_cd_s("):
        assert new in lp, new
    for old in ("def cooldown_window_cell(", "def window_verdict(", "enemy_cd_s"):
        assert old not in re.sub(r"#[^\n]*|\"\"\"[\s\S]*?\"\"\"", "", lp), f"{old} is back: the ban is on the behaviour"
    pc = _read("core/precomputed_laning_coach.py")
    assert "def _threat_chip(" in pc and "_THREAT_LABELS" in pc
    mm = _read("core/match_metrics.py")
    assert not re.search(r"""["']enemy_summs_tracked["']\s*:""", mm), "the B1 residual entry is back"
    assert "class EnemySummsRegistryResidualTests" in _read("tests/test_cc_threat_cell_riot_compliance.py")
    # The three CC routes section 6d says are intact.
    for route in ("routes_cc_pairing", "routes_cc_conditional_pressure", "routes_cc_blended_ehp_threat"):
        assert (REPO_ROOT / f"dashboard/{route}.py").is_file(), route


def test_the_per_spell_cc_registry_is_seeded_and_the_trap_prose_says_so():
    from agents.daemon_slayer import _per_spell_cc, ability_dps

    assert _per_spell_cc._PER_SPELL_CC_DURATIONS is ability_dps._PER_SPELL_CC_DURATIONS
    n = len(ability_dps._PER_SPELL_CC_DURATIONS)
    assert n > 0, "the registry is empty again: the section 6d trap is live, say so"
    assert f"({n} champions)" in _TEXT, f"section 6d quotes a champion count that is not the registry's {n}"
    assert "EMPTY BY DESIGN" not in _TEXT.replace("was EMPTY BY DESIGN", "")
    assert "ENGINE 1.29.0 shipped the seam EMPTY" in _read("agents/daemon_slayer/_per_spell_cc.py")
    assert "seeded since engine 1.30.0" in _TEXT
    assert "Leona" in _read("tests/test_cc_threat_cell_riot_compliance.py")


def test_the_rename_and_hexcore_claims_match_the_rename_page():
    rename = _read("docs/RENAME_SWEEP_AMBERSTONE.md")
    assert "**Tier 0: EXECUTED 2026-08-11**" in rename
    assert "scoped, not executed" not in _TEXT
    assert "Tier 0" in _status() and "docs/RENAME_SWEEP_AMBERSTONE.md" in _status()
    # s185: the README carries Riot's boilerplate verbatim ("isn't endorsed").
    assert re.search(r"(?:is not|isn't) endorsed by Riot Games", " ".join(_read("README.md").split()))
    assert "deleted 2026-09-14" in _TEXT
    assert "Amberstone" in json.dumps(json.loads(_read("rc-shell/package.json")).get("productName", ""))


def test_the_shell_versions_and_the_wiki_consent_facts_are_the_trees():
    pkg = json.loads(_read("rc-shell/package.json"))
    assert f"v{pkg['version']}" in _TEXT
    assert f"electron {pkg['devDependencies']['electron']}" in _TEXT
    assert "electron-builder 26" in _TEXT and pkg["devDependencies"]["electron-builder"].lstrip("^").startswith("26.")
    consent = _read("lib/wiki_consent.py")
    assert 'PROJECT_ROOT / "ops" / "wiki_fetch_consent.json"' in consent
    assert not (REPO_ROOT / "ops/wiki_fetch_consent.json").exists(), "a consent record exists: N9 must say so"
    assert 'add_argument("--staleness-recent"' in _read("tools/upstream_drift_check.py")
    for rel, sym in (("lib/game_data/sources.py", "_WIKI_MODULE ="),
                     ("tools/daemon_slayer_wiki_ability_extract.py", "WIKI_API ="),
                     ("tools/daemon_slayer_wiki_stats_extract.py", "WIKI_RAW_MODULE ="),
                     ("tools/ds_windup_offset_compare.py", "WIKI_MODULE =")):
        assert sym in _read(rel), (rel, sym)
        assert sym.split(" ")[0] in _TEXT, sym


def test_the_asserts_are_not_vacuous():
    """Positive control: the line-cite regex catches the cites this slice removed."""
    for old in ("core/event_callouts.py:119", "core/event_callouts.py:127", "web/css/overlay.css:127"):
        assert _LINE_CITE.findall(old), old
    assert not _LINE_CITE.findall("Drake spawns 5:00 - set up vision")
