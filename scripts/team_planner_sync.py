"""Load every S/A-tier comp into the Riot client Team Planner with matching names.

scripts/team_planner_sync.py

Pre-loads ALL S/A-tier comps into the Riot client Team Planner with matching names.
Run once while in the client lobby (not mid-game):
`python scripts/team_planner_sync.py`. The sync writes to the client's Team
Planner, so nothing runs at import: main() does the work (RM-1172).

Import format discovered: POST /sets/{set}/teams/{team}/import
Body: plain JSON array of champion ID strings e.g. ["TFT17_Jhin","TFT17_Gnar",...]

Trust boundaries (S144-T-1068..1072). The lockfile and the meta file are the
only inputs, and both feed LCU WRITES, so both are checked before use:
- the lockfile port must be 1-65535 in ASCII digits and the password a
  non-empty printable ASCII token, or the lockfile reads as absent (a port
  like "1@other.example" would move the request, and its Basic-auth
  password, to another host);
- every unit name must map to ``TFT17_<ASCII letters and digits>`` or it is
  skipped (it is a URL path segment in the per-unit fallback);
- the meta must be a JSON object whose tier lists are lists and whose comps
  are objects; anything else is skipped, never walked one character at a time.
Requests go straight to 127.0.0.1 (no environment / registry proxy) and never
follow a redirect (the Authorization header would follow it); TLS keeps the
default context's 1.2 floor with verification off for the Riot self-signed
certificate.
"""
import base64
import http.client
import json
import re
import ssl
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

PROJECT  = Path(__file__).parent.parent
META_DIR = PROJECT / "data" / "meta"
META_FILE = META_DIR / "tft_set17_meta.json"

LOCKFILES = (
    Path(r"C:\Riot Games\League of Legends (PBE)\lockfile"),
    Path(r"C:\Riot Games\League of Legends\lockfile"),
)

SET_ID = "TFTSet17"
PLANNER = f"/lol-tft-team-planner/v1/sets/{SET_ID}/teams"

# S144-T-1068: ASCII digits only (str.isdigit() also admits other scripts'
# digits), range-checked in read_lockfile.
_PORT_RE = re.compile(r"[0-9]{1,5}")
# S144-T-1070: the unit id is a URL path segment; letters and digits only.
_UNIT_ID_RE = re.compile(r"TFT17_[A-Za-z0-9]{1,40}")
# A request that cannot reach the client reports this status.
UNREACHABLE = 0
_TIMEOUT_S = 8
_MAX_UNITS = 10


def read_lockfile(lockfiles):
    """(port, password) from the first existing lockfile, or None.

    None too when that lockfile cannot be read or decoded, has fewer than four
    fields, or carries a port outside 1-65535 / an empty or non-printable
    password (S144-T-1068) - the caller prints NO_LOCKFILE either way."""
    lf = next((p for p in lockfiles if p.exists()), None)
    if not lf:
        return None
    try:
        text = lf.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None  # vanished, locked, a directory, or not UTF-8
    parts = text.strip().split(":")
    if len(parts) < 4:
        return None
    port, pw = parts[2], parts[3]
    if not _PORT_RE.fullmatch(port) or not 1 <= int(port) <= 65535:
        return None
    if not pw or not pw.isascii() or not pw.isprintable():
        return None
    return port, pw


def _tls_context() -> ssl.SSLContext:
    """Verification off for the LCU's Riot self-signed cert; the default
    context already carries the TLS 1.2 floor (pinned by the s144t1068 test)."""
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _refuse_redirect(req, fp, code, msg, headers, newurl):
    """Never follow: urllib then raises HTTPError(code), reported as such."""
    return None


def make_lcu(port, pw):
    """An LCU request function bound to 127.0.0.1:<port> (ADR-011).

    It returns (status, body text). A transport failure (refused, reset,
    timeout, a broken HTTP reply) is (UNREACHABLE, reason); any other
    exception is a bug and propagates (S144-T-1069)."""
    auth = base64.b64encode(f"riot:{pw}".encode()).decode()
    hdrs = {"Authorization": f"Basic {auth}", "Accept": "application/json", "Content-Type": "application/json"}
    base = f"https://127.0.0.1:{port}"  # game host is local (ADR-011)
    no_redirect = urllib.request.HTTPRedirectHandler()
    no_redirect.redirect_request = _refuse_redirect
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),  # loopback: never via a proxy
        urllib.request.HTTPSHandler(context=_tls_context()),
        no_redirect,
    )

    def lcu(method, ep, body=None, silent=False):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(f"{base}{ep}", data=data, headers=hdrs, method=method)
        try:
            with opener.open(r, timeout=_TIMEOUT_S) as resp:
                return resp.status, resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            try:
                msg = e.read().decode("utf-8", "replace")[:200]
            except (OSError, http.client.HTTPException):
                msg = ""
            finally:
                e.close()
            if not silent: print(f"  HTTP {e.code}: {msg}")
            return e.code, msg
        except (OSError, http.client.HTTPException) as e:
            # URLError, TimeoutError, ConnectionResetError, RemoteDisconnected
            if not silent: print(f"  ERR: {type(e).__name__}: {e}")
            return UNREACHABLE, str(e)

    return lcu


def champ_to_lcu_id(name):
    """Display name to the LCU TFT17_ id, or None when the name is not a str
    or does not reduce to ASCII letters and digits (S144-T-1070)."""
    if not isinstance(name, str):
        return None
    clean = name.replace("'", "").replace(" ", "").replace(".", "")
    cid = f"TFT17_{clean}"
    return cid if _UNIT_ID_RE.fullmatch(cid) else None


