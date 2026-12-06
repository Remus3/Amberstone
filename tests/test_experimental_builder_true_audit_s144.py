"""True-audit of coaches/experimental_builder.py (s144 lane 8, S144-T-1313..1318).

Every regression test here was red on the pre-audit file; the few that
pass there are characterization pins (round trips, good input kept). The module is reached live on
every post-game rating (performance_tracker.save_rating calls consume_active
and, on a marker, record_result), and its store data/experimental_builds.json
is read by the ARAM coach. Every test redirects both state files to tmp_path
and stubs the anthropic module and the cost tracker, so nothing reaches the
live data/ tree or the real spend ledger.

- S144-T-1313 the client was built per call with the SDK default max_retries=2
  (three 15 s timeouts plus backoff on the rating save path) and never closed;
  only content[0] was read; a blank or non-string key was sent to the API.
- S144-T-1314 a junk store shape (non-dict top level, entry, current or
  history entry, non-list history, non-int iteration) raised out of
  get_current / get_history / record_result / clear / generate.
- S144-T-1315 the parsed build could be unplayable: a duplicate summoner
  ([4, 4], or Mark + Snowball = [32, 32]) and a keystone outside its own
  primary tree (Conqueror on a Sorcery page); a non-string reply raised.
- S144-T-1316 a None / blank / non-string champion spent a Haiku call and
  wrote a "null" or "" key; a non-string grade or non-dict game_state raised;
  consume_active handed back a list or a non-string champion.
- S144-T-1317 a failed store write raised out of generate / record_result /
  clear, which document a dict / None / bool return.
- S144-T-1318 the read-modify-write sections had no lock, so a clear() racing
  a record_result() was undone by the stale save.
"""
from __future__ import annotations

import json
import sys
import threading
import time
import types

import pytest

import coaches.experimental_builder as eb
from tests._timing_budget import fleet_test_guard

_GOOD_REPLY = (
    "Label: On-Hit Bruiser\n"
    "Rationale: Lean into attack speed.\n"
    "Keystone: Lethal Tempo\n"
    "Primary: Precision\n"
    "Secondary: Resolve\n"
    "Summoners: Flash, Snowball\n"
    "Items: Blade of the Ruined King, Wit's End, Guinsoo's Rageblade, "
    "Terminus, Sterak's Gage, Jak'Sho\n"
)


class _Block:
    def __init__(self, text=None, kind="text"):
        self.type = kind
        if text is not None:
            self.text = text


class _Resp:
    def __init__(self, blocks):
        self.content = blocks


class _FakeClient:
    instances: list = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.closed = False
        self.reply = _FakeClient.next_reply
        self.raise_on_create = _FakeClient.next_raise
        _FakeClient.instances.append(self)
        self.messages = self

    def create(self, **kwargs):
        if self.raise_on_create is not None:
            raise self.raise_on_create
        return self.reply

    def close(self):
        self.closed = True


@pytest.fixture
def iso(tmp_path, monkeypatch):
    monkeypatch.setattr(eb, "_BUILDS_PATH", tmp_path / "experimental_builds.json")
    monkeypatch.setattr(eb, "_ACTIVE_PATH", tmp_path / "experimental_active.json")
    _FakeClient.instances = []
    _FakeClient.next_reply = _Resp([_Block(_GOOD_REPLY)])
    _FakeClient.next_raise = None
    fake_anthropic = types.ModuleType("anthropic")
    fake_anthropic.Anthropic = _FakeClient
    monkeypatch.setitem(sys.modules, "anthropic", fake_anthropic)
    import core.cost_tracker as ct

    class _Tracker:
        def gate_disabled(self, gate):
            return False

    monkeypatch.setattr(ct, "get_tracker", lambda: _Tracker())
    monkeypatch.setattr(ct, "record_anthropic_response", lambda *a, **k: None)
    return tmp_path


def _write_store(iso_dir, payload):
    (iso_dir / "experimental_builds.json").write_text(
        payload if isinstance(payload, str) else json.dumps(payload),
        encoding="utf-8")


