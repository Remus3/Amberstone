"""s144 true-audit cycle 566: dashboard/routes_sr_user_builds.py.

The store half (coaches/sr_user_builds.py) was audited in lane 8 cycle 22 and
s144 cycle 560; the route half only had the RM-1376 / RM-1377 400 fixes. This
file pins four route findings:

- S144-T-2253: GET and POST ``list`` dumped the stored records with the
  default ``allow_nan=True``. ``json.loads`` accepts NaN / Infinity in a
  hand-edited ``user_builds.json`` and ``list_for`` returns the records as
  stored, so the reply carried a bare ``NaN`` / ``Infinity`` token. That is
  not JSON: the panel's ``JSON.parse`` rejects the whole reply and the
  champion's builds vanish. Every non-finite float is now null and the dump
  is strict.
- S144-T-2254: a champion name longer than the store's ``MAX_CHAMPION_LEN``
  (which ``add`` refuses, so no such name can be stored) was accepted by GET
  and by the list / update / delete actions, and GET / list echoed the whole
  caller-sent name back in a 200. It is now the store's own fixed 400 on
  every path, with no echo.
- S144-T-2255: the module docstring says a POST without ``action`` defaults
  to ``add`` "when a ``build`` key is present", but the code tested the
  build's TRUTHINESS, so ``{"build": {}}`` / ``[]`` / ``0`` / ``""`` became a
  200 ``list`` - a save the client sent was answered as a successful read.
  A present, non-null ``build`` now means ``add`` (and gets ``add``'s 400).
- S144-T-2256: both blanket handlers logged the raw cause, uncapped, before
  ``send_error`` logged the same cause scrubbed and capped (S144-T-779), so
  every failure wrote two lines and the first bypassed the cap; and the 400
  path for an untrusted ValueError logged its raw text uncapped too. The
  route line now carries only the route context and the exception TYPE; the
  text goes through ``send_error``'s capped, scrubbed line.

Every case drives the route entry point with the store redirected to
tmp_path, so the real store is never read or written.
"""
from __future__ import annotations

import json
import logging

import pytest

from coaches import sr_user_builds as store_mod
from dashboard import routes_sr_user_builds as ub

_MARK = "ECHOMARKt566"
_LOGGER = "rc.web_dashboard"


class _Handler:
    def __init__(self, path: str = "/api/sr-draft/user-builds"):
        self.path = path
        self.sent = None

    def _send(self, code, body, ctype):
        self.sent = (code, body, ctype)

    @property
    def code(self):
        return self.sent[0]

    @property
    def raw(self) -> str:
        return self.sent[1].decode("utf-8")

    @property
    def strict(self):
        """The reply parsed STRICTLY: NaN / Infinity tokens raise."""
        def _refuse(token):
            raise ValueError(f"non-JSON constant {token}")
        return json.loads(self.raw, parse_constant=_refuse)


@pytest.fixture
def store(tmp_path, monkeypatch):
    path = tmp_path / "user_builds.json"
    monkeypatch.setattr(store_mod, "_STORE_PATH", path)
    store_mod.clear_cache()
    try:
        yield path
    finally:
        store_mod.clear_cache()


def _get(query: str) -> _Handler:
    h = _Handler(f"/api/sr-draft/user-builds{query}")
    ub._serve_user_builds_get(h)
    return h


def _post(payload) -> _Handler:
    h = _Handler()
    ub._serve_user_builds_post(h, payload)
    return h


# -- S144-T-2253: strict JSON over a hand-edited store ----------------------

_HAND_EDITED = (
    '{"_schema_version": 1, "champions": {"Tristana": [{'
    '"id": "abcd1234", "label": "Crit", "mode": "sr", "role": null,'
    ' "runes": {"keystone": "Lethal Tempo", "primary": "Precision",'
    ' "secondary": "Domination", "minor_primary": [], "minor_secondary": [],'
    ' "weight": NaN},'
    ' "summoner_spells": [4, 14], "items": ["Infinity Edge"],'
    ' "notes": "", "created_at": Infinity, "updated_at": -Infinity,'
    ' "scores": [1.5, NaN, 2]}]}}'
)