def team_uuid_for(comp_name: str) -> str:
    """Stable UUID per comp name."""
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, f"amberstone.{comp_name}"))


def units_for(comp_data):
    """The comp's unit names: a non-empty ``lv9`` list, else the ``core_units``
    and ``flex_units`` lists. A field that is not a list reads as no units (a
    str is never walked one character at a time); a non-dict comp has none."""
    if not isinstance(comp_data, dict):
        return []
    lv9 = comp_data.get("lv9")
    if isinstance(lv9, list) and lv9:
        return list(lv9)
    units = []
    for key in ("core_units", "flex_units"):
        value = comp_data.get(key)
        if isinstance(value, list):
            units.extend(value)
    return units


def collect_target_comps(meta):
    """[(comp name, tier)] for the S then A tier entries that have a comp row.

    A tier entry is a str name or a dict with a str "name"; anything else, a
    tier that is not a list, and a meta / tier_list / comps that is not a dict
    are skipped. A comp listed twice is kept once, at its first (best) tier."""
    if not isinstance(meta, dict):
        return []
    tier_list = meta.get("tier_list")
    comps_db = meta.get("comps")
    if not isinstance(tier_list, dict) or not isinstance(comps_db, dict):
        return []
    target_comps = []
    seen = set()
    for tier in ("S", "A"):
        entries = tier_list.get(tier)
        if not isinstance(entries, list):
            continue
        for cd in entries:
            name = cd.get("name") if isinstance(cd, dict) else cd
            if not isinstance(name, str) or name in seen or name not in comps_db:
                continue
            seen.add(name)
            target_comps.append((name, tier))
    return target_comps


def _load_meta():
    """The parsed meta, or None (with the reason printed) when unreadable."""
    try:
        return json.loads(META_FILE.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError) as e:
        # ValueError covers JSONDecodeError and UnicodeDecodeError.
        print(f"Meta file unreadable ({type(e).__name__})")
        return None


def main() -> int:
    creds = read_lockfile(LOCKFILES)
    if not creds:
        print("NO_LOCKFILE - launch League client first"); return 1
    lcu = make_lcu(*creds)

    # Load meta
    if not META_FILE.exists():
        print("Meta file not found"); return 1
    meta = _load_meta()
    if meta is None:
        return 1

    # Collect S/A tier comps (validated: meta and its comps are dicts)
    target_comps = collect_target_comps(meta)

    if not target_comps:
        print("No S/A tier comps found in meta"); return 1
    comps_db = meta["comps"]

    print(f"Syncing {len(target_comps)} comps to Team Planner ({SET_ID})...\n")

    created = 0
    failed  = 0
    created_uuids = []  # track for capacity rotation
    unreachable = False

    for comp_name, tier in target_comps:
        units = units_for(comps_db[comp_name])
        champ_ids = [cid for cid in map(champ_to_lcu_id, units) if cid]
        skipped = len(units) - len(champ_ids)
        champ_ids = champ_ids[:_MAX_UNITS]
        if skipped:
            print(f"  [{tier}] {comp_name}: skipped {skipped} unit name(s) "
                  "that are not a Team Planner id")
        if not champ_ids:
            # No LCU write for a comp with nothing to import.
            print(f"  [{tier}] {comp_name}: * FAILED (no usable units)")
            failed += 1
            continue

        team_uuid = team_uuid_for(comp_name)
        team = f"{PLANNER}/{team_uuid}"

        # Step 1: Create team slot (idempotent - 409 if exists)
        s, _ = lcu("POST", team, silent=True)
        if s == UNREACHABLE:
            print("LCU unreachable - stopping (is the client still running?)")
            unreachable = True
            break

        # Step 2: Clear existing champions
        lcu("DELETE", f"{team}/champions", silent=True)
        time.sleep(0.05)

        # Step 3: Import champions as string array (correct format)
        s, b = lcu("POST", f"{team}/import", champ_ids)
        # If at capacity, delete oldest created team and retry once
        if s == 400 and "capacity" in b.lower():
            oldest = created_uuids[0] if created_uuids else None
            if oldest and oldest != team_uuid:
                lcu("DELETE", f"{PLANNER}/{oldest}", silent=True)
                created_uuids.pop(0)
                created -= 1  # S144-T-1072: no longer in the Team Planner
                print(f"  evicted team {oldest} at Team Planner capacity")
                s, b = lcu("POST", f"{team}/import", champ_ids, silent=True)
        if s in (200, 201, 204):
            created_uuids.append(team_uuid)
            # Step 4: Set team name
            lcu("PATCH", f"{team}/name", {"name": comp_name[:24]}, silent=True)
            print(f"  [{tier}] {comp_name}: * import OK ({len(champ_ids)} units)")
            created += 1
        else:
            # Fallback: individual adds
            ok = 0
            for cid in champ_ids:
                sc, _ = lcu("POST", f"{team}/champions/{cid}", silent=True)
                if sc in (200, 201, 204):
                    ok += 1
            lcu("PATCH", f"{team}/name", {"name": comp_name[:24]}, silent=True)
            if ok > 0:
                print(f"  [{tier}] {comp_name}: * individual adds ({ok}/{len(champ_ids)})")
                created += 1
            else:
                print(f"  [{tier}] {comp_name}: * FAILED")
                failed += 1

        time.sleep(0.15)

    print(f"\nDone: {created} synced, {failed} failed")
    if unreachable:
        return 1
    print("Open Team Planner in the client to see all comps!")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
