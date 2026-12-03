"""S144-P-922 - the claims in ``docs/AGENTS.md`` are pinned against the code they describe.

``docs/AGENTS.md`` is the deep reference for the Phase 3 agent roster and had no test naming it (measured 2026-11-14:
zero files under ``tests/`` mention it). Read against the tree it carried one false claim and a set of true numbers
nothing held in place:
  * it said ``agents/state/task_queue.jsonl`` "grows unbounded"; ``agents/agent1_lead/scheduler.py`` compacts it
    (latest event per task id) once it passes ``_COMPACT_THRESHOLD_BYTES`` (2 MB), checked every
    ``_COMPACT_INTERVAL_S`` (hourly) by an ``agent1-compact`` thread - the module's own comment says the opposite of
    the doc ("Without periodic compaction the file grows unbounded");
  * the gate kinds (1,7,8 hard; 5 via Agent 0; 2,3,4,6 ungated), the rejection reasons (1,2,3,6 dead-letter; 4,5 retry
    once), the :8890 / :8891 ports, the 5 s lock heartbeat, ``MATCHUP_ACTIVATE_THRESHOLD``, the ``phase3-1.1`` decisions
    version and the route names are all numbers or names in code that can change under the doc.

Pinned here, each value read from the source file itself (parsed with ``ast`` / a regex, never imported, so no module
side effect runs):
  * the doc is 7-bit ASCII with LF only;
  * every module the roster and the architecture map name is a tracked file or directory, and every tracked
    ``agents/agentN_*`` directory appears in the roster;
  * the gate kinds and the rejection reasons equal the code's sets;
  * the two ports equal the defaults in ``agents/_supervisor_common.py`` and the doc's heartbeat equals
    ``HEARTBEAT_INTERVAL``;
  * the queue-log row states compaction (and names the 2 MB threshold) and never says "grows unbounded";
  * the runtime files in the state table are untracked-and-ignored while ``resolved_decisions.json`` is tracked and
    carries the version the supervisor pins;
  * ``/api/analyze`` and ``/api/locked-champion`` are served by the Phase 3 HTTP handler, and ``/api/analyze`` is
    reached from the dashboard on :8890.
"""
from __future__ import annotations

import ast
import json
import re
import subprocess

from tests._repo_walk import REPO_ROOT

_DOC = "docs/AGENTS.md"
_RAW = (REPO_ROOT / _DOC).read_bytes()
_TEXT = _RAW.decode("utf-8")
_COMMON = "agents/_supervisor_common.py"
_SCHED = "agents/agent1_lead/scheduler.py"
_EVAL = "agents/agent0_gatekeeper/evaluator.py"


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _tracked() -> set[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=REPO_ROOT, capture_output=True, check=True,
    ).stdout.decode("utf-8")
    return {p for p in out.split("\0") if p}


def _module_constants(rel: str) -> dict[str, object]:
    """Top-level ``NAME = <literal or set/tuple of names>`` assignments of a module, evaluated against each other."""
    env: dict[str, object] = {}

    def value(node: ast.expr) -> object:
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            return env[node.id]
        if isinstance(node, ast.Set):
            return {value(e) for e in node.elts}
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
            return value(node.left) * value(node.right)  # type: ignore[operator]
        raise KeyError(type(node).__name__)

    for node in ast.parse(_read(rel)).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            try:
                env[node.targets[0].id] = value(node.value)
            except KeyError:
                continue  # a non-literal right-hand side is simply not a constant
    return env


def _doc_kinds(label_pattern: str) -> set[int]:
    """The integers in the first ``(kind(s) a,b,c)`` / ``kind N`` group that follows the label in the doc."""
    m = re.search(label_pattern + r"[^.;|]*?\(?kinds? ([0-9,]+)\)?", _TEXT)
    assert m, label_pattern
    return {int(x) for x in m.group(1).split(",") if x}


def _table_rows(heading: str) -> list[list[str]]:
    """Cells of the markdown table that follows ``heading`` (header and rule rows dropped)."""
    block = _TEXT.split(heading, 1)[1]
    rows = []
    for line in block.splitlines()[1:]:
        if not line.startswith("|"):
            if rows:
                break
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if set("".join(cells)) <= set("-: "):
            continue
        rows.append(cells)
    return rows[1:]


def test_doc_is_ascii_and_lf() -> None:
    assert _RAW.isascii(), "docs/AGENTS.md must be 7-bit ASCII"
    assert b"\r" not in _RAW, "docs/AGENTS.md must use LF only"


def test_roster_modules_and_architecture_map_resolve() -> None:
    tracked = _tracked()
    roster = _table_rows("## Agent roster")
    assert len(roster) == 8, "the roster names Agents 0 through 7"
    for cells in roster:
        module = cells[2].strip("`")
        rel = "agents/" + module
        if module.endswith("/"):
            assert any(p.startswith(rel) for p in tracked), rel
        else:
            assert rel in tracked, rel
    for rel in ("ops/rc_supervisor.py", "agents/supervisor.py"):
        assert rel in tracked, rel
        assert "`" + rel + "`" in _TEXT, rel
    amap = _TEXT.split("## Architecture map", 1)[1]
    mapped = set(re.findall(r"^  (agent\d_\w+|state)/", amap, re.MULTILINE))
    dirs = {p.split("/")[1] for p in tracked if re.match(r"agents/agent\d_\w+/", p)}
    assert dirs and dirs <= mapped, "every tracked agents/agentN_* directory is in the architecture map"
    for name in mapped:
        assert (REPO_ROOT / "agents" / name).is_dir(), name


