r"""S144-P-979 - the build-state claims in ADR-016 are pinned against the tree.

``docs/adr/ADR-016-local-match-recording.md`` is the record of the decision to drive the operator's OBS over
obs-websocket. Read against the tree (2026-11-14), the Decision holds but four sentences do not, and nothing said so:

  * the Context says "Production code has NO record call today"; ``core/obs_recorder.py`` sends StartRecord and
    StopRecord;
  * the Decision says the replay buffer "follows the same rule" and the disk guard stops it; no module sends
    StartReplayBuffer, StopReplayBuffer or SaveReplayBuffer (``core/highlight_reel.py`` returns a descriptor only);
  * "N consecutive transport failures" is two counters, 20 Live Client and 5 OBS;
  * "behind the existing auth" is a token gate that is open when ``RC_DASH_TOKEN`` is unset;
  * the retention module is imported by no non-test module, so its dry-run default is also "nothing runs it".

The record keeps its original sentences; this module pins that a dated Update names each change and that every
fact the Update states is read from the code:

  * the Update section exists and names each of the five changes;
  * the original sentences are kept;
  * the record call, the config default, the two failure counters, the auth gate, the replay-buffer absence and the
    retention importer set are measured from code, not from the record;
  * the numbers the Decision quotes (20 / 2 / 8 / 60 GB, 5.0 MB/s, 60 s, 14 days) are the code's constants.

Not pinned (named so a gap is not read as covered): the OBS-side hazards (resolution swap, keyframe interval) and
the single batched operator ask.
"""
from __future__ import annotations

import ast
import json
import re

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

_ADR = "docs/adr/ADR-016-local-match-recording.md"
_REPLAY_REQUESTS = ("StartReplayBuffer", "StopReplayBuffer", "SaveReplayBuffer")
_RETENTION_PIN = ("core/vod_retention.py",)


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _update_section(text: str) -> str:
    m = re.search(r"^## Update 2026-11-14\b.*$", text, re.M)
    assert m, "ADR-016 has no '## Update 2026-11-14' section"
    rest = text[m.end():]
    nxt = re.search(r"^## ", rest, re.M)
    return rest[: nxt.start()] if nxt else rest


def _production_files() -> list[str]:
    out = []
    for path in repo_files():
        rel = relative_posix(path)
        if rel.startswith(("tests/", "agents/agent3_testing/", "ops/fleet_kit/")) or "/tests/" in rel:
            continue
        out.append(rel)
    return sorted(out)


def _string_constants(rel: str) -> set[str]:
    tree = ast.parse(_read(rel))
    return {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}


def _imports_module(rel: str, module: str) -> bool:
    pkg, _, leaf = module.rpartition(".")
    tree = ast.parse(_read(rel))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.module == module:
                return True
            if node.module == pkg and any(a.name == leaf for a in node.names):
                return True
        if isinstance(node, ast.Import) and any(a.name == module for a in node.names):
            return True
    return False


