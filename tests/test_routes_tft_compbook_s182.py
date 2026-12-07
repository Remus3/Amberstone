"""s182 S3: the TFT Comp Book routes (GET /api/tft/engine/compbook, POST .../select).

Rulings (scratchpad tft_comp_builds_rulings.md): R1 the book is STATIC and FROZEN for the length of
a live game, no live board-fit anywhere; R6 never another set's data (`set_not_ingested`); R7 the
planner route never passes lobby boards; R8 lobby clustering feeds on FINISHED games only and
carries no identity; R9 the selection lives in gitignored data/tft/compbook_selected.json, never in
the tracked comp selector file. The engine modules (tft.engine.compbook, tft_set.resolve_set_strict)
belong to other slices, so the unit tests inject fakes; ONE integration test uses the real modules
and runs once they exist (it skips before the S1 + S2 merge).
"""
# ruff: noqa: F811  (the `env` fixture is imported from test_routes_tft and used as a parameter)
from __future__ import annotations

import builtins
import copy
import hashlib
import importlib.util
import json
import re
import sys
import types
from pathlib import Path

import pytest

from dashboard import _dispatch
from dashboard import routes_tft as rt
from tests.test_routes_tft import ENGINE_FINISHED, _get, _H, _post, _rm616, _store, env
from tft import compbook_files
from tft import engine as tft_engine
from tft import tft_placement as tp
from tft import tft_set

# `env` is imported from test_routes_tft only to register the fixture; it is used by
# name as a test/fixture parameter, so read it once here to keep the import live (F401).
_FIXTURES = (env,)

REPO = Path(__file__).resolve().parent.parent
RESPONSE_FIXTURE = json.loads(
    (REPO / "tests" / "fixtures" / "tft_compbook" / "compbook_response_v1.json").read_text(encoding="utf-8"))
URL = "/api/tft/engine/compbook"
SELECT = "/api/tft/engine/compbook/select"
GOOD_SOURCE = "operator-measured: my own games, set-data ids only"
CONTRACT_KEYS = {"engine", "schema", "ok", "set_id", "live_set", "status", "live", "frozen",
                 "suppressed", "set_complete", "last_match_fit", "book"}


# --------------------------------------------------------------- fake S2 module


def _book(set_id=18, tag="a", comps=("op-x", "l-1111111111", "s-2222222222")):
    return {"engine": tft_engine.ENGINE_NAME, "schema": 1, "compbook_schema": 1, "set_id": set_id,
            "set_content_version": "16.0.1", "set_complete": True, "built_at": 1765000000.0,
            "version": "", "selected_comp_id": None,
            "sources": {"operator": 1, "own": 0, "lobby": 1, "solver": 1}, "solver_status": "ok",
            "comps": [{"comp_id": cid, "origin": "solver", "source_label": "UNTESTED", "label": f"{cid} {tag}",
                       "boards": {"early": [], "mid": [], "late": [f"U_{tag}"]}, "carry": {"unit_api": f"U_{tag}"}}
                      for cid in comps]}


class FakeCompbook:
    """Stands in for tft.engine.compbook; records what the route hands it."""

    def __init__(self):
        self.built = []
        self.validated = []
        self.fits = []
        self.tag = "a"
        self.fit_scores = {}
        self.problems = []
        self.votes_args = []

    def module(self):
        mod = types.ModuleType("tft.engine.compbook")
        mod.build_compbook = self.build_compbook
        mod.validate_curated = self.validate_curated
        mod.item_votes = self.item_votes
        mod.fit = self.fit
        mod.book_version = self.book_version
        return mod

    def build_compbook(self, setdata, **kw):
        self.built.append(dict(kw, setdata=setdata))
        return _book(kw["set_id"], self.tag)

    def validate_curated(self, doc, setdata):
        self.validated.append(doc)
        return [{"comp_id": "op-x", "origin": "operator"}], list(self.problems)

    def item_votes(self, boards, setdata):
        boards = [list(b) for b in boards]
        self.votes_args.append(boards)
        return {"n_boards": len(boards)}

    def fit(self, board, comp):
        self.fits.append((list(board), comp["comp_id"]))
        return self.fit_scores.get(comp["comp_id"], 0.0)

    @staticmethod
    def book_version(book, selected):
        raw = json.dumps([[c["comp_id"] for c in book["comps"]], selected, book["comps"][0]["label"]])
        return hashlib.sha1(raw.encode("ascii"), usedforsecurity=False).hexdigest()[:10]


