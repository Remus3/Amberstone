"""True-audit (s144 lane 8): tools/regen_ranged_marksman_builds_item213.py.

The tool rewrites data/champion_loadouts.json, the tracked file
coaches.loadout_resolver serves live. Each test points `_LOADOUTS` at a
copy in tmp_path with a fake DataSnapshot, a pinned `_is_ranged_marksman`
and stubbed engine calls, so the real data file is never read or written
and no DS server is started.

- S144-T-2030: the temp DS engine is started only when a carry path needs a
  regen, is shut down and closed afterwards, and the client port and
  timeout it patched are restored; its /health wait catches only transport
  errors; a start failure is a FAILED row, not a traceback.
- S144-T-2031: an absent, unreadable or wrong-shaped loadouts file is one
  "error:" line and exit 2; a malformed row is left as it is, reported
  MALFORMED, exit 1 (a string primary was split into characters).
- S144-T-2032: a carry path whose regen failed or came back off-class is
  left unchanged and reported FAILED, exit 1 (a 2-item stub was written).
- S144-T-2033: only a variant the run changed has its items re-synced.
- S144-T-2034: a backup never overwrites an earlier one and a backup or
  write failure is one stderr line, exit 3, the prior file kept.
- S144-T-2035: --port outside 1..65535 and a --champion that names no
  champion in the file are usage errors; every printed line is ASCII.
"""
from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

import core.daemon_slayer_client as client
from core import polled_json
from tests._module_view import this_thread_only
from tools import regen_ranged_marksman_builds_item213 as tool

_TRINITY = "Trinity Force"
_HEART = "Heartsteel"
_REGEN = ["Kraken Slayer", "Berserker's Greaves", "Infinity Edge",
          "Phantom Dancer", "Lord Dominik's Regards", "Bloodthirster"]
_KOGMAW = "Kog" + chr(0x2019) + "Maw"


class _FakeSnap:
    champions = {
        "Ashe": {"ranged": True},
        "Jinx": {"ranged": True},
        _KOGMAW: {"ranged": True},
        "Garen": {"ranged": False},
    }

    @classmethod
    def load(cls):
        return cls()


def _ashe() -> dict:
    return {"variants": {"sr-collapsed": {
        "items": [_TRINITY, "Kraken Slayer"],
        "build_paths": [
            {"key": "adc-crit", "items": [_TRINITY, "Kraken Slayer"]},
            {"key": "mage-flavor",
             "items": ["Luden's Echo", _HEART, "Rabadon's Deathcap"]},
        ]}}}


