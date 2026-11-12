"""S144-T-1081..1084: scripts/probe_missing_codes.py checks what it reads.

The script clears the operator's TFT team planner team, adds candidate unit
ids and decodes the team code, then rewrites the TRACKED Set 17 code map
data/meta/tft_set17_champion_codes.json. Measured on the old file:

- S144-T-1081 the lockfile: a short lockfile raised IndexError, an
  undecodable one raised, a port like "1@rc-host.invalid" moved the request
  (and its Basic-auth password) to another host, and NO_LOCKFILE exited 0.
- S144-T-1082 the transport: its own urlopen honoured an environment proxy
  and followed redirects with the Authorization header; an unreachable
  client raised mid-probe and lost every code already found. The script now
  uses discover_champion_codes.Lcu (tested there) and stops on status 0,
  keeping what it found.
- S144-T-1083 previous-context: the status was ignored, a non-JSON or
  non-object reply raised, an unchecked team / set id went into the DELETE
  URL path, and a Set 18 planner (setId "TFTSet18") wrote its codes into
  the SET 17 map.
- S144-T-1084 the map: a list map passed the read and raised after the
  planner had been cleared; a non-hex code prefix raised mid-probe, losing
  every code already found.

No test touches a League client: probe() runs against a recording fake
planner, main() only against tmp lockfiles that fail before any request, and
the script's own urllib (old file only) is refused through bind_urlopen.
"""
from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest

from tests._module_view import bind_urlopen

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import discover_champion_codes as dcc  # noqa: E402

_MOD = "scripts.probe_missing_codes"
_NAME = "tft_set17_champion_codes.json"
_PW = "s3cr3t-Pw_x"
_GOOD_CTX = {"optionalTeamId": "team-1", "setId": "TFTSet17"}


@pytest.fixture
def pmc(monkeypatch):
    sys.modules.pop(_MOD, None)
    mod = importlib.import_module(_MOD)
    calls: list[object] = []

    def refuse(*args, **kwargs):
        calls.append(args)
        raise RuntimeError("test refuses network access")

    if hasattr(mod, "urllib"):  # the old file's own transport (RM-801 scoped)
        bind_urlopen(monkeypatch, mod, refuse)
    else:
        # The shared client, built for real (its lockfile checks run), but
        # every request it would send is refused and recorded.
        class _RefusingLcu(mod.Lcu):
            def request(self, method, ep, body=None):
                return refuse(method, ep)

        monkeypatch.setattr(mod, "Lcu", _RefusingLcu)
    yield mod
    sys.modules.pop(_MOD, None)
    assert calls == [], f"the script attempted network access: {calls}"


class _Planner:
    """A fake team planner: a one-unit team's code carries the unit's hex at
    [2:5]; ``dead_after`` makes every call past that count status 0."""

    def __init__(self, prev, hexes: dict, status: int = 200, dead_after=None):
        self.prev = prev
        self.status = status
        self.hexes = hexes  # unit id -> 3-char prefix
        self.calls: list[tuple[str, str]] = []
        self.unit = None
        self.dead_after = dead_after

    def request(self, method, ep, body=None):
        self.calls.append((method, ep))
        if self.dead_after is not None and len(self.calls) > self.dead_after:
            return dcc.UNREACHABLE, "URLError: refused"
        if method == "GET":
            body = self.prev if isinstance(self.prev, str) else json.dumps(self.prev)
            return self.status, body
        if method == "DELETE":
            self.unit = None
            return 204, ""
        if "/team-code/" in ep:
            return 200, json.dumps("AB" + self.hexes.get(self.unit, "000") + "CDEF")
        unit = ep.rsplit("/", 1)[-1]
        if unit in self.hexes:
            self.unit = unit
            return 200, ""
        return 404, "no such unit"

    def get(self, ep):
        return self.request("GET", ep)


def _mutations(lcu) -> list:
    return [c for c in lcu.calls if c[0] != "GET"]


def _seed(path: Path, known: dict) -> bytes:
    raw = json.dumps(known, indent=2, sort_keys=True).encode("utf-8")
    path.write_bytes(raw)
    return raw


def _all_known_but(pmc, *missing) -> dict:
    return {d: 900 + i for i, d in enumerate(pmc.MISSING) if d not in missing}


def _no_sleep(_s):
    return None


# --- S144-T-1081: the lockfile -------------------------------------------------