@pytest.fixture
def fake(env, monkeypatch):
    """Env + fakes for the other slices' modules + tmp comp root; set 18 is the live set."""
    f = FakeCompbook()
    monkeypatch.setitem(sys.modules, "tft.engine.compbook", f.module())
    monkeypatch.setattr(tft_set, "resolve_set_strict", lambda live_set=None, *, root=None: 18, raising=False)
    monkeypatch.setattr(tft_set, "noted_live_set", lambda: 18)
    monkeypatch.setattr(tft_set, "env_pin", lambda: None)
    monkeypatch.setattr(rt, "COMPBOOK_ROOT", env)
    f.root = env
    return f


def _warm(path=URL):
    first = _get(path).json()
    rt._engine_join()
    return first, _get(path).json()


def _ready(fake_, **kw):
    _store(fake_.root, **kw)
    _rm616(fake_.root)
    return _warm()[1]


# ------------------------------------------------------------------ happy path


def test_compbook_warms_then_serves_the_book_with_the_contract_keys(fake):
    first, got = _warm()
    assert first["status"] == "warming" and first["book"] is None and first["set_id"] == 18
    assert set(got) == CONTRACT_KEYS
    assert got["ok"] is True and got["status"] == "ready" and got["engine"] == tft_engine.ENGINE_NAME
    assert got["schema"] == 1 and got["set_id"] == 18 and got["live_set"] == 18
    assert got["live"] is False and got["frozen"] is False and got["suppressed"] is None
    assert got["set_complete"] is True and got["last_match_fit"] is None
    book = got["book"]
    assert [c["comp_id"] for c in book["comps"]] == ["op-x", "l-1111111111", "s-2222222222"]
    assert book["selected_comp_id"] is None and re.fullmatch(r"[0-9a-f]{10}", book["version"])


def test_compbook_build_inputs_follow_the_contract(fake):
    _store(fake.root)
    _rm616(fake.root, extra_game=True)
    compbook_files.curated_path(18, fake.root).parent.mkdir(parents=True, exist_ok=True)
    compbook_files.curated_path(18, fake.root).write_text(
        json.dumps({"_source": GOOD_SOURCE, "schema": 1, "set_id": 18, "comps": []}), encoding="utf-8")
    fake.problems = ["comp op-bad: unknown unit"]
    _warm()
    assert len(fake.built) >= 1
    kw = fake.built[-1]
    assert kw["set_id"] == 18 and isinstance(kw["built_at"], float)
    assert kw["catalogue"]["set_id"] == 18 and kw["curated"] == [{"comp_id": "op-x", "origin": "operator"}]
    assert kw["lobby_catalogue"] is not None and kw["votes"]["n_boards"] >= 1
    assert isinstance(kw["set_complete"], bool) and "content_version" in kw
    assert fake.validated and fake.validated[-1]["_source"] == GOOD_SOURCE


def test_a_provenance_failing_curated_file_never_reaches_the_engine(fake):
    p = compbook_files.curated_path(18, fake.root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"_source": "from some-site.gg", "comps": [{"top4_rate": 0.9}]}), encoding="utf-8")
    _store(fake.root)
    _rm616(fake.root)
    _warm()
    assert fake.validated == [] and fake.built[-1]["curated"] == []


def test_editing_the_curated_file_rebuilds_the_book(fake):
    _store(fake.root)
    _rm616(fake.root)
    _warm()
    n_before = len(fake.built)
    key_before = rt._engine_key(18)
    p = compbook_files.curated_path(18, fake.root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"_source": GOOD_SOURCE, "comps": []}), encoding="utf-8")
    assert rt._engine_key(18) != key_before and rt._engine_key(18)[-1] is not None
    rt._engine_refresh(18)
    assert len(fake.built) == n_before + 1