def _write(tmp_path: Path, champions) -> Path:
    out = tmp_path / "champion_loadouts.json"
    out.write_bytes(
        (json.dumps({"champions": champions}, indent=2) + "\n").encode("utf-8"))
    return out


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Point the tool at tmp_path; record engine starts and regen calls."""
    state = {"starts": [], "regens": [], "regen": list(_REGEN)}
    monkeypatch.setattr(tool, "DataSnapshot", _FakeSnap)
    monkeypatch.setattr(tool, "_is_ranged_marksman",
                        lambda rec: bool(rec.get("ranged")))

    def _start(port):
        state["starts"].append(port)

    def _regen(champ, mode, boots):
        state["regens"].append((champ, mode))
        r = state["regen"]
        return list(r) if isinstance(r, list) else r

    monkeypatch.setattr(tool, "_start_worktree_engine", _start)
    monkeypatch.setattr(tool, "_regen_carry_path", _regen)

    def _seed(champions):
        out = _write(tmp_path, champions)
        monkeypatch.setattr(tool, "_LOADOUTS", out)
        return out

    state["seed"] = _seed
    return state


def _listing(tmp_path: Path) -> list[str]:
    return sorted(p.name for p in tmp_path.iterdir())


def _champs(out: Path) -> dict:
    return json.loads(out.read_text(encoding="utf-8"))["champions"]


# -- S144-T-2030: engine lifecycle ------------------------------------------


def test_engine_not_started_when_no_carry_path_needs_a_regen(env, capsys):
    # The only polluted path is a non-carry flavor path: a strip, no regen.
    env["seed"]({"Ashe": {"variants": {"sr-collapsed": {
        "items": ["Kraken Slayer"],
        "build_paths": [
            {"key": "adc-crit", "items": ["Kraken Slayer"]},
            {"key": "mage-flavor", "items": ["Luden's Echo", _HEART]},
        ]}}}})
    assert tool.main(["--dry-run"]) == 0
    assert env["starts"] == []
    assert env["regens"] == []


def test_engine_started_once_and_stopped_after_the_run(env, monkeypatch):
    stopped = []
    handle = object()
    monkeypatch.setattr(tool, "_start_worktree_engine",
                        lambda port: env["starts"].append(port) or handle)
    monkeypatch.setattr(tool, "_stop_worktree_engine",
                        lambda h: stopped.append(h), raising=False)
    env["seed"]({"Ashe": _ashe(), "Jinx": _ashe()})
    assert tool.main(["--dry-run"]) == 0
    assert env["starts"] == [18893]
    assert stopped == [handle]


class _FakeServer:
    def __init__(self):
        self.calls = []

    def serve_forever(self):
        self.calls.append("serve")

    def shutdown(self):
        self.calls.append("shutdown")

    def server_close(self):
        self.calls.append("close")


class _Resp:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def fake_server(monkeypatch):
    from agents.daemon_slayer import server as ds_server
    srv = _FakeServer()
    monkeypatch.setattr(tool, "DataSnapshot", _FakeSnap)
    monkeypatch.setattr(ds_server, "start_server",
                        lambda host, port, snapshot=None: srv)
    monkeypatch.setattr(tool.time, "sleep", lambda s: None)
    monkeypatch.setattr(client, "DEFAULT_PORT", 8860)
    monkeypatch.setattr(client, "DEFAULT_TIMEOUT", 0.5)
    return srv


def test_stop_restores_the_client_and_closes_the_server(fake_server, monkeypatch):
    import urllib.request
    monkeypatch.setattr(urllib.request, "urlopen",
                        this_thread_only(lambda *a, **k: _Resp(), urllib.request.urlopen))
    handle = tool._start_worktree_engine(18893)
    assert client.DEFAULT_PORT == 18893
    assert client.DEFAULT_TIMEOUT == 15.0
    tool._stop_worktree_engine(handle)
    assert client.DEFAULT_PORT == 8860
    assert client.DEFAULT_TIMEOUT == 0.5
    assert "shutdown" in fake_server.calls and "close" in fake_server.calls


def test_health_never_up_closes_the_server_and_restores_the_client(
        fake_server, monkeypatch):
    import urllib.request

    def _refused(*a, **k):
        raise ConnectionRefusedError(10061, "refused")

    monkeypatch.setattr(urllib.request, "urlopen",
                        this_thread_only(_refused, urllib.request.urlopen))
    with pytest.raises(RuntimeError):
        tool._start_worktree_engine(18893)
    assert client.DEFAULT_PORT == 8860
    assert client.DEFAULT_TIMEOUT == 0.5
    assert "close" in fake_server.calls


def test_health_wait_does_not_swallow_a_programming_error(fake_server, monkeypatch):
    import urllib.request

    def _bug(*a, **k):
        raise TypeError("bug")

    monkeypatch.setattr(urllib.request, "urlopen",
                        this_thread_only(_bug, urllib.request.urlopen))
    with pytest.raises(TypeError):
        tool._start_worktree_engine(18893)
    assert client.DEFAULT_PORT == 8860
    assert "close" in fake_server.calls


def test_engine_start_failure_is_a_failed_row_not_a_traceback(
        env, monkeypatch, capsys):
    def _bind_fails(port):
        raise OSError(10048, "address in use")

    monkeypatch.setattr(tool, "_start_worktree_engine", _bind_fails)
    out = env["seed"]({"Ashe": _ashe()})
    assert tool.main([]) == tool.EXIT_FAILED
    ashe = _champs(out)["Ashe"]["variants"]["sr-collapsed"]
    # The carry path is unchanged; the flavor path is still stripped.
    assert ashe["build_paths"][0]["items"] == [_TRINITY, "Kraken Slayer"]
    assert ashe["build_paths"][1]["items"] == ["Luden's Echo",
                                               "Rabadon's Deathcap"]
    text = capsys.readouterr()
    assert "FAILED" in text.out + text.err
    assert "OSError" in text.out + text.err


# -- S144-T-2031: input validation ------------------------------------------


@pytest.mark.parametrize("raw", [
    b"{not json",
    b"\xff\xfe\x00junk",
    b"[]\n",
    b'{"champions": []}\n',
    b'{"other": {}}\n',
    b"[" * 100000 + b"]" * 100000,
])
def test_bad_loadouts_file_is_one_error_line_exit_2(env, tmp_path, monkeypatch,
                                                    capsys, raw):
    out = tmp_path / "champion_loadouts.json"
    out.write_bytes(raw)
    monkeypatch.setattr(tool, "_LOADOUTS", out)
    assert tool.main([]) == tool.EXIT_INPUT
    err = capsys.readouterr().err
    assert err.startswith("error:") and err.count("\n") == 1
    assert out.read_bytes() == raw
    assert _listing(tmp_path) == [out.name]


def test_absent_loadouts_file_is_exit_2_and_creates_nothing(
        env, tmp_path, monkeypatch, capsys):
    out = tmp_path / "champion_loadouts.json"
    monkeypatch.setattr(tool, "_LOADOUTS", out)
    assert tool.main([]) == tool.EXIT_INPUT
    assert capsys.readouterr().err.startswith("error:")
    assert _listing(tmp_path) == []


def test_string_primary_is_never_split_into_characters(env, capsys):
    out = env["seed"]({"Ashe": {"variants": {"sr-collapsed": {
        "items": "Kraken Slayer",
        "build_paths": [
            {"key": "adc-crit", "items": "Kraken Slayer"},
            {"key": "mage-flavor", "items": ["Luden's Echo", _HEART]},
        ]}}}})
    assert tool.main([]) == tool.EXIT_FAILED
    ashe = _champs(out)["Ashe"]["variants"]["sr-collapsed"]
    assert ashe["items"] == "Kraken Slayer"
    assert ashe["build_paths"][0]["items"] == "Kraken Slayer"
    # The well-formed flavor path is still cleaned.
    assert ashe["build_paths"][1]["items"] == ["Luden's Echo"]
    assert "MALFORMED" in capsys.readouterr().out


@pytest.mark.parametrize("bad_entry", [
    ["not", "an", "object"],
    {"variants": "sr-collapsed"},
    {"variants": {"sr-collapsed": ["x"]}},
    {"variants": {"sr-collapsed": {"build_paths": {"key": "adc"}}}},
    {"variants": {"sr-collapsed": {"build_paths": ["adc-crit"]}}},
    {"variants": {"sr-collapsed": {"build_paths": [
        {"key": "adc", "items": [_TRINITY, 7]}]}}},
    {"variants": {"sr-collapsed": {"build_paths": [
        {"key": ["adc"], "items": [_TRINITY]}]}}},
])
def test_malformed_row_is_left_unchanged_and_reported(env, capsys, bad_entry):
    out = env["seed"]({"Jinx": bad_entry, "Ashe": _ashe()})
    rc = tool.main([])
    assert rc == tool.EXIT_FAILED
    champs = _champs(out)
    assert champs["Jinx"] == bad_entry
    # The good row still gets its fix.
    assert champs["Ashe"]["variants"]["sr-collapsed"]["build_paths"][0][
        "items"] == _REGEN
    assert "MALFORMED" in capsys.readouterr().out


# -- S144-T-2032: failed regen ----------------------------------------------


@pytest.mark.parametrize("regen", [
    None,
    [],
    ["Kraken Slayer", _TRINITY, "Infinity Edge", "Phantom Dancer",
     "Bloodthirster"],
    ["Kraken Slayer", None, "Infinity Edge", "Phantom Dancer",
     "Bloodthirster"],
])
def test_failed_regen_leaves_the_carry_path_unchanged(env, capsys, regen):
    env["regen"] = regen
    out = env["seed"]({"Ashe": _ashe()})
    assert tool.main([]) == tool.EXIT_FAILED
    ashe = _champs(out)["Ashe"]["variants"]["sr-collapsed"]
    assert ashe["build_paths"][0]["items"] == [_TRINITY, "Kraken Slayer"]
    assert ashe["items"] == [_TRINITY, "Kraken Slayer"]
    assert "FAILED" in capsys.readouterr().out


def test_failed_regen_on_dry_run_still_exits_1(env):
    env["regen"] = None
    env["seed"]({"Ashe": _ashe()})
    assert tool.main(["--dry-run"]) == tool.EXIT_FAILED


# -- S144-T-2033: re-sync only changed variants -----------------------------


def test_untouched_drifted_variant_is_not_resynced(env):
    ashe = _ashe()
    ashe["variants"]["aram-collapsed"] = {
        "items": ["Infinity Edge"],
        "build_paths": [{"key": "adc-crit", "items": ["Kraken Slayer"]}]}
    out = env["seed"]({"Ashe": ashe})
    assert tool.main([]) == 0
    aram = _champs(out)["Ashe"]["variants"]["aram-collapsed"]
    assert aram["items"] == ["Infinity Edge"]
    sr = _champs(out)["Ashe"]["variants"]["sr-collapsed"]
    assert sr["items"] == _REGEN


# -- S144-T-2034: backup and write failures ---------------------------------


class _FixedClock:
    @staticmethod
    def now():
        import datetime as _dt
        return _dt.datetime(2026, 11, 15, 12, 0, 0)


def test_two_runs_in_one_second_keep_both_backups(env, tmp_path, monkeypatch):
    monkeypatch.setattr(tool, "datetime", _FixedClock)
    out = env["seed"]({"Ashe": _ashe()})
    first = out.read_bytes()
    assert tool.main([]) == 0
    second = _write(tmp_path, {"Ashe": _ashe(), "Jinx": _ashe()}).read_bytes()
    assert tool.main([]) == 0
    backups = sorted(p for p in tmp_path.iterdir() if ".bak-item213-" in p.name)
    assert len(backups) == 2
    assert {b.read_bytes() for b in backups} == {first, second}


def test_backup_write_failure_is_exit_3_and_keeps_the_prior_file(
        env, tmp_path, monkeypatch, capsys):
    out = env["seed"]({"Ashe": _ashe()})
    prior = out.read_bytes()
    real_open = Path.open
    real_write_bytes = Path.write_bytes

    def _open(self, mode="r", *a, **k):
        if ".bak-item213-" in self.name:
            raise PermissionError(13, "denied")
        return real_open(self, mode, *a, **k)

    def _write_bytes(self, data):
        if ".bak-item213-" in self.name:
            raise PermissionError(13, "denied")
        return real_write_bytes(self, data)

    monkeypatch.setattr(Path, "open", _open)
    monkeypatch.setattr(Path, "write_bytes", _write_bytes)
    assert tool.main([]) == tool.EXIT_WRITE
    assert out.read_bytes() == prior
    assert _listing(tmp_path) == [out.name]
    err = capsys.readouterr().err
    assert err.startswith("error:") and "PermissionError" in err


class _TornFile:
    def __init__(self, fh):
        self.fh = fh

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.fh.close()
        return False

    def write(self, data):
        self.fh.write(data[:10])
        raise OSError(28, "No space left on device")


def test_torn_backup_removes_only_its_own_file(env, tmp_path, monkeypatch):
    monkeypatch.setattr(tool, "datetime", _FixedClock)
    out = env["seed"]({"Ashe": _ashe()})
    prior = out.read_bytes()
    earlier = out.with_name(out.name + ".bak-item213-20261115-120000")
    earlier.write_bytes(b"earlier backup")
    real_open = Path.open

    def _open(self, mode="r", *a, **k):
        fh = real_open(self, mode, *a, **k)
        if ".bak-item213-" in self.name and "x" in mode:
            return _TornFile(fh)
        return fh

    monkeypatch.setattr(Path, "open", _open)
    assert tool.main([]) == tool.EXIT_WRITE
    assert out.read_bytes() == prior
    assert earlier.read_bytes() == b"earlier backup"
    assert _listing(tmp_path) == sorted([out.name, earlier.name])


def test_refused_swap_is_exit_3_and_keeps_the_prior_file(
        env, tmp_path, monkeypatch, capsys):
    out = env["seed"]({"Ashe": _ashe()})
    prior = out.read_bytes()

    def _refuse(a, b):
        raise PermissionError(5, "Access is denied")

    monkeypatch.setattr(polled_json, "_replace_with_retry", _refuse)
    assert tool.main([]) == tool.EXIT_WRITE
    assert out.read_bytes() == prior
    assert "error:" in capsys.readouterr().err


# -- S144-T-2035: CLI and output --------------------------------------------


@pytest.mark.parametrize("port", ["0", "-1", "65536", "70000"])
def test_port_out_of_range_is_a_usage_error(env, port):
    env["seed"]({"Ashe": _ashe()})
    with pytest.raises(SystemExit) as exc:
        tool.main(["--port", port])
    assert exc.value.code == tool.EXIT_INPUT


def test_unknown_champion_is_a_usage_error(env, capsys):
    out = env["seed"]({"Ashe": _ashe()})
    prior = out.read_bytes()
    assert tool.main(["--champion", "Ahse"]) == tool.EXIT_INPUT
    assert capsys.readouterr().err.startswith("error:")
    assert out.read_bytes() == prior


def test_champion_that_is_not_a_ranged_marksman_is_a_clean_no_op(env, capsys):
    env["seed"]({"Ashe": _ashe(), "Garen": _ashe()})
    assert tool.main(["--champion", "Garen"]) == 0
    assert "not a ranged marksman" in capsys.readouterr().out


def test_every_printed_line_is_ascii_on_a_cp1252_stdout(
        env, tmp_path, monkeypatch):
    sub = tmp_path / ("d" + chr(0x0100))
    sub.mkdir()
    env["regen"] = None
    out = _write(sub, {_KOGMAW: _ashe()})
    monkeypatch.setattr(tool, "_LOADOUTS", out)
    buf = io.BytesIO()
    stream = io.TextIOWrapper(buf, encoding="cp1252", errors="strict",
                              newline="\n")
    monkeypatch.setattr("sys.stdout", stream)
    rc = tool.main([])
    stream.flush()
    assert rc == tool.EXIT_FAILED
    raw = buf.getvalue()
    assert raw and all(b < 0x80 for b in raw)
    assert b"Kog\\u2019Maw" in raw
