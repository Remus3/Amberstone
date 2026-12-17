"""Lane-8 true audit of tools/rofl_archiver.py (S144-T-2356..2362).

The CLI's own contract (module docstring and the comments in main()): every
--pull step that cannot run is a SKIP, never a failure, and it must not stop
the archive / highlights / extract steps that need no client at all. Each
case below is an input that broke that contract, or that sent the LCU request
somewhere it should not go:

- S144-T-2356: the read-only DB URI was a raw f"file:{path}?mode=ro"; a '#'
  in the path cut the URI there (mode=ro dropped, a different file opened
  read-write and CREATED) and a '%xx' was decoded.
- S144-T-2357: a missing, unreadable or schema-less --db raised out of main()
  before the archive step ran.
- S144-T-2358: --limit 0 or a negative --limit read the WHOLE table ("if
  limit:" skipped the clause; SQLite treats LIMIT -n as no limit).
- S144-T-2359: the lockfile port field went into the URL unvalidated, so
  "1@host" moved the request (and its Basic auth) off loopback.
- S144-T-2360: a JSON body that is not an object made game_version() and
  pull_replays()'s metadata().get() raise AttributeError.
- S144-T-2361: the replays-path answer was trusted as-is: a non-string raised
  TypeError, "" became Path(".") (the archiver then read the CURRENT
  DIRECTORY as the Replays dir), and a relative path did the same.
- S144-T-2362: an http.client.HTTPException (IncompleteRead, BadStatusLine:
  not OSError subclasses) from a client shutting down mid-response escaped
  both LCU readers.
"""
from __future__ import annotations

import http.client
import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests._module_view import bind_urlopen  # noqa: E402
from tools import rofl_archiver  # noqa: E402

_SECRET = "s3cretLcuPassword"


def _seed_replay(d: Path, name: str = "NA1-1000000001.rofl") -> Path:
    d.mkdir(parents=True, exist_ok=True)
    p = d / name
    p.write_bytes(b"RIOT\x02\x00" + b"\x00" * 32)
    return p


def _make_db(path: Path, rows) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path))
    try:
        con.execute("create table matches (match_id text, patch text, game_creation_ts integer)")
        con.executemany("insert into matches values (?, ?, ?)", rows)
        con.commit()
    finally:
        con.close()
    return path


_ROWS = [("NA1_100", "16.14", 3), ("NA1_101", "16.14", 2), ("NA1_102", "16.13", 1)]


class _Resp:
    """Minimal urlopen() result: a context manager with read() and status."""

    def __init__(self, body: bytes, status: int = 200, exc: Exception | None = None) -> None:
        self._body = body
        self.status = status
        self._exc = exc

    def __enter__(self):
        return self

    def __exit__(self, *a) -> None:
        return None

    def read(self) -> bytes:
        if self._exc is not None:
            raise self._exc
        return self._body


def _fake_urlopen(monkeypatch, body: bytes = b"{}", exc: Exception | None = None) -> list:
    seen = []

    def _open(req, *a, **kw):
        seen.append(req.full_url)
        return _Resp(body, exc=exc)

    bind_urlopen(monkeypatch, rofl_archiver, _open)
    return seen


def _lockfile(tmp_path: Path, port: str = "54321", pw: str = _SECRET) -> Path:
    p = tmp_path / "lockfile"
    p.write_text(f"LeagueClient:4242:{port}:{pw}:https", encoding="utf-8")
    return p


class _FakeClient:
    """LCU stand-in on patch 16.14 that never reaches a real client."""

    def game_version(self) -> str:
        return "16.14.794.5912"

    def request_download(self, game_id) -> int:
        return 404

    def metadata(self, game_id) -> dict:
        return {}


# ---------------------------------------------------------------- S144-T-2356


@pytest.mark.parametrize("dirname", ["a#b", "a%41b"])
def test_db_path_with_uri_special_chars_opens_that_file_read_only(tmp_path, dirname):
    db = _make_db(tmp_path / dirname / "rewind_history.db", _ROWS)
    rows = rofl_archiver._db_rows(db, 10)
    assert rows == [("NA1_100", "16.14"), ("NA1_101", "16.14"), ("NA1_102", "16.13")]
    # The raw URI cut "a#b" at the '#' and opened (creating) "<tmp>/a" read-write.
    assert not (tmp_path / "a").exists(), "a truncated URI opened and created a different file"
    assert not (tmp_path / "aAb").exists()


