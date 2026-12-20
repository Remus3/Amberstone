# arch: true-audit s144 cycle 874 tests for dashboard/routes_loadout | section=tests | frozen=no
"""dashboard/routes_loadout.py: one reply per request, and honest answers.

S144-T-3387 (this route's five sites): the routes sent their reply inside
their own try, so a client that hung up was logged as a route fault and then
sent a second, 500 reply. Plus three faults found by the same audit:

- an apply that was asked to push but queued no command answered ok: true,
  so the item-build panel showed a green check for a push that never happened;
- the /api/lcu-cmd edge passed number strings int() refuses ("--5", a
  superscript two), so the LCU agent failed on a command already accepted;
- a user build's item set carried champion id 0 (every champion) for a name
  form the DDragon index does not hold verbatim.

Synthetic values only.
"""
from __future__ import annotations

import io
import json
import logging
import urllib.error
from unittest import mock

import pytest

from dashboard import routes_loadout as mod

_APPLY = {"champion": "Jinx", "variant": "v1"}
_ITEM_CMD = {"cmd": "apply_item_set",
             "blocks": [{"items": [{"id": "3031", "count": 1}]}]}


class _Handler:
    def __init__(self, path="/api/x", exc=None):
        self.path = path
        self.exc = exc
        self.sent = []

    def _send(self, code, body, _ctype):
        self.sent.append((code, json.loads(body)))
        if self.exc is not None:
            raise self.exc


class _Reply(io.BytesIO):
    """A context-managed upstream 200."""


def _resolved(**cmds):
    return {"ok": True, "mode": "sr", "label": "x", "rune_cmd": None,
            "item_cmd": None, "summ_cmd": None, "raw_items": [], **cmds}


def _http_404(*_a, **_k):
    raise urllib.error.HTTPError("http://127.0.0.1", 404, "nf", None,
                                 io.BytesIO(b"{}"))


# -- one reply per request -----------------------------------------------------

def _list(h):
    mod._serve_loadout_list_post(h, {"champion": "Jinx"})


def _list_400(h):
    mod._serve_loadout_list_post(h, {})


def _pages(h):
    mod._serve_rune_pages_post(h, {"champion": "Jinx"})


def _pages_400(h):
    mod._serve_rune_pages_post(h, {})


def _apply(h):
    with mock.patch.object(mod, "_resolve_variant",
                           return_value=_resolved(item_cmd=_ITEM_CMD)), \
         mock.patch.object(mod, "_post_lcu_cmd", return_value=b'{"id":1}'):
        mod._serve_loadout_apply_post(h, _APPLY)


def _apply_400(h):
    mod._serve_loadout_apply_post(h, {})


def _apply_bad_flag(h):
    mod._serve_loadout_apply_post(h, {**_APPLY, "push_items": "maybe"})


def _apply_404(h):
    with mock.patch.object(mod, "_resolve_variant",
                           return_value={"ok": False, "err": "x"}):
        mod._serve_loadout_apply_post(h, _APPLY)


def _cmd(h):
    with mock.patch.object(mod, "_urlopen", return_value=_Reply(b'{"id":1}')):
        mod._serve_lcu_cmd_post(h, {"cmd": "reroll"})


def _result(h):
    h.path = "/api/lcu-cmd-result?id=7"
    with mock.patch.object(mod, "_urlopen", return_value=_Reply(b'{"ok":true}')):
        mod._serve_lcu_cmd_result_get(h)


def _result_400(h):
    h.path = "/api/lcu-cmd-result"
    mod._serve_lcu_cmd_result_get(h)


def _result_pending(h):
    h.path = "/api/lcu-cmd-result?id=7"
    with mock.patch.object(mod, "_urlopen", side_effect=_http_404):
        mod._serve_lcu_cmd_result_get(h)


_REPLIES = [
    (_list, 200), (_list_400, 400), (_pages, 200), (_pages_400, 400),
    (_apply, 200), (_apply_400, 400), (_apply_bad_flag, 400),
    (_apply_404, 404), (_cmd, 200), (_result, 200), (_result_400, 400),
    (_result_pending, 404),
]


@pytest.mark.parametrize(("call", "code"), _REPLIES)
def test_each_path_replies_once(call, code):
    h = _Handler()
    call(h)
    assert [c for c, _ in h.sent] == [code]


