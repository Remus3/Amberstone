"""True-audit pass on tools/perf/process_inventory.py (S144-T-2702..2706).

The REL-8 release-QA gate runs this tool twice per release (.github/workflows/
release-qa.yml): once against the live install (loopback-only listeners, no
unexpected process, :8888 held) and once after Quit (nothing left). Its exit
code IS the verdict, so these tests pin the exit-code contract and the two
fail-open seams the audit found. Fakes only: no real process table.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from tools.perf import process_inventory as inv


def _conn(ip, port, status="LISTEN", pid=20, udp=False, raddr=None):
    return SimpleNamespace(
        laddr=SimpleNamespace(ip=ip, port=port),
        raddr=raddr,
        status=status,
        type=2 if udp else 1,
        pid=pid,
    )


class _FakeProc:
    def __init__(self, pid, ppid, name, exe=None):
        self.info = {"pid": pid, "ppid": ppid, "name": name, "exe": exe}


class _FakePs:
    def __init__(self, procs, conns=()):
        self._procs = procs
        self._conns = list(conns)

    def process_iter(self, attrs, ad_value=None):  # noqa: ARG002 - psutil shape
        return iter(self._procs)

    def net_connections(self, kind="inet"):  # noqa: ARG002 - psutil shape
        return list(self._conns)


# ------------------------------------------------ S144-T-2702: evaluate fail-open


def test_non_loopback_check_does_not_depend_on_the_private_selected_key():
    """A snapshot without "_selected" (the --out JSON read back, or a caller's
    own dict) still flags a selected process listening on a wildcard."""
    snap = {
        "processes": [{"pid": 20, "name": "Amberstone.exe"}],
        "listeners": inv.listeners_from_conns([_conn("0.0.0.0", 9000)], {20}),
    }
    bad = inv.evaluate(snap, expect_empty=False)
    assert bad == ["non-loopback listener tcp 0.0.0.0:9000 pid 20"]


def test_round_tripped_out_json_still_flags_the_wildcard_listener(tmp_path, monkeypatch):
    ps = _FakePs(
        [_FakeProc(20, 1, "Amberstone.exe")],
        conns=[_conn("0.0.0.0", 9000, pid=20)],
    )
    monkeypatch.setattr(inv.sampler_mod, "load_psutil", lambda: ps)
    monkeypatch.setattr(inv.sampler_mod, "win_probe", lambda _pid: {"in_job": None})
    out = tmp_path / "inv.json"
    assert inv.main(["--match", "amberstone", "--out", str(out)]) == inv.EXIT_VIOLATION
    loaded = json.loads(out.read_text(encoding="ascii"))
    assert "_selected" not in loaded
    assert inv.evaluate(loaded, expect_empty=False) == loaded["violations"] != []


def test_a_listener_of_an_unselected_pid_on_a_watched_port_is_still_not_flagged():
    """The fallback widens nothing: only selected pids are loopback-checked."""
    snap = {
        "processes": [{"pid": 20}],
        "listeners": inv.listeners_from_conns(
            [_conn("0.0.0.0", 8888, pid=999)], {20}, [8888],
        ),
    }
    assert inv.evaluate(snap, expect_empty=False) == []


# ------------------------------------------------ S144-T-2703: parse_ports range


@pytest.mark.parametrize(
    "text",
    [
        "0",
        "-1",
        "65536",
        "70000",
        "1_000",
        "\uff18\uff18\uff18\uff18",  # full-width digits: int() reads 8888
        "+8888",
        "8888.0",
        "0x22b8",
        "abc",
        "8888,,x",
    ],
)
def test_parse_ports_refuses_anything_but_an_ascii_port_number(text):
    with pytest.raises(ValueError, match=r"not a port number|port out of range"):
        inv.parse_ports(text)


def test_parse_ports_accepts_the_real_shapes():
    assert inv.parse_ports("") == []
    assert inv.parse_ports(None) == []
    assert inv.parse_ports("8888") == [8888]
    assert inv.parse_ports(" 8888 , 8889,8860,") == [8888, 8889, 8860]
    assert inv.parse_ports("1,65535") == [1, 65535]


def test_out_of_range_require_port_is_a_usage_error_not_a_violation(capsys):
    assert inv.main(["--pid", "self", "--require-ports", "99999"]) == inv.EXIT_USAGE
    assert "99999" not in capsys.readouterr().out


# ------------------------------------------------ S144-T-2704: --pid junk


@pytest.mark.parametrize("pid", ["abc", "12x", "1.5", ""])
def test_a_non_integer_pid_is_a_usage_error(pid, capsys):
    assert inv.main(["--pid", pid]) == inv.EXIT_USAGE
    err = capsys.readouterr().err
    assert "--pid" in err and "Traceback" not in err


# ------------------------------------------------ S144-T-2705: argparse exit code


def test_an_unknown_option_exits_3_as_documented():
    assert inv.main(["--pid", "self", "--bogus"]) == inv.EXIT_USAGE


def test_help_still_exits_0(capsys):
    assert inv.main(["--help"]) == inv.EXIT_OK
    assert "usage" in capsys.readouterr().out


# ------------------------------------------------ S144-T-2706: --out failure


def test_an_unwritable_out_path_is_reported_not_a_traceback(tmp_path, monkeypatch, capsys):
    ps = _FakePs([_FakeProc(20, 1, "Amberstone.exe")], conns=[_conn("127.0.0.1", 8888)])
    monkeypatch.setattr(inv.sampler_mod, "load_psutil", lambda: ps)
    monkeypatch.setattr(inv.sampler_mod, "win_probe", lambda _pid: {"in_job": None})
    blocker = tmp_path / "a-file"
    blocker.write_bytes(b"x")
    rc = inv.main(["--match", "amberstone", "--out", str(blocker / "inv.json")])
    assert rc == inv.EXIT_USAGE
    cap = capsys.readouterr()
    assert json.loads(cap.out)["violations"] == []  # the snapshot still printed
    assert "--out" in cap.err


# ------------------------------------------------ S144-T-2707: required port = TCP


def test_a_udp_socket_does_not_satisfy_a_required_tcp_listener():
    snap = {
        "processes": [{"pid": 20}],
        "_selected": {20},
        "listeners": inv.listeners_from_conns(
            [_conn("127.0.0.1", 8888, status="NONE", udp=True)], {20},
        ),
    }
    assert inv.evaluate(snap, expect_empty=False, require_ports=[8888]) == [
        "no listener on required port 8888",
    ]
    snap["listeners"] += inv.listeners_from_conns([_conn("127.0.0.1", 8888)], {20})
    assert inv.evaluate(snap, expect_empty=False, require_ports=[8888]) == []


def test_main_happy_path_exit_0(monkeypatch, capsys):
    ps = _FakePs([_FakeProc(20, 1, "Amberstone.exe")], conns=[_conn("127.0.0.1", 8888)])
    monkeypatch.setattr(inv.sampler_mod, "load_psutil", lambda: ps)
    monkeypatch.setattr(inv.sampler_mod, "win_probe", lambda _pid: {"in_job": True})
    rc = inv.main(
        ["--match", "amberstone", "--require-ports", "8888", "--allow-names", "amberstone.exe"],
    )
    assert rc == inv.EXIT_OK
    assert json.loads(capsys.readouterr().out)["violations"] == []
