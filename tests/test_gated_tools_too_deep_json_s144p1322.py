"""S144-P-1322 and S144-P-1334: five more tools survive a JSON record they cannot read.

``json.loads`` raises RecursionError, not ValueError, on JSON nested deeper
than the parser allows. Five read-only tools caught only ValueError, so one
such record ended the tool in a traceback. The first seven tools are in
``test_gated_tools_too_deep_json_s144p1320.py``.

Contract: a too-deep record is treated exactly as the malformed record the tool
already handles. Two readers of hand-saved files also read one with a byte
order mark, as their sibling readers do.
"""
from __future__ import annotations

import codecs
import hashlib
import json
from types import SimpleNamespace
from typing import Self

import pytest

from tests._module_view import bind_urlopen
from tools import (
    gated_frame_readback as gfr,
    gated_g601_shell_fresh as g601,
    gated_g718_carry_fold as g718,
    gated_lx02_payload_check as lx02,
    gated_tls_2999_probe as gtp,
    shadow_archive_split as sas,
)

TOO_DEEP = "[" * 200_000
MALFORMED = "{not json"
BAD = pytest.mark.parametrize("bad", [MALFORMED, TOO_DEEP], ids=["malformed", "too-deep"])

PAYLOAD = {"gameData": {"gameMode": "CLASSIC", "gameTime": 600.0}, "events": {"Events": []}}


class _Reply:
    """One HTTP reply whose body is ``body``; also its own context manager."""

    status = 200

    def __init__(self, body: str) -> None:
        self._body = body.encode("ascii")

    def read(self, *_size: int) -> bytes:
        return self._body

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> bool:
        return False


class _Conn:
    """Stands in for an HTTPSConnection whose handshake works."""

    sock = SimpleNamespace(version=lambda: "TLSv1.3", cipher=lambda: ("SYNTHETIC", "", 0))

    def __init__(self, body: str) -> None:
        self._body = body

    def connect(self) -> None:
        """Do nothing: the handshake is taken as done."""

    def request(self, *_args: object) -> None:
        """Do nothing: the reply is fixed."""

    def getresponse(self) -> _Reply:
        return _Reply(self._body)

    def close(self) -> None:
        """Do nothing: there is no socket."""


def test_the_too_deep_sample_really_raises_recursion_error():
    with pytest.raises(RecursionError):
        json.loads(TOO_DEEP)


@BAD
def test_the_frame_readback_passes_a_body_it_cannot_parse_through_as_raw_bytes(bad):
    assert gfr.decode_envelope(bad.encode("ascii")) == (bad.encode("ascii"), {})


@BAD
def test_g601_reads_a_bad_process_list_as_a_failed_query(bad):
    reply = SimpleNamespace(returncode=0, stdout=bad, stderr="")
    assert g601.list_shell_processes(run=lambda *_a, **_k: reply) is None


@BAD
def test_lx02_keeps_the_captures_around_a_bad_one(bad, tmp_path):
    good = json.dumps(PAYLOAD)
    for name, text in (("a.json", good), ("b.json", bad), ("c.json", good)):
        (tmp_path / name).write_text(text, encoding="utf-8")
    assert [payload for payload, _ts, _sha in lx02.load(tmp_path)] == [PAYLOAD, PAYLOAD]


@pytest.mark.parametrize("raw", [
    codecs.BOM_UTF8 + json.dumps(PAYLOAD).encode("utf-8"),
    codecs.BOM_UTF16_LE + json.dumps(PAYLOAD).encode("utf-16-le"),
], ids=["utf-8-bom", "utf-16-le"])
def test_lx02_reads_a_capture_saved_with_a_byte_order_mark(raw, tmp_path):
    path = tmp_path / "capture.json"
    path.write_bytes(raw)
    assert lx02.load(path) == [(PAYLOAD, None, hashlib.sha256(raw).hexdigest())]


@BAD
def test_the_tls_probe_records_a_200_with_a_bad_body_and_no_keys(bad):
    out = gtp.probe_one("relay", None, conn_factory=lambda *_a, **_k: _Conn(bad))
    assert (out["handshake"], out["status"], out["json_keys"], out["error"]) == (True, 200, None, None)


@BAD
def test_the_tls_probe_reads_a_bad_state_reply_as_no_league_game(bad, monkeypatch):
    bind_urlopen(monkeypatch, gtp, lambda *_a, **_k: _Reply(bad))
    out = gtp.read_state()
    assert out["in_league_game"] is False
    assert out["error"]


@BAD
def test_the_tls_probe_names_a_bad_relay_envelope(bad, monkeypatch):
    monkeypatch.setattr(gtp, "resolve_token", lambda: ("tok-synthetic", "config"))
    monkeypatch.setattr(gtp, "_OPENER", SimpleNamespace(open=lambda *_a, **_k: _Reply(bad)))
    out = gtp.read_liveclient_source()
    assert (out["status"], out["source"]) == (200, None)
    assert out["error"]


@BAD
def test_the_archive_split_leaves_a_bad_line_in_the_live_file(bad, tmp_path):
    leak = json.dumps({"ts": "2026-07-01T00:00:00+00:00", "enemy_comp": []}).encode("ascii") + b"\n"
    bad_line = bad.encode("ascii") + b"\n"
    live, archive = tmp_path / "live.jsonl", tmp_path / "archive.jsonl"
    live.write_bytes(leak + bad_line + leak)
    out = sas.archive_split(live, archive, game_live=lambda: False)
    assert out["verified"] is True
    assert live.read_bytes() == bad_line
    assert archive.read_bytes() == leak + leak


@BAD
def test_the_archive_window_skips_a_bad_line(bad):
    rows = [json.dumps({"ts": f"2026-{month}-01T00:00:00+00:00"}).encode("ascii") for month in ("07", "08")]
    assert sas.window_months([rows[0], bad.encode("ascii"), rows[1]]) == "2026-07_2026-08"


def test_g718_reads_the_account_ids_from_a_state_file_with_a_byte_order_mark(tmp_path):
    state = tmp_path / "state.json"
    state.write_bytes(codecs.BOM_UTF8 + json.dumps({"puuid": "ME", "stale_puuid": "OLD"}).encode("ascii"))
    assert g718.load_puuids(state) == ("ME", "OLD")
