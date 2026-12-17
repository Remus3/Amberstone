"""Pin S144-U-909: the Pre-Game Lobby header names a queue from the one table.

tests/snapshot_panels/test_lobby_queue_name_one_table_s144u909.py

S144-U-909: the Pre-Game Lobby header (#lv-queue-name) names a queue from
the one table champ select, the Replay list and the Active Match idle line
already read (web/js/lib/queue_names.js QUEUE_NAMES, S144-U-901), and falls
back to the lobby envelope's own queue_name only for an id that table does
not name (the TFT / Swarm queues).

Before: _lobbyViewRefresh (web/js/main.js) painted the envelope's
queue_name, which lcu/snapshot_shape.py builds from its own
_LOBBY_QUEUE_NAMES. That copy names 900 "URF" (the table: ARURF) and 720
"Clash ARAM" (the table: ARAM Clash) and has no row for the ARAM Mayhem
variants 2401 / 2403 / 2405 / 2410 / 2450, so their lobby read "QUEUE 2401"
while champ select one click later read "ARAM MAYHEM". The backend half
(the envelope's own names, S144-U-903) is left to a later cycle because
lcu/snapshot_shape.py carries an unlanded lane/true-audit edit.

Drive: the same ?ui_mock=1#lobby router path test_lobby_view.py uses, with
/data/ui_mock/lobby.json served through a route that rewrites only
lobby.queue_id / lobby.queue_name. The backend names below are the ones
lcu/snapshot_shape.py _LOBBY_QUEUE_NAMES holds today ("" for an id it
lacks), so each case is the envelope the page really receives. Synthetic
ids only; no real game or player id.
"""
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent

# (queue_id as the envelope carries it, envelope queue_name, painted label)
_CASES = [
    # The table and the envelope disagree: the table wins.
    (900, "URF", "ARURF"),
    (720, "Clash ARAM", "ARAM CLASH"),
    # The envelope has no name: the table names it.
    (2401, "", "ARAM MAYHEM"),
    (2403, "", "ARAM MAYHEM"),
    (2405, "", "ARAM MAYHEM"),
    (2410, "", "ARAM MAYHEM"),
    (2450, "", "ARAM MAYHEM"),
    (710, "", "RANKED 5S"),
    # A string id (RM-313) reads the same table.
    ("900", "URF", "ARURF"),
    # Both agree: unchanged.
    (420, "Ranked Solo/Duo", "RANKED SOLO/DUO"),
    (2400, "ARAM Mayhem", "ARAM MAYHEM"),
    (1900, "URF", "URF"),
    (1750, "Arena", "ARENA"),
    # The table does not name it: the envelope's name is kept.
    (1090, "TFT Normal", "TFT NORMAL"),
    (1100, "TFT Ranked", "TFT RANKED"),
    (1810, "Swarm", "SWARM"),
    # Neither names it: the id stays visible.
    (4242, "", "QUEUE 4242"),
]


def _lobby_body(queue_id, queue_name):
    body = json.loads(
        (ROOT / "web" / "data" / "ui_mock" / "lobby.json")
        .read_text(encoding="utf-8"))
    body["lobby"]["queue_id"] = queue_id
    body["lobby"]["queue_name"] = queue_name
    return json.dumps(body)


def _painted_label(pw_browser, mock_server, queue_id, queue_name):
    from tests.snapshot_panels.conftest import _WS_STUB

    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 1080}
    )
    body = _lobby_body(queue_id, queue_name)
    served = []

    def _handle_lobby(route, request):
        served.append(request.url)
        route.fulfill(status=200, content_type="application/json", body=body)

    ctx.route("**/data/ui_mock/lobby.json*", _handle_lobby)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1#lobby",
                  wait_until="domcontentloaded", timeout=15_000)
        # The fixture's party roster painted, so the refresh that read this
        # lobby block (and set the label in the same pass) has run.
        page.wait_for_function(
            "document.querySelectorAll("
            "'#lv-members-list .lobby-member-row:not(.is-placeholder)')"
            ".length >= 2",
            timeout=10_000,
        )
        label = (page.locator("#lv-queue-name").text_content() or "").strip()
    finally:
        page.close()
        ctx.close()
    assert served, "the lobby fixture route was never asked"
    assert not errors, f"JS errors: {errors[:3]}"
    return label


@pytest.mark.parametrize(
    ("queue_id", "queue_name", "expected"), _CASES,
    ids=[f"{q!r}-{e}" for q, _n, e in _CASES])
def test_lobby_header_names_the_queue_from_the_one_table(
        mock_server, pw_browser, queue_id, queue_name, expected):
    assert _painted_label(
        pw_browser, mock_server, queue_id, queue_name) == expected


def test_backend_names_in_the_cases_are_the_envelope_names():
    """Each case's envelope name is what lcu/snapshot_shape.py serves today,
    so the table above is the page's real input, not an invented one. A
    later backend fix (S144-U-903) that renames an id updates this case
    list; the painted labels must not move."""
    from lcu.snapshot_shape import _LOBBY_QUEUE_NAMES

    for queue_id, queue_name, _expected in _CASES:
        qid = int(queue_id)
        assert _LOBBY_QUEUE_NAMES.get(qid, "") == queue_name, (
            qid, _LOBBY_QUEUE_NAMES.get(qid, ""), queue_name)


def test_the_lobby_refresh_asks_the_table_before_the_envelope():
    """Read the shipped files: the refresh asks queueName() before the
    envelope's name, and main.js imports it from web/js/lib/queue_names.js."""
    src = (ROOT / "web" / "js" / "main.js").read_text(encoding="utf-8")
    assert "queueName(lobby.queue_id) || lobby.queue_name" in src
    imports = [ln for ln in src.splitlines()
               if ln.startswith("import ") and "lib/queue_names.js" in ln]
    assert imports and "queueName" in imports[0], imports
