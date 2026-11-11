"""True-audit hardening of core/local_hosts.py (S144-T-958..962).

The per-host config reader decides what RC's servers bind to (mc/server.py
tailnet address) and which Host / Origin names they accept
(core/http_host_gate.py, agents/agent2_backend/ws_server.py). Its contract
is "an absent or malformed file is an empty config"; these tests pin the
holes the audit found in that contract:

- S144-T-958: a UTF-8 BOM (PowerShell 5.1 ``Set-Content -Encoding UTF8``,
  older Notepad) or a UTF-16 file (PowerShell 5.1 ``Out-File`` / ``>``)
  read as malformed, so a valid config was silently dropped while
  tools/regen_rc_cert.ps1 (ConvertFrom-Json) read the same file fine.
- S144-T-959: a pathologically nested file raised RecursionError out of
  load() (not a ValueError), crashing mc/server.py at import.
- S144-T-960: an existing but unreadable / malformed / non-object file fell
  back to loopback with no log line at all.
- S144-T-961: a non-dict cfg argument raised AttributeError out of
  tailnet_ipv4() / cert_sans() instead of meaning "empty config".
- S144-T-962: cert_sans() passed through entries that can never be a TLS
  SAN (whitespace, control characters, non-ASCII, over-long), which the
  WebSocket origin allowlist then trusted verbatim.
"""

from __future__ import annotations

import json
import logging
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from core import local_hosts  # noqa: E402

_LOGGER = "rc.local_hosts"
_NON_ASCII = "rc-h" + chr(0xF6) + "st"   # source stays 7-bit ASCII
_DOC = {"tailnet_ipv4": "100.64.0.7", "cert_sans": ["rc-host", "100.64.0.7"]}


def _warnings(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records
            if r.name == _LOGGER and r.levelno >= logging.WARNING]


# ---- S144-T-958: byte-order marks and UTF-16 -------------------------------

def test_utf8_bom_file_loads(tmp_path):
    p = tmp_path / "local_hosts.json"
    p.write_bytes(b"\xef\xbb\xbf" + json.dumps(_DOC).encode("ascii"))
    cfg = local_hosts.load(p)
    assert cfg == _DOC
    assert local_hosts.tailnet_ipv4(cfg) == "100.64.0.7"


def test_utf16_file_loads(tmp_path):
    p = tmp_path / "local_hosts.json"
    p.write_bytes(json.dumps(_DOC).encode("utf-16"))
    assert local_hosts.load(p) == _DOC


def test_undecodable_bytes_are_empty_config(tmp_path, caplog):
    p = tmp_path / "local_hosts.json"
    p.write_bytes(b'{"tailnet_ipv4": "\xff\xfe\xfa"}')
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert local_hosts.load(p) == {}
    assert _warnings(caplog)


# ---- S144-T-959: nesting depth never raises out of load() ------------------

def test_deeply_nested_array_is_empty_config(tmp_path):
    p = tmp_path / "local_hosts.json"
    depth = 200_000
    p.write_text("[" * depth + "]" * depth, encoding="ascii")
    assert local_hosts.load(p) == {}


def test_deeply_nested_object_is_empty_config(tmp_path):
    p = tmp_path / "local_hosts.json"
    depth = 200_000
    p.write_text('{"a":' * depth + "1" + "}" * depth, encoding="ascii")
    assert local_hosts.load(p) == {}


def test_mc_bind_addresses_survive_a_nested_file(tmp_path):
    from mc import server
    p = tmp_path / "local_hosts.json"
    depth = 200_000
    p.write_text("[" * depth + "]" * depth, encoding="ascii")
    assert server.bind_addresses(local_hosts.load(p)) == ["127.0.0.1"]


# ---- S144-T-960: a present-but-bad file is a WARNING, absent is silent -----

def test_absent_file_logs_nothing(tmp_path, caplog):
    with caplog.at_level(logging.DEBUG, logger=_LOGGER):
        assert local_hosts.load(tmp_path / "nope.json") == {}
    assert _warnings(caplog) == []


def test_malformed_file_warns_without_echoing_content(tmp_path, caplog):
    p = tmp_path / "local_hosts.json"
    p.write_text('{"tailnet_ipv4": "100.64.0.77", oops', encoding="ascii")
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert local_hosts.load(p) == {}
    msgs = _warnings(caplog)
    assert len(msgs) == 1
    assert "local_hosts.json" in msgs[0]
    assert "100.64.0.77" not in msgs[0]


def test_non_object_file_warns(tmp_path, caplog):
    p = tmp_path / "local_hosts.json"
    p.write_text('["100.64.0.77"]', encoding="ascii")
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert local_hosts.load(p) == {}
    msgs = _warnings(caplog)
    assert len(msgs) == 1
    assert "100.64.0.77" not in msgs[0]


def test_nested_file_warns(tmp_path, caplog):
    p = tmp_path / "local_hosts.json"
    depth = 200_000
    p.write_text("[" * depth + "]" * depth, encoding="ascii")
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert local_hosts.load(p) == {}
    assert len(_warnings(caplog)) == 1