def _read_store(iso_dir):
    return json.loads((iso_dir / "experimental_builds.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- S144-T-1313

class TestClientLifetime:
    def test_client_has_no_sdk_retries(self, iso):
        assert eb.generate("Lulu", "sk-test") is not None
        assert _FakeClient.instances[0].kwargs.get("max_retries") == 0

    def test_client_closed_on_success(self, iso):
        eb.generate("Lulu", "sk-test")
        assert _FakeClient.instances[0].closed is True

    def test_client_closed_when_the_call_raises(self, iso):
        _FakeClient.next_raise = RuntimeError("boom")
        assert eb.generate("Lulu", "sk-test") is None
        assert _FakeClient.instances[0].closed is True

    def test_reply_after_a_non_text_first_block_is_read(self, iso):
        _FakeClient.next_reply = _Resp([_Block(None, kind="thinking"), _Block(_GOOD_REPLY)])
        build = eb.generate("Lulu", "sk-test")
        assert build is not None
        assert build["runes"]["keystone"] == "Lethal Tempo"

    @pytest.mark.parametrize("key", ["   ", "\n", 12345, b"sk-bytes"])
    def test_blank_or_non_string_key_is_treated_as_missing(self, iso, key):
        assert eb.generate("Lulu", key) is None
        assert eb.adapt("Lulu", key) is None
        assert _FakeClient.instances == []

    def test_key_is_stripped_before_use(self, iso):
        eb.generate("Lulu", "  sk-test\n")
        assert _FakeClient.instances[0].kwargs["api_key"] == "sk-test"


# ---------------------------------------------------------------- S144-T-1314

class TestJunkStoreShape:
    @pytest.mark.parametrize("payload", [
        "[1, 2]", '"text"', "7", '{"Lulu": "x"}', '{"Lulu": [1]}',
        '{"Lulu": {"current": "x"}}', '{"Lulu": {"current": [1]}}',
    ])
    def test_get_current_never_raises(self, iso, payload):
        _write_store(iso, payload)
        assert eb.get_current("Lulu") is None

    @pytest.mark.parametrize("payload", [
        "[1, 2]", '{"Lulu": "x"}', '{"Lulu": {"history": "abc"}}',
        '{"Lulu": {"history": {"a": 1}}}',
    ])
    def test_get_history_is_a_list_of_dicts(self, iso, payload):
        _write_store(iso, payload)
        assert eb.get_history("Lulu") == []

    def test_get_history_drops_non_dict_entries(self, iso):
        _write_store(iso, {"Lulu": {"history": [1, "x", {"iteration": 1}]}})
        assert eb.get_history("Lulu") == [{"iteration": 1}]

    @pytest.mark.parametrize("payload", [
        '{"Lulu": "x"}', '{"Lulu": {"current": "x"}}', '{"Lulu": {"current": [1, 2]}}',
    ])
    def test_record_result_on_junk_entry_is_no_current(self, iso, payload):
        _write_store(iso, payload)
        assert eb.record_result("Lulu", "A", {})["verdict"] == "no_current"

    def test_record_result_replaces_a_non_list_history(self, iso):
        _write_store(iso, {"Lulu": {"current": {"iteration": 1}, "history": "x"}})
        out = eb.record_result("Lulu", "A", {})
        assert out["verdict"] == "validated"
        hist = _read_store(iso)["Lulu"]["history"]
        assert isinstance(hist, list) and len(hist) == 1

    def test_history_block_tolerates_junk_entries(self, iso):
        block = eb._build_history_block(
            [1, {"result": "x"}, {"items": "abcdef", "runes": "x"}, {"iteration": 2}])
        assert "a, b, c" not in block
        assert "it.2" in block

    @pytest.mark.parametrize("it_json", ['"2"', "null", "2.5", "true", "-3", "NaN",
                                         "1e400"])
    def test_non_int_iteration_restarts_cleanly(self, iso, it_json):
        _write_store(iso, '{"Lulu": {"current": {"iteration": ' + it_json
                     + '}, "history": []}}')
        build = eb.generate("Lulu", "sk-test")
        assert build is not None
        assert isinstance(build["iteration"], int) and build["iteration"] >= 1
        assert not isinstance(build["iteration"], bool)

    def test_next_iteration_follows_the_highest_history_iteration(self, iso):
        _write_store(iso, {"Lulu": {"current": None, "history": [
            {"iteration": 1}, {"iteration": 4}, {"iteration": 4}]}})
        assert eb.generate("Lulu", "sk-test")["iteration"] == 5

    def test_history_length_is_a_floor_without_a_current(self, iso):
        _write_store(iso, {"Lulu": {"current": None, "history": [
            {"label": "a"}, {"label": "b"}, {"label": "c"}]}})
        assert eb.generate("Lulu", "sk-test")["iteration"] == 4

    def test_deeply_nested_store_reads_as_empty(self, iso):
        _write_store(iso, '{"Lulu": ' + "[" * 50000 + "]" * 50000 + "}")
        assert eb.get_current("Lulu") is None
        assert eb.record_result("Lulu", "A", {})["verdict"] == "no_current"

    @pytest.mark.parametrize("champ", [["Lulu"], {"a": 1}, None, 5])
    def test_non_string_champion_reads_as_absent(self, iso, champ):
        _write_store(iso, {"Lulu": {"current": {"iteration": 1}}})
        assert eb.get_current(champ) is None
        assert eb.get_history(champ) == []
        assert eb.record_result(champ, "A", {})["verdict"] == "no_current"
        assert eb.clear(champ) is False

    def test_clear_on_non_dict_store_is_false(self, iso):
        _write_store(iso, "[1, 2]")
        assert eb.clear("Lulu") is False

    def test_load_does_not_swallow_a_programming_error(self, iso, monkeypatch):
        _write_store(iso, {"Lulu": {}})

        def _bad_loads(*a, **k):
            raise KeyError("bug")

        monkeypatch.setattr(eb.json, "loads", _bad_loads)
        with pytest.raises(KeyError):
            eb._load()


# ---------------------------------------------------------------- S144-T-1315

class TestParsedBuildIsPlayable:
    def test_duplicate_summoner_is_dropped(self):
        out = eb._parse_haiku("Keystone: Conqueror\nSummoners: Flash, Flash\nItems: A")
        assert out["summoners"] == [4, 32]

    def test_mark_and_snowball_are_one_spell(self):
        out = eb._parse_haiku("Keystone: Conqueror\nSummoners: Mark, Snowball\nItems: A")
        assert len(set(out["summoners"])) == 2
        assert 32 in out["summoners"]

    def test_primary_tree_follows_the_keystone(self):
        out = eb._parse_haiku(
            "Keystone: Conqueror\nPrimary: Sorcery\nSecondary: Sorcery\nItems: A")
        assert out["runes"]["primary"] == "Precision"
        assert out["runes"]["secondary"] == "Sorcery"

    def test_secondary_never_equals_primary(self):
        out = eb._parse_haiku(
            "Keystone: Electrocute\nPrimary: Domination\nSecondary: Domination\nItems: A")
        assert out["runes"]["primary"] == "Domination"
        assert out["runes"]["secondary"] not in ("", "Domination")

    def test_missing_secondary_is_filled(self):
        out = eb._parse_haiku("Keystone: Glacial Augment\nItems: A")
        assert out["runes"]["primary"] == "Inspiration"
        assert out["runes"]["secondary"] in eb._TREES
        assert out["runes"]["secondary"] != "Inspiration"

    @pytest.mark.parametrize("ks,tree", [
        ("Press the Attack", "Precision"), ("Fleet Footwork", "Precision"),
        ("Dark Harvest", "Domination"), ("Hail of Blades", "Domination"),
        ("Summon Aery", "Sorcery"), ("Arcane Comet", "Sorcery"), ("Stormraider's Surge", "Sorcery"),
        ("Grasp of the Undying", "Resolve"), ("Aftershock", "Resolve"), ("Guardian", "Resolve"),
        ("Unsealed Spellbook", "Inspiration"), ("First Strike", "Inspiration"),
    ])
    def test_every_keystone_has_its_tree(self, ks, tree):
        assert eb._parse_haiku(f"Keystone: {ks}\nItems: A")["runes"]["primary"] == tree

    @pytest.mark.parametrize("raw", [5, b"Keystone: Conqueror", ["x"]])
    def test_non_string_reply_is_an_empty_parse(self, raw):
        out = eb._parse_haiku(raw)
        assert out["runes"]["keystone"] == "" and out["items"] == []

    def test_duplicate_items_are_dropped(self):
        out = eb._parse_haiku("Keystone: Conqueror\nItems: A, B, A, C")
        assert out["items"] == ["A", "B", "C"]


# ---------------------------------------------------------------- S144-T-1316

class TestInputValidation:
    @pytest.mark.parametrize("champ", [None, "", "   ", 5, ["Lulu"]])
    def test_bad_champion_spends_nothing_and_writes_nothing(self, iso, champ):
        assert eb.generate(champ, "sk-test") is None
        assert eb.adapt(champ, "sk-test") is None
        assert _FakeClient.instances == []
        assert not (iso / "experimental_builds.json").exists()

    @pytest.mark.parametrize("grade", [5, None, ["A"], 2.0])
    def test_non_string_grade_does_not_raise(self, iso, grade):
        _write_store(iso, {"Lulu": {"current": {"iteration": 1}}})
        out = eb.record_result("Lulu", grade, {})
        assert out["verdict"].startswith("regen")

    def test_lower_case_grade_still_validates(self, iso):
        _write_store(iso, {"Lulu": {"current": {"iteration": 1}}})
        assert eb.record_result("Lulu", " a ", {})["verdict"] == "validated"

    @pytest.mark.parametrize("gs", [[1, 2], "x", 5])
    def test_non_dict_game_state_does_not_raise(self, iso, gs):
        _write_store(iso, {"Lulu": {"current": {"iteration": 1}}})
        out = eb.record_result("Lulu", "A", gs)
        assert out["verdict"] == "validated"
        assert _read_store(iso)["Lulu"]["history"][0]["result"]["kda_str"] == "?"

    def test_junk_result_numbers_are_stored_as_zero(self, iso):
        _write_store(iso, {"Lulu": {"current": {"iteration": 1}}})
        eb.record_result("Lulu", "A", {"kp_pct": float("nan"), "gold_per_min": True,
                                       "kda": 5, "notes": ["ok", 3]})
        res = _read_store(iso)["Lulu"]["history"][0]["result"]
        assert res["kp_pct"] == 0 and res["gold_per_min"] == 0
        assert res["kda_str"] == "?" and res["notes"] == ["ok"]

    def test_good_result_numbers_are_kept(self, iso):
        _write_store(iso, {"Lulu": {"current": {"iteration": 1}}})
        eb.record_result("Lulu", "A", {"kp_pct": 61.5, "gold_per_min": 410,
                                       "kda": "5/2/9", "notes": ["n"]})
        res = _read_store(iso)["Lulu"]["history"][0]["result"]
        assert res == {"grade": "A", "kda_str": "5/2/9", "kp_pct": 61.5,
                       "gold_per_min": 410, "notes": ["n"]}

    @pytest.mark.parametrize("payload", ["[1]", '{"champion": 5}', '"Lulu"',
                                         '{"champion": ""}', "{bad json"])
    def test_consume_active_rejects_a_junk_marker(self, iso, payload):
        (iso / "experimental_active.json").write_text(payload, encoding="utf-8")
        assert eb.consume_active() is None
        assert not (iso / "experimental_active.json").exists()

    def test_deeply_nested_marker_is_removed_and_ignored(self, iso):
        marker = iso / "experimental_active.json"
        marker.write_text("[" * 50000 + "]" * 50000, encoding="utf-8")
        assert eb.consume_active() is None
        assert not marker.exists()

    def test_consume_active_round_trip(self, iso):
        eb.mark_active("Lulu", "ARAM")
        got = eb.consume_active()
        assert got["champion"] == "Lulu" and got["mode"] == "ARAM"
        assert not (iso / "experimental_active.json").exists()

    @pytest.mark.parametrize("champ", [None, "", 5])
    def test_mark_active_refuses_a_bad_champion(self, iso, champ):
        eb.mark_active(champ, "ARAM")
        assert not (iso / "experimental_active.json").exists()


# ---------------------------------------------------------------- S144-T-1317

class TestSaveFailure:
    @pytest.fixture(params=[PermissionError("locked by a reader"),
                            RecursionError("stack overflow while encoding"),
                            TypeError("not serializable"),
                            ValueError("circular reference")],
                    ids=["permission", "recursion", "type", "value"])
    def broken_save(self, iso, monkeypatch, request):
        def _boom(*a, **k):
            raise request.param

        monkeypatch.setattr(eb, "atomic_write_json", _boom)
        return iso

    def test_generate_returns_none(self, broken_save):
        assert eb.generate("Lulu", "sk-test") is None

    def test_record_result_reports_save_failed(self, broken_save):
        _write_store(broken_save, {"Lulu": {"current": {"iteration": 1}}})
        out = eb.record_result("Lulu", "A", {})
        assert out["verdict"] == "save_failed"

    def test_record_result_does_not_regen_after_a_failed_save(self, broken_save):
        _write_store(broken_save, {"Lulu": {"current": {"iteration": 1}}})
        out = eb.record_result("Lulu", "F", {}, api_key="sk-test")
        assert out["verdict"] == "save_failed"
        assert _FakeClient.instances == []

    def test_clear_returns_false(self, broken_save):
        _write_store(broken_save, {"Lulu": {"current": {"iteration": 1}}})
        assert eb.clear("Lulu") is False


# ---------------------------------------------------------------- S144-T-1318

def test_clear_racing_record_result_is_not_undone(iso, monkeypatch):
    _write_store(iso, {"Lulu": {"current": {"iteration": 1}}})
    real_load = eb._load
    gate = threading.Event()
    a_inside = threading.Event()

    def _slow_load():
        data = real_load()
        if threading.current_thread().name == "rec":
            a_inside.set()
            gate.wait(5)
        return data

    monkeypatch.setattr(eb, "_load", _slow_load)
    rec = threading.Thread(target=eb.record_result, args=("Lulu", "A", {}), name="rec")
    clr = threading.Thread(target=eb.clear, args=("Lulu",), name="clr")
    rec.start()
    assert a_inside.wait(fleet_test_guard.budget(5))
    clr.start()
    time.sleep(0.3)
    gate.set()
    rec.join(fleet_test_guard.budget(5))
    clr.join(fleet_test_guard.budget(5))
    assert not rec.is_alive() and not clr.is_alive()
    assert "Lulu" not in _read_store(iso)
