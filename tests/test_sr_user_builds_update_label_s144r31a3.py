"""S144-R-31 (a3): ``update()`` could blank a stored build's label.

coaches/sr_user_builds.py ``add()`` refuses a missing or blank label with
``BuildValidationError("build.label required")``, but ``update()`` merged
the patch and normalised it with no label check (``_normalize_record`` "Trusts
caller for label"). The CRUD route passes ``payload["patch"]`` straight to
``update()``, so ``{"label": ""}`` (or whitespace, or null) stored a build
with an empty label and answered 200.

Fixed: one ``_require_label`` check, used by ``add()`` and by ``update()``
whenever the patch carries a ``label`` key; the route's update branch maps
the rejection to the RC-authored 400 through ``_send_validation_error``, as
the add branch does. A patch without a ``label`` key keeps the stored label.

Same-root sibling (swept in the same slice): ``add()`` read the label as
``(build.get("label") or "").strip()``, so a truthy non-string label raised
AttributeError and the route answered the generic 500; it is now the same
fixed 400.

The store is redirected to tmp_path so the real one is never read or
written.
"""
from __future__ import annotations

import json

import pytest

from dashboard import routes_sr_user_builds as ub

_MARK = "ECHOMARKr31a3"
_BAD_LABELS = ["", "   ", "\t\n", None]
_BAD_LABEL_IDS = ["empty", "spaces", "tab-newline", "null"]
_NON_STRING_LABELS = [5, 1.5, True, [_MARK], {_MARK: 1}]
_NON_STRING_IDS = ["int", "float", "true", "list", "dict"]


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
    def payload(self):
        return json.loads(self.raw)


@pytest.fixture
def store(tmp_path, monkeypatch):
    from coaches import sr_user_builds as store_mod
    path = tmp_path / "user_builds.json"
    monkeypatch.setattr(store_mod, "_STORE_PATH", path)
    store_mod.clear_cache()
    try:
        yield store_mod, path
    finally:
        store_mod.clear_cache()


def _post(payload):
    h = _Handler()
    ub._serve_user_builds_post(h, payload)
    return h


def _labels(store_mod, champion="Tristana"):
    return [b["label"] for b in store_mod.list_for(champion)]


@pytest.mark.parametrize("label", _BAD_LABELS, ids=_BAD_LABEL_IDS)
def test_update_refuses_a_blank_label_and_keeps_the_stored_one(label, store):
    store_mod, path = store
    bid = store_mod.add("Tristana", {"label": "keep me"})
    before = path.read_bytes()
    with pytest.raises(store_mod.BuildValidationError) as exc:
        store_mod.update("Tristana", bid, {"label": label})
    assert exc.value.public_message == "build.label required"
    assert _labels(store_mod) == ["keep me"]
    assert path.read_bytes() == before


@pytest.mark.parametrize("label", _NON_STRING_LABELS, ids=_NON_STRING_IDS)
def test_update_refuses_a_non_string_label(label, store):
    store_mod, path = store
    bid = store_mod.add("Tristana", {"label": "keep me"})
    before = path.read_bytes()
    with pytest.raises(store_mod.BuildValidationError):
        store_mod.update("Tristana", bid, {"label": label})
    assert _labels(store_mod) == ["keep me"]
    assert path.read_bytes() == before


def test_update_without_a_label_key_keeps_the_label(store):
    store_mod, _ = store
    bid = store_mod.add("Tristana", {"label": "keep me"})
    assert store_mod.update("Tristana", bid, {"notes": "vs poke"}) is True
    [rec] = store_mod.list_for("Tristana")
    assert rec["label"] == "keep me"
    assert rec["notes"] == "vs poke"


def test_update_with_a_real_label_still_renames(store):
    store_mod, _ = store
    bid = store_mod.add("Tristana", {"label": "old"})
    assert store_mod.update("Tristana", bid, {"label": "  new  "}) is True
    assert _labels(store_mod) == ["new"]


def test_update_of_an_unknown_id_still_returns_false(store):
    store_mod, _ = store
    store_mod.add("Tristana", {"label": "keep me"})
    assert store_mod.update("Tristana", "deadbeef", {"label": "x"}) is False


@pytest.mark.parametrize("label", _BAD_LABELS + _NON_STRING_LABELS,
                         ids=_BAD_LABEL_IDS + _NON_STRING_IDS)
def test_route_update_answers_the_fixed_400(label, store):
    store_mod, path = store
    bid = store_mod.add("Tristana", {"label": "keep me"})
    before = path.read_bytes()
    h = _post({"action": "update", "champion": "Tristana", "id": bid,
               "patch": {"label": label}})
    assert h.code == 400, h.sent
    assert h.payload == {"error": "build.label required"}
    assert _MARK not in h.raw
    assert _labels(store_mod) == ["keep me"]
    assert path.read_bytes() == before


def test_route_update_with_a_real_label_is_still_200(store):
    store_mod, _ = store
    bid = store_mod.add("Tristana", {"label": "old"})
    h = _post({"action": "update", "champion": "Tristana", "id": bid,
               "patch": {"label": "new"}})
    assert h.code == 200, h.sent
    assert h.payload == {"ok": True}
    assert _labels(store_mod) == ["new"]


@pytest.mark.parametrize("label", _NON_STRING_LABELS, ids=_NON_STRING_IDS)
def test_add_refuses_a_non_string_label_with_the_fixed_400(label, store):
    """Sibling: add() raised AttributeError on a truthy non-string label."""
    store_mod, path = store
    with pytest.raises(store_mod.BuildValidationError):
        store_mod.add("Tristana", {"label": label})
    h = _post({"action": "add", "champion": "Tristana",
               "build": {"label": label}})
    assert h.code == 400, h.sent
    assert h.payload == {"error": "build.label required"}
    assert _MARK not in h.raw
    assert store_mod.list_for("Tristana") == []
    assert not path.exists()


@pytest.mark.parametrize("label", _BAD_LABELS, ids=_BAD_LABEL_IDS)
def test_add_still_refuses_a_blank_label(label, store):
    store_mod, _ = store
    with pytest.raises(store_mod.BuildValidationError) as exc:
        store_mod.add("Tristana", {"label": label})
    assert exc.value.public_message == "build.label required"
