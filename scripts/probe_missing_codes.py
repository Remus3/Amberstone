"""Probe remaining missing Set 17 champion codes with more variants.

Run as `python scripts/probe_missing_codes.py` with a League client up. The
probe CLEARS the operator's TFT team planner team and adds units to it (the
same mutating method as discover_champion_codes.py --legacy-mutating-probe),
so it is never run during a lobby or game, and nothing runs at import: main()
does the work (RM-1131).

Trust boundaries (S144-T-1081..1084). The lockfile and the LCU's replies are
untrusted input and the output is the TRACKED Set 17 code map, so:
- the lockfile and the transport are discover_champion_codes.Lcu: a port of
  1-65535 in ASCII digits and a printable ASCII password, or BAD_LOCKFILE and
  exit 1 (a port like "1@other.example" moved the request and its Basic-auth
  password to another host); no proxy, no redirect (urllib copied the
  Authorization header to the new URL), a transport failure is status 0;
- previous-context must be a JSON object naming setId exactly "TFTSet17" (the
  candidate ids are TFT17_ ones and the output is the set-17 map; a Set 18
  planner used to write its codes into the set-17 file) and a team id that is
  a plain path segment, all checked, with the existing map, BEFORE the first
  planner write;
- a non-hex code prefix is a miss, never a crash that lost every code found;
  an unreachable client stops the probe, keeps the codes already found and
  exits 1.
"""
import json
import sys
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
# Run as `python scripts/probe_missing_codes.py`, sys.path[0] is scripts/;
# the repo root makes `core` and `scripts` importable (same as
# discover_champion_codes.py and rewind_catchup.py).
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

# RM-1131: the tracked code map is read by the gated TFT planner tools, so
# the save goes through core.polled_json (per-writer scratch, fsync, WinError
# 5 retry, no scratch left on a failed rename) instead of an in-place write.
from core.polled_json import atomic_write_bytes  # noqa: E402

# S144-T-1081 / 1082: one hardened lockfile reader and LCU transport, shared
# with the sibling planner probe instead of a second hand-rolled copy.
from scripts.discover_champion_codes import (  # noqa: E402
    _HEX3_RE,
    _TEAM_ID_RE,
    LOCKFILES,
    PLANNER_CONTEXT,
    UNREACHABLE,
    Lcu,
    _json_object,
    _load_results,
)

CODES_FILE = PROJECT / "data" / "meta" / "tft_set17_champion_codes.json"
# S144-T-1083: the candidate ids below and CODES_FILE are Set 17 only.
SET_ID = "TFTSet17"
_PLANNER = "/lol-tft-team-planner/v1/sets"

# More variants + try known units for collision check
MISSING = {
    "Kai'Sa":         [
        "TFT17_KaiSa", "TFT17_Kaisa", "TFT17_KAISA",
        "TFT13_KaiSa",  # might use older set ID
        "TFT17_KaiSaSentinel",
    ],
    "The Mighty Mech":[
        "TFT17_GigaMech", "TFT17_MightyMechRobot",
        "TFT17_Mech_Preview", "TFT17_MechPrime",
        "TFT17_RiotMech",
    ],
    "Morgana":        [
        "TFT17_MorganaFallen", "TFT17_MorganaAngel",
        "TFT17_MorganaWings", "TFT13_Morgana",
    ],
    "LeBlanc":        [
        "TFT17_LeBlanc", "TFT17_LeBlancNew",
        "TFT17_LeBlanck", "TFT13_LeBlanc",
    ],
    "Bel'Veth":       [
        "TFT17_BelVeth", "TFT17_Belveth",
        "TFT17_BelVethVoid", "TFT12_BelVeth",
    ],
    "Ekko":           [
        "TFT17_Ekko", "TFT17_EkkoNew",
        "TFT17_EkkoArcane", "TFT_EKKO_Set17",
        "TFT17_EkkoTimewinder",
    ],
}


