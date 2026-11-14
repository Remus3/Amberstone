"""S144-P-928 - the claims in ``docs/ADJUDICATOR_SWAP.md`` are pinned against the adjudicator, the controller and the configs.

The page was written 2026-07-21 for the Gemini-to-Claude failover seam and never revised when the second vendor and
the whole failover were deleted on 2026-08-01. Read against the tree (2026-11-14) it described machinery that is gone
as live: an automatic ``ADJUDICATOR FAILOVER`` on credit exhaustion, an ``adjudicator_active.txt`` state file, the
``adjudicator_fallback`` / ``adjudicator_failover`` / ``count_against_ceiling`` keys, a ``ceiling_usd`` default of 200,
a Gemini rollback, and a ``gemini_usd`` budget key. Its only test (``tests/test_rm511_model_pins_current.py``) pins two
table rows. ``tests/test_loop_adjudicator.py`` already holds the decommission guard for the CODE; this file pins the
DOC to it, so the page cannot go back to advertising a vendor swap that no longer exists.

Pinned here, each value read from the files and never from the doc:
  * the doc names no removed key as a config key (the table rows) and lists exactly the live ones;
  * every removed name the doc lists is really absent from the loop's code and every ``ops/loop/config*.json``;
  * the table's defaults are the code's: model, 300 s timeout, the 1..86400 range, ``adjudicator`` = claude in the
    shipped config, and an unknown ``adjudicator`` value is ignored with a log line, not honoured;
  * the bridge-liveness paragraph: 60 s staleness, the two stale messages, the 1 s heartbeat chunk and temp-then-move
    write in the AHK bridge, ``launch_loop.ps1`` pre-cleaning the heartbeat, ``cycle_deadline_sec`` 5400;
  * the verify steps: the per-cycle ``adjudicator=... est=$`` log, the ``budget.json`` keys, ``done_sentinel.py``;
  * the contracts that did not change: ``NO_WORK`` in the director prompt, ``VERDICT:`` in the auditor prompt;
  * every backticked repo path exists and every section / ledger reference resolves.
"""
from __future__ import annotations

import importlib
import importlib.util
import json
import re
import subprocess

import pytest

from tests._repo_walk import REPO_ROOT

_DOC = "docs/ADJUDICATOR_SWAP.md"
_TEXT = (REPO_ROOT / _DOC).read_text(encoding="utf-8")
_FLAT = " ".join(_TEXT.split())
_LOOP = REPO_ROOT / "ops" / "loop"
_CTRL = (_LOOP / "loop_controller.py").read_text(encoding="utf-8")

_REMOVED_KEYS = ("adjudicator_fallback", "adjudicator_failover", "count_against_ceiling", "ceiling_usd", "gemini_usd")
_LIVE_KEYS = ("adjudicator", "claude_adjudicator.cmd", "claude_adjudicator.model", "claude_adjudicator.timeout_sec")


@pytest.fixture(scope="module")
def adj():
    spec = importlib.util.spec_from_file_location("adjudicator_doc_pin_uut", _LOOP / "adjudicator.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _table_rows() -> dict[str, str]:
    rows = {}
    for ln in _TEXT.splitlines():
        m = re.match(r"\| `([^`]+)` \| (.*?) \| (.*) \|$", ln)
        if m:
            rows[m.group(1)] = m.group(2) + " | " + m.group(3)
    return rows


def _tracked(*patterns: str) -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z", "--", *patterns], cwd=REPO_ROOT, capture_output=True,
                         check=True, text=True).stdout
    return [p for p in out.split("\0") if p]


def _loop_code_and_configs() -> dict[str, str]:
    paths = _tracked("ops/loop/*.py", "ops/loop/config*.json")
    return {p: (REPO_ROOT / p).read_text(encoding="utf-8") for p in paths}


def _json_keys(node) -> set[str]:
    if isinstance(node, dict):
        return set(node) | {k for v in node.values() for k in _json_keys(v)}
    if isinstance(node, list):
        return {k for v in node for k in _json_keys(v)}
    return set()


def _bare_token_hits(sources: dict[str, str], token: str) -> list[str]:
    pat = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(token) + r"(?![A-Za-z0-9_])")
    return [p for p, txt in sources.items() if pat.search(txt)]


def test_the_page_is_not_empty_and_the_scan_sees_the_loop():
    sources = _loop_code_and_configs()
    assert len(_TEXT.splitlines()) > 60
    assert "ops/loop/adjudicator.py" in sources and "ops/loop/config.json" in sources
    assert len(sources) >= 20, sorted(sources)


def test_the_table_lists_exactly_the_live_keys_and_no_removed_one():
    rows = _table_rows()
    assert tuple(rows) == _LIVE_KEYS, tuple(rows)
    assert not set(rows) & set(_REMOVED_KEYS)
    assert "not read" in rows["claude_adjudicator.cmd"] and "removed" in rows["claude_adjudicator.cmd"]


