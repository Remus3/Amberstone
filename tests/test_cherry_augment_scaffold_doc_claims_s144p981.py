"""S144-P-981 - the claims in ``docs/CHERRY_AUGMENT_SCAFFOLD_NOTES.md`` are pinned against the tree.

``tests/test_set_augment_intent_handler.py`` tests the handler; nothing tested the page that explains it. Read
against the tree (2026-11-14) the page had drifted:

  * it cited the handler as ``tools/gamepc_lcu_agent.py:1179`` (the file is gone; the branch is in
    ``tools/lcu_agent.py``) and a ``docs/LIVE_GAME_GATED_SYNC.md:1072`` flag (the flag moved);
  * it described the failure envelope as ``{"ok": False, "tried": [...]}`` and the success envelope as
    ``{"ok": True, "endpoint": ...}`` - the real replies also carry ``err``, ``augment_id``, ``slot`` and ``resp``;
  * it called the dispatch chain "dashboard -> :8889 vision -> Game-PC agent", but the vision relay is a pipe with no
    allowlist of its own (``dashboard/routes_loadout.py`` says so) and the agent is on the one box;
  * it quoted a ~50-200 ms vs ~10-30 ms timing that was an estimate, never measured, and said the handler is
    "allowlist-routable without any RC restart", which the allowlist cannot promise.

Pinned here, every value read from the code and never from the page:
  * the page carries no ``file:NNN`` line cite and its Status names this id and this file;
  * every backticked repo path resolves, except the one retired path the banner names (which must stay absent);
  * the numbered endpoint chain on the page equals the ``attempts`` tuple of the handler, method and path, in order;
  * the request body keys, the two input refusals and both reply envelopes are what the page says (driven through the
    handler with a stubbed ``lcu_request``, and first-2xx-wins stops the chain);
  * ``set_augment_intent`` is in the dashboard allowlist and its payload schema is ``augment_id`` / ``slot`` ints;
  * the vision relay is a pipe (a ``lcu_queue_command`` and ``_post_lcu_cmd`` exist, no allowlist name in ``vision_server``);
  * the gated live test class and its three env vars exist where the page names them;
  * a positive-control probe proves the cite regex and the chain extractor catch a planted drift.
"""
from __future__ import annotations

import ast
import importlib.util
import re
import sys
from unittest.mock import patch

from tests._repo_walk import REPO_ROOT

_DOC = "docs/CHERRY_AUGMENT_SCAFFOLD_NOTES.md"
_TEXT = (REPO_ROOT / _DOC).read_text(encoding="utf-8")
_SELF = "tests/test_cherry_augment_scaffold_doc_claims_s144p981.py"
_AGENT = "tools/lcu_agent.py"
_RETIRED = "tools/gamepc_lcu_agent.py"
_CITE_RE = re.compile(r"[\w/.-]+\.(?:py|md|js|css|mjs|json|html|ps1):\d+")
_FLAT = " ".join(_TEXT.split())


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _handler_attempts(source: str) -> list[tuple[str, str]]:
    """The ``attempts`` tuple assigned inside the ``set_augment_intent`` branch of ``execute_command``."""
    tree = ast.parse(source)
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "execute_command")
    for node in ast.walk(fn):
        if (isinstance(node, ast.If) and isinstance(node.test, ast.Compare)
                and isinstance(node.test.comparators[0], ast.Constant)
                and node.test.comparators[0].value == "set_augment_intent"):
            for sub in ast.walk(node):
                if (isinstance(sub, ast.Assign) and any(getattr(t, "id", "") == "attempts" for t in sub.targets)
                        and isinstance(sub.value, ast.Tuple)):
                    return [(e.elts[0].value, e.elts[1].value) for e in sub.value.elts]
    raise AssertionError("no attempts tuple in the set_augment_intent branch of execute_command")


def _doc_chain(text: str) -> list[tuple[str, str]]:
    start = text.index("## Endpoint priority chain")
    end = text.index("## Live verification recipe")
    return re.findall(r"^\d\. `(PATCH|POST) (/[\w/.-]+)`", text[start:end], flags=re.M)