def test_lobby_pseudo_records_carry_no_identity_and_skip_the_local_player(env):
    _rm616(env, extra_game=True)
    pairs = rt._set_rm616_records(18)
    assert len(pairs) >= 2
    records = rt._lobby_pseudo_records(pairs, 18)
    assert records, "no lobby records built: the test would pass on an empty set"
    allowed = {"match_id", "set_id", "queue_kind", "placement", "placement_conf", "placement_src",
               "final_board", "rounds", "shop_refreshes", "units", "champion_api", "star", "items", "cost"}

    def keys(node):
        if isinstance(node, dict):
            for k, v in node.items():
                yield k
                yield from keys(v)
        elif isinstance(node, list):
            for v in node:
                yield from keys(v)

    assert set(keys(records)) <= allowed
    dumped = json.dumps(records)
    for _gid, rec in pairs:
        for p in rec["players"]:
            for k, v in p.items():
                if k != "board" and isinstance(v, str) and len(v) > 3:
                    assert v not in dumped, f"identity field {k} leaked into a lobby record"
    for gid, rec in pairs:
        mine = [r for r in records if r["match_id"].startswith(f"{gid}-p")]
        assert all(re.fullmatch(rf"{gid}-p[1-8]", r["match_id"]) for r in mine)
        assert rec["local_placement"] not in {r["placement"] for r in mine}
        assert len(mine) <= 7 and all(r["final_board"] for r in mine)


def test_a_record_with_no_local_player_makes_no_lobby_rows(env):
    _rm616(env)
    gid, rec = rt._set_rm616_records(18)[0]
    for p in rec["players"]:
        p["is_local"] = False
    assert rt._lobby_pseudo_records([(gid, rec)], 18) == []


# ------------------------------------------------------------------ set handling


def test_a_live_set_that_is_not_ingested_serves_no_book_never_another_set(fake, monkeypatch):
    monkeypatch.setattr(tft_set, "resolve_set_strict", lambda live_set=None, *, root=None: None, raising=False)
    monkeypatch.setattr(tft_set, "noted_live_set", lambda: 19)
    monkeypatch.setattr(rt, "engine_model", lambda *a, **k: pytest.fail("a set-18 model was consulted for set 19"))
    got = _get(URL).json()
    assert got["status"] == "set_not_ingested" and got["book"] is None
    assert got["set_id"] is None and got["live_set"] == 19 and got["set_complete"] is False
    assert set(got) == CONTRACT_KEYS and got["last_match_fit"] is None


def test_nothing_ingested_and_no_live_set_reads_empty(fake, monkeypatch):
    monkeypatch.setattr(tft_set, "resolve_set_strict", lambda live_set=None, *, root=None: None, raising=False)
    monkeypatch.setattr(tft_set, "noted_live_set", lambda: None)
    got = _get(URL).json()
    assert got["status"] == "empty" and got["book"] is None and got["live_set"] is None


def test_the_set_query_param_selects_an_ingested_set_only(fake, monkeypatch):
    monkeypatch.setattr(tft_set, "ingested_sets", lambda root=None: [17, 18])
    got = _get(URL + "?set=19").json()
    assert got["status"] == "set_not_ingested" and got["book"] is None and got["live_set"] == 19
    assert got["set_id"] is None
    ok = _get(URL + "?set=18").json()
    assert ok["set_id"] == 18 and ok["live_set"] == 18 and ok["status"] == "warming"


def test_a_book_that_could_not_be_built_reads_empty_and_the_rest_still_serves(fake):
    mod = fake.module()

    def boom(*a, **k):
        raise RuntimeError("raw internal detail: do-not-leak")

    mod.build_compbook = boom
    sys.modules["tft.engine.compbook"] = mod
    _store(fake.root)
    _rm616(fake.root)
    _first, got = _warm()
    assert got["status"] == "empty" and got["book"] is None and set(got) == CONTRACT_KEYS
    assert "do-not-leak" not in json.dumps(got)
    ms = _get("/api/tft/engine/milestones?set=18").json()
    assert ms["status"] == "ready"                                # the model itself still built


# --------------------------------------------------------------- live game: frozen


def _force_book(tag):
    with rt._ENGINE_LOCK:
        rt._ENGINE_MODELS[18]["compbook"] = _book(18, tag)