@pytest.mark.parametrize("text", [
    b"LeagueClient:4242:50123",
    b"LeagueClient:4242:1@rc-host.invalid:" + _PW.encode() + b":https",
    b"LeagueClient:4242:0:" + _PW.encode() + b":https",
    b"LeagueClient:4242:65536:" + _PW.encode() + b":https",
    "LeagueClient:4242:\u0665\u0660\u0661:".encode() + _PW.encode() + b":https",
    b"LeagueClient:4242:50123::https",
    b"LeagueClient:4242:50123:pass word:https",
    b"\xff\xfe\x00bad",
], ids=["short", "host-in-port", "port-0", "port-65536", "arabic-digits",
        "empty-pw", "space-pw", "not-utf8"])
def test_a_bad_lockfile_exits_1_before_any_request(pmc, tmp_path, monkeypatch, capsys, text):
    lock = tmp_path / "lockfile"
    lock.write_bytes(text)
    out = tmp_path / _NAME
    raw = _seed(out, {"Ahri": 1})
    monkeypatch.setattr(pmc, "LOCKFILES", (lock,))
    monkeypatch.setattr(pmc, "CODES_FILE", out)
    assert pmc.main() == 1
    printed = capsys.readouterr().out
    assert "BAD_LOCKFILE" in printed
    assert _PW not in printed
    assert out.read_bytes() == raw


def test_an_unreadable_lockfile_exits_1(pmc, tmp_path, monkeypatch, capsys):
    lock = tmp_path / "lockfile"
    lock.mkdir()  # exists() is True, reading it raises
    monkeypatch.setattr(pmc, "LOCKFILES", (lock,))
    monkeypatch.setattr(pmc, "CODES_FILE", tmp_path / _NAME)
    assert pmc.main() == 1
    assert "BAD_LOCKFILE" in capsys.readouterr().out
    assert not (tmp_path / _NAME).exists()


