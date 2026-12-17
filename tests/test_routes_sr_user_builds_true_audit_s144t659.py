"""s144 true-audit cycle 659: dashboard/routes_sr_user_builds.py, second pass.

First pass: s144 cycle 566 (S144-T-2253..2256). This file pins two more
route findings:

- S144-T-2663: the ``update`` action chose its patch with
  ``payload.get("patch") or payload.get("build")`` - TRUTHINESS, the same
  class S144-T-2255 closed for the default action. A present ``patch`` that
  is falsy (``{}``, ``[]``, ``0``, ``""``, ``false``) was silently replaced by
  the ``build`` key, so ``{"patch": {}, "build": {...}}`` rewrote the stored
  build from ``build`` and answered 200, and ``{"patch": [], "build": ...}``
  (a wrong-shaped patch) was applied instead of refused. A present, non-null
  ``patch`` is now THE patch: a dict is applied, an empty dict or a
  non-dict is the existing ``id + patch required`` 400, and ``build`` is the
  fallback only when ``patch`` is absent or JSON null (unchanged).
- S144-T-2664: the module docstring promised "422 if engine rejects shape";
  the route has never sent a 422 - a store rejection is the store's own
  RC-authored 400 (``BuildValidationError``), and an update / delete of an
  unknown id is a 404 the docstring did not list. The docstring now states
  what the code sends, and this test pins that no 422 literal remains.

Every case drives the route entry point with the store redirected to
tmp_path, so the real store is never read or written.
"""
from __future__ import annotations

import inspect
import json

import pytest

from coaches import sr_user_builds as store_mod
from dashboard import routes_sr_user_builds as ub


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
    def body(self):
        return json.loads(self.sent[1].decode("utf-8"))


@pytest.fixture
def store(tmp_path, monkeypatch):
    path = tmp_path / "user_builds.json"
    monkeypatch.setattr(store_mod, "_STORE_PATH", path)
    store_mod.clear_cache()
    try:
        yield path
    finally:
        store_mod.clear_cache()


def _post(payload) -> _Handler:
    h = _Handler()
    ub._serve_user_builds_post(h, payload)
    return h


def _seed_one() -> str:
    """Add one build through the route; return its id."""
    h = _post({"action": "add", "champion": "Tristana",
               "build": {"label": "Crit", "items": ["Infinity Edge"]}})
    assert h.code == 200, h.sent
    return h.body["id"]


def _stored(build_id: str) -> dict:
    (rec,) = [b for b in store_mod.list_for("Tristana")
              if b["id"] == build_id]
    return rec


# -- S144-T-2663: a present patch is THE patch ------------------------------

@pytest.mark.parametrize("falsy_patch", [{}, [], 0, "", False],
                         ids=["empty-dict", "empty-list", "zero",
                              "empty-str", "false"])
def test_present_falsy_patch_never_falls_back_to_build(store, falsy_patch):
    build_id = _seed_one()
    before = store.read_bytes()
    h = _post({"action": "update", "champion": "Tristana", "id": build_id,
               "patch": falsy_patch,
               "build": {"label": "FROM-BUILD", "items": ["Kraken Slayer"]}})
    assert h.code == 400, h.sent
    assert h.body == {"error": "id + patch required"}
    # The build key was NOT applied: the store is byte-identical.
    assert store.read_bytes() == before
    rec = _stored(build_id)
    assert rec["label"] == "Crit"
    assert rec["items"] == ["Infinity Edge"]


def test_present_non_dict_truthy_patch_is_refused_not_replaced(store):
    build_id = _seed_one()
    h = _post({"action": "update", "champion": "Tristana", "id": build_id,
               "patch": ["label"], "build": {"label": "FROM-BUILD"}})
    assert h.code == 400, h.sent
    assert _stored(build_id)["label"] == "Crit"


def test_dict_patch_wins_over_build(store):
    build_id = _seed_one()
    h = _post({"action": "update", "champion": "Tristana", "id": build_id,
               "patch": {"label": "FROM-PATCH"},
               "build": {"label": "FROM-BUILD"}})
    assert h.code == 200, h.sent
    assert _stored(build_id)["label"] == "FROM-PATCH"


@pytest.mark.parametrize("payload_extra", [{}, {"patch": None}],
                         ids=["patch-absent", "patch-null"])
def test_build_is_the_fallback_when_patch_is_absent_or_null(
        store, payload_extra):
    build_id = _seed_one()
    payload = {"action": "update", "champion": "Tristana", "id": build_id,
               "build": {"label": "FROM-BUILD"}}
    payload.update(payload_extra)
    h = _post(payload)
    assert h.code == 200, h.sent
    assert _stored(build_id)["label"] == "FROM-BUILD"


def test_no_patch_and_no_build_is_still_the_400(store):
    build_id = _seed_one()
    h = _post({"action": "update", "champion": "Tristana", "id": build_id})
    assert h.code == 400, h.sent
    assert h.body == {"error": "id + patch required"}


def test_unknown_id_update_is_404(store):
    _seed_one()
    h = _post({"action": "update", "champion": "Tristana", "id": "ffffffff",
               "patch": {"label": "X"}})
    assert h.code == 404, h.sent


# -- S144-T-2664: the docstring states what the route sends -----------------

def test_docstring_promises_no_422_and_lists_the_404():
    doc = inspect.getdoc(ub) or ""
    assert "422" not in doc
    assert "404" in doc


def test_store_rejection_is_a_400_not_a_422(store):
    h = _post({"action": "add", "champion": "Tristana", "build": {"items": []}})
    assert h.code == 400, h.sent
    assert h.body == {"error": "build.label required"}
