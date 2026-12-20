# arch: s144 true-audit - Defer-Once re-enters after one completed item (RM-1515) | section=web | frozen=no
"""True-audit (s144 lane 8, cycle 866) of web/js/lib/item_overrides.js, second
pass: RM-1515, the client half of Defer-Once.

The build ring's DEFER wedge is named "Defer - move this item to the back
once" and the design says the item re-enters after exactly one full item
completes. deferItem only ever SET the flag: nothing on the page cleared it,
a second press did nothing, and the server loop that does re-enter
(core/build_planner/replan.py ItemOverrideStore.reconcile) never sees the
page's store, because active_match.js sends no overrides snapshot. So one
DEFER sank the item to the end of the row for the rest of the match.

noteCompletedItems(count) is the page's reconcile: active_match.js hands it
the finished-item count on every BUILD render.

Browser-free: the module is pure and imported in node. The render wiring is
pinned by tests/snapshot_panels/test_item_defer_reentry_s144t866.py.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from core.build_planner.replan import ItemOverrideStore

REPO = Path(__file__).resolve().parent.parent
MODULE = REPO / "web" / "js" / "lib" / "item_overrides.js"

_PRELUDE = r"""
const m = await import("__URI__");
const ORDER = () => m.applyItemOverrides([{ id: "1" }, { id: "2" }, { id: "3" }])
  .map((r) => r.id).join("");
const out = [];
const see = () => out.push(ORDER());
"""


def _run(script: str) -> list:
    node = shutil.which("node")
    if not node:  # pragma: no cover - node is present on the dev box
        pytest.skip("node not on PATH")
    full = (_PRELUDE + script + "\nconsole.log(JSON.stringify(out));").replace(
        "__URI__", MODULE.resolve().as_uri())
    res = subprocess.run(
        [node, "--input-type=module", "-e", full],
        capture_output=True, text=True, cwd=str(REPO), timeout=30, check=False,
    )
    assert res.returncode == 0, f"node failed: {res.stderr.strip()}"
    return json.loads(res.stdout.strip().splitlines()[-1])


def test_deferred_item_re_enters_after_exactly_one_completed_item():
    assert _run("""
m.noteCompletedItems(1);
m.deferItem("1"); see();
m.noteCompletedItems(1); m.noteCompletedItems(1); see();
m.noteCompletedItems(2); see();
""") == ["231", "231", "123"]


def test_re_entry_matches_the_server_store():
    counts = [0, 0, 1, 1, 2]
    server = ItemOverrideStore()
    server.reconcile(0)
    server.defer("1")
    want = []
    for c in counts:
        server.reconcile(c)
        want.append("".join(server.apply_ordering(["1", "2", "3"])))
    assert "231" in want and "123" in want, want
    got = _run(f"""
m.noteCompletedItems(0); m.deferItem("1");
for (const c of {json.dumps(counts)}) {{ m.noteCompletedItems(c); see(); }}
""")
    assert got == want


def test_a_defer_before_the_first_count_takes_that_count_as_its_start():
    # A page opened mid-game: the items owned already are not a completion.
    assert _run("""
m.deferItem("1");
m.noteCompletedItems(3); see();
m.noteCompletedItems(4); see();
""") == ["231", "123"]


def test_an_unread_count_changes_nothing():
    assert _run("""
m.noteCompletedItems(2); m.deferItem("1");
for (const junk of [null, undefined, NaN, Infinity, -1, 2.5, "3", true, [9], {}]) {
  m.noteCompletedItems(junk);
}
see();
m.noteCompletedItems(2); see();
m.noteCompletedItems(3); see();
""") == ["231", "231", "123"]


def test_a_sale_then_a_completed_item_still_re_enters():
    # 3 finished, one sold (2), one more finished (3): one item completed.
    assert _run("""
m.noteCompletedItems(3); m.deferItem("1");
m.noteCompletedItems(2); see();
m.noteCompletedItems(3); see();
""") == ["231", "123"]


def test_each_deferred_item_waits_for_its_own_next_completion():
    assert _run("""
m.noteCompletedItems(0); m.deferItem("1");
m.noteCompletedItems(1); see();
m.deferItem("2"); see();
m.noteCompletedItems(1); see();
m.noteCompletedItems(2); see();
""") == ["123", "132", "132", "123"]


def test_re_entry_keeps_the_other_overrides():
    assert _run("""
m.noteCompletedItems(0);
m.buildLater("1"); m.keepItem("1"); m.silenceItem("1"); m.deferItem("1"); see();
m.noteCompletedItems(1); see();
out.push(m.ITEM_OVERRIDES["1"]);
""") == ["231", "213", {"shift": 1, "deferred": False, "keep": True, "silenced": True}]


def test_clear_forgets_the_count_and_every_waiting_item():
    # Game end: the last game's count must not start the next game's defer.
    assert _run("""
m.noteCompletedItems(1); m.deferItem("1");
m.clearItemOverrides(); see();
m.deferItem("1");
m.noteCompletedItems(5); see();
m.noteCompletedItems(6); see();
""") == ["123", "231", "123"]


def test_a_prototype_id_re_enters_like_any_other():
    assert _run("""
m.noteCompletedItems(0); m.deferItem("__proto__");
m.noteCompletedItems(1);
out.push(m.ITEM_OVERRIDES["__proto__"].deferred, Object.keys(Object.prototype).length);
""") == [False, 0]