def test_in_game_the_book_is_suppressed_frozen_and_has_no_fit(fake, monkeypatch):
    _store(fake.root, open_match=False)
    _rm616(fake.root)
    fake.fit_scores = {"op-x": 0.9}
    _warm()                                                       # not live: model + book exist
    assert _get(URL).json()["last_match_fit"] is not None         # post-game fit works when not live
    fake.fits.clear()
    monkeypatch.setattr(rt, "_live_game_now", lambda: True)
    # a half-live view: the store has no fresh round in this assertion, only the health flag
    one = _get(URL).json()
    assert one["live"] is True and one["suppressed"] == "live_game" and one["frozen"] is True
    assert one["last_match_fit"] is None and fake.fits == []
    _force_book("zzz")                                            # the model moves under a live game
    two = _get(URL).json()
    assert two["book"] == one["book"] and two["frozen"] is True
    monkeypatch.setattr(rt, "_live_game_now", lambda: False)
    three = _get(URL).json()
    assert three["live"] is False and three["frozen"] is False and three["suppressed"] is None
    assert three["book"]["comps"][0]["label"].endswith("zzz")     # unfrozen: the new model shows


def test_a_fresh_round_freezes_the_book_too(fake):
    _store(fake.root, fresh=True)                                 # an open match with a fresh round
    _rm616(fake.root)
    first = _warm()[1]
    assert first["live"] is True and first["suppressed"] == "live_game" and first["frozen"] is True
    assert first["last_match_fit"] is None
    _force_book("new")
    assert _get(URL).json()["book"]["comps"][0]["label"].endswith(" a")


def test_selection_is_allowed_in_game_and_changes_only_selection_and_version(fake, monkeypatch):
    _ready(fake)
    monkeypatch.setattr(rt, "_live_game_now", lambda: True)
    before = _get(URL).json()["book"]
    code = _post(SELECT, {"comp_id": "l-1111111111"})
    assert code.status == 200 and code.json()["selected_comp_id"] == "l-1111111111"
    after = _get(URL).json()
    assert after["frozen"] is True and after["book"]["selected_comp_id"] == "l-1111111111"
    assert after["book"]["version"] == code.json()["version"] != before["version"]
    assert after["book"]["comps"] == before["comps"]


def test_a_frozen_copy_older_than_the_cap_is_refrozen(fake, monkeypatch):
    _ready(fake)
    monkeypatch.setattr(rt, "_live_game_now", lambda: True)
    _get(URL)
    _force_book("next-game")
    with rt._COMPBOOK_LOCK:
        for snap in rt._COMPBOOK_FROZEN.values():
            snap["at"] -= rt.COMPBOOK_FROZEN_MAX_AGE_S + 1
    assert _get(URL).json()["book"]["comps"][0]["label"].endswith("next-game")


# ------------------------------------------------------------- post-game fit


def test_last_match_fit_is_the_nearest_comp_to_the_newest_finished_board(fake):
    _store(fake.root, open_match=False)
    _rm616(fake.root)
    fake.fit_scores = {"op-x": 0.2, "l-1111111111": 0.624, "s-2222222222": 0.5}
    _first, got = _warm()
    assert got["last_match_fit"] == {"match_id": str(1000000001), "comp_id": "l-1111111111", "score": 0.62}
    board, _cid = fake.fits[-1]
    assert board and all(isinstance(a, str) for a in board)
    assert board == [u["champion_api"] for u in rt._rm616_board(rt._rm616_load(1000000001))]


def test_last_match_fit_is_null_when_nothing_is_near(fake):
    _store(fake.root, open_match=False)
    _rm616(fake.root)
    fake.fit_scores = {}
    assert _warm()[1]["last_match_fit"] is None


def test_a_live_detection_gap_still_nulls_the_fit_fail_safe(fake):
    """s182 C5 (audit P2): a stale OPEN round with the live gate momentarily
    off (no fresh capture, no health flag) is a mid-game detection gap, not a
    finished game. `live` reads False, yet the previous game's board-fit must
    NOT be served to a surface that could be in game (fail safe toward
    suppression): the fit is nulled and never computed."""
    # open match present but its round is stale, and _live_game_now is False by
    # default here (the same half-live store the gap produces).
    _store(fake.root, open_match=True, fresh=False)
    _rm616(fake.root)
    fake.fit_scores = {"op-x": 0.9, "l-1111111111": 0.624}
    got = _warm()[1]
    assert got["live"] is False                      # the live gate did not fire
    assert got["last_match_fit"] is None             # ... but the fit is suppressed anyway
    assert fake.fits == []                            # and never even scored (no board read)


