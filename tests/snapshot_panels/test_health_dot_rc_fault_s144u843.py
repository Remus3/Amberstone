"""
tests/snapshot_panels/test_health_dot_rc_fault_s144u843.py
S144-U-843 (s144 uiux): a footer health dot that is yellow because of a recent
RC fault names that fault in its tooltip.

Measured at lane/uiux cf25a967d3: dashboard/routes_state.py
_serve_health_all turned the rollup yellow on a DevRuntime fault in the last
300 s (`rc_fatal_recent`) but did not serve that flag, so the dot read
"Health: needs a look" over lines that all read healthy (RC up, vision up,
Daemon Slayer up, cost in budget, nothing unmeasured). The rollup now serves
rc_fatal_recent and rc_fatal_age_s (tests/test_health_all_rc_fatal_s144u843.py)
and web/js/lib/health_dot_text.js adds "RC fault logged <n> min ago" right
under the RC lines. Rendered headless at 1920x920 on ?ui_mock=1#home. Values
are synthetic (RM-906).
"""
import copy

from tests.snapshot_panels.conftest import HEALTH_ALL_ROLLUP
from tests.snapshot_panels.test_health_dot_real_rollup_s144u840 import _page


def _fault_rollup(age_s):
    r = copy.deepcopy(HEALTH_ALL_ROLLUP)
    r["rc_fatal"] = {"count": 1, "last_at": "2026-01-01T00:00:00+00:00",
                     "recent": [{"at": "2026-01-01T00:00:00+00:00",
                                 "kind": "heartbeat_error",
                                 "summary": "An internal error occurred."}]}
    r["rc_fatal_recent"] = True
    r["rc_fatal_age_s"] = age_s
    r["status"] = "yellow"
    return r


def test_a_recent_rc_fault_is_named_under_the_rc_line(mock_server, pw_browser):
    dot = _page(mock_server, pw_browser, _fault_rollup(185.2))
    assert dot["cls"] == ["yellow"], dot
    lines = dot["tt"].split("\n")
    assert lines[0] == "Health: needs a look", lines
    assert lines[1].startswith("RC 9.8.7"), lines
    assert lines[2] == "RC fault logged 3 min ago", lines
    assert not any("not read" in ln for ln in lines), lines
    assert dot["label"] == ". ".join(lines), dot


def test_the_healthy_mock_rollup_names_no_fault(mock_server, pw_browser):
    dot = _page(mock_server, pw_browser)
    assert dot["cls"] == ["green"], dot
    assert not any(ln.startswith("RC fault")
                   for ln in dot["tt"].split("\n")), dot["tt"]
