"""
tests/snapshot_panels/test_champ_select_mode_word_s144u904.py
S144-U-904 (s144 uiux): the champ select sub-line says "SR DRAFT" only for a
queue that has a draft.

THE DEFECT. MEASURED on the prior tree (source read + headless render):
web/js/panels/champ_select.js painted the mode word from the layout family
alone, `{ sr: "SR DRAFT", aram: "ARAM", arena: "ARENA" }[mode]`, and every
queue that is not ARAM or Arena takes the "sr" layout. So the sub-line read
"SR DRAFT . ARURF", "SR DRAFT . URF", "SR DRAFT . One for All",
"SR DRAFT . Ultimate Spellbook" (the rotating queues, blind pick), and
"SR DRAFT . Normal Blind", "SR DRAFT . Quickplay", "SR DRAFT . Swiftplay",
"SR DRAFT . Co-op vs AI Intermediate" - the word contradicted the queue
name printed beside it. An unknown queue ("SR DRAFT . queue 4242") and a
missing id ("SR DRAFT") claimed a draft with no evidence of one.

THE FIX. web/js/lib/queue_names.js names the draft queues once
(DRAFT_QUEUE_IDS: 400 Normal Draft, 420 Ranked Solo/Duo, 440 Ranked Flex,
700 Clash, 710 Ranked 5s - the Rift queues with a ban-and-pick draft) and
isDraftQueue(q) reads it. The sub-line says "SR DRAFT" for those and "SR"
for every other Rift-layout champ select. ARAM / ARENA are unchanged. The
layout family (data-cs-mode "sr") does not change: only the word does.

WHAT IS MEASURED: the draft set against core/queue_modes.py and the
upstream queue catalog snapshot (every draft id is an "sr" queue of the
kSummonersRift group, never a rotating kAlternativeLeagueGameModes queue,
and the blind / quickplay / bot queues are not in it); the painted
sub-line for draft, blind, rotating, bot, unknown and missing ids, plus
ARAM / Arena controls; no family-only "SR DRAFT" map left in the panel.
"""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from core.queue_modes import QUEUE_ID_TO_MODE_KEY
from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parents[2]
LIB = ROOT / "web" / "js" / "lib"
PANEL = ROOT / "web" / "js" / "panels" / "champ_select.js"
SNAPSHOT = ROOT / "data" / "queue_catalog_snapshot.json"

_DRAFT = (400, 420, 440, 700, 710)


def _node_json(module: str, expr: str):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not on PATH")
    url = (LIB / module).as_uri()
    script = (f"import({json.dumps(url)}).then((m) => "
              f"process.stdout.write(JSON.stringify({expr})))")
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    proc = subprocess.run([node, "--input-type=module", "-e", script],
                          capture_output=True, text=True, timeout=60,
                          check=False, creationflags=flags)
    assert proc.returncode == 0, proc.stderr[-2000:]
    return json.loads(proc.stdout)


# --- the table ------------------------------------------------------------

@pytest.fixture(scope="module")
def draft_ids():
    return sorted(_node_json("queue_names.js", "[...m.DRAFT_QUEUE_IDS]"))


def test_draft_set_is_the_rift_draft_queues(draft_ids):
    assert draft_ids == sorted(_DRAFT), draft_ids


def test_every_draft_queue_is_a_summoners_rift_queue(draft_ids):
    mapped = json.loads(SNAPSHOT.read_text(encoding="utf-8"))["mapped_queues"]
    assert draft_ids, "empty draft set would pass vacuously"
    for q in draft_ids:
        assert QUEUE_ID_TO_MODE_KEY.get(q) == "sr", q
        assert mapped[str(q)]["group"] == "kSummonersRift", (q, mapped[str(q)])


def test_no_rotating_or_blind_queue_is_a_draft(draft_ids):
    mapped = json.loads(SNAPSHOT.read_text(encoding="utf-8"))["mapped_queues"]
    rotating = [int(q) for q, row in mapped.items()
                if row.get("mode_key") == "sr"
                and row.get("group") == "kAlternativeLeagueGameModes"]
    # Anchor: 900 / 1020 / 1400 / 1900 at the snapshot date.
    assert {900, 1020, 1400, 1900} <= set(rotating), rotating
    blind = (430, 480, 490, 830, 840, 850, 870, 880, 890, 893)
    assert not set(draft_ids) & (set(rotating) | set(blind)), draft_ids