def test_the_post_game_fit_still_serves_once_the_open_match_closes(fake):
    """The control for the gap guard: a genuinely finished game closes the open
    match (no round in the live store), so the real post-game fit is kept."""
    _store(fake.root, open_match=False)
    _rm616(fake.root)
    fake.fit_scores = {"op-x": 0.2, "l-1111111111": 0.624}
    got = _warm()[1]
    assert got["live"] is False and got["last_match_fit"] is not None
    assert got["last_match_fit"]["comp_id"] == "l-1111111111"


def test_fit_suppressed_predicate_rules_out_a_live_game_before_serving_a_fit():
    """Unit check of the fail-safe predicate itself: live -> suppressed; a
    present round -> suppressed; only a cleared live store serves the fit."""
    now = 1765000000.0
    calls = {"round": None}
    orig_live = rt._live_cached
    orig_game = rt._live_game_now
    try:
        rt._live_cached = lambda _now=None: {"round": calls["round"]}  # type: ignore[assignment]
        rt._live_game_now = lambda: False  # type: ignore[assignment]
        assert rt._fit_suppressed(now, live=True) is True       # definitely live
        assert rt._fit_suppressed(now, live=False) is False     # cleared store -> serve
        calls["round"] = {"stage": "5-1"}
        assert rt._fit_suppressed(now, live=False) is True      # open round -> gap, suppress
    finally:
        rt._live_cached = orig_live
        rt._live_game_now = orig_game


# ------------------------------------------------------------------- select POST


def test_select_round_trips_through_the_tmp_root_and_the_get(fake):
    got = _ready(fake, open_match=False)
    assert got["book"]["selected_comp_id"] is None
    r = _post(SELECT, {"comp_id": "l-1111111111"})
    assert r.status == 200
    body = r.json()
    assert body["ok"] is True and body["set_id"] == 18 and body["selected_comp_id"] == "l-1111111111"
    path = compbook_files.selected_path(fake.root)
    assert path == fake.root / "data" / "tft" / "compbook_selected.json" and path.is_file()
    assert json.loads(path.read_text(encoding="utf-8"))["comp_id"] == "l-1111111111"
    assert [p.name for p in path.parent.iterdir() if p.suffix == ".tmp"] == []
    served = _get(URL).json()["book"]
    assert served["selected_comp_id"] == "l-1111111111" and served["version"] == body["version"]
    cleared = _post(SELECT, {"comp_id": None, "set": 18})
    assert cleared.status == 200 and cleared.json()["selected_comp_id"] is None
    assert _get(URL).json()["book"]["selected_comp_id"] is None


@pytest.mark.parametrize("body", [
    {"comp_id": "../etc/passwd"}, {"comp_id": ""}, {"comp_id": "x" * 65}, {"comp_id": 5},
    {"comp_id": ["op-x"]}, {"comp_id": "has space"}, {"comp_id": "not-in-the-book"}, {},
])
def test_select_rejects_a_malformed_or_unknown_comp_id(fake, body):
    _ready(fake, open_match=False)
    r = _post(SELECT, body)
    assert r.status == 400 and r.json() == {"ok": False, "error": "bad_comp_id"}
    assert not compbook_files.selected_path(fake.root).exists()


@pytest.mark.parametrize(("body", "code", "error"), [
    ([], 400, "bad_request"), ("op-x", 400, "bad_request"), (None, 400, "bad_request"),
    ({"comp_id": None, "extra": 1}, 400, "bad_request"), ({"comp_id": None, "set": "18"}, 400, "bad_request"),
    ({"comp_id": None, "set": True}, 400, "bad_request"), ({"comp_id": None, "set": 0}, 400, "bad_request"),
    ({"comp_id": "x" * 5000}, 413, "body_too_large"),
])
def test_select_validates_the_body_shape_and_bounds_its_size(fake, body, code, error):
    _ready(fake, open_match=False)
    r = _post(SELECT, body)
    assert r.status == code and r.json() == {"ok": False, "error": error}
    assert not compbook_files.selected_path(fake.root).exists()


def test_select_with_no_book_is_409(fake):
    r = _post(SELECT, {"comp_id": "op-x"})                       # still warming: no model yet
    assert r.status == 409 and r.json() == {"ok": False, "error": "no_book"}
    rt._engine_join()


def test_select_for_a_set_that_is_not_ingested_is_409(fake, monkeypatch):
    monkeypatch.setattr(tft_set, "resolve_set_strict", lambda live_set=None, *, root=None: None, raising=False)
    r = _post(SELECT, {"comp_id": "op-x"})
    assert r.status == 409 and r.json()["error"] == "no_book"