def _seed(path):
    path.write_bytes(_HAND_EDITED.encode("ascii"))
    store_mod.clear_cache()


def _assert_strict_tristana(h):
    assert h.code == 200, h.sent
    body = h.strict  # raises on a NaN / Infinity token
    assert body["champion"] == "Tristana"
    (rec,) = body["builds"]
    assert rec["created_at"] is None
    assert rec["updated_at"] is None
    assert rec["runes"]["weight"] is None
    assert rec["scores"] == [1.5, None, 2]
    # Everything finite is served unchanged.
    assert rec["label"] == "Crit"
    assert rec["items"] == ["Infinity Edge"]
    assert rec["summoner_spells"] == [4, 14]
    assert rec["runes"]["keystone"] == "Lethal Tempo"


def test_get_serves_strict_json_over_a_non_finite_store(store):
    _seed(store)
    _assert_strict_tristana(_get("?champion=Tristana"))


def test_post_list_serves_strict_json_over_a_non_finite_store(store):
    _seed(store)
    _assert_strict_tristana(_post({"action": "list", "champion": "Tristana"}))


def test_strict_serving_never_rewrites_the_store(store):
    # The fix is on the wire only: the operator's bytes stay as they were.
    _seed(store)
    _get("?champion=Tristana")
    _post({"action": "list", "champion": "Tristana"})
    assert store.read_bytes() == _HAND_EDITED.encode("ascii")


def test_finite_store_is_served_unchanged(store):
    # Positive control: a store written by the route round-trips exactly.
    h = _post({"champion": "Tristana",
               "build": {"label": "Crit", "items": ["Infinity Edge"]}})
    assert h.code == 200, h.sent
    want = store_mod.list_for("Tristana")
    got = _get("?champion=Tristana")
    assert got.code == 200
    assert got.strict == {"champion": "Tristana", "builds": want}


# -- S144-T-2254: a champion name no store can hold -------------------------

_TOO_LONG_TEXT = f"champion name too long (max {store_mod.MAX_CHAMPION_LEN})"
_LONG = _MARK + "x" * (store_mod.MAX_CHAMPION_LEN + 1 - len(_MARK))


def test_long_name_fixture_is_just_past_the_cap():
    assert len(_LONG) == store_mod.MAX_CHAMPION_LEN + 1


def test_get_refuses_an_over_long_champion_without_echo(store):
    h = _get(f"?champion={_LONG}")
    assert h.code == 400, h.sent
    assert h.strict == {"error": _TOO_LONG_TEXT}
    assert _MARK not in h.raw
    assert not store.exists()


@pytest.mark.parametrize("payload", [
    {"action": "list"},
    {"action": "update", "id": "abcd1234", "patch": {"label": "x"}},
    {"action": "delete", "id": "abcd1234"},
    {"action": "add", "build": {"label": "x"}},
    {"build": {"label": "x"}},
], ids=["list", "update", "delete", "add", "default-add"])
def test_post_refuses_an_over_long_champion_without_echo(store, payload):
    h = _post({**payload, "champion": _LONG})
    assert h.code == 400, h.sent
    assert h.strict == {"error": _TOO_LONG_TEXT}
    assert _MARK not in h.raw
    assert not store.exists()


def test_name_at_the_cap_is_still_served(store):
    # Boundary positive control: exactly MAX_CHAMPION_LEN is a real name.
    name = "y" * store_mod.MAX_CHAMPION_LEN
    h = _post({"champion": name, "build": {"label": "ok"}})
    assert h.code == 200, h.sent
    got = _get(f"?champion={name}")
    assert got.code == 200
    assert got.strict["champion"] == name
    assert len(got.strict["builds"]) == 1


