"""agents/agent5_ui/champion_fallback.py - second s144 true-audit pass.

First pass: tests/test_champion_fallback_true_audit_s144.py (RM-1966..1973).
Each group below held at least one test RED against the module before this
pass; the rest are controls the old code already met.

- S144-T-2680: the DDragon name lookup was cached for the life of the process
  at its first good read, so a DDragon refresh written while the supervisor
  runs (a champion newer than the static list) was never matched until a
  restart, against the module's own "matches once DDragon is refreshed"
  comment. The cache is now keyed on the file's (mtime_ns, size); an
  unchanged file is not re-read, a vanished or unreadable refresh keeps the
  last good lookup, and a later good write is picked up.
- S144-T-2681: when the queue log was longer than the 64 KiB tail window, the
  first line of the window was always dropped as "truncated mid-record", even
  when the window began exactly on a record boundary, so that complete record
  (the oldest note in the window) was never read. A window that really starts
  mid-record still drops its fragment.
- S144-T-2682: the LCU probe's "champion#<id>" placeholder took any positive
  int, so a junk championId past the int32 range LCU uses (10**30) put a
  40-char string on the pill, past the module's 32-char pill bound.
"""
from __future__ import annotations

import json
import os

import pytest

from agents.agent5_ui import champion_fallback as cf


def _dd(path, champs):
    data = {cid: {"id": cid, "name": cid} for cid in champs}
    path.write_text(json.dumps({"data": data}), encoding="utf-8")


@pytest.fixture
def ddragon(tmp_path, monkeypatch):
    dd = tmp_path / "ddragon_champions.json"
    monkeypatch.setattr(cf, "_DDRAGON_CHAMPS_PATH", dd)
    monkeypatch.setattr(cf, "_LOOKUP_CACHE", None)
    monkeypatch.setattr(cf, "_LOOKUP_STATE", {"sig": None}, raising=False)
    return dd


def _bump_mtime(path):
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 10_000_000_000))


# -- S144-T-2680: DDragon refresh seen without a restart -----------------------

def test_2680_ddragon_refresh_is_picked_up(ddragon):
    _dd(ddragon, ["Zzyzx"])
    assert cf._champion_lookup().get("zzyzx") == "Zzyzx"
    _dd(ddragon, ["Zzyzx", "Qwopple"])
    _bump_mtime(ddragon)
    assert cf._champion_lookup().get("qwopple") == "Qwopple"
    assert cf._champion_lookup().get("zzyzx") == "Zzyzx"


def test_2680_unchanged_file_is_not_reread(ddragon, monkeypatch):
    _dd(ddragon, ["Zzyzx"])
    reads = []
    real = type(ddragon).read_text

    def counting(self, *a, **kw):
        reads.append(self)
        return real(self, *a, **kw)

    monkeypatch.setattr(type(ddragon), "read_text", counting)
    for _ in range(5):
        assert cf._champion_lookup()["zzyzx"] == "Zzyzx"
    assert len(reads) == 1


@pytest.mark.parametrize("body", [b"not json", b"[1]", b'{"data": 5}', b""])
def test_2680_bad_refresh_keeps_last_good_then_recovers(ddragon, body):
    _dd(ddragon, ["Zzyzx"])
    assert cf._champion_lookup()["zzyzx"] == "Zzyzx"
    ddragon.write_bytes(body)
    _bump_mtime(ddragon)
    assert cf._champion_lookup().get("zzyzx") == "Zzyzx"
    assert cf._champion_lookup()["jinx"] == "Jinx"
    _dd(ddragon, ["Zzyzx", "Qwopple"])
    _bump_mtime(ddragon)
    assert cf._champion_lookup().get("qwopple") == "Qwopple"


def test_2680_vanished_file_keeps_last_good(ddragon):
    _dd(ddragon, ["Zzyzx"])
    assert cf._champion_lookup()["zzyzx"] == "Zzyzx"
    ddragon.unlink()
    assert cf._champion_lookup()["zzyzx"] == "Zzyzx"


def test_2680_refresh_reaches_the_note_probe(ddragon, tmp_path, monkeypatch):
    q = tmp_path / "task_queue.jsonl"
    q.write_text(json.dumps({"task": {"payload": {"user_text": "on Qwopple"}}})
                 + "\n", encoding="utf-8")
    monkeypatch.setattr(cf, "_QUEUE_LOG_PATH", q)
    _dd(ddragon, ["Zzyzx"])
    assert cf._try_recent_user_note() is None
    _dd(ddragon, ["Zzyzx", "Qwopple"])
    _bump_mtime(ddragon)
    assert cf._try_recent_user_note() == "Qwopple"