def test_a_failed_save_answers_a_fixed_message(fake, monkeypatch):
    _ready(fake, open_match=False)
    monkeypatch.setattr(compbook_files, "save_selected", lambda *a, **k: False)
    r = _post(SELECT, {"comp_id": "op-x"})
    assert r.status == 500 and r.json() == {"ok": False, "error": "save_failed"}


def test_a_stale_selection_from_another_book_reads_as_none(fake):
    _ready(fake, open_match=False)
    compbook_files.save_selected(18, "c-gone000000", fake.root)
    assert _get(URL).json()["book"]["selected_comp_id"] is None


def test_unexpected_failures_answer_a_fixed_500_and_log_the_raw_error(fake, monkeypatch, caplog):
    monkeypatch.setattr(rt, "_compbook_set", lambda qs: (_ for _ in ()).throw(RuntimeError("raw secret detail")))
    h = _get(URL)
    assert h.status == 500 and h.json() == rt.INTERNAL_ERROR and b"secret" not in h.body
    h2 = _H(SELECT)
    assert _dispatch.dispatch_post(h2, {"comp_id": None}) is True
    assert h2.status == 500 and b"secret" not in h2.body


# --------------------------------------------------------------------- planner (R7)


def test_the_planner_route_never_passes_lobby_boards(fake, monkeypatch):
    from tft.engine import recommend
    calls = []
    real = recommend.planner_choices

    def spy(*a, **k):
        calls.append(k)
        return real(*a, **k)

    monkeypatch.setattr(recommend, "planner_choices", spy)
    _store(fake.root, fresh=True, finished=ENGINE_FINISHED)      # fresh round + opponent boards in the store
    _rm616(fake.root)
    _get("/api/tft/engine/planner?set=18")
    rt._engine_join()
    out = _get("/api/tft/engine/planner?set=18").json()
    assert out["live_status"] == "live" and out["planner"]["choices"], "needs a live lobby and a choice"
    assert all(c["contest"] is None for c in out["planner"]["choices"])
    assert calls and all(k.get("lobby_boards") is None for k in calls)


# --------------------------------------------------------- write targets / contract


def test_the_tracked_comp_selector_is_never_written(fake, monkeypatch):
    written = []
    real_open = builtins.open

    def spy_open(file, mode="r", *a, **k):
        if any(c in str(mode) for c in "wax+"):
            written.append(str(file))
        return real_open(file, mode, *a, **k)

    real_write = Path.write_text
    real_replace = Path.replace

    def spy_write(self, *a, **k):
        written.append(str(self))
        return real_write(self, *a, **k)

    def spy_replace(self, target):
        written.append(str(target))
        return real_replace(self, target)

    monkeypatch.setattr(builtins, "open", spy_open)
    monkeypatch.setattr(Path, "write_text", spy_write)
    monkeypatch.setattr(Path, "replace", spy_replace)
    _ready(fake, open_match=False)
    assert _post(SELECT, {"comp_id": "op-x"}).status == 200
    _post(SELECT, {"comp_id": None})
    joined = "\n".join(written).replace("\\", "/")
    assert "compbook_selected.json" in joined
    assert "comp_state" not in joined
    for p in written:
        assert not Path(p).resolve().is_relative_to(REPO / "data") or "tft" in Path(p).parts


def test_routes_are_registered_in_the_module_tables_only():
    assert any(m(URL) and not m(SELECT) for m, _f in rt.GET_ROUTES)
    assert any(m(URL + "?set=19") for m, _f in rt.GET_ROUTES)
    assert any(m(SELECT) for m, _f in rt.POST_ROUTES)
    assert not any(m(SELECT) for m, _f in rt.GET_ROUTES)
    assert not any(m(URL) for m, _f in rt.POST_ROUTES)


