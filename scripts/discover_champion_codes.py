"""
scripts/discover_champion_codes.py
Writes data/meta/tft_set<N>_champion_codes.json: TFT team-planner display
name -> team_planner_code, read from the local League client.

DEFAULT (passive, GET only - safe while the operator is in a lobby or game):
  GET /lol-tft-team-planner/v1/previous-context   -> the planner's "setId"
  GET /lol-game-data/assets/v1/tftchampions-teamplanner.json
      -> {"TFTSet17": [...], "TFTSet18": [...]}, each row carrying
         display_name + team_planner_code
  Options: --set TFTSet18 (override the planner's setId), --root <repo>,
  --dry-run (print, write nothing).

  Measured 2026-10-25 (session 134, live Set 18 lobby): the game-data rows
  agree with the legacy probe's measured Set 17 file on 63 of its 64 units
  (its "Nunu" is "Nunu & Willump" = 57 there); the one mismatch is Morgana
  (file 0, game data 88). Set 18: 65 units, codes 1001-1085, every name in
  the CommunityDragon Set 18 roster, every planner tier equal to its cost.

--legacy-mutating-probe: the original Set 17 method. It POSTs and DELETEs on
  the team planner (clears the planner team, adds each champion, POSTs for a
  team code and decodes code[2:5]). It DESTROYS the operator's planner team
  and is hard-wired to TFT17_ character ids, so it is never run during a
  lobby or game; kept only for reproducing the Set 17 measurement.

Trust boundaries (S144-T-1075..1079). The lockfile and the LCU's replies are
untrusted input, and the output is a TRACKED file, so both are checked first:
- the lockfile port must be 1-65535 in ASCII digits and the password a
  non-empty printable ASCII token without spaces, or the run stops with
  exit 1 (a port like "1@other.example" would move the request, and its
  Basic-auth password, to another host);
- requests go straight to 127.0.0.1 (no environment / registry proxy) and
  never follow a redirect (urllib would copy the Authorization header to the
  new URL); a transport failure is status 0, any other exception surfaces;
- a set id must be exactly "TFTSet<N>" (ASCII digits, no leading zero), so a
  variant id such as "TFTSet9_2" can no longer name the file tft_set92;
- a reply that is not a JSON object, or a game-data row that is not an
  object with a non-empty name and a positive int code, ends the run with
  exit 1 and writes nothing;
- the legacy probe reads its results file and checks the set / team id
  BEFORE its first planner write.
"""
from __future__ import annotations

import argparse
import base64
import http.client
import json
import re
import ssl
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
# Run as `python scripts/discover_champion_codes.py`, sys.path[0] is scripts/;
# the repo root makes `core` importable (same as build_spell_cast_rates.py).
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

# RM-1129: the tracked code maps are read by the gated TFT planner tools
# (tools/gated_tft15_planner.py, tools/gated_tft_lt02r.py), so the swap goes
# through core.polled_json (per-writer scratch, fsync, WinError 5 retry, no
# scratch left on a failed rename). passive() and legacy_probe() call it.
from core.polled_json import atomic_write_bytes  # noqa: E402

META_REL = Path("data") / "meta"

LOCKFILES = (
    Path(r"C:\Riot Games\League of Legends (PBE)\lockfile"),
    Path(r"C:\Riot Games\League of Legends\lockfile"),
)
PLANNER_CONTEXT = "/lol-tft-team-planner/v1/previous-context"
PLANNER_GAME_DATA = "/lol-game-data/assets/v1/tftchampions-teamplanner.json"

# S144-T-1075: ASCII digits only (str.isdigit() also admits other scripts'
# digits, and int() reads them), range-checked in read_lockfile.
_PORT_RE = re.compile(r"[0-9]{1,5}")
# S144-T-1075: the password goes into a Basic-auth header; printable ASCII,
# no space (the client mints a URL-safe token).
_PASSWORD_RE = re.compile(r"[\x21-\x7e]{1,256}")
# S144-T-1077: the planner's set ids are "TFTSet17" / "TFTSet18"; nothing else
# maps onto the flat tft_set<N> file name.
_SET_ID_RE = re.compile(r"TFTSet([1-9][0-9]{0,2})")
# S144-T-1079: the legacy probe puts the team id into a URL path segment.
_TEAM_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,128}")
_HEX3_RE = re.compile(r"[0-9A-Fa-f]{3}")
# A request that cannot reach the client reports this status.
UNREACHABLE = 0
_TIMEOUT_S = 10


