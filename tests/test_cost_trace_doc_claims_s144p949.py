"""S144-P-949 - the claims in ``docs/COST_TRACE.md`` OUTSIDE its call-site matrix are pinned against the tree.

``tests/test_cost_trace_matrix_is_live.py`` guards the matrix rows (and requires their stale ``path:N`` shape, so
this module leaves the table alone). The prose around it drifted unguarded. Read against the tree (2026-11-14):

  * the header priced "sonnet 3.00 / 15.0; opus 15.0 / 75.0", but ``core.cost_tracker.MODEL_PRICING`` carries
    sonnet-5-5 2.00 / 10.0 and opus-5-5 4.00 / 20.0 (RM-516);
  * three dashboard readers and ``_base_coach.py`` were cited by line (all moved);
  * the Opus section named ``claude-opus-4-7`` as the role-table id and cited ``phase3_setup.py:77,80`` and
    ``_supervisor_common.py:46``; the id is ``claude-opus-5-5`` and the lines had moved.

Pinned here, every value read from the code and never from the page:
  * outside the matrix the page carries no ``file:NNN`` line cite;
  * the Status names this id and this file;
  * every backticked repo path resolves;
  * each priced model in the header carries the exact MODEL_PRICING numbers, and DEFAULT_PRICING is stated;
  * each symbol the prose cites exists, and the Opus id in the role tables is the one the page names;
  * there is still no ``def advisor(`` and no Opus ``messages.create``.
"""
from __future__ import annotations

import re

from tests._repo_walk import REPO_ROOT

_DOC = "docs/COST_TRACE.md"
_TEXT = (REPO_ROOT / _DOC).read_text(encoding="utf-8")
_SELF = "tests/test_cost_trace_doc_claims_s144p949.py"
_DRIFT_EXAMPLES = ("coaches/arena_coach.py:587", "coaches/aram_coach.py:743")
# Prose only: the matrix keeps its deliberately stale `path:N` cites (test_cost_trace_matrix_is_live.py).
_PROSE = "\n".join(ln for ln in _TEXT.splitlines() if not ln.lstrip().startswith("|"))
_STATUS = " ".join(_TEXT[_TEXT.index("**Status (2026-11-14"):_TEXT.index("`core/moon_proxy.py` does NOT")].split())


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _header() -> str:
    return " ".join(_TEXT[:_TEXT.index("## Call-site matrix")].split())


def _fmt(x: float) -> str:
    return f"{x:.2f}"


def test_the_prose_carries_no_line_cite():
    hits = re.findall(r"[\w/.-]+\.(?:py|md|js|css|mjs|json|html):\d+", _PROSE)
    # The "every line number has drifted" note quotes two matrix cites as dated examples (measured 2026-08-06).
    hits = [h for h in hits if h not in _DRIFT_EXAMPLES]
    assert not hits, f"the prose cites file:line (cite by symbol): {hits}"
    assert all(h in _PROSE for h in _DRIFT_EXAMPLES), "the drift note changed its examples: drop the allowance"


def test_the_status_names_this_id_and_its_pin():
    assert "S144-P-949" in _STATUS
    assert _SELF in _STATUS
    assert (REPO_ROOT / _SELF).is_file()


def test_every_backticked_repo_path_resolves():
    paths = set(re.findall(
        r"`((?:core|tools|docs|tests|data|coaches|dashboard|web|modes|agents|ops|tft|vision_server|coach_integration)"
        r"/[\w./-]+\.(?:py|md|js|json))`", _PROSE))
    assert len(paths) >= 15, f"path extraction went vacuous: {sorted(paths)}"
    missing = sorted(p for p in paths if not (REPO_ROOT / p).is_file() and not p.startswith("data/spend/"))
    assert not missing, f"the prose names paths that do not exist: {missing}"