def test_unreadable_path_warns(tmp_path, caplog):
    # A directory where the file should be: read fails with an OSError
    # that is not "absent", so the operator gets told.
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert local_hosts.load(tmp_path) == {}
    assert len(_warnings(caplog)) == 1


def test_valid_file_logs_nothing(tmp_path, caplog):
    p = tmp_path / "local_hosts.json"
    p.write_text(json.dumps(_DOC), encoding="ascii")
    with caplog.at_level(logging.DEBUG, logger=_LOGGER):
        assert local_hosts.load(p) == _DOC
    assert _warnings(caplog) == []


# ---- S144-T-961: a non-dict cfg is an empty config, never a raise ----------

def test_non_dict_cfg_is_empty_config():
    for junk in ([], ["tailnet_ipv4"], "tailnet_ipv4", 5, 1.5, True, object()):
        assert local_hosts.tailnet_ipv4(junk) is None, junk
        assert local_hosts.cert_sans(junk) == [], junk


def test_mc_bind_addresses_with_a_non_dict_cfg():
    from mc import server
    assert server.bind_addresses(["100.64.0.1"]) == ["127.0.0.1"]


# ---- S144-T-962: cert_sans only yields entries that can be a SAN ---------

def test_cert_sans_drops_entries_that_cannot_be_a_san(caplog):
    cfg = {"cert_sans": [
        "rc-host",
        "rc-host 100.64.0.1",          # two values in one string
        "rc-host,other",               # comma list in one string
        "rc\x00host",                  # control character
        _NON_ASCII,                    # non-ASCII (a SAN dNSName is IA5)
        "a" * 254,                     # longer than a DNS name can be
        "\ud800",                      # lone surrogate from a JSON escape
        "100.64.0.1",
        "rc-host.example-tailnet.ts.net",
        "[::1]",                       # brackets are URL syntax, not a SAN
        7,                             # not a string
        None,                          # not a string
        "::1",
        "*.example-tailnet.ts.net",    # wildcard SAN
    ]}
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        out = local_hosts.cert_sans(cfg)
    assert out == ["rc-host", "100.64.0.1", "rc-host.example-tailnet.ts.net",
                   "::1", "*.example-tailnet.ts.net"]
    msgs = _warnings(caplog)
    assert len(msgs) == 1
    assert re.search(r"\b9\b", msgs[0]), msgs[0]
    for bad in ("rc-host 100.64.0.1", "rc-host,other", _NON_ASCII, "rc-host"):
        assert bad not in msgs[0]


def test_cert_sans_clean_list_logs_nothing(caplog):
    cfg = {"cert_sans": ["rc-host", " 100.64.0.1 ", "rc-host", "", "  "]}
    with caplog.at_level(logging.DEBUG, logger=_LOGGER):
        assert local_hosts.cert_sans(cfg) == ["rc-host", "100.64.0.1"]
        assert local_hosts.cert_sans({"cert_sans": []}) == []
        assert local_hosts.cert_sans({}) == []
    assert _warnings(caplog) == []


def test_cert_sans_not_a_list_warns(caplog):
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert local_hosts.cert_sans({"cert_sans": "rc-host"}) == []
    msgs = _warnings(caplog)
    assert len(msgs) == 1
    assert "rc-host" not in msgs[0]


def test_tailnet_ipv4_unset_is_silent(caplog):
    with caplog.at_level(logging.DEBUG, logger=_LOGGER):
        for unset in ({}, {"tailnet_ipv4": ""}, {"tailnet_ipv4": "  "},
                      {"tailnet_ipv4": None}):
            assert local_hosts.tailnet_ipv4(unset) is None
    assert _warnings(caplog) == []


def test_tailnet_ipv4_unusable_value_warns_without_echoing_it(caplog):
    for bad in ("192.0.2.10", "100.128.0.1", "rc-host", "100.64.0.1/24", 5, True, ["x"]):
        caplog.clear()
        with caplog.at_level(logging.WARNING, logger=_LOGGER):
            assert local_hosts.tailnet_ipv4({"tailnet_ipv4": bad}) is None, bad
        msgs = _warnings(caplog)
        assert len(msgs) == 1, bad
        if isinstance(bad, str):
            assert bad not in msgs[0]


def test_tailnet_ipv4_valid_value_is_silent(caplog):
    with caplog.at_level(logging.DEBUG, logger=_LOGGER):
        assert local_hosts.tailnet_ipv4({"tailnet_ipv4": " 100.64.0.1 "}) == "100.64.0.1"
    assert _warnings(caplog) == []


def test_ws_origin_hosts_never_trust_an_unusable_san():
    from agents.agent2_backend import ws_server
    hosts = ws_server._normalise_hosts(
        local_hosts.cert_sans({"cert_sans": ["RC-Host", "rc host", "a\tb"]}))
    assert hosts == frozenset({"rc-host"})
