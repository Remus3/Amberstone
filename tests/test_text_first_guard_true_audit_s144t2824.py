"""tools/text_first_guard.py first true-audit pass (S144-T-2824..2826).

S144-T-2824: the reason (a deny then, a hint since 2026-12-24) echoed the RAW TEXT_FIRST_FLAG value. An
accepted absolute override put a machine path (drive letter, checkout
directory) into the model's context, from where it can reach a note or a
tracked file, and an accepted `..` spelling was echoed un-normalised. The
reason now names the accepted flag as its repo-relative POSIX path.

S144-T-2825: a TEXT_FIRST_STATE_HINT ending in a full stop rendered "..";
the hint's own trailing full stops are dropped before the clause adds one.

S144-T-2826: the settings-template matcher and HINT_TOOLS were not pinned
together. A tool added to HINT_TOOLS without the matcher never reaches the
guard (inert hint); a matcher entry outside HINT_TOOLS spawns an interpreter
per call for nothing.

Same harness as tests/test_text_first_guard.py: a COPY of the guard in a
throwaway repo root under tmp_path, run as a child with JSON on stdin.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.test_text_first_guard import SCRAPE, _hint_text, _load, _repo, _run, _touch

PAYLOAD = json.dumps({"tool_name": SCRAPE})
ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "ops" / "claude_settings.example.json"


# ---------------------------------------------------------------- S144-T-2824

def test_an_absolute_override_is_named_repo_relative_not_by_machine_path(tmp_path):
    root = _repo(tmp_path)
    (root / "ops" / "runtime").mkdir(parents=True)
    absolute = root / "ops" / "runtime" / "host.flag"
    reason = _hint_text(_run(PAYLOAD, tmp_path, TEXT_FIRST_FLAG=str(absolute)))
    assert "create ops/runtime/host.flag." in reason, reason
    assert str(tmp_path) not in reason
    assert tmp_path.name not in reason, "no machine directory reaches the model"


@pytest.mark.parametrize("value", [
    "ops/runtime/../runtime/host.flag", str(Path("ops", "runtime", "host.flag")),
    "./ops/runtime/host.flag",
])
def test_an_accepted_override_is_named_normalised(value, tmp_path):
    (_repo(tmp_path) / "ops" / "runtime").mkdir(parents=True)
    reason = _hint_text(_run(PAYLOAD, tmp_path, TEXT_FIRST_FLAG=value))
    assert reason.endswith("create ops/runtime/host.flag."), reason


def test_an_override_below_a_subdirectory_is_named_with_forward_slashes(tmp_path):
    root = _repo(tmp_path)
    (root / "ops" / "runtime").mkdir(parents=True)
    value = str(root / "ops" / "runtime" / "sub" / "host.flag")
    reason = _hint_text(_run(PAYLOAD, tmp_path, TEXT_FIRST_FLAG=value))
    assert reason.endswith("create ops/runtime/sub/host.flag."), reason


def test_the_named_override_is_the_file_that_switches_the_guard_off(tmp_path):
    """The path the reason tells the model to create IS the escape flag."""
    root = _repo(tmp_path)
    (root / "ops" / "runtime").mkdir(parents=True)
    value = str(root / "ops" / "runtime" / ".." / "runtime" / "sub.flag")
    reason = _hint_text(_run(PAYLOAD, tmp_path, TEXT_FIRST_FLAG=value))
    named = reason.rsplit("create ", 1)[1].rstrip(".")
    _touch(root / named)
    proc = _run(PAYLOAD, tmp_path, TEXT_FIRST_FLAG=value)
    assert (proc.returncode, proc.stdout) == (0, ""), named


# ---------------------------------------------------------------- S144-T-2825

@pytest.mark.parametrize("hint", [
    "read health.json.", "read health.json...", "read health.json. ", "read health.json . ",
])
def test_a_hint_ending_in_a_full_stop_is_not_doubled(hint, tmp_path):
    reason = _hint_text(_run(PAYLOAD, tmp_path, TEXT_FIRST_STATE_HINT=hint))
    assert "Runtime state -> read health.json. To silence" in reason, reason
    assert ".." not in reason


def test_a_hint_of_only_full_stops_drops_the_clause(tmp_path):
    reason = _hint_text(_run(PAYLOAD, tmp_path, TEXT_FIRST_STATE_HINT=" .. "))
    assert "Runtime state" not in reason, reason


# ---------------------------------------------------------------- S144-T-2826

def _guard_matchers() -> list[str]:
    data = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    found = []
    for event, groups in data["hooks"].items():
        for group in groups:
            for hook in group.get("hooks", []):
                if "tools/text_first_guard.py" in hook.get("command", ""):
                    assert event == "PreToolUse", event
                    found.append(group.get("matcher", ""))
    return found


def test_the_template_matcher_is_exactly_the_hint_list():
    matchers = _guard_matchers()
    assert len(matchers) == 1, matchers
    assert set(matchers[0].split("|")) == set(_load().HINT_TOOLS)


def test_every_hint_tool_is_a_literal_matcher_token():
    """A regex metacharacter in a name would widen or break the matcher."""
    for name in _load().HINT_TOOLS:
        assert name.replace("_", "").replace("-", "").isalnum(), name