def test_the_finders_see_a_real_import_and_a_real_constant(tmp_path, monkeypatch):
    """Positive control: an empty scan would pass the two absence tests above."""
    (tmp_path / "a.py").write_text("from core import vod_retention\nx = 'StartReplayBuffer'\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("import core.vod_retention\n", encoding="utf-8")
    (tmp_path / "c.py").write_text("from core.vod_retention import apply\n", encoding="utf-8")
    (tmp_path / "d.py").write_text("'''StartReplayBuffer in prose'''\nimport os\n", encoding="utf-8")
    monkeypatch.setitem(globals(), "REPO_ROOT", tmp_path)
    assert [_imports_module(n, "core.vod_retention") for n in ("a.py", "b.py", "c.py", "d.py")] == [
        True, True, True, False]
    assert _string_constants("a.py") & set(_REPLAY_REQUESTS)
    assert not _string_constants("d.py") & set(_REPLAY_REQUESTS)


def test_update_names_each_change():
    upd = _update_section(_read(_ADR))
    assert "S144-P-979" in _read(_ADR)
    for needle in ("StartRecord", "StopRecord", "core/obs_recorder.py", "obs.record.enabled",
                   "StartReplayBuffer", "StopReplayBuffer", "SaveReplayBuffer", "core/highlight_reel.py",
                   "core/moment_marks.py", "20 Live Client", "5 OBS", "RC_DASH_TOKEN", "X-RC-Token",
                   "core/vod_retention.py", "dry-run", "push-only"):
        assert needle in upd, f"the Update must name {needle}"


def test_the_original_sentences_are_kept():
    body = _read(_ADR).split("## Update 2026-11-14")[0]
    assert "Production code has NO record call today" in body  # a dated record: the Update corrects, never rewrites
    assert "The replay buffer follows the same rule" in body
    assert "behind the existing auth" in body


def test_a_record_call_exists_and_is_opt_in_default_off():
    src = _read("core/obs_recorder.py")
    assert 'self._req("StartRecord")' in src
    assert 'self._req("StopRecord")' in src
    cfg = json.loads(_read("config/coach_settings.example.json"))
    assert cfg["obs"]["record"]["enabled"] is False
    assert cfg["obs"]["enabled"] is False


def test_every_module_the_update_names_is_tracked():
    for rel in ("core/obs_recorder.py", "core/disk_guard.py", "core/vod_alignment.py", "core/vod_retention.py",
                "dashboard/routes_recordings.py", "core/highlight_reel.py", "core/moment_marks.py",
                "core/lcu_events.py"):
        assert (REPO_ROOT / rel).is_file(), rel


def test_no_module_sends_a_replay_buffer_request():
    files = _production_files()
    assert "core/obs_recorder.py" in files  # an empty walk must not pass
    holders = sorted(rel for rel in files if rel.endswith(".py") and _string_constants(rel) & set(_REPLAY_REQUESTS))
    # The one place the name is a value is the descriptor a future producer may act on; no module sends it.
    assert holders == ["core/highlight_reel.py"], holders
    assert not _string_constants("core/obs_recorder.py") & set(_REPLAY_REQUESTS)
    assert '"request": "SaveReplayBuffer"' in _read("core/highlight_reel.py")


def test_the_two_failure_counters_are_20_and_5():
    from core import obs_recorder

    assert obs_recorder._DEFAULTS["liveclient_failures_to_stop"] == 20
    assert obs_recorder._DEFAULTS["obs_failures_to_stop"] == 5
    assert obs_recorder._DEFAULTS["poll_s"] == 1.0
    from core import liveclient_cache

    assert liveclient_cache._DEFAULT_POLL_S == 0.5
    cfg = json.loads(_read("config/coach_settings.example.json"))["obs"]["record"]
    assert cfg["liveclient_failures_to_stop"] == 20 and cfg["obs_failures_to_stop"] == 5


class _Handler:
    def __init__(self, headers):
        self.headers = headers


def test_the_auth_gate_is_open_without_a_token_and_exact_with_one(monkeypatch):
    from dashboard import routes_recordings as rr

    monkeypatch.delenv("RC_DASH_TOKEN", raising=False)
    assert rr._auth_ok(_Handler({})) is True
    monkeypatch.setenv("RC_DASH_TOKEN", "  ")
    assert rr._auth_ok(_Handler({})) is True
    monkeypatch.setenv("RC_DASH_TOKEN", "synthetic-token")
    assert rr._auth_ok(_Handler({})) is False
    assert rr._auth_ok(_Handler({"X-RC-Token": "wrong"})) is False
    assert rr._auth_ok(_Handler({"X-RC-Token": "synthetic-token"})) is True


def test_retention_is_imported_by_no_non_test_module_and_defaults_to_dry_run():
    importers = [rel for rel in _production_files()
                 if rel.endswith(".py") and rel not in _RETENTION_PIN
                 and _imports_module(rel, "core.vod_retention")]
    assert importers == [], importers
    assert any(rel.endswith("vod_retention.py") for rel in _production_files())
    import inspect

    from core import vod_retention

    assert inspect.signature(vod_retention.apply).parameters["dry_run"].default is True
    assert vod_retention.DEFAULT_KEEP_DAYS == 14.0
    assert vod_retention.DEFAULT_CAP_BYTES == 60 * 10**9


def test_the_decision_numbers_are_the_disk_guard_constants():
    from core import disk_guard as dg

    gb = 10**9
    assert gb == dg.GB
    assert 20 * gb == dg.FLOOR_BYTES
    assert 2 * gb == dg.FINALIZE_BUFFER_BYTES
    assert 8 * gb == dg.START_HEADROOM_BYTES
    assert 60 * gb == dg.CAP_BYTES
    assert dg.FALLBACK_RATE_BPS == 5.0e6
    assert dg.CHECK_INTERVAL_S == 60.0
    assert dg.start_precondition(27 * gb, 0)[0] is False
    assert dg.start_precondition(28 * gb, 0)[0] is True
    assert dg.start_precondition(100 * gb, 53 * gb)[0] is False
    text = _read(_ADR)
    for phrase in ("Floor 20 GB", "finalize buffer\n  2 GB", "floor + 8 GB", "60 GB cap", "5.0 MB/s", "14 days"):
        assert phrase in text, phrase


def test_the_known_limit_is_stated_in_the_recorder():
    assert "push-only" in _read("core/obs_recorder.py")
    assert "InProgress" in _read("core/obs_recorder.py")