def test_db_rows_never_writes_the_database(tmp_path):
    db = _make_db(tmp_path / "rh.db", _ROWS)
    before = db.read_bytes()
    rofl_archiver._db_rows(db, 2)
    assert db.read_bytes() == before


# ---------------------------------------------------------------- S144-T-2357


@pytest.mark.parametrize("kind", ["missing", "no_table", "not_a_db"])
def test_unreadable_db_is_a_skip_and_the_archive_still_runs(tmp_path, monkeypatch, capsys, kind):
    src, arc = tmp_path / "Replays", tmp_path / "arc"
    _seed_replay(src)
    db = tmp_path / "rh.db"
    if kind == "no_table":
        sqlite3.connect(str(db)).close()
    elif kind == "not_a_db":
        db.write_bytes(b"this is not a sqlite database at all, just bytes" * 4)
    monkeypatch.setattr(rofl_archiver, "LcuReplayClient", _FakeClient)

    rc = rofl_archiver.main([
        "--pull", "--no-api-pull", "--db", str(db), "--source", str(src), "--archive", str(arc),
    ])

    out = capsys.readouterr().out
    assert rc == 0, out
    assert (arc / "NA1-1000000001.rofl").exists(), "the archive step never ran"
    assert "SKIPPED" in out
    if kind == "missing":
        assert not db.exists(), "a read-only open created the missing DB"


def test_unreadable_db_returns_none_from_db_rows(tmp_path):
    assert rofl_archiver._db_rows(tmp_path / "absent.db", 5) is None


def test_readable_db_still_drives_the_pull(tmp_path, monkeypatch, capsys):
    """Positive control for 2357: a good DB reaches pull_replays with the current-patch ids."""
    src, arc = tmp_path / "Replays", tmp_path / "arc"
    _seed_replay(src)
    db = _make_db(tmp_path / "rh.db", _ROWS)
    asked = []

    class _Client(_FakeClient):
        def request_download(self, game_id) -> int:
            asked.append(game_id)
            return 404

    monkeypatch.setattr(rofl_archiver, "LcuReplayClient", _Client)
    rc = rofl_archiver.main([
        "--pull", "--no-api-pull", "--db", str(db), "--source", str(src), "--archive", str(arc),
    ])
    out = capsys.readouterr().out
    assert sorted(asked) == ["100", "101"], out
    assert "considered 3 match(es) -> 2 on the current patch" in out
    assert rc == 0


# ---------------------------------------------------------------- S144-T-2358


@pytest.mark.parametrize("limit", ["0", "-1", "-50"])
def test_limit_below_one_is_refused(tmp_path, limit, capsys):
    with pytest.raises(SystemExit) as ei:
        rofl_archiver.main(["--limit", limit, "--source", str(tmp_path), "--archive", str(tmp_path / "arc")])
    assert ei.value.code == 2
    assert "--limit" in capsys.readouterr().err
    assert not (tmp_path / "arc").exists(), "a refused run still did work"


def test_limit_one_is_accepted_and_bounds_the_rows(tmp_path):
    db = _make_db(tmp_path / "rh.db", _ROWS)
    assert rofl_archiver._db_rows(db, 1) == [("NA1_100", "16.14")]


# ---------------------------------------------------------------- S144-T-2359


@pytest.mark.parametrize("port", ["1@evil.example", "evil.example", "0", "70000", "", "12 34", "+5"])
def test_bad_lockfile_port_is_refused_without_echoing_the_lockfile(tmp_path, port):
    lock = _lockfile(tmp_path, port=port)
    with pytest.raises(ValueError, match="port field is not a TCP port") as ei:
        rofl_archiver.LcuReplayClient(lock)
    msg = str(ei.value)
    assert _SECRET not in msg
    if port:
        assert port not in msg


def test_bad_lockfile_port_never_sends_a_request(tmp_path, monkeypatch, capsys):
    src, arc = tmp_path / "Replays", tmp_path / "arc"
    _seed_replay(src)
    lock = _lockfile(tmp_path, port="1@evil.example")
    seen = _fake_urlopen(monkeypatch, body=b'{"gameVersion": "16.14.1.1"}')
    real = rofl_archiver.LcuReplayClient
    monkeypatch.setattr(rofl_archiver, "LcuReplayClient", lambda: real(lock))
    monkeypatch.setattr(rofl_archiver, "_LOCKFILE", lock)

    rc = rofl_archiver.main([
        "--pull", "--no-api-pull", "--lcu-path", "--db", str(tmp_path / "rh.db"),
        "--source", str(src), "--archive", str(arc),
    ])
    out = capsys.readouterr().out
    assert seen == [], f"a request left with an unvalidated port: {seen}"
    assert rc == 0
    assert "SKIPPED" in out
    assert _SECRET not in out
    assert (arc / "NA1-1000000001.rofl").exists()