@pytest.mark.parametrize("exc", [BrokenPipeError("gone"), ValueError("header")])
@pytest.mark.parametrize(("call", "code"), _REPLIES)
def test_a_failed_send_is_not_answered_twice(call, code, exc, caplog):
    h = _Handler(exc=exc)
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"), \
         pytest.raises(type(exc)):
        call(h)
    assert [c for c, _ in h.sent] == [code]
    assert str(exc) not in caplog.text


@pytest.mark.parametrize(("target", "call"), [
    ("coaches.loadout_resolver.list_variants", _list),
    ("coaches.rune_pages.enumerate_pages", _pages),
    ("dashboard.routes_loadout._coerce_override_summoners", _apply),
    ("dashboard.routes_loadout._scrub_result_err", _result),
])
def test_a_route_fault_is_one_generic_500(target, call, caplog):
    h = _Handler()
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"), \
         mock.patch(target, side_effect=RuntimeError("secret path")):
        call(h)
    assert h.sent == [(500, {"error": mod._GENERIC_ERR})]
    assert "secret path" in caplog.text


def test_a_dead_relay_is_one_generic_500(caplog):
    h = _Handler()
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"), \
         mock.patch.object(mod, "_urlopen", side_effect=OSError("refused")):
        mod._serve_lcu_cmd_post(h, {"cmd": "reroll"})
    assert h.sent == [(500, {"error": mod._GENERIC_ERR})]
    assert "refused" in caplog.text


def test_lcu_cmd_goes_to_the_relay_queue_as_validated():
    h = _Handler()
    with mock.patch.object(mod, "_urlopen",
                           return_value=_Reply(b'{"id":1}')) as opened:
        mod._serve_lcu_cmd_post(h, {"cmd": " lock_pick ", "championId": "3",
                                    "junk": 1})
    req = opened.call_args.args[0]
    assert req.full_url == "http://127.0.0.1:8889/lcu-cmd"
    assert json.loads(req.data) == {"cmd": "lock_pick", "championId": "3"}
    assert h.sent == [(200, {"id": 1})]


# -- an apply that queued nothing is not a success -----------------------------

@pytest.mark.parametrize(("cmds", "flags", "ok"), [
    # The item-build panel's own request, for a build with no item set.
    ({}, {"push_runes": False, "push_summoners": False}, False),
    ({"summ_cmd": {"cmd": "set_summoners", "d": 4, "f": 7}},
     {"push_runes": False, "push_summoners": False}, False),
    ({}, {}, False),
    # A part the build does not declare is not a failure when others went.
    ({"item_cmd": _ITEM_CMD}, {}, True),
    # Nothing was asked for, so nothing is missing.
    ({}, {"push_runes": False, "push_summoners": False, "push_items": False},
     True),
])
def test_ok_needs_a_queued_command_when_a_push_was_asked(cmds, flags, ok):
    h = _Handler()
    with mock.patch.object(mod, "_resolve_variant",
                           return_value=_resolved(**cmds)), \
         mock.patch.object(mod, "_post_lcu_cmd", return_value=b'{"id":1}'):
        mod._serve_loadout_apply_post(h, {**_APPLY, **flags})
    code, body = h.sent[0]
    assert code == 200
    assert body["ok"] is ok
    assert body["failed"] == []


# -- the edge passes only numbers the agent can read ---------------------------

@pytest.mark.parametrize("val", ["--5", "---1", "\u00b2", "1\u00b2", "-", "",
                                 "9" * 5000, "1_0", "0x1"])
def test_an_unreadable_number_string_is_refused(val):
    assert mod._validate_lcu_cmd("lock_pick", {"championId": val}) == (
        None, "championId")


@pytest.mark.parametrize("val", ["3", " 222 ", "-1", "0", "9223372036854775807",
                                 3, 3.0])
def test_a_readable_number_is_forwarded_as_sent(val):
    out, bad = mod._validate_lcu_cmd("lock_pick", {"championId": val})
    assert bad is None
    assert out["championId"] == val
    int(out["championId"])


# -- a user build's item set names its champion --------------------------------

@pytest.mark.parametrize("name", ["Kai'Sa", "Kaisa", "kaisa", "KAI'SA"])
def test_user_build_item_set_carries_the_champion_id(name):
    rec = {"id": "0badf00d", "label": "b", "mode": "sr", "runes": {},
           "summoner_spells": [], "items": ["Infinity Edge"]}
    with mock.patch("coaches.sr_user_builds.list_for", return_value=[rec]):
        out = mod._resolve_user_build(name, "userbuild_0badf00d", "sr", None)
    assert out["item_cmd"]["champion_id"] == 145