def test_every_removed_name_the_page_lists_is_absent_from_the_loop_code_and_configs():
    sources = _loop_code_and_configs()
    removed_section = _TEXT.split("## What was removed", 1)[1].split("\n## ", 1)[0]
    for key in _REMOVED_KEYS:
        assert key in removed_section, key
    code = {p: t for p, t in sources.items() if p.endswith(".py")}
    for key in ("adjudicator_fallback", "adjudicator_failover", "count_against_ceiling", "gemini_usd"):
        assert _bare_token_hits(code, key) == [], (key, _bare_token_hits(code, key))
    for path, txt in sources.items():
        if path.endswith(".json"):
            # a config NOTE may still say the key is gone; a KEY of that name may not exist
            keys = _json_keys(json.loads(txt))
            assert not keys & set(_REMOVED_KEYS), (path, keys & set(_REMOVED_KEYS))
    for path in ("ops/loop/adjudicator.py", "ops/loop/loop_controller.py", "ops/loop/executor.py"):
        assert "ADJUDICATOR FAILOVER" not in sources[path], path
        assert "adjudicator_active" not in sources[path], path
    assert 'CFG.get("ceiling_usd"' not in _CTRL


def test_the_page_no_longer_tells_the_reader_the_swap_is_live():
    for stale in ("RETRIES THE SAME", "Rollback", "gemini-3-pro-preview", "stays on Claude for the rest of the run",
                  "ceiling_usd` (default 200)", "alongside the legacy"):
        assert stale not in _TEXT, stale
    assert "no one-key rollback any more" in _FLAT
    assert "claude-only since 2026-08-01" in _FLAT


def test_the_table_defaults_are_the_codes(adj):
    rows = _table_rows()
    assert f"`{adj.DEFAULT_CLAUDE_MODEL}`" in rows["claude_adjudicator.model"].split(" | ")[0]
    assert f"`{adj.DEFAULT_CLAUDE_TIMEOUT_SEC}`" in rows["claude_adjudicator.timeout_sec"].split(" | ")[0]
    assert f"1..{adj._MAX_TIMEOUT_SEC}" in rows["claude_adjudicator.timeout_sec"]
    assert adj._timeout_of(0, lambda _m: None) == adj.DEFAULT_CLAUDE_TIMEOUT_SEC
    assert adj._timeout_of(adj._MAX_TIMEOUT_SEC + 1, lambda _m: None) == adj.DEFAULT_CLAUDE_TIMEOUT_SEC
    assert adj._timeout_of("junk", lambda _m: None) == adj.DEFAULT_CLAUDE_TIMEOUT_SEC
    cfg = json.loads((_LOOP / "config.json").read_text(encoding="utf-8"))
    assert cfg["adjudicator"] == "claude"
    assert cfg["claude_adjudicator"]["model"] == adj.DEFAULT_CLAUDE_MODEL
    assert cfg["claude_adjudicator"]["timeout_sec"] == adj.DEFAULT_CLAUDE_TIMEOUT_SEC
    assert set(cfg["claude_adjudicator"]) == {"model", "timeout_sec"}
    assert cfg["cycle_deadline_sec"] == 5400
    assert "`cycle_deadline_sec` of 5400 seconds" in _FLAT and "90 minutes of dead air" in _FLAT


def test_an_unknown_adjudicator_value_is_ignored_with_a_log_line(adj):
    seen: list[str] = []
    backend = adj.resolve({"adjudicator": "not-a-vendor"}, log=seen.append)
    assert backend.name == "claude"
    assert len(seen) == 1 and "claude-only since 2026-08-01" in seen[0], seen
    assert "claude-only since 2026-08-01; using claude" in _FLAT
    quiet: list[str] = []
    assert adj.resolve({"adjudicator": "claude"}, log=quiet.append).name == "claude"
    assert quiet == []


def test_the_adjudicator_returns_none_for_an_empty_answer_and_the_page_says_so(adj):
    src = (_LOOP / "adjudicator.py").read_text(encoding="utf-8")
    assert "if not out:\n            return None" in src
    assert "fr.spawn(" in src and '"--permission-mode", "plan"' in src
    assert "`--permission-mode plan`" in _TEXT and "`spawn()`" in _TEXT
    assert "returns `None`" in _FLAT


def test_bridge_liveness_claims_match_the_controller_and_the_bridge():
    m = re.search(r"^AHK_HEARTBEAT_STALE_SEC = (\d+)$", _CTRL, re.MULTILINE)
    assert m and int(m.group(1)) == 60
    assert "older than 60 seconds as stale" in _FLAT
    assert 'return "AHK BRIDGE STALE (missing)"' in _CTRL
    assert 'return f"AHK BRIDGE STALE ({age}s)"' in _CTRL
    assert "`AHK BRIDGE STALE (<n>s)`" in _TEXT and "`AHK BRIDGE STALE (missing)`" in _TEXT
    ahk = (_LOOP / "claude_gui_bridge.ahk").read_text(encoding="utf-8")
    assert "chunk := remain > 1000 ? 1000 : remain" in ahk
    assert "FileMove(BEATT, BEATF, 1)" in ahk
    assert 'BEATF := CTL "\\ahk_heartbeat.txt"' in ahk
    assert "temp-then-move" in _TEXT and "roughly once per second" in _FLAT
    ps1 = (_LOOP / "launch_loop.ps1").read_text(encoding="utf-8")
    assert '"ahk_heartbeat.txt"' in ps1 and "Remove-Item" in ps1
    assert "`launch_loop.ps1`\npre-cleans the heartbeat" in _TEXT