def test_the_response_matches_the_published_fixture_shape(fake):
    """The fixture is the shape S4 / S5 code against: serve it through the route unchanged."""
    book = copy.deepcopy(RESPONSE_FIXTURE["book"])
    fixed = FakeCompbook()
    mod = fixed.module()
    mod.build_compbook = lambda setdata, **kw: copy.deepcopy(book)
    mod.book_version = lambda b, selected: book["version"]
    mod.fit = lambda board, comp: 0.62 if comp["comp_id"] == "l-0a1b2c3d4e" else 0.1
    sys.modules["tft.engine.compbook"] = mod
    p = compbook_files.selected_path(fake.root)
    p.parent.mkdir(parents=True, exist_ok=True)
    compbook_files.save_selected(18, "op-ahri-line", fake.root)
    _store(fake.root, open_match=False)
    _rm616(fake.root)
    got = _warm()[1]
    assert set(got) == set(RESPONSE_FIXTURE) == CONTRACT_KEYS
    assert got["status"] == "ready" and got["book"] == dict(book, selected_comp_id="op-ahri-line")
    assert got["last_match_fit"]["comp_id"] == RESPONSE_FIXTURE["last_match_fit"]["comp_id"]
    assert set(got["last_match_fit"]) == set(RESPONSE_FIXTURE["last_match_fit"])


def test_the_fixture_itself_obeys_the_contract():
    fx = RESPONSE_FIXTURE
    assert set(fx) == CONTRACT_KEYS and fx["status"] in ("ready", "warming", "set_not_ingested", "empty")
    comps = fx["book"]["comps"]
    assert len(comps) >= 3, "empty fixture would pass the loops below"
    labels = {"PINNED", "OWN-HISTORY", "CLUSTER", "UNTESTED"}
    for c in comps:
        assert c["source_label"] in labels and c["label"] and c["carry"]["unit_api"]
        assert set(c["boards"]) == {"early", "mid", "late"} and c["boards"]["late"]
        assert (c["sample"] is None) == (c["source_label"] == "UNTESTED")
        assert set(c["units"]) >= set(c["boards"]["late"]) | {c["carry"]["unit_api"]}
        assert len(c["notes"]) <= 120 and c["notes"].isascii()
    raw = json.dumps(fx)
    raw.encode("ascii")
    for banned in ("puuid", "riot_id", "summoner", "gameName"):
        assert banned not in raw


def test_no_state_payload_change_is_part_of_this_slice():
    src = (REPO / "dashboard" / "routes_tft.py").read_text(encoding="utf-8")
    assert "compbook_version" not in src


# ------------------------------------------------------------ real modules


def _real_modules_exist():
    return all(importlib.util.find_spec(m) is not None
               for m in ("tft.engine.compbook", "tft.engine.solver")) and hasattr(tft_set, "resolve_set_strict")


@pytest.mark.skipif(not _real_modules_exist(), reason="S1 + S2 are not merged in this tree yet")
def test_integration_real_engine_serves_a_cold_start_book(env, monkeypatch):
    monkeypatch.setattr(rt, "COMPBOOK_ROOT", env)
    monkeypatch.setattr(tft_set, "noted_live_set", lambda: None)
    monkeypatch.setenv("RC_TFT_SET", "18")
    _store(env, open_match=False)
    _rm616(env, extra_game=True)
    _first, got = _warm()
    assert got["status"] == "ready" and got["set_id"] == 18
    comps = got["book"]["comps"]
    assert len(comps) >= 5
    for c in comps:
        assert c["source_label"] in {"PINNED", "OWN-HISTORY", "CLUSTER", "UNTESTED"}
        assert c["label"] and c["carry"]["unit_api"] and set(c["boards"]) == {"early", "mid", "late"}
        assert isinstance(c["trait_targets"], list)
    assert re.fullmatch(r"[0-9a-f]{10}", got["book"]["version"])
    pick = comps[0]["comp_id"]
    r = _post(SELECT, {"comp_id": pick})
    assert r.status == 200 and r.json()["selected_comp_id"] == pick
    after = _get(URL).json()["book"]
    assert after["selected_comp_id"] == pick and after["version"] == r.json()["version"]
    assert tp._STORE_DIR.exists()                                 # the env fixture pinned the stores to tmp


def test_the_fixture_carries_the_c4c_additive_keys():
    # s182 C4c: per-item sources, items_basis, inferred / data_basis (additive)
    book = RESPONSE_FIXTURE["book"]
    assert isinstance(book["data_basis"], list)
    assert book["comps"], "an empty fixture would pass the loop below"
    for c in book["comps"]:
        assert len(c["carry"]["item_sources"]) == len(c["carry"]["items"])
        assert "items_basis" in c["carry"]
        assert c["inferred"] == bool(c["data_basis"])