def save_codes(path: Path, results: dict) -> None:
    """Write the code map: indent 2, sorted keys, LF, no trailing newline."""
    atomic_write_bytes(path, json.dumps(results, indent=2, sort_keys=True).encode("utf-8"))


def _planner_context(lcu) -> str:
    """The planner team id; ValueError (naming the field) when previous-context
    is not a usable Set 17 context (S144-T-1083)."""
    status, body = lcu.request("GET", PLANNER_CONTEXT)
    if status != 200:
        raise ValueError(f"previous-context HTTP {status}")
    ctx = _json_object(body, "previous-context")
    set_id = ctx.get("setId", SET_ID)
    if set_id != SET_ID:
        raise ValueError(f"planner set is {set_id!r:.80}, this probe only knows {SET_ID}")
    team_id = ctx.get("optionalTeamId", "")
    if not isinstance(team_id, str) or not _TEAM_ID_RE.fullmatch(team_id):
        raise ValueError(f"previous-context carries no usable optionalTeamId: {team_id!r:.80}")
    return team_id


def probe(lcu, out: Path = CODES_FILE, sleep=time.sleep) -> int:
    """Probe every MISSING champion not yet in ``out`` and save the map.

    Everything is read and checked BEFORE the first planner write: an unusable
    map or context returns 1 with the planner team and ``out`` untouched. An
    unreachable client stops the probe; the codes found so far are saved and
    the exit code is 1."""
    out = Path(out)
    try:
        results = _load_results(out)
        team_id = _planner_context(lcu)
    except ValueError as e:
        print(f"Cannot start the probe: {e}")
        return 1
    team = f"{_PLANNER}/{SET_ID}/teams/{team_id}/champions"

    class _UnreachableError(Exception):
        """The client stopped answering mid-probe (a status-0 reply)."""

    def call(method: str, ep: str):
        status, body = lcu.request(method, ep)
        if status == UNREACHABLE:
            raise _UnreachableError(body)
        return status, body

    def get_code():
        s, b = call("POST", f"{_PLANNER}/{SET_ID}/team-code/{team_id}")
        return b.strip().strip('"') if s == 200 else None

    def clr():
        call("DELETE", team)
        sleep(0.2)

    rc = 0
    try:
        for display, fmts in MISSING.items():
            if display in results:
                print(f"{display}: already known ({results[display]})")
                continue
            clr()
            found = False
            for fmt in fmts:
                s2, _b2 = call("POST", f"{team}/{fmt}")
                if s2 in (200, 201, 204):
                    sleep(0.15)
                    code = get_code()
                    if code and len(code) > 5:
                        prefix = code[2:5]
                        # S144-T-1084: a non-hex prefix is a miss.
                        if prefix != "000" and _HEX3_RE.fullmatch(prefix):
                            num = int(prefix, 16)
                            # Check for collision with known code
                            collision = [k for k, v in results.items() if v == num]
                            if collision:
                                print(f"  {display}: code {num} via {fmt} - COLLISION with {collision}")
                            else:
                                results[display] = num
                                print(f"  {display}: {num} (0x{prefix}) via {fmt}")
                            found = True
                            break
                sleep(0.06)
            if not found:
                print(f"  {display}: NOT FOUND in PBE catalog")
    except _UnreachableError as e:
        print(f"Client unreachable, probe stopped: {e}")
        rc = 1

    save_codes(out, results)
    print(f"\nWrote {len(results)} codes")
    return rc


def main() -> int:
    lf = next((p for p in LOCKFILES if p.exists()), None)
    if not lf:
        print("NO_LOCKFILE - launch League client first")
        return 1
    try:
        lcu = Lcu(lf)
    except ValueError as e:
        print(f"BAD_LOCKFILE - {e}")  # names the field, never the password
        return 1
    return probe(lcu, CODES_FILE)


if __name__ == "__main__":
    sys.exit(main())
