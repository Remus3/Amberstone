"""
tests/snapshot_panels/_mock_mode.py
S144-Q-509: give a ?ui_mock=1 League page the mode a live game has.

A live game stamps body[data-mode] from the mode_key of /api/state
(web/js/main.js setMode). The mock page stamps TFT by itself, but no League
mode, so with an empty state a CSS rule scoped to one mode never applies. A
sweep that takes a mode serves mode_state(mode) and calls wait_for_mode before
it reads or settles the layout (the stamp re-places the widget field).
"""
import json
import re
from functools import cache

from tests.snapshot_panels.conftest import WEB_DIR


@cache
def mode_key(mode):
    """The mode_key of the game the mock fixture of this mode depicts (mayhem
    is an ARAM game), read from the page's own fixture table."""
    js = (WEB_DIR / "js" / "panels" / "active_match.js").read_text(
        encoding="utf-8")
    table = re.search(r"const AM_MOCK_FIXTURES = \{(.*?)\n\};", js, re.DOTALL)
    assert table, "AM_MOCK_FIXTURES not found"
    path = re.search(rf'^\s*{re.escape(mode)}:\s*"/([\w./]+)"',
                     table.group(1), re.MULTILINE)
    assert path, f"{mode} is not a ui_mock mode"
    return json.loads(
        (WEB_DIR / path.group(1)).read_text(encoding="utf-8"))["mode"]


def mode_state(mode):
    """The /api/state answer to serve: the mode and nothing else."""
    return {"mode_key": mode_key(mode)}


def wait_for_mode(page, mode):
    page.wait_for_function(
        "(want) => document.body.dataset.mode === want",
        arg=mode_key(mode), timeout=10_000)
