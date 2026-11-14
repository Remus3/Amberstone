"""S144-P-947 - the claims in ``docs/OVERLAY_B4_DESIGN.md`` are pinned against the tree.

The page opened on "Status: DESIGN, not built" and said "every claim below is measured ... cited file:line".
Read against the tree (2026-11-14) B4-a through B4-e are all built and guarded, the match key shipped as
``game_id`` + ``game_run_id`` (no key is called ``match_id``, which section 2 proposed), the "Plates fall 14:00"
callout it quotes no longer exists, section 9's "Reliquary" drift was fixed in the compliance plan, and about
twenty ``file:NNN`` cites (``overlay.css:127``, ``index.html:482``, ``event_callouts.py:107`` ...) had all moved.

Pinned here, every value read from the code and never from the page:
  * the page carries no ``file:NNN`` line cite and no stale ``DESIGN, not built`` header;
  * the Status section exists, names this id and this file;
  * every backticked repo path resolves;
  * each BUILT claim in the Status is a real symbol and the suppression field sets are the ones it lists;
  * the shadow record carries ``game_id`` / ``game_run_id`` and no ``match_id`` key;
  * the plates callout is absent from ``core/event_callouts.py`` and the other quoted lines are present;
  * the overlay CSS rule the page quotes still exists, the three survivor ids exist in ``web/index.html``;
  * the compliance plan locks the name Amberstone (section 6b2.9).
"""
from __future__ import annotations

import re

from tests._repo_walk import REPO_ROOT

_DOC = "docs/OVERLAY_B4_DESIGN.md"
_TEXT = (REPO_ROOT / _DOC).read_text(encoding="utf-8")
_SELF = "tests/test_overlay_b4_design_doc_claims_s144p947.py"
# Named by the page as deleted (B3, Riot-compliance removal), so it is meant to be absent.
_DELETED_ON_PURPOSE = {"web/js/panels/spike_cue.js"}


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _status() -> str:
    m = re.search(r"^## Status \(.*?\)\n(.*?)^## 1\. ", _TEXT, re.S | re.M)
    assert m, "the page has lost its Status section"
    return " ".join(m.group(1).split())


def test_the_page_carries_no_line_cite_and_no_stale_header():
    hits = re.findall(r"[\w/.-]+\.(?:py|md|js|css|mjs|json|html):\d+", _TEXT)
    assert not hits, f"the page cites file:line (cite by symbol): {hits}"
    assert "Status: DESIGN, not built" not in _TEXT
    assert _TEXT.startswith("# B4 design"), "the title moved"
    assert "Status: BUILT for B4-a through B4-e" in _TEXT


def test_the_status_section_names_this_id_and_its_pin():
    heading = re.search(r"^## Status \(.*?\)$", _TEXT, re.M)
    assert heading and "S144-P-947" in heading.group(0)
    assert _SELF in _status()
    assert (REPO_ROOT / _SELF).is_file()


def test_every_backticked_repo_path_resolves():
    paths = set(re.findall(
        r"`((?:core|tools|docs|tests|data|coaches|dashboard|web|modes)/[\w./-]+\.(?:py|md|js|css|html))`", _TEXT))
    assert len(paths) >= 18, f"path extraction went vacuous: {sorted(paths)}"
    missing = sorted(p for p in paths if not (REPO_ROOT / p).is_file() and p not in _DELETED_ON_PURPOSE)
    assert not missing, f"the page names paths that do not exist: {missing}"
    for gone in _DELETED_ON_PURPOSE:
        assert gone in paths, "the page stopped naming its deleted file: drop the allowance"
        assert not (REPO_ROOT / gone).exists(), f"{gone} is back: the page says it was deleted"


def test_the_guard_tests_the_status_names_exist():
    named = set(re.findall(r"`(tests/test_b4_[\w]+\.py)`", _status()))
    assert len(named) >= 4, named
    for rel in named:
        assert (REPO_ROOT / rel).is_file(), rel
    for suffix in ("reader", "route", "panel_dom"):
        assert (REPO_ROOT / f"tests/test_b4_branch_review_{suffix}.py").is_file()
    assert "`_route.py` and `_panel_dom.py`" in _status()


def test_b4a_suppressed_field_sets_are_the_ones_the_status_lists():
    from dashboard import _state_builder as sb

    assert set(sb.LIVE_SUPPRESSED_FIELDS) == {
        "action", "immediate", "fight_rule", "next", "risk", "target_priority", "round_strategy", "choices"}
    assert set(sb.LIVE_SUPPRESSED_ENVELOPE_FIELDS) == {"callouts", "lead_projection"}
    status = _status()
    for field in (*sb.LIVE_SUPPRESSED_FIELDS, *sb.LIVE_SUPPRESSED_ENVELOPE_FIELDS):
        assert field in status, f"the Status does not list {field}"
    assert callable(sb.suppress_live_directives) and callable(sb.suppress_live_envelope)
    # The producer predicate has one home, re-exported by the state builder.
    from core import live_game_gate as gate

    assert sb.is_live_game is gate.is_live_game
    assert callable(gate.live_game_now)
    # Section 3's table says choices blank to [] and lead_projection to {}.
    assert sb._LIVE_SUPPRESSED_EMPTY["choices"] == []
    assert sb._LIVE_SUPPRESSED_ENVELOPE_EMPTY == {"callouts": [], "lead_projection": {}}


