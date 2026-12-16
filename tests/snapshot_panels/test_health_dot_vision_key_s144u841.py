"""
tests/snapshot_panels/test_health_dot_vision_key_s144u841.py
S144-U-841 (s144 uiux): the footer health dot says when the vision server is
up without its API key.

Measured on the parent with this file, ?ui_mock=1#home at 1920x920:
- vision answers /health with api_key_ok (vision_server/_http.py
  _route_get: {"alive", "model", "api_key_ok", "uptime_s", "workers"}), and
  dashboard/routes_state.py _serve_health_all copies that block into the
  rollup as "vision";
- without its key the server cannot ask Claude to read the screen, and RC's
  vision proxy skips it for screen reads (core/moon_proxy.py
  MoonProxy._ping returns alive AND api_key_ok); its frame and live-client
  relays still serve, so it is up, not unused;
- the dot still read "Vision up for 30 min", with no word about the key.

Now the dot adds "Vision API key: not loaded" under the up line when the
block says api_key_ok false, and nothing when the key loaded. The verdict
(the dot colour) stays the server's. Since S144-U-842 _serve_health_all
caps a keyless vision at yellow (tests/test_health_all_vision_key_s144u842.py),
so the keyless payload here carries the status the server now serves, and
the dot reads yellow, "Health: needs a look". Values are synthetic (RM-906).
"""
import copy

from tests.snapshot_panels.conftest import HEALTH_ALL_ROLLUP
from tests.snapshot_panels.test_health_dot_real_rollup_s144u840 import _page


def test_a_vision_server_without_its_key_says_not_loaded(
        mock_server, pw_browser):
    nokey = copy.deepcopy(HEALTH_ALL_ROLLUP)
    nokey["vision"]["api_key_ok"] = False
    # S144-U-842: the server's verdict for this block.
    nokey["status"] = "yellow"
    dot = _page(mock_server, pw_browser, nokey)
    assert dot["cls"] == ["yellow"], dot
    lines = dot["tt"].split("\n")
    assert lines[0] == "Health: needs a look", lines
    up = [i for i, ln in enumerate(lines) if ln.startswith("Vision up")]
    assert len(up) == 1, lines
    assert lines[up[0]] == "Vision up for 30 min", lines
    assert lines[up[0] + 1] == "Vision API key: not loaded", lines
    assert dot["label"] == ". ".join(lines), dot


def test_a_vision_server_with_its_key_adds_no_key_line(
        mock_server, pw_browser):
    assert HEALTH_ALL_ROLLUP["vision"]["api_key_ok"] is True
    dot = _page(mock_server, pw_browser)
    lines = dot["tt"].split("\n")
    assert "Vision up for 30 min" in lines, lines
    assert not any("API key" in ln for ln in lines), lines