def test_2680_concurrent_lookups_agree(ddragon):
    import threading
    _dd(ddragon, ["Zzyzx"])
    out = []

    def worker():
        out.append(cf._champion_lookup().get("zzyzx"))

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert out == ["Zzyzx"] * 8
    assert cf._LOOKUP_STATE["sig"] == (ddragon.stat().st_mtime_ns,
                                       ddragon.stat().st_size)


# -- S144-T-2681: tail window starting on a record boundary --------------------

def _line(text):
    return (json.dumps({"task": {"payload": {"user_text": text}}}) + "\n").encode()


def test_2681_window_on_record_boundary_keeps_that_record(tmp_path, monkeypatch):
    older = _line("filler with no champion at all") * 3
    good = _line("playing Vayne")
    newer = _line("nothing here") * 2
    q = tmp_path / "task_queue.jsonl"
    q.write_bytes(older + good + newer)
    monkeypatch.setattr(cf, "_QUEUE_LOG_PATH", q)
    monkeypatch.setattr(cf, "_QUEUE_TAIL_BYTES", len(good + newer))
    assert cf._try_recent_user_note() == "Vayne"


def test_2681_window_mid_record_still_drops_the_fragment(tmp_path, monkeypatch):
    # The window starts inside the older line, at a suffix that is valid JSON
    # on its own: it must still be dropped as a fragment, never read.
    frag = _line("playing Jinx")
    older = b"garbage" + frag
    newer = _line("nothing here") * 2
    q = tmp_path / "task_queue.jsonl"
    q.write_bytes(older + newer)
    monkeypatch.setattr(cf, "_QUEUE_LOG_PATH", q)
    monkeypatch.setattr(cf, "_QUEUE_TAIL_BYTES", len(frag + newer))
    assert cf._try_recent_user_note() is None


def test_2681_window_one_byte_past_boundary_drops_fragment(tmp_path, monkeypatch):
    good = _line("playing Vayne")
    newer = _line("nothing here")
    q = tmp_path / "task_queue.jsonl"
    q.write_bytes(_line("x") + good + newer)
    monkeypatch.setattr(cf, "_QUEUE_LOG_PATH", q)
    monkeypatch.setattr(cf, "_QUEUE_TAIL_BYTES", len(good + newer) - 1)
    assert cf._try_recent_user_note() is None


def test_2681_window_without_newline_reads_nothing(tmp_path, monkeypatch):
    q = tmp_path / "task_queue.jsonl"
    q.write_bytes(b"x" * 50 + b"playing Jinx" + b"y" * 50)
    monkeypatch.setattr(cf, "_QUEUE_LOG_PATH", q)
    monkeypatch.setattr(cf, "_QUEUE_TAIL_BYTES", 80)
    assert cf._try_recent_user_note() is None


def test_2681_small_file_read_whole_with_bom(tmp_path, monkeypatch):
    q = tmp_path / "task_queue.jsonl"
    q.write_bytes(b"\xef\xbb\xbf" + _line("playing Jinx"))
    monkeypatch.setattr(cf, "_QUEUE_LOG_PATH", q)
    assert cf._try_recent_user_note() == "Jinx"


# -- S144-T-2682: placeholder id bound -----------------------------------------

class _FakeLcu:
    session: object = None

    def connect(self):
        return True

    def _request(self, method, endpoint, data=None):
        if endpoint == "/lol-champ-select/v1/session":
            return type(self).session
        return None


@pytest.fixture
def fake_lcu(monkeypatch):
    import lcu.lcu_client as real

    class Fake(_FakeLcu):
        session = None

    monkeypatch.setattr(real, "LcuClient", Fake)
    return Fake


@pytest.mark.parametrize("cid", [2**31, 10**30])
def test_2682_out_of_range_id_is_none(fake_lcu, cid):
    fake_lcu.session = {"localPlayerCellId": 0,
                        "myTeam": [{"cellId": 0, "championId": cid}]}
    assert cf._try_lcu_champ_select() is None


def test_2682_int32_max_keeps_placeholder_within_pill_bound(fake_lcu):
    cid = 2**31 - 1
    fake_lcu.session = {"localPlayerCellId": 0,
                        "myTeam": [{"cellId": 0, "championId": cid}]}
    got = cf._try_lcu_champ_select()
    assert got == f"champion#{cid}"
    assert len(got) <= cf._MAX_NAME_LEN


def test_2682_out_of_range_lock_falls_back_to_pick_intent(fake_lcu):
    fake_lcu.session = {"localPlayerCellId": 0,
                        "myTeam": [{"cellId": 0, "championId": 10**30,
                                    "championPickIntent": 987654}]}
    assert cf._try_lcu_champ_select() == "champion#987654"