def test_cap_applies_after_strip(store):
    # Surrounding whitespace is stripped before the length test, as before.
    name = "z" * store_mod.MAX_CHAMPION_LEN
    h = _post({"action": "list", "champion": f"  {name}  "})
    assert h.code == 200, h.sent


# -- S144-T-2255: default action keys on PRESENCE, as documented ------------

@pytest.mark.parametrize(("build", "want"), [
    ({}, "build.label required"),
    ([], "build object required"),
    (0, "build object required"),
    ("", "build object required"),
    (False, "build object required"),
], ids=["empty-dict", "empty-list", "zero", "empty-str", "false"])
def test_present_build_without_action_is_an_add(store, build, want):
    h = _post({"champion": "Tristana", "build": build})
    assert h.code == 400, h.sent
    assert h.strict == {"error": want}
    assert not store.exists()


@pytest.mark.parametrize("payload", [
    {"champion": "Tristana"},
    {"champion": "Tristana", "build": None},
], ids=["absent", "null"])
def test_absent_or_null_build_without_action_is_a_list(store, payload):
    h = _post(payload)
    assert h.code == 200, h.sent
    assert h.strict == {"champion": "Tristana", "builds": []}


def test_truthy_build_without_action_still_adds(store):
    h = _post({"champion": "Tristana", "build": {"label": "Crit"}})
    assert h.code == 200, h.sent
    assert h.strict["ok"] is True
    assert len(store_mod.list_for("Tristana")) == 1


# -- S144-T-2256: one capped log line per failure ---------------------------

_HUGE = "Q" * 5000 + _MARK


def _boom(*_a, **_k):
    raise RuntimeError(_HUGE)


def _assert_capped_logs(caplog, context):
    msgs = [r.getMessage() for r in caplog.records if r.name == _LOGGER]
    assert msgs, "nothing logged"
    # The tail of the cause sits past the S144-T-779 cap: no line carries it.
    assert not [m for m in msgs if _MARK in m], msgs
    assert all(len(m) < 1000 for m in msgs), [len(m) for m in msgs]
    # The route context is still on the record.
    assert [m for m in msgs if context in m], msgs


def test_get_failure_logs_capped(store, monkeypatch, caplog):
    monkeypatch.setattr(store_mod, "list_for", _boom)
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        h = _get("?champion=Tristana")
    assert h.code == 500
    assert _MARK not in h.raw
    _assert_capped_logs(caplog, "api/sr-draft/user-builds GET")


def test_post_failure_logs_capped(store, monkeypatch, caplog):
    monkeypatch.setattr(store_mod, "delete", _boom)
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        h = _post({"action": "delete", "champion": "Tristana", "id": "a1"})
    assert h.code == 500
    assert _MARK not in h.raw
    _assert_capped_logs(caplog, "api/sr-draft/user-builds POST")


def test_untrusted_value_error_is_scrubbed_and_logged_capped(
        store, monkeypatch, caplog):
    def _bad_add(*_a, **_k):
        raise ValueError(_HUGE)
    monkeypatch.setattr(store_mod, "add", _bad_add)
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        h = _post({"champion": "Tristana", "build": {"label": "x"}})
    assert h.code == 400
    assert h.strict == {"error": "invalid request - see logs"}
    _assert_capped_logs(caplog, "api/sr-draft/user-builds add")


def test_validation_error_keeps_its_public_message(store, caplog):
    # Positive control: an RC-authored rejection still reaches the caller
    # verbatim, and its log line names the route.
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        h = _post({"champion": "Tristana", "build": {"label": "   "}})
    assert h.code == 400
    assert h.strict == {"error": "build.label required"}
    msgs = [r.getMessage() for r in caplog.records if r.name == _LOGGER]
    assert [m for m in msgs if "api/sr-draft/user-builds add" in m], msgs