def read_lockfile(lockfile: Path) -> tuple[str, str]:
    """(port, password) from the client's lockfile.

    Raises ValueError (naming the field, never the password) when the file
    cannot be read or decoded, has fewer than four fields, or carries a port
    outside 1-65535 / a password that is not a printable ASCII token."""
    try:
        text = Path(lockfile).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise ValueError(f"lockfile unreadable: {type(e).__name__}") from None
    parts = text.strip().split(":")
    if len(parts) < 4:
        raise ValueError(f"lockfile has {len(parts)} fields, expected 5")
    port, pw = parts[2], parts[3]
    if not _PORT_RE.fullmatch(port) or not 1 <= int(port) <= 65535:
        raise ValueError("lockfile port is not 1-65535")
    if not _PASSWORD_RE.fullmatch(pw):
        raise ValueError("lockfile password is not a printable ASCII token")
    return port, pw


def _tls_context() -> ssl.SSLContext:
    """Verification off for the LCU's Riot self-signed cert on 127.0.0.1; the
    default context already carries the TLS 1.2 floor (pinned by a test)."""
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _refuse_redirect(req, fp, code, msg, headers, newurl):
    """Never follow: urllib then raises HTTPError(code), reported as such."""
    return None


class Lcu:
    """Minimal LCU client; the passive path only ever calls get().

    Raises ValueError when the lockfile is unusable (read_lockfile)."""

    def __init__(self, lockfile: Path):
        port, pw = read_lockfile(lockfile)
        auth = base64.b64encode(f"riot:{pw}".encode("ascii")).decode("ascii")
        self.base = f"https://127.0.0.1:{port}"  # game host is local (ADR-011)
        self.hdrs = {"Authorization": f"Basic {auth}",
                     "Accept": "application/json",
                     "Content-Type": "application/json"}
        self.ctx = _tls_context()
        no_redirect = urllib.request.HTTPRedirectHandler()
        no_redirect.redirect_request = _refuse_redirect
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),  # loopback: never via a proxy
            urllib.request.HTTPSHandler(context=self.ctx),
            no_redirect,
        )

    def request(self, method: str, ep: str, body=None):
        """(status, body text). A transport failure (refused, reset, timeout,
        a broken HTTP reply) is (UNREACHABLE, reason); any other exception is
        a bug and propagates (S144-T-1076)."""
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(f"{self.base}{ep}", data=data,
                                     headers=self.hdrs, method=method)
        try:
            with self.opener.open(req, timeout=_TIMEOUT_S) as resp:
                return resp.status, resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            try:
                msg = e.read().decode("utf-8", "replace")[:200]
            except (OSError, http.client.HTTPException):
                msg = ""
            finally:
                e.close()
            return e.code, msg
        except (OSError, http.client.HTTPException) as e:
            # URLError, TimeoutError, ConnectionResetError, RemoteDisconnected
            return UNREACHABLE, f"{type(e).__name__}: {e}"

    def get(self, ep: str):
        return self.request("GET", ep)


def set_number(set_id: str) -> int:
    """N of a "TFTSet<N>" set id; ValueError for anything else (S144-T-1077)."""
    m = _SET_ID_RE.fullmatch(set_id) if isinstance(set_id, str) else None
    if m is None:
        raise ValueError(f"not a TFTSet<N> set id: {set_id!r:.80}")
    return int(m.group(1))


def _json_object(body: str, what: str) -> dict:
    """The reply as a JSON object; ValueError naming ``what`` otherwise."""
    try:
        doc = json.loads(body)
    except (ValueError, RecursionError):
        raise ValueError(f"{what} is not JSON") from None
    if not isinstance(doc, dict):
        raise ValueError(f"{what} is a JSON {type(doc).__name__}, not an object")
    return doc


def codes_path(set_id: str, root: Path = PROJECT) -> Path:
    return Path(root) / META_REL / f"tft_set{set_number(set_id)}_champion_codes.json"