def test_the_header_prices_are_the_model_pricing_table():
    from core import cost_tracker as ct

    head = _header()
    expected = {
        "haiku-4-5": "claude-haiku-4-5-20251001",
        "sonnet-5-5": "claude-sonnet-5-5",
        "sonnet-4-6": "claude-sonnet-4-6",
        "opus-5-5": "claude-opus-5-5",
        "opus-4-7": "claude-opus-4-7",
    }
    for short, key in expected.items():
        price = ct.MODEL_PRICING[key]
        want = f"{short} {_fmt(price['input'])} / {_fmt(price['output'])}"
        assert want in head, f"the header does not carry {want!r} for {key}"
    dflt = ct.DEFAULT_PRICING
    assert f"`DEFAULT_PRICING` {_fmt(dflt['input'])} / {_fmt(dflt['output'])}" in head
    # The cache multipliers the header states: write x1.25 everywhere, read x0.10 except sonnet-5-5 and opus-5-5 x0.05 (RM-2056).
    assert {p["cache_write_mult"] for p in ct.MODEL_PRICING.values()} == {1.25}
    reads = {k: p["cache_read_mult"] for k, p in ct.MODEL_PRICING.items()}
    assert reads.pop("claude-opus-5-5") == 0.05 and reads.pop("claude-sonnet-5-5") == 0.05
    assert set(reads.values()) == {0.10}
    assert "cache write x1.25, cache read x0.10 except sonnet-5-5 and opus-5-5 x0.05" in head
    assert "opus 15.0 / 75.0" not in head.split("This header read")[0]


def test_the_dashboard_readers_the_page_names_exist_and_read_the_ledger():
    cases = {
        "dashboard/routes_metrics.py": "_refresh_spend_gauges",
        "dashboard/routes_coach.py": "_serve_cost",
    }
    for rel, symbol in cases.items():
        src = _read(rel)
        assert f"def {symbol}(" in src, f"{symbol} left {rel}"
        assert symbol in _TEXT
        assert "daily_spend()" in src[src.index(f"def {symbol}("):], rel
    state = _read("dashboard/routes_state.py")
    assert 'daily_spend().get("total_usd"' in state and '"today_usd"' in state
    assert "cost.today_usd" in _TEXT


def test_the_cited_cost_symbols_exist():
    base = _read("coaches/_base_coach.py")
    body = base[base.index("def _record_coach_call("):]
    for field in ("cache_read_input_tokens", "cache_creation_input_tokens", "input_tokens", "output_tokens"):
        assert field in body[:3000], field
    assert "`_record_coach_call`" in _TEXT
    assert "def tracked_anthropic(" in _read("core/anthropic_client.py")
    ct = _read("core/cost_tracker.py")
    for symbol in ("def record_call(", "def record_anthropic_response(", "def daily_spend(", "MODEL_PRICING", "GATE_META"):
        assert symbol in ct, symbol


def test_the_opus_id_in_the_role_tables_is_the_one_the_page_names():
    from agents import _supervisor_common as sc

    opus = sc.AGENT_MODELS["6"]
    assert opus == "claude-opus-5-5"
    section = _TEXT[_TEXT.index("## Opus / advisor path"):_TEXT.index("## Reconciliation")]
    assert f"`{opus}`" in section
    assert "`AGENT_MODELS[\"6\"]`" in section
    setup = _read("ops/phase3_setup.py")
    assert setup.count(f'"{opus}"') >= 2, "phase3_setup no longer carries the opus id for Agent-4 model_deep and Agent-6"
    assert "claude-opus-4-7" not in setup and "claude-opus-4-7" not in _read("agents/_supervisor_common.py")
    assert "claude-opus-4-7" in _read("core/cost_tracker.py"), "the legacy price row left: fix the page"


def test_there_is_still_no_advisor_and_no_opus_messages_create():
    section = _TEXT[_TEXT.index("## Opus / advisor path"):_TEXT.index("## Reconciliation")]
    assert "No `def advisor(`" in section
    for rel in ("coaches/_base_coach.py", "core/anthropic_client.py", "tft/tft_coach_engine.py",
                "coach_integration/_coach.py", "modes/shared_vision.py", "vision_server/_inference.py",
                "agents/agent7_context/warm_session.py", "agents/_supervisor_ephemeral.py"):
        src = _read(rel)
        assert "def advisor(" not in src, rel
        assert not re.search(r"model\s*=\s*[\"']claude-opus", src), rel
    eph = _read("agents/_supervisor_ephemeral.py")
    assert "messages.create" not in eph, "the Phase-3 agents now call the API directly: fix the page"
    assert 'writes_code = "opus" in model.lower()' in eph