def _load_agent():
    spec = importlib.util.spec_from_file_location("_lcu_agent_s144p981", REPO_ROOT / _AGENT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.modules.pop(spec.name, None)
    return mod


def test_the_page_carries_no_line_cite():
    hits = _CITE_RE.findall(_TEXT)
    assert not hits, f"the page cites file:line (cite by symbol): {hits}"


def test_the_status_names_this_id_and_its_pin():
    assert "S144-P-981" in _TEXT
    assert _SELF in _TEXT
    assert (REPO_ROOT / _SELF).is_file()


def test_every_backticked_repo_path_resolves_and_the_retired_one_stays_absent():
    paths = set(re.findall(
        r"`((?:core|tools|docs|tests|coaches|dashboard|web|modes|agents|ops|vision_server)/[\w./-]+\.(?:py|md|js|json))`",
        _TEXT))
    assert len(paths) >= 5, f"path extraction went vacuous: {sorted(paths)}"
    assert _RETIRED in paths, "the banner stopped naming the retired agent path: re-read the banner claim"
    assert not (REPO_ROOT / _RETIRED).exists(), f"{_RETIRED} is back: the banner's 'does not exist' is false"
    missing = sorted(p for p in paths - {_RETIRED} if not (REPO_ROOT / p).is_file())
    assert not missing, f"the page names paths that do not exist: {missing}"


def test_the_numbered_chain_is_the_handlers_attempts_tuple():
    code = _handler_attempts(_read(_AGENT))
    doc = _doc_chain(_TEXT)
    assert len(code) == 4, code
    assert doc == code, f"page chain {doc} != handler chain {code}"
    assert [m for m, _ in code].count("PATCH") == 3 and code[-1][0] == "POST"
    assert "three PATCH, one POST" in _FLAT


def test_the_chain_extractor_and_cite_regex_catch_planted_drift():
    src = _read(_AGENT)
    first = '("PATCH", "/lol-cherry-game-intra-event/v1/augment-select"),'
    second = '("PATCH", "/lol-cherry/v1/augment-select"),'
    assert first in src and second in src
    swapped = src.replace(first, "@@A@@").replace(second, first).replace("@@A@@", second)
    assert _handler_attempts(swapped) != _doc_chain(_TEXT), "a swapped chain would pass: the extractor is blind"
    assert _CITE_RE.findall("see tools/gamepc_lcu_agent.py:1179 and docs/LIVE_GAME_GATED_SYNC.md:1072")


def test_the_handler_refusals_envelopes_and_first_2xx_wins():
    agent = _load_agent()
    # refusals: no LCU call, the exact strings the page quotes
    with patch.object(agent, "lcu_request") as req:
        assert agent.execute_command({"cmd": "set_augment_intent"}) == {"ok": False, "err": "no augment_id"}
        bad = agent.execute_command({"cmd": "set_augment_intent", "augment_id": 5, "slot": 4})
        assert bad == {"ok": False, "err": "bad slot 4 (want 0-3)"}
        req.assert_not_called()
    assert '`"no augment_id"`' in _FLAT and "`augment_id <= 0`" in _FLAT
    assert "(want 0-3)" in _FLAT and "slot outside 0-3" in _FLAT
    # success: first 2xx wins, body keys are augmentId / slotIndex
    calls = []

    def second_ok(method, path, body=None):
        calls.append((method, path, body))
        return ({"done": True}, None) if len(calls) == 2 else (None, "HTTP 404")

    with patch.object(agent, "lcu_request", side_effect=second_ok):
        ok = agent.execute_command({"cmd": "set_augment_intent", "augment_id": 7, "slot": 2})
    assert len(calls) == 2, "the chain kept going after a 2xx"
    assert all(c[2] == {"augmentId": 7, "slotIndex": 2} for c in calls)
    assert set(ok) == {"ok", "augment_id", "slot", "endpoint", "resp"} and ok["ok"] is True
    assert ok["endpoint"] == "PATCH /lol-cherry/v1/augment-select"
    for key in ('"augment_id"', '"slot"', '"endpoint"', '"resp"'):
        assert key in _TEXT.split("Inspect the response envelope")[1].split("4.")[0], key
    assert '`{"augmentId": <int>, "slotIndex": 0..3}`' in _FLAT
    # failure: every attempt tried, one "<METHOD> <path> -> <error>" string each
    with patch.object(agent, "lcu_request", return_value=(None, "HTTP 404")):
        fail = agent.execute_command({"cmd": "set_augment_intent", "augment_id": 7, "slot": 0})
    assert set(fail) == {"ok", "err", "augment_id", "slot", "tried"} and fail["ok"] is False
    assert fail["err"] == "augment_intent_all_endpoints_failed"
    assert fail["tried"] == [f"{m} {p} -> HTTP 404" for m, p in _handler_attempts(_read(_AGENT))]
    assert '"err": "augment_intent_all_endpoints_failed"' in _FLAT
    assert '`"<METHOD> <path> -> <error>"`' in _FLAT


def test_the_dashboard_allowlist_and_payload_schema():
    from dashboard import routes_loadout as rl

    assert "set_augment_intent" in rl._LCU_ALLOWED_CMDS
    assert rl._LCU_CMD_SCHEMA["set_augment_intent"] == {"augment_id": "int", "slot": "int"}
    assert "`_LCU_ALLOWED_CMDS`" in _FLAT and "`augment_id` int, `slot` int" in _FLAT
    assert "/api/lcu-cmd" in _read("dashboard/routes_loadout.py") and "/api/lcu-cmd" in _TEXT


def test_the_vision_relay_is_a_pipe_and_the_agent_is_the_second_gate():
    http = _read("vision_server/_http.py")
    relay = _read("vision_server/_relay.py")
    assert "def _post_lcu_cmd" in http and "def lcu_queue_command" in relay
    for name in ("_LCU_ALLOWED_CMDS", "_LCU_CMD_SCHEMA"):
        assert name not in http and name not in relay, f"vision_server now holds {name}: the 'pipe' claim is stale"
    assert "a pipe, no allowlist of its own" in _FLAT
    agent = _read(_AGENT)
    assert "def execute_command(" in agent and '"unknown cmd' in agent
    assert "`execute_command` (the second gate, name-dispatched)" in _FLAT


def test_the_twin_doc_still_flags_the_stale_path():
    twin = _read("docs/LIVE_GAME_GATED_SYNC.md")
    assert "PATH IS STALE" in twin and "gamepc_lcu_agent.py" in twin
    assert 'the row that says "PATH IS STALE"' in _FLAT


def test_the_gated_live_test_and_its_env_vars_exist_where_the_page_names_them():
    live = _read("tests/test_set_augment_intent_handler.py")
    assert "class LiveAugmentSelectIntegrationTests" in live
    for var in ("RC_LIVE_ARENA", "RC_LIVE_AUG_ID", "RC_LIVE_AUG_SLOT"):
        assert var in live and var in _TEXT, var
    assert "tests/test_set_augment_intent_handler.py::LiveAugmentSelectIntegrationTests" in _TEXT.replace("\n   ", " ")