def codes_from_game_data(game_data: dict, set_id: str) -> dict:
    """display_name -> team_planner_code for one set of the game-data table.

    Raises ValueError when the set is absent or empty, a row is not an object,
    lacks a non-empty name or a positive int code (0 is the legacy probe's
    decode miss, LT-04), or one display name maps to two codes (the flat map
    cannot hold both)."""
    rows = game_data.get(set_id) if isinstance(game_data, dict) else None
    if not isinstance(rows, list) or not rows:
        have = sorted(str(k) for k in game_data)[:20] if isinstance(game_data, dict) else []
        raise ValueError(f"set {set_id!r:.80} not in game data (have {have})")
    out: dict = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError(f"bad planner row: {row!r:.200}")
        name = row.get("display_name")
        code = row.get("team_planner_code")
        if not isinstance(name, str) or not name or type(code) is not int or code < 1:
            raise ValueError(f"bad planner row: {row!r:.200}")
        if name in out and out[name] != code:
            raise ValueError(f"{name!r} has two codes: {out[name]} and {code}")
        out[name] = code
    return out


def encode(codes: dict) -> bytes:
    """Byte format of the committed Set 17 file: indent 2, sorted, LF."""
    return json.dumps(codes, indent=2, sort_keys=True).encode("utf-8")


def passive(lcu: Lcu, set_override: str | None, root: Path, dry_run: bool) -> int:
    """GET the planner's set and its game-data table, write the code map.

    Every bad input (a bad --set, a reply that is not a JSON object, a
    non-str setId, a bad table) prints one line and returns 1 with nothing
    written (S144-T-1078)."""
    if set_override is not None:
        try:
            set_number(set_override)
        except ValueError as e:
            print(f"--set: {e}")
            return 1
    s, b = lcu.get(PLANNER_CONTEXT)
    if s != 200:
        print(f"Cannot get previous-context: HTTP {s}")
        return 1
    if set_override is not None:
        set_id = set_override
    else:
        try:
            set_id = _json_object(b, "previous-context").get("setId") or ""
        except ValueError as e:
            print(f"Cannot read previous-context: {e}")
            return 1
        if not set_id:
            print("previous-context carries no setId; pass --set")
            return 1
    try:
        out = codes_path(set_id, root)
    except ValueError as e:
        print(f"Cannot use the planner's setId: {e}; pass --set")
        return 1
    s, b = lcu.get(PLANNER_GAME_DATA)
    if s != 200:
        print(f"Cannot get {PLANNER_GAME_DATA}: HTTP {s}")
        return 1
    try:
        codes = codes_from_game_data(_json_object(b, "game data"), set_id)
    except ValueError as e:
        print(f"Cannot read {PLANNER_GAME_DATA}: {e}")
        return 1
    print(f"set={set_id} units={len(codes)} -> {out}")
    if not dry_run:
        atomic_write_bytes(out, encode(codes))
        print(f"Wrote {len(codes)} codes to {out}")
    return 0


# --- legacy Set 17 probe (MUTATES the team planner; see module docstring) ---

LEGACY_CHAMPIONS = [
    "Aatrox", "Caitlyn", "Talon", "Twisted Fate", "Poppy", "Veigar",
    "Chogath", "Lissandra", "Leona", "Teemo", "Nasus",
    "Akali", "Jax", "Gnar", "Meepsie", "Mordekaiser", "Shen", "Ezreal", "Diana",
    "Maokai", "Lulu", "Fizz", "Illaoi", "KaiSa", "MissFortune", "Ornn",
    "Urgot", "Nami", "Viktor", "Rhaast",
    "Kindred", "Nunu", "Xayah", "Corki", "Rammus", "Karma", "Riven",
    "AurelionSol", "TheMightyMech", "Pantheon", "Sona", "TahmKench",
    "Samira", "Morgana", "LeBlanc",
    "Bard", "Jhin", "Fiora", "Graves", "Blitzcrank", "MasterYi", "Pyke", "Aurora",
    "BelVeth", "Briar", "Jinx", "Gragas", "Gwen", "Ekko", "RekSai",
    "TwistedFate", "Meepsie",
]
LEGACY_DISPLAY = {
    "Chogath": "Cho'Gath", "KaiSa": "Kai'Sa", "MissFortune": "Miss Fortune",
    "AurelionSol": "Aurelion Sol", "TheMightyMech": "The Mighty Mech",
    "TahmKench": "Tahm Kench", "MasterYi": "Master Yi",
    "BelVeth": "Bel'Veth", "RekSai": "Rek'Sai", "TwistedFate": "Twisted Fate",
}