def test_no_lockfile_exits_1(pmc, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(pmc, "LOCKFILES", (tmp_path / "absent" / "lockfile",))
    monkeypatch.setattr(pmc, "CODES_FILE", tmp_path / _NAME)
    assert pmc.main() == 1
    assert "NO_LOCKFILE" in capsys.readouterr().out


def test_main_hands_the_shared_client_to_the_probe(pmc, tmp_path, monkeypatch):
    lock = tmp_path / "lockfile"
    lock.write_bytes(b"LeagueClient:4242:50123:" + _PW.encode() + b":https")
    seen = {}

    def fake_probe(lcu, out):
        seen["lcu"], seen["out"] = lcu, out
        return 7

    monkeypatch.setattr(pmc, "LOCKFILES", (lock,))
    monkeypatch.setattr(pmc, "probe", fake_probe)
    assert pmc.main() == 7
    assert isinstance(seen["lcu"], dcc.Lcu)
    assert seen["lcu"].base == "https://127.0.0.1:50123"
    assert seen["out"] == pmc.CODES_FILE


# --- S144-T-1082: the transport ------------------------------------------------


def test_the_transport_is_the_hardened_shared_client():
    """No second hand-rolled urlopen: proxy / redirect / status-0 behaviour is
    discover_champion_codes.Lcu's, pinned by its own tests."""
    sys.modules.pop(_MOD, None)
    pmc = importlib.import_module(_MOD)
    assert pmc.Lcu is dcc.Lcu
    assert pmc.LOCKFILES is dcc.LOCKFILES
    assert not hasattr(pmc, "urllib")
    assert not hasattr(pmc, "ssl")


def test_an_unreachable_client_stops_and_keeps_the_codes_found(pmc, tmp_path, capsys):
    out = tmp_path / _NAME
    _seed(out, _all_known_but(pmc, "Morgana", "Ekko"))
    # GET, DELETE, POST unit (found), POST team-code -> Morgana decoded; then dead.
    lcu = _Planner(_GOOD_CTX, {"TFT17_MorganaFallen": "058"}, dead_after=4)
    assert pmc.probe(lcu, out, sleep=_no_sleep) == 1
    doc = json.loads(out.read_bytes())
    assert doc["Morgana"] == 0x058
    assert "Ekko" not in doc
    assert len(lcu.calls) == 5  # stopped at the first status-0 reply
    assert "unreachable" in capsys.readouterr().out


# --- S144-T-1083: previous-context -----------------------------------------------


@pytest.mark.parametrize("prev,status", [
    (_GOOD_CTX, 500),
    ("not json", 200),
    ([], 200),
    ({"optionalTeamId": "", "setId": "TFTSet17"}, 200),
    ({"optionalTeamId": "../x", "setId": "TFTSet17"}, 200),
    ({"optionalTeamId": 7, "setId": "TFTSet17"}, 200),
    ({"optionalTeamId": "team-1", "setId": "TFTSet18"}, 200),
    ({"optionalTeamId": "team-1", "setId": "TFTSet17/../x"}, 200),
    ({"optionalTeamId": "team-1", "setId": 17}, 200),
], ids=["http-500", "not-json", "list", "empty-team", "path-team", "int-team",
        "set-18", "path-set", "int-set"])
def test_a_bad_context_exits_1_before_any_mutation(pmc, tmp_path, prev, status):
    out = tmp_path / _NAME
    raw = _seed(out, {"Ahri": 1})
    lcu = _Planner(prev, {"TFT17_KaiSa": "020"}, status=status)
    assert pmc.probe(lcu, out, sleep=_no_sleep) == 1
    assert _mutations(lcu) == []
    assert out.read_bytes() == raw


def test_a_context_without_set_id_is_set_17(pmc, tmp_path):
    out = tmp_path / _NAME
    _seed(out, _all_known_but(pmc, "Kai'Sa"))
    lcu = _Planner({"optionalTeamId": "team-1"}, {"TFT17_KaiSa": "020"})
    assert pmc.probe(lcu, out, sleep=_no_sleep) == 0
    assert json.loads(out.read_bytes())["Kai'Sa"] == 0x020
    assert ("DELETE", "/lol-tft-team-planner/v1/sets/TFTSet17/teams/team-1/champions") in lcu.calls


# --- S144-T-1084: the map and the decode ------------------------------------------


@pytest.mark.parametrize("raw", [b"{not json", b"[]", b"\xff\xfe{}", b"7"],
                         ids=["not-json", "list", "not-utf8", "number"])
def test_a_bad_map_exits_1_before_any_mutation(pmc, tmp_path, raw):
    out = tmp_path / _NAME
    out.write_bytes(raw)
    lcu = _Planner(_GOOD_CTX, {"TFT17_KaiSa": "020"})
    assert pmc.probe(lcu, out, sleep=_no_sleep) == 1
    assert _mutations(lcu) == []
    assert out.read_bytes() == raw


def test_a_non_hex_prefix_is_a_miss_and_every_code_found_is_kept(pmc, tmp_path):
    out = tmp_path / _NAME
    _seed(out, _all_known_but(pmc, "Kai'Sa", "Ekko"))
    lcu = _Planner(_GOOD_CTX, {"TFT17_KaiSa": "ZZ!", "TFT17_Ekko": "02A"})
    assert pmc.probe(lcu, out, sleep=_no_sleep) == 0
    doc = json.loads(out.read_bytes())
    assert "Kai'Sa" not in doc
    assert doc["Ekko"] == 0x02A


def test_a_colliding_code_is_reported_not_written(pmc, tmp_path, capsys):
    out = tmp_path / _NAME
    known = _all_known_but(pmc, "LeBlanc")
    _seed(out, known)
    taken = next(iter(known.values()))
    lcu = _Planner(_GOOD_CTX, {"TFT17_LeBlanc": f"{taken:03X}"})
    assert pmc.probe(lcu, out, sleep=_no_sleep) == 0
    assert "LeBlanc" not in json.loads(out.read_bytes())
    assert "COLLISION" in capsys.readouterr().out


def test_happy_path_writes_the_found_code_with_the_unchanged_bytes(pmc, tmp_path):
    out = tmp_path / _NAME
    known = _all_known_but(pmc, "Bel'Veth")
    _seed(out, known)
    lcu = _Planner(_GOOD_CTX, {"TFT17_Belveth": "00F"})
    assert pmc.probe(lcu, out, sleep=_no_sleep) == 0
    assert out.read_bytes() == json.dumps(
        {**known, "Bel'Veth": 15}, indent=2, sort_keys=True).encode("utf-8")
    assert ("POST", "/lol-tft-team-planner/v1/sets/TFTSet17/teams/team-1/champions/TFT17_Belveth") in lcu.calls


def test_an_absent_map_is_created(pmc, tmp_path):
    out = tmp_path / "data" / "meta" / _NAME
    lcu = _Planner(_GOOD_CTX, {"TFT17_Ekko": "02A"})
    assert pmc.probe(lcu, out, sleep=_no_sleep) == 0
    assert json.loads(out.read_bytes()) == {"Ekko": 0x02A}
