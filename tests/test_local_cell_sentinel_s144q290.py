"""S144-Q-290 - the -1 "no local cell" sentinel never adopts a cell -1 row.

`session.get("localPlayerCellId", -1)` followed by `cellId == my_cell`
made the -1 default (and a real -1 from a spectator / pre-assignment
session) match any myTeam row or action that ALSO carried -1, so RC read a
stranger's spells and champion as the operator's, and `lock_pick` could
PATCH a lock onto an action that was never the operator's.

Same root as S144-T-1714 (the browser half, web/js/lib/local_cell.js). The
Python readers in lcu/lcu_rune_writer.py and tools/lcu_agent.py now resolve
the local cell through one helper, lcu/local_cell.py. The frozen
lcu/lcu_client.py site is NOT covered here (frozen list; plan only).

Pure fakes throughout - no live LCU, no repo data written.
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parent.parent
for _p in (str(ROOT), str(ROOT / "tools")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from lcu import lcu_rune_writer as rw_mod  # noqa: E402
from lcu.lcu_rune_writer import RuneWriter  # noqa: E402

_MYSEL = "/lol-champ-select/v1/session/my-selection"
_SESSION = "/lol-champ-select/v1/session"


def _session(local_cell, row_cell, *, champ=99, s1=4, s2=14, actions=None):
    """One myTeam row at `row_cell`; the session names `local_cell`."""
    sess = {
        "myTeam": [
            {"cellId": row_cell, "championId": champ,
             "championPickIntent": 0, "assignedPosition": "BOTTOM",
             "spell1Id": s1, "spell2Id": s2},
        ],
        "actions": actions if actions is not None else [],
    }
    if local_cell is not _ABSENT:
        sess["localPlayerCellId"] = local_cell
    return sess


_ABSENT = object()


# ------------------------------------------------------------ the helper


def test_helper_accepts_only_a_real_cell_index():
    from lcu.local_cell import cell_index, local_cell
    assert cell_index(0) == 0
    assert cell_index(4) == 4
    assert cell_index("3") == 3  # s155: some LCU builds emit string cells
    for bad in (-1, -2, None, True, False, 1.0, "", "-1", " ", "x", "1.5",
                "\u0663", [], {}):
        assert cell_index(bad) is None, bad
    assert local_cell({"localPlayerCellId": 2}) == 2
    assert local_cell({"localPlayerCellId": -1}) is None
    assert local_cell({}) is None
    assert local_cell(None) is None
    assert local_cell([1]) is None


# ------------------------------------------------------------ RuneWriter


class _FakeLcu:
    def __init__(self, session):
        self._session = session
        self.calls: list[tuple] = []

    def get_champ_select(self):
        return self._session

    def _request(self, method, path, data=None):
        self.calls.append((method, path))
        return {"ok": True}

    def set_summoner_spells(self, s1, s2, *, current_pair=None):
        self.calls.append(("PATCH", _MYSEL))
        return True

    def get_all_rune_pages(self):
        return []


def _writer(lcu, monkeypatch, tmp_path):
    monkeypatch.setattr(rw_mod, "_SPELL_PREFS_PATH", tmp_path / "prefs.json")
    rw = RuneWriter(lcu)
    rw._detect_game_mode = lambda: "CLASSIC"
    rw._champ_id_map = {99: "Lux"}
    # Never read the real postgame corpus: no WR pair, so the role default
    # decides the positive control.
    rw._wr_spell_pair = lambda champion, mode: None
    return rw


@pytest.mark.parametrize("sentinel", [-1, _ABSENT, None])
def test_detect_my_champion_ignores_a_sentinel_cell_row(sentinel, monkeypatch,
                                                        tmp_path):
    row_cell = -1 if sentinel in (-1, _ABSENT) else None
    sess = _session(sentinel, row_cell)
    rw = _writer(_FakeLcu(sess), monkeypatch, tmp_path)
    assert rw._detect_my_champion(sess) == ""


def test_detect_my_champion_cell_zero_still_resolves(monkeypatch, tmp_path):
    sess = _session(0, 0)
    rw = _writer(_FakeLcu(sess), monkeypatch, tmp_path)
    assert rw._detect_my_champion(sess) == "Lux"


def test_detect_my_champion_string_cell_still_resolves(monkeypatch, tmp_path):
    sess = _session("2", 2)
    rw = _writer(_FakeLcu(sess), monkeypatch, tmp_path)
    assert rw._detect_my_champion(sess) == "Lux"


@pytest.mark.parametrize("sentinel", [-1, _ABSENT])
def test_sync_spells_writes_nothing_for_a_sentinel_cell(sentinel, monkeypatch,
                                                         tmp_path):
    sess = _session(sentinel, -1, s1=7, s2=21)
    lcu = _FakeLcu(sess)
    rw = _writer(lcu, monkeypatch, tmp_path)
    assert rw._sync_spells(sess, "CLASSIC") is False
    assert lcu.calls == []
    assert not (tmp_path / "prefs.json").exists()


def test_sync_spells_cell_zero_still_pushes(monkeypatch, tmp_path):
    sess = _session(0, 0, s1=0, s2=0)
    lcu = _FakeLcu(sess)
    rw = _writer(lcu, monkeypatch, tmp_path)
    assert rw._sync_spells(sess, "CLASSIC") is True
    assert ("PATCH", _MYSEL) in lcu.calls


# ------------------------------------------------------------ lcu_agent


@pytest.fixture
def agent():
    import lcu_agent
    saved_cfg = dict(lcu_agent.CONFIG)
    saved_ss = dict(lcu_agent._session_state)
    saved_port = lcu_agent._lcu.get("port")
    yield lcu_agent
    lcu_agent.CONFIG.clear()
    lcu_agent.CONFIG.update(saved_cfg)
    lcu_agent._session_state.clear()
    lcu_agent._session_state.update(saved_ss)
    lcu_agent._lcu["port"] = saved_port


def _fake(session):
    calls: list[tuple] = []

    def fake(method, path, body=None, *a, **kw):
        calls.append((method, path, body))
        if method == "GET" and path == _SESSION:
            return session, None
        if method == "GET":
            return None, "404"
        return {}, None
    return fake, calls


def _writes(calls):
    return [c for c in calls if c[0] != "GET"]


def _pick_actions(actor_cell):
    return [[{"id": 77, "actorCellId": actor_cell, "type": "pick",
              "completed": False, "championId": 0}]]


@pytest.mark.parametrize("sentinel", [-1, _ABSENT])
def test_lock_pick_never_locks_a_sentinel_cell_action(agent, sentinel):
    sess = _session(sentinel, -1, actions=_pick_actions(-1))
    fake, calls = _fake(sess)
    with mock.patch.object(agent, "lcu_request", side_effect=fake):
        out = agent.execute_command({"cmd": "lock_pick", "championId": 99})
    assert out["ok"] is False
    assert _writes(calls) == []


@pytest.mark.parametrize("local", [0, "0"])
def test_lock_pick_cell_zero_still_locks(agent, local):
    sess = _session(local, 0, actions=_pick_actions(0))
    fake, calls = _fake(sess)
    with mock.patch.object(agent, "lcu_request", side_effect=fake):
        out = agent.execute_command({"cmd": "lock_pick", "championId": 99})
    assert out["ok"] is True
    assert ("PATCH", "/lol-champ-select/v1/session/actions/77",
            {"championId": 99, "completed": True}) in calls


@pytest.mark.parametrize("sentinel", [-1, _ABSENT])
def test_set_summoner_spell_never_reads_a_sentinel_cell_pair(agent, sentinel):
    # The stranger's pair (7, 21) must not be carried into the PATCH.
    sess = _session(sentinel, -1, s1=7, s2=21)
    fake, calls = _fake(sess)
    with mock.patch.object(agent, "lcu_request", side_effect=fake):
        out = agent.execute_command(
            {"cmd": "set_summoner_spell", "slot": 1, "spellId": 4})
    assert out["ok"] is False
    assert _writes(calls) == []


def test_set_summoner_spell_cell_zero_keeps_partner_slot(agent):
    sess = _session(0, 0, s1=7, s2=21)
    fake, calls = _fake(sess)
    with mock.patch.object(agent, "lcu_request", side_effect=fake):
        out = agent.execute_command(
            {"cmd": "set_summoner_spell", "slot": 1, "spellId": 4})
    assert out["ok"] is True
    assert _writes(calls) == [("PATCH", _MYSEL, {"spell1Id": 4, "spell2Id": 21})]


def _auto_summoner(agent):
    agent._lcu["port"] = 1
    agent.CONFIG.update({"auto_accept": False, "summoner_override": True,
                         "summoner_d": 4, "summoner_f": 14})
    agent._session_state["last_summoner_set_for"] = None
    agent._session_state["live_tft"] = False


@pytest.mark.parametrize("sentinel", [-1, _ABSENT])
def test_auto_summoner_override_ignores_a_sentinel_cell_row(agent, sentinel):
    # Adopting the cell -1 row as mine judged the override against a
    # stranger's pair (7, 21) and PATCHed on that basis. With no resolvable
    # local cell nothing is read and nothing is written.
    _auto_summoner(agent)
    sess = _session(sentinel, -1, s1=7, s2=21)
    sess["queueId"] = 420
    fake, calls = _fake(sess)
    with mock.patch.object(agent, "lcu_request", side_effect=fake):
        agent.auto_features()
    assert _writes(calls) == []


def test_auto_summoner_override_cell_zero_still_patches(agent):
    _auto_summoner(agent)
    sess = _session(0, 0, s1=7, s2=21)
    sess["queueId"] = 420
    fake, calls = _fake(sess)
    with mock.patch.object(agent, "lcu_request", side_effect=fake):
        agent.auto_features()
    assert ("PATCH", _MYSEL, {"spell1Id": 4, "spell2Id": 14}) in calls


# ------------------------------------------------------------ source guard


@pytest.mark.parametrize("rel", ["lcu/lcu_rune_writer.py", "tools/lcu_agent.py"])
def test_no_raw_local_cell_read_left(rel):
    """Every localPlayerCellId read in these files goes through
    lcu.local_cell, so a bare `.get("localPlayerCellId", -1)` compare cannot
    come back unseen."""
    tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
    raw = [n.lineno for n in ast.walk(tree)
           if isinstance(n, ast.Call)
           and isinstance(n.func, ast.Attribute) and n.func.attr == "get"
           and n.args and isinstance(n.args[0], ast.Constant)
           and n.args[0].value == "localPlayerCellId"]
    assert raw == [], f"{rel}: raw localPlayerCellId reads at {raw}"