def test_b4b_client_gate_is_imported_by_the_three_panels():
    gate = _read("web/js/lib/live_directive_gate.js")
    assert "directivesAllowed" in re.search(r"export[ ]*[{][^}]*[}]", gate).group(0), "directivesAllowed is no longer exported"
    for rel in ("right_now", "coach_choices", "branch_review"):
        assert "live_directive_gate.js" in _read(f"web/js/panels/{rel}.js"), rel


def test_b4c_speak_is_gated_before_dedup_bookkeeping():
    src = _read("coaches/voice_coach.py")
    body = src[src.index("def speak("):]
    code = re.sub(r"#[^\n]*", "", body)  # drop comments: they mention the dedup slot
    gate_at = code.index("live_game_gate.live_game_now()")
    # "It sits BEFORE the dedup / rate-limit bookkeeping": no dedup state is read or written above the gate.
    for state in ("_LAST_TS", "_LAST_TEXT", "_lock"):
        assert state not in code[:gate_at], f"{state} is touched before the gate: the page's ordering claim is false"
    for state in ("_LAST_TS", "_LAST_TEXT"):
        assert state in code[gate_at:], f"{state} bookkeeping vanished after the gate"


def test_b4d_the_match_key_is_game_id_and_game_run_id_not_match_id():
    src = _read("core/hz_choice_shadow.py")
    assert '"game_id":' in src and '"game_run_id":' in src
    assert not re.search(r'["\']match_id["\']\s*:', src), "a match_id key is back: fix the Status"
    assert "No key is called `match_id`" in _status()


def test_b4e_review_reader_routes_and_card_exist():
    from core import branch_review as br

    assert callable(br.load_branch_series) and callable(br.list_recent_runs)
    assert br.DEFAULT_TAIL_BYTES == 4_000_000, "the page says the review reads a 4 MB tail"
    routes = _read("dashboard/routes_coach.py")
    assert 'equals("/api/branch-review/runs")' in routes and 'equals("/api/branch-review")' in routes
    assert 'id="lm-branch-review"' in _read("web/index.html")
    assert "legacy-only" in _read("core/branch_review.py")


def test_the_overlay_css_rule_and_the_three_survivors_still_exist():
    css = _read("web/css/overlay.css")
    assert ('body[data-shell="overlay"] #right-now .panel-body > '
            '*:not(#rn-lead):not(#rn-choices):not(#rn-callouts)') in css
    html = _read("web/index.html")
    for node in ("rn-action", "rn-immediate", "rn-lead", "rn-choices", "rn-callouts"):
        assert f'id="{node}"' in html, node
    assert "rebranchLine" in _read("web/js/panels/coach_choices.js")
    assert "reset_item" in _read("web/js/panels/right_now.js")


def test_the_quoted_directive_lines_exist_and_the_plates_line_is_gone():
    ev = _read("core/event_callouts.py")
    for line in ("Drake spawns 5:00 - set up vision", "Your lvl-6 spike - look for all-in",
                 "2-item spike - force fights now"):
        assert line in ev, line
    assert "Plates fall 14:00" not in ev, "the plates callout is back: fix the Status"
    for name in ("_SR_OBJECTIVES", "_SPIKE_LEVEL_LINES", "_SPIKE_ITEM_LINES", "_RECALL_KIND"):
        assert name in ev, name
    assert "correct-by-construction directive" in ev
    lead = _read("core/lead_projection.py")
    assert "Big lead: dive or roam, snowball it now." in lead
    assert "_LINES_BY_MODE" in lead and "Per-mode directive table" in lead
    assert "log_precomputed_choices" in _read("core/hz_choice_shadow.py")
    assert "false comparable" in _read("tools/hz_shadow_report.py")


def test_section_9_is_resolved_in_the_compliance_plan():
    plan = _read("docs/OVERLAY_COMPLIANCE_PLAN.md")
    assert "### 6b2.9 NAME LOCKED" in plan
    assert re.search(r"\*\*Amberstone\*\* \(product\)", plan)
    for row in ("B2", "B3", "B4", "B5"):
        assert re.search(rf"^\| {row} ", plan, re.M), row
    assert "BUILT 2026-08-12 (a-e); only B4-f is open" in plan
    assert "Reliquary" in _TEXT and "RESOLVED (see Status)" in _TEXT


def test_the_asserts_are_not_vacuous():
    """Positive control: the line-cite regex catches the cites this slice removed."""
    for old in ("overlay.css:127", "web/index.html:482", "core/event_callouts.py:107",
                "hz_choice_shadow.py:38-45", "right_now.js:549", "OVERLAY_COMPLIANCE_PLAN.md:162"):
        assert re.findall(r"[\w/.-]+\.(?:py|md|js|css|mjs|json|html):\d+", old), old
