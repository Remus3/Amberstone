"""S144-P-1279 - the rc-cause line's own fixed text never moves the kit's cause.

ops/loop/usage_cause.annotate() appends its line to the child's stderr inside RC's
`run` seam, and since kit v31 (FI-A3) the vendored fleet_headless reads that same
stderr twice more after the run: classify_cause() names the row's "cause" from it, and
classify_limit() / proxy_text_seen() read it for a usage-limit refusal (the account
fallback) and the proxy's pinned-unavailable text (a live proxy probe). RC's line is a
report, so the words RC itself authors in it - the prefix, the "with result subtype
success; result: ...; last tool: ..." frame, "(empty)" and NO_TOOL - must add nothing
any of those three readers can see. A wording edit that says "error:", "failed",
"exception", "network" or "limit reached" would silently reclassify every rc-not-0
success run, so this pins it: for every POSIX exit code 1..255, a neutral result and
no tool, the annotated stderr classifies exactly as the bare one ("other", no limit,
no proxy text), and the same holds through the REAL kit's usage row.

What this does NOT pin (measured 2026-12-17, filed as S144-P-1280): the line's two
VARIABLE parts are classifiable. A tool name such as "mcp__x__authenticate" reads as
"auth", "..network.." as "proxy", "..fatal.." as "tool-crash"; and a Windows exit code
of 401 / 429 / 502 matches the kit's whole-word 40[13] / 429 / 50[234] patterns. Those are
the run's own data, not RC's wording, and the fix is a kit or format decision.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from subprocess import CompletedProcess

import pytest

from ops.loop import fleet_route
from ops.loop import usage_cause as UC
from tests._module_view import bind_subprocess

_KIT = Path(__file__).resolve().parents[1] / "ops" / "fleet_kit" / "fleet_headless.py"
_NEUTRAL = "All done."


def _kit():
    spec = importlib.util.spec_from_file_location("rc_p1279_fleet_headless", _KIT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def kit():
    return _kit()


def _readers(kit, stderr, res):
    """The three kit readers over the text the kit itself joins (stderr, result)."""
    text = "\n".join(x for x in (stderr, res) if isinstance(x, str))
    return (kit.classify_cause(text), kit.classify_limit(text), kit.proxy_text_seen(text))


def _annotated(rc, result_text, denials=()):
    res = {"type": "result", "subtype": "success", "result": result_text,
           "permission_denials": [{"tool_name": n} for n in denials]}
    proc = CompletedProcess(["c"], rc, stdout=json.dumps(res), stderr="")
    line = UC.annotate(proc)
    assert line is not None and proc.stderr == line + "\n"
    return proc.stderr


@pytest.mark.parametrize("result_text", [_NEUTRAL, "", "\n\n"])
def test_the_fixed_wording_adds_nothing_the_kit_readers_see(kit, result_text):
    bare = _readers(kit, "", result_text)
    assert bare == ("other", None, False)
    for rc in range(1, 256):
        err = _annotated(rc, result_text)
        assert ("(empty)" in err) == (not result_text.strip())
        assert UC.NO_TOOL in err
        assert _readers(kit, err, result_text) == bare, (rc, err)


def test_a_neutral_tool_name_adds_nothing_either(kit):
    for tool in ("Bash", "Edit", "Read", "Write", "Grep", "Glob", "Agent"):
        err = _annotated(1, _NEUTRAL, (tool,))
        assert err.rstrip("\n").endswith("last tool: " + tool)
        assert _readers(kit, err, _NEUTRAL) == ("other", None, False), tool


def test_the_probe_can_see_a_cause_word_so_the_neutral_pass_is_not_vacuous(kit):
    # Positive control: the same readers DO move on a cause word in the same position,
    # so the passes above are a property of RC's wording, not of a blind reader.
    reworded = _annotated(1, _NEUTRAL).replace("with result subtype", "with exception, subtype")
    assert _readers(kit, reworded, _NEUTRAL)[0] == "tool-crash"
    assert _readers(kit, _annotated(1, _NEUTRAL, ("mcp__x__network",)), _NEUTRAL)[0] == "proxy"


class _Rec:
    def __init__(self, stdout, rc):
        self.stdout, self.rc = stdout, rc

    def __call__(self, argv, **kw):
        return CompletedProcess(args=argv, returncode=self.rc, stdout=self.stdout, stderr="")


def test_the_real_kit_row_keeps_cause_other_with_the_line_in_the_detail(monkeypatch, tmp_path):
    res = {"type": "result", "subtype": "success", "is_error": False, "result": _NEUTRAL,
           "permission_denials": [{"tool_name": "Edit"}]}
    for mod in (fleet_route, fleet_route.kit()):
        bind_subprocess(monkeypatch, mod, run=_Rec(json.dumps(res), 1))
    fleet_route.spawn("TASK", caller="t", note="lane-s144-repo", root=tmp_path)
    rows = (tmp_path / "ops/loop/control/headless_usage.jsonl").read_text(
        encoding="utf-8").splitlines()
    row = json.loads(rows[-1])
    want = "rc-cause: rc 1 with result subtype success; result: All done.; last tool: Edit"
    assert row["rc"] == 1
    assert row["cause"] == "other"
    assert row["error"] == "other; rc 1; " + want
    assert row["limit"] is None
    assert "limit_probe" not in row and "limit_source" not in row