def test_is_draft_queue_reads_ids_like_queue_name():
    got = _node_json(
        "queue_names.js",
        "[420, '420', 430, 900, 0, -1, null, '', '42x', 4242, 400.5]"
        ".map((q) => m.isDraftQueue(q))")
    assert got == [True, True, False, False, False, False, False, False,
                   False, False, False], got


def test_no_family_only_draft_word_left_in_the_panel():
    src = PANEL.read_text(encoding="utf-8")
    assert not re.search(r"\bsr\s*:\s*[\"']SR DRAFT[\"']", src)
    assert "isDraftQueue" in src


# --- painted --------------------------------------------------------------

_CASES = (
    # draft queues
    (400, None, "SR DRAFT . Normal Draft"),
    (420, None, "SR DRAFT . Ranked Solo/Duo"),
    (440, None, "SR DRAFT . Ranked Flex"),
    (700, None, "SR DRAFT . Clash"),
    ("440", None, "SR DRAFT . Ranked Flex"),
    # blind / quick / bot Rift queues
    (430, None, "SR . Normal Blind"),
    (480, None, "SR . Swiftplay"),
    (490, None, "SR . Quickplay"),
    (850, None, "SR . Co-op vs AI Intermediate"),
    # rotating queues
    (900, None, "SR . ARURF"),
    (1020, None, "SR . One for All"),
    (1400, None, "SR . Ultimate Spellbook"),
    (1900, None, "SR . URF"),
    # no evidence of a draft
    (4242, None, "SR . queue 4242"),
    (0, None, "SR"),
    # controls: unchanged families
    (2401, True, "ARAM . ARAM Mayhem"),
    (450, True, "ARAM . ARAM"),
    (1750, None, "ARENA . Arena"),
)


def _cs_env(queue_id, is_aram):
    cs = {
        "queue_id": queue_id, "my_champion": 103,
        "my_team": [{"championId": c} for c in (103, 266, 84, 22, 12)],
        "their_team": [{"championId": c} for c in (32, 34, 1, 523, 136)],
        "bench": [],
    }
    if is_aram is not None:
        cs["is_aram"] = is_aram
    return {"mode_key": "client", "coach": {},
            "lcu": {"phase": "ChampSelect", "champ_select": cs}}


@pytest.fixture(scope="module")
def painted(mock_server, pw_browser):
    got = {}
    errors: list[str] = []
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    try:
        for queue_id, is_aram, want in _CASES:
            mock_server._store["data"] = _cs_env(queue_id, is_aram)
            page = ctx.new_page()
            page.add_init_script(_WS_STUB)
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(mock_server.url + "/#champ-select",
                      wait_until="domcontentloaded", timeout=15_000)
            try:
                page.wait_for_function(
                    "(document.getElementById('csv-sub')?.textContent || '')"
                    f".trim() === {want!r}", timeout=8_000)
            except Exception:  # noqa: BLE001 - the read below reports it
                pass
            got[repr(queue_id)] = page.evaluate(
                "() => ({sub: (document.getElementById('csv-sub')"
                "?.textContent || '').replace(/\\s+/g, ' ').trim(),"
                " mode: document.getElementById('view-champ-select')"
                "?.dataset.csMode || ''})")
            page.close()
    finally:
        ctx.close()
        mock_server._store["data"] = {}
    assert not errors, f"page errors: {errors[:3]}"
    return got


@pytest.mark.parametrize("case", _CASES, ids=lambda c: repr(c[0]))
def test_sub_line_mode_word(painted, case):
    queue_id, _aram, want = case
    out = painted[repr(queue_id)]
    assert out["sub"] == want, (queue_id, out)


@pytest.mark.parametrize("queue_id", [430, 900, 1900, 4242])
def test_layout_family_is_unchanged_for_non_draft_rift(painted, queue_id):
    # Only the word changes: the blind / rotating / unknown queues keep the
    # Rift layout they had.
    assert painted[repr(queue_id)]["mode"] == "sr", painted[repr(queue_id)]