def test_replays_path_query_refuses_a_bad_port(tmp_path, monkeypatch):
    monkeypatch.setattr(rofl_archiver, "_LOCKFILE", _lockfile(tmp_path, port="1@evil.example"))
    seen = _fake_urlopen(monkeypatch, body=json.dumps(str(tmp_path)).encode())
    assert rofl_archiver._lcu_replays_path() is None
    assert seen == []


def test_good_lockfile_targets_loopback_on_its_port(tmp_path, monkeypatch):
    """Positive control for 2359: a well-formed lockfile still works."""
    client = rofl_archiver.LcuReplayClient(_lockfile(tmp_path))
    seen = _fake_urlopen(monkeypatch, body=b'{"gameVersion": "16.14.794.5912"}')
    assert client.game_version() == "16.14.794.5912"
    assert seen == ["https://127.0.0.1:54321/lol-replays/v1/configuration"]
    assert _SECRET not in repr(client)


# ---------------------------------------------------------------- S144-T-2360


@pytest.mark.parametrize("body", [b"[1, 2]", b'"16.14.1.1"', b"7", b"null", b"true"])
def test_non_object_bodies_read_as_absent(tmp_path, monkeypatch, body):
    client = rofl_archiver.LcuReplayClient(_lockfile(tmp_path))
    _fake_urlopen(monkeypatch, body=body)
    assert client.game_version() is None
    assert client.metadata("100") == {}


def test_pull_replays_survives_a_list_metadata_body(tmp_path, monkeypatch):
    client = rofl_archiver.LcuReplayClient(_lockfile(tmp_path))
    _fake_urlopen(monkeypatch, body=b'["watch"]')
    res = rofl_archiver.rofl_archive.pull_replays(["NA1_100"], client, poll_interval=0, max_polls=1)
    assert res.failed == ["NA1_100"]


# ---------------------------------------------------------------- S144-T-2361


@pytest.mark.parametrize("answer", [{"path": "x"}, ["x"], 5, None, "", "   ", "relative/Replays"])
def test_replays_path_rejects_a_non_absolute_answer(tmp_path, monkeypatch, answer):
    monkeypatch.setattr(rofl_archiver, "_LOCKFILE", _lockfile(tmp_path))
    _fake_urlopen(monkeypatch, body=json.dumps(answer).encode())
    assert rofl_archiver._lcu_replays_path() is None


def test_replays_path_accepts_an_absolute_answer(tmp_path, monkeypatch):
    """Positive control for 2361."""
    monkeypatch.setattr(rofl_archiver, "_LOCKFILE", _lockfile(tmp_path))
    _fake_urlopen(monkeypatch, body=json.dumps(str(tmp_path / "Replays")).encode())
    assert rofl_archiver._lcu_replays_path() == tmp_path / "Replays"


def test_empty_replays_path_answer_falls_back_to_the_default_dir(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(rofl_archiver, "_LOCKFILE", _lockfile(tmp_path))
    _fake_urlopen(monkeypatch, body=b'""')
    default = tmp_path / "DefaultReplays"
    monkeypatch.setattr(rofl_archiver.rofl_archive, "default_replays_dir", lambda: default)
    rofl_archiver.main(["--lcu-path", "--dry-run", "--archive", str(tmp_path / "arc")])
    out = capsys.readouterr().out
    assert str(default) in out, out


# ---------------------------------------------------------------- S144-T-2362


@pytest.mark.parametrize("exc", [http.client.IncompleteRead(b"{"), http.client.BadStatusLine("x")])
def test_http_protocol_errors_are_a_skip(tmp_path, monkeypatch, exc):
    client = rofl_archiver.LcuReplayClient(_lockfile(tmp_path))
    _fake_urlopen(monkeypatch, exc=exc)
    assert client.game_version() is None
    assert client.request_download("100") is None
    monkeypatch.setattr(rofl_archiver, "_LOCKFILE", _lockfile(tmp_path))
    assert rofl_archiver._lcu_replays_path() is None