def _load_results(out: Path) -> dict:
    """The existing code map (empty when absent); ValueError when unusable."""
    if not out.exists():
        return {}
    try:
        doc = json.loads(out.read_bytes().decode("utf-8"))
    except (OSError, ValueError, RecursionError) as e:
        raise ValueError(f"{out.name} unreadable: {type(e).__name__}") from None
    if not isinstance(doc, dict):
        raise ValueError(f"{out.name} is not a JSON object")
    return doc


def legacy_probe(lcu: Lcu, root: Path) -> int:
    """Reads, checks and loads everything BEFORE the first planner write
    (S144-T-1079): a bad context, set / team id or results file returns 1
    with the operator's planner team untouched."""
    out = Path(root) / META_REL / "tft_set17_champion_codes.json"
    try:
        results = _load_results(out)
    except ValueError as e:
        print(f"Cannot read the existing codes: {e}")
        return 1
    s, b = lcu.get(PLANNER_CONTEXT)
    if s != 200:
        print(f"Cannot get previous-context: HTTP {s}")
        return 1
    try:
        prev = _json_object(b, "previous-context")
    except ValueError as e:
        print(f"Cannot read previous-context: {e}")
        return 1
    team_id = prev.get("optionalTeamId", "")
    set_id = prev.get("setId", "TFTSet17")
    if not isinstance(team_id, str) or not _TEAM_ID_RE.fullmatch(team_id):
        print(f"previous-context carries no usable optionalTeamId: {team_id!r:.80}")
        return 1
    try:
        set_number(set_id)
    except ValueError as e:
        print(f"previous-context setId: {e}")
        return 1
    print(f"Using team_id={team_id}  set={set_id}")

    def get_code():
        s, b = lcu.request("POST", f"/lol-tft-team-planner/v1/sets/{set_id}/team-code/{team_id}")
        return b.strip().strip('"') if s == 200 else None

    def clear_team():
        lcu.request("DELETE", f"/lol-tft-team-planner/v1/sets/{set_id}/teams/{team_id}/champions")
        time.sleep(0.2)

    clear_team()
    baseline = get_code()
    if not baseline:
        print("ERROR: Cannot get baseline code - is the client in a game?")
        return 1
    print(f"Baseline: {baseline}")
    print(f"Loaded {len(results)} existing codes\n")
    seen = set()
    for clean in LEGACY_CHAMPIONS:
        if clean in seen:
            continue
        seen.add(clean)
        display = LEGACY_DISPLAY.get(clean, clean)
        if display in results:
            continue  # already known
        clear_team()
        found = False
        for fmt in (f"TFT17_{clean}", f"TFT17_{clean.replace('The', '')}", clean):
            s, _ = lcu.request(
                "POST", f"/lol-tft-team-planner/v1/sets/{set_id}/teams/{team_id}/champions/{fmt}")
            if s in (200, 201, 204):
                time.sleep(0.15)
                code = get_code()
                if code and len(code) > 5:
                    prefix = code[2:5]
                    # S144-T-1079: a non-hex prefix is a miss, not a crash
                    # that loses every code already found this run.
                    if prefix != "000" and _HEX3_RE.fullmatch(prefix):
                        results[display] = int(prefix, 16)
                        print(f"  {display}: {results[display]} (0x{prefix})")
                        found = True
                        break
            time.sleep(0.06)
        if not found:
            print(f"  {display}: NOT FOUND")
    atomic_write_bytes(out, encode(results))
    print(f"\nWrote {len(results)} codes to {out}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[2])
    ap.add_argument("--set", dest="set_id", default=None,
                    help="planner set id, e.g. TFTSet18 (default: the planner's setId)")
    ap.add_argument("--root", type=Path, default=PROJECT)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--legacy-mutating-probe", action="store_true",
                    help="original Set 17 method; POST/DELETE on the team planner")
    args = ap.parse_args(argv)
    lf = next((p for p in LOCKFILES if p.exists()), None)
    if not lf:
        print("NO_LOCKFILE - launch League client first")
        return 1
    try:
        lcu = Lcu(lf)
    except ValueError as e:
        print(f"BAD_LOCKFILE - {e}")  # names the field, never the password
        return 1
    if args.legacy_mutating_probe:
        return legacy_probe(lcu, args.root)
    return passive(lcu, args.set_id, args.root, args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
