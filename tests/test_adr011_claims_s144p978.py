r"""S144-P-978 - the task, file and reader claims in ADR-011 are pinned against the tree.

``docs/adr/ADR-011-one-pc-consolidation.md`` is the record of the Game-PC -> Legion move. Read against the tree
(2026-11-14), three of its sentences no longer hold and nothing said so:

  * Decision 2 says the LCU agent, the Live Client relay and the hotkey listener "now run on Legion as ONLOGON
    scheduled tasks (RC-LCUAgent, RC-LiveClientRelay, RC-HotkeyListener)". The 2026-10-31 launcher cutover
    unregistered those tasks; the rc-shell service host (``ops/launcher/services.json``) starts all three, and
    ``docs/ARCHITECTURE.md`` says so in its agent table.
  * Decision 1 lists seven readers of ``core.game_host.GAME_HOST`` and says a flip needs no change "to nine files".
    Twelve non-test modules import it today; the vision relay and frame modules, the OBS recorder, the hotkey
    listener, the TFT icon cache and a gated probe are among the ones the list never named, and one the list does
    name (``coaches/_base_coach.py``) stopped importing it when its unused :2999 reader went (S144-P-1105).
  * "Peer stays as the sole cross-Claude peer" and "the Peer bridge" were true on 2026-06-20; the bridge is
    decommissioned (ADR-012).

The record keeps its original sentences (an ADR is dated); this module pins that a dated Update names each change
and that every fact the Update states is read from the code, never from the record:

  * the Update section exists, names the launcher cutover date and ``ops/launcher/services.json``, and names
    ADR-012 for the bridge;
  * ``ops/launcher/services.json`` lists ``lcu_agent``, ``liveclient_relay`` and ``hotkey_listener`` with argv
    ``tools/<name>.py``, and no registered-task name from the record is claimed to be live;
  * ``core/game_host.py`` defaults to loopback and reads ``RC_GAME_HOST``; each module the original Decision 1
    names still imports ``GAME_HOST`` except the one the Update names as dropped; the importer census (non-test
    modules importing ``core.game_host``) equals
    the set the Update names, so a new reader or a dropped one fails here until the Update is refreshed;
  * the self-heal numbers the 2026-06-02 section quotes (stale after 2 s, one attempt per 1.5 s) are the
    constants in ``vision_server/_relay.py``, and a remote ``GAME_HOST`` disables the self-read.

Not pinned (named so a gap is not read as covered): the OBS Display Capture advice and the hardware trade-offs.
"""
from __future__ import annotations

import ast
import json
import re

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

_ADR = "docs/adr/ADR-011-one-pc-consolidation.md"
_NAMED_READERS = (
    "game_reader/poller.py",
    "lcu/lcu_client.py",
    "lcu/lcu_pregame.py",
    "lcu/lcu_postgame_collector.py",
    "dashboard/builders.py",
    "tft/tft_state_reader.py",
)
# Named by Decision 1, no longer an importer (S144-P-1105 removed its only use); the Update must say so.
_DROPPED_READERS = ("coaches/_base_coach.py",)
_AGENTS = ("lcu_agent", "liveclient_relay", "hotkey_listener")


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _update_section(text: str) -> str:
    m = re.search(r"^## Update 2026-11-14\b.*$", text, re.M)
    assert m, "ADR-011 has no '## Update 2026-11-14' section"
    rest = text[m.end():]
    nxt = re.search(r"^## ", rest, re.M)
    return rest[: nxt.start()] if nxt else rest


def _imports_game_host(rel: str) -> bool:
    tree = ast.parse(_read(rel))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "core.game_host":
            return True
        if isinstance(node, ast.Import) and any(a.name == "core.game_host" for a in node.names):
            return True
    return False


def _importers() -> list[str]:
    out = []
    for path in repo_files():
        rel = relative_posix(path)
        if rel.startswith(("tests/", "agents/agent3_testing/", "ops/fleet_kit/")) or "/tests/" in rel:
            continue
        if rel == "core/game_host.py":
            continue
        if _imports_game_host(rel):
            out.append(rel)
    return sorted(out)


def test_update_names_the_cutover_and_the_service_manifest():
    upd = _update_section(_read(_ADR))
    assert "2026-10-31" in upd
    assert "ops/launcher/services.json" in upd
    for name in ("RC-LCUAgent", "RC-LiveClientRelay", "RC-HotkeyListener"):
        assert name in upd, f"the Update must name {name} as the unregistered task"
    assert re.search(r"unregister", upd, re.I)
    assert "ADR-012" in upd


def test_service_manifest_runs_the_three_agents():
    manifest = json.loads(_read("ops/launcher/services.json"))
    by_name = {s["name"]: s for s in manifest["services"]}
    for name in _AGENTS:
        assert name in by_name, f"services.json lost {name}"
        assert by_name[name]["argv"] == [f"tools/{name}.py"]
        assert (REPO_ROOT / "tools" / f"{name}.py").is_file()


def test_game_host_defaults_to_loopback_from_the_env_var():
    from core import game_host

    assert game_host.ENV_VAR == "RC_GAME_HOST"
    assert game_host.DEFAULT_GAME_HOST == "127.0.0.1"
    assert (REPO_ROOT / "tests" / "test_game_host.py").is_file()


def test_every_reader_the_decision_names_still_imports_game_host():
    missing = [rel for rel in _NAMED_READERS if not _imports_game_host(rel)]
    assert not missing, missing
    assert len(_NAMED_READERS) + len(_DROPPED_READERS) == 7  # Decision 1 names seven readers


def test_a_dropped_reader_is_named_as_dropped_in_the_update():
    upd = _update_section(_read(_ADR))
    for rel in _DROPPED_READERS:
        assert (REPO_ROOT / rel).is_file(), rel
        assert not _imports_game_host(rel), f"{rel} imports game_host again: move it back to _NAMED_READERS"
        assert f"`{rel}`, no longer imports it" in upd, rel


def test_the_update_names_exactly_the_importer_census():
    upd = _update_section(_read(_ADR))
    census = _importers()
    assert len(census) >= len(_NAMED_READERS)  # an empty walk would pass the set test below
    named = sorted(set(re.findall(r"`([A-Za-z0-9_./]+\.py)`", upd)) & set(census))
    assert named == census, {"unnamed": sorted(set(census) - set(named))}
    stated = re.search(r"(\d+)\s+non-test\s+modules\s+import", upd)
    assert stated and int(stated.group(1)) == len(census), (stated and stated.group(0), len(census))


def test_self_heal_numbers_are_the_relay_constants():
    from vision_server import _relay

    assert _relay._SELF_READ_STALE_S == 2.0
    assert _relay._SELF_READ_MIN_INTERVAL_S == 1.5
    assert {"127.0.0.1", "localhost"} <= set(_relay._LOCAL_HOSTS)
    text = _read(_ADR)
    assert ">2s" in text and "1.5s" in text
    src = _read("vision_server/_relay.py")
    assert "GAME_HOST in _LOCAL_HOSTS" in src


def test_the_original_sentences_are_kept():
    body = _read(_ADR).split("## Update 2026-11-14")[0]
    assert "ONLOGON scheduled tasks" in body  # a dated record: the Update corrects, never rewrites
    assert "Peer stays as the sole cross-Claude peer" in body