def test_gate_kinds_equal_the_scheduler_sets() -> None:
    env = _module_constants(_SCHED)
    hard, soft = env["HARD_GATES"], env["SOFT_AGENT0"]
    row = next(c for c in _table_rows("## Agent roster") if c[0].strip("*") == "1")[3]
    hard_doc = {int(x) for x in re.search(r"hard gates \(kinds ([0-9,]+)\)", row).group(1).split(",")}
    soft_doc = {int(x) for x in re.search(r"Agent 0 review for kind ([0-9]+)", row).group(1).split(",")}
    free_doc = {int(x) for x in re.search(r"ungated \(([0-9,]+)\)", row).group(1).split(",")}
    assert hard_doc == set(hard)
    assert soft_doc == set(soft)
    assert free_doc == set(range(1, 9)) - set(hard) - set(soft), "the ungated kinds are what the two gates leave"


def test_rejection_reasons_equal_the_evaluator_sets() -> None:
    env = _module_constants(_EVAL)
    row = next(c for c in _table_rows("## Agent roster") if c[0].strip("*") == "0")[3]
    dead = {int(x) for x in re.search(r"reasons ([0-9,]+) -> dead_letter", row).group(1).split(",")}
    retry = {int(x) for x in re.search(r"([0-9,]+) -> auto_retry_once", row).group(1).split(",")}
    assert dead == set(env["DEAD_LETTER_REASONS"])
    assert retry == set(env["RETRY_REASONS"])
    assert "6 criteria" in row
    assert len(dead | retry) == 6, "six criteria, each with exactly one disposition"


def test_ports_and_heartbeat_equal_the_supervisor_constants() -> None:
    common = _read(_COMMON)
    web = int(re.search(r'WEB_PORT = _env_port\("RC_PHASE3_WEB_PORT", ([0-9]+)\)', common).group(1))
    ws = int(re.search(r'WS_PORT = _env_port\("RC_PHASE3_WS_PORT", ([0-9]+)\)', common).group(1))
    assert f"`:{web}` HTTP + `:{ws}` WS" in _TEXT
    assert f":{web} HTTP + :{ws} WS" in _TEXT.split("## Architecture map", 1)[1]
    beat = _module_constants(_COMMON)["HEARTBEAT_INTERVAL"]
    m = re.search(r"heartbeats every ([0-9]+)s", _TEXT)
    assert m and float(m.group(1)) == float(beat)


def test_queue_log_row_states_compaction_not_unbounded_growth() -> None:
    env = _module_constants(_SCHED)
    assert env["_COMPACT_THRESHOLD_BYTES"] == 2 * 1024 * 1024
    assert "def _compact_loop" in _read(_SCHED), "the compaction thread the doc describes must exist"
    row = next(c for c in _table_rows("## `agents/state/` runtime files") if c[0] == "`task_queue.jsonl`")[1]
    assert "unbounded" not in row.lower(), "the scheduler compacts the log; the doc must not say it grows unbounded"
    assert "compact" in row.lower()
    assert "2 MB" in row


def test_state_files_tracked_and_ignored_as_the_doc_says() -> None:
    tracked = _tracked()
    for cells in _table_rows("## `agents/state/` runtime files"):
        name = cells[0].strip("`")
        rel = "agents/state/" + name
        if name == "resolved_decisions.json":
            assert rel in tracked
            continue
        assert rel not in tracked, rel + " is runtime state, never tracked"
        ignored = subprocess.run(["git", "check-ignore", "-q", rel], cwd=REPO_ROOT, check=False).returncode
        assert ignored == 0, rel + " must be gitignored"
    version = json.loads(_read("agents/state/resolved_decisions.json"))["version"]
    assert _module_constants(_COMMON)["EXPECTED_DECISIONS_VERSION"] == version
    assert f"phase3-{version.split('phase3-', 1)[1]}" in _TEXT


def test_named_constants_and_routes_exist_in_code() -> None:
    assert "MATCHUP_ACTIVATE_THRESHOLD" in _TEXT
    assert isinstance(_module_constants("agents/agent4_coach_mentor/analyzer.py")["MATCHUP_ACTIVATE_THRESHOLD"], int)
    http = _read("agents/_supervisor_http.py")
    for route in ("/api/analyze", "/api/locked-champion"):
        assert "`" + route + "`" in _TEXT, route
        assert route in http, route
    assert "http://127.0.0.1:8890/api/analyze" in _read("dashboard/routes_state.py")
    assert "~80%" in _TEXT and "~80%" in _read("agents/agent7_context/input_parser.py")
    assert "agents/agent6_auditor/source_quality.json" in _tracked()
    assert "source_quality.json" in _TEXT


def test_table_parser_and_kind_probe_positive_control() -> None:
    """The helpers must read a table and a constant set the way the tests above rely on."""
    assert [c[0] for c in _table_rows("## Agent roster")][:2] == ["**0**", "**1**"]
    assert _doc_kinds("hard gates") == {1, 7, 8}
    assert _module_constants(_EVAL)["DEAD_LETTER_REASONS"] == {1, 2, 3, 6}