def test_the_verify_steps_name_what_the_controller_writes():
    assert 'f"cycle {cycle}: adjudicator={brain} est=${round(brain_usd, 4)} "' in _CTRL
    assert "`adjudicator=claude est=$<n>`" in _TEXT
    assert '"adjudicator": brain, "adjudicator_usd": round(brain_usd, 4)' in _CTRL
    assert '"claude_usd_info": claude_info' in _CTRL
    assert 'budget_rec["executor_usd"]' in _CTRL
    for key in ("adjudicator", "adjudicator_usd", "claude_usd_info", "executor_usd"):
        assert f"`{key}`" in _TEXT, key
    executor = importlib.import_module("ops.loop.executor")
    cfg = json.loads((_LOOP / "config.json").read_text(encoding="utf-8"))
    assert cfg["channel"] == "sdk" and "shipped `sdk` channel" in _FLAT
    ahk_step = executor.final_step_instruction("ahk")
    sdk_step = executor.final_step_instruction("sdk")
    assert "done_sentinel.py" in ahk_step and "do NOT run" not in ahk_step
    assert "do NOT run ops/loop/done_sentinel.py" in sdk_step and "JSON object" in sdk_step
    assert "on the `ahk` channel the `done_sentinel.py` command" in _FLAT and "NOT to run it" in _FLAT
    assert "`final_step_instruction()`" in _TEXT


def test_the_unchanged_prompt_contracts_are_still_in_the_prompts():
    assert "NO_WORK" in (_LOOP / "director_prompt.md").read_text(encoding="utf-8")
    auditor = (_LOOP / "auditor_prompt.md").read_text(encoding="utf-8")
    assert "VERDICT: CLEAN" in auditor and "VERDICT: REGRESS" in auditor
    assert 'VERDICT: REGRESS' in _CTRL
    assert "`NO_WORK`" in _TEXT and "`VERDICT:`" in _TEXT


def test_every_backticked_repo_path_exists_and_every_reference_resolves():
    tracked = set(_tracked())
    seen = set()
    for tok in re.findall(r"`([^`\s]+)`", _TEXT):
        if not re.fullmatch(r"[A-Za-z0-9_.][A-Za-z0-9_./-]*/[A-Za-z0-9_.-]+", tok):
            continue
        seen.add(tok)
        if tok.startswith("ops/loop/control/"):
            continue  # gitignored runtime artifacts, absent from a clean checkout
        assert tok in tracked, tok
    assert {"ops/loop/adjudicator.py", "docs/CONCURRENT_HEADLESS_CONTRACT.md", "docs/LOOP_CONFIG_NOTES.md",
            "ops/loop/control/ahk_heartbeat.txt"} <= seen
    assert "`launch_loop.ps1`" in _TEXT and (_LOOP / "launch_loop.ps1").is_file()
    contract = (REPO_ROOT / "docs/CONCURRENT_HEADLESS_CONTRACT.md").read_text(encoding="utf-8")
    assert "section 9" in _TEXT and re.search(r"^## 9\. One AI vendor, self-adjudicating$", contract, re.MULTILINE)
    ledger = (REPO_ROOT / "docs/LEDGER.md").read_text(encoding="utf-8")
    assert "LEDGER 993" in _TEXT and re.search(r"^993\. DONE \*\*2026-07-21 \(ADJUDICATOR SWAP SEAM", ledger,
                                              re.MULTILINE)


def test_the_page_is_ascii_and_lf_only():
    raw = (REPO_ROOT / _DOC).read_bytes()
    assert b"\r" not in raw
    assert all(b < 128 for b in raw)
    assert raw.endswith(b"\n") and not raw.endswith(b"\n\n")


def test_probe_the_json_key_walker_sees_nested_keys_and_ignores_prose_values():
    doc = {"a": {"ceiling_usd": 1}, "b": [{"gemini_usd": 2}], "_note": "no count_against_ceiling flag"}
    assert _json_keys(doc) >= {"ceiling_usd", "gemini_usd"}
    assert "count_against_ceiling" not in _json_keys(doc)


def test_probe_the_scanners_catch_a_planted_removed_key_and_a_near_miss():
    assert _bare_token_hits({"a.py": "x = cfg.get('adjudicator_fallback')"}, "adjudicator_fallback") == ["a.py"]
    assert _bare_token_hits({"a.py": "my_adjudicator_fallback_x"}, "adjudicator_fallback") == []
    rows = {}
    for ln in ("| `adjudicator` | `claude` | the only backend |", "| not a row |", "|---|---|---|"):
        m = re.match(r"\| `([^`]+)` \| (.*?) \| (.*) \|$", ln)
        if m:
            rows[m.group(1)] = m.group(2)
    assert rows == {"adjudicator": "`claude`"}
