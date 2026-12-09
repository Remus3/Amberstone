#!/usr/bin/env python
"""Synthetic Live Client game loop for the REL-8 soak (ADR-021 D8, s185 C46).

Serves a FAKE League Live Client API on 127.0.0.1 (default port 2999, the
real one's port) so the release-QA soak runs the app against a game that is
always in progress, with no League, no Riot client, no Vanguard and no live
game anywhere. The game clock advances in real time (times --speed); after
--game-length seconds a new game starts at 0, so the app also sees game ends
and starts during a long soak.

Routes (GET, JSON, the real API's shapes, trimmed):
  /liveclientdata/allgamedata      activePlayer, allPlayers, events, gameData
  /liveclientdata/activeplayer
  /liveclientdata/activeplayername
  /liveclientdata/playerlist
  /liveclientdata/eventdata
  /liveclientdata/gamestats
Anything else is 404.

Like the real :2999 it speaks HTTPS with a self-signed certificate, generated
per run into --cert-dir (a temp dir by default) with the `cryptography`
package when importable, else an `openssl` binary on PATH. --plain-http
serves HTTP (for tests; the app reads https). The bind host is fixed at
127.0.0.1 with no option to widen it.

Every name in the payload is invented (the fictional set of data/demo/README.md
plus BotN#DEMO); champion and item names are public game data. Nothing here
reads a real game, a log or a local config.

  python tools/perf/fake_game_loop.py --duration 2400
  python tools/perf/fake_game_loop.py --port 0 --ready-file <f.json> --plain-http

Exit codes: 0 served for --duration (or until killed), 3 usage error.
"""

from __future__ import annotations

import argparse
import datetime as dt
import importlib
import ipaddress
import json
import operator
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import ModuleType

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


def _mod(name: str) -> ModuleType:
    """Import one module by its literal name (every caller in this file passes a literal)."""
    return importlib.import_module(name)


# Bound after the sys.path insert above, so a direct `python tools/perf/...` run resolves tools/.
inv_mod = _mod("tools.perf.process_inventory")
polled_json = _mod("core.polled_json")
tls_policy = _mod("core.tls_policy")

EXIT_OK, EXIT_USAGE = 0, 3
HOST = "127.0.0.1"  # fixed: no env / config / CLI override (loopback-only order, 2026-12-08)
DEFAULT_PORT = 2999
DEFAULT_GAME_LENGTH_S = 1500.0
_NO_WINDOW = 0x08000000

_PLAYERS = (
    # Each row: riot id, champion, team and position.
    ("Demo#AMB1", "Ahri", "ORDER", "MIDDLE"),
    ("Lantern#AMB1", "Garen", "ORDER", "TOP"),
    ("Hearth#0001", "Lee Sin", "ORDER", "JUNGLE"),
    ("Pebble#DEMO", "Jinx", "ORDER", "BOTTOM"),
    ("Bot5#DEMO", "Thresh", "ORDER", "UTILITY"),
    ("Bot6#DEMO", "Darius", "CHAOS", "TOP"),
    ("Bot7#DEMO", "Lux", "CHAOS", "MIDDLE"),
    ("Bot8#DEMO", "Vi", "CHAOS", "JUNGLE"),
    ("Bot9#DEMO", "Ezreal", "CHAOS", "BOTTOM"),
    ("Bot10#DEMO", "Leona", "CHAOS", "UTILITY"),
)
# Public item ids, bought in this order (one per 150 s of game time).
_ITEM_PATH = (1056, 2003, 3802, 3020, 6655, 3165, 4645, 3089, 3135)
_KILL_EVERY_S = 90.0
_DRAGON_EVERY_S = 300.0
_MINIONS_AT_S = 65.0
_LEVEL_MAX = 18


def _num(x: float) -> float:
    return round(float(x), 3)


def _events(t: float) -> list:
    """Return the event list of a synthetic game at game time t."""
    ev = [{"EventID": 0, "EventName": "GameStart", "EventTime": 0.0}]
    if t >= _MINIONS_AT_S:
        ev.append({"EventID": 1, "EventName": "MinionsSpawning", "EventTime": _MINIONS_AT_S})
    k = 1
    while k * _KILL_EVERY_S <= t:
        killer = _PLAYERS[(k * 3) % len(_PLAYERS)][0]
        victim = _PLAYERS[(k * 7 + 5) % len(_PLAYERS)][0]
        name = "FirstBlood" if k == 1 else "ChampionKill"
        row = {"EventID": len(ev), "EventName": name, "EventTime": _num(k * _KILL_EVERY_S)}
        if name == "FirstBlood":
            row["Recipient"] = killer
        else:
            row.update({"KillerName": killer, "VictimName": victim, "Assisters": []})
        ev.append(row)
        if k * _KILL_EVERY_S % _DRAGON_EVERY_S == 0:
            ev.append(
                {
                    "EventID": len(ev),
                    "EventName": "DragonKill",
                    "EventTime": _num(k * _KILL_EVERY_S),
                    "DragonType": "Fire",
                    "Stolen": "False",
                    "KillerName": killer,
                    "Assisters": [],
                },
            )
        k += 1
    ev.sort(key=operator.itemgetter("EventTime"))
    for i, e in enumerate(ev):
        e["EventID"] = i
    return ev


def _player(i: int, t: float) -> dict:
    riot_id, champ, team, pos = _PLAYERS[i]
    level = min(_LEVEL_MAX, 1 + int(t // 90))
    n_items = min(len(_ITEM_PATH), int(t // 150))
    kills = int(t // (_KILL_EVERY_S * 10)) + (i % 3)
    return {
        "championName": champ,
        "isBot": False,
        "isDead": False,
        "items": [
            {"itemID": iid, "slot": s, "count": 1} for s, iid in enumerate(_ITEM_PATH[:min(n_items, 6)])
        ],
        "level": level,
        "position": pos,
        "rawChampionName": "game_character_displayname_" + champ.replace(" ", ""),
        "respawnTimer": 0.0,
        "riotId": riot_id,
        "riotIdGameName": riot_id.split("#")[0],
        "riotIdTagLine": riot_id.split("#")[1],
        "scores": {
            "assists": int(t // 200),
            "creepScore": int(t // 9),
            "deaths": int(t // 400),
            "kills": kills,
            "wardScore": _num(t / 60.0),
        },
        "skinID": 0,
        "summonerName": riot_id,
        "summonerSpells": {
            "summonerSpellOne": {"displayName": "Flash"},
            "summonerSpellTwo": {"displayName": "Ignite"},
        },
        "team": team,
    }


def game_state(elapsed_s: float, game_length_s: float = DEFAULT_GAME_LENGTH_S) -> dict:
    """Return the full /allgamedata payload elapsed_s into the loop."""
    t = _num(elapsed_s % game_length_s)
    me = _player(0, t)
    gold = 500.0 + 21.0 * t - 400.0 * len(me["items"])
    active = {
        "abilities": {k: {"abilityLevel": min(5, me["level"] // 3 + 1), "displayName": k} for k in ("Q", "W", "E")}
        | {"R": {"abilityLevel": min(3, me["level"] // 6), "displayName": "R"}},
        "championStats": {
            "attackDamage": _num(53 + 3 * me["level"]),
            "abilityPower": _num(20 * len(me["items"])),
            "currentHealth": _num(590 + 90 * me["level"]),
            "maxHealth": _num(590 + 96 * me["level"]),
            "resourceValue": _num(418 + 25 * me["level"]),
            "resourceMax": _num(418 + 25 * me["level"]),
            "moveSpeed": 330.0,
        },
        "currentGold": _num(max(0.0, gold % 3000.0)),
        "level": me["level"],
        "riotId": me["riotId"],
        "riotIdGameName": me["riotIdGameName"],
        "riotIdTagLine": me["riotIdTagLine"],
        "summonerName": me["summonerName"],
        "teamRelativeColors": True,
    }
    return {
        "activePlayer": active,
        "allPlayers": [_player(i, t) for i in range(len(_PLAYERS))],
        "events": {"Events": _events(t)},
        "gameData": {
            "gameMode": "CLASSIC",
            "gameTime": t,
            "mapName": "Map11",
            "mapNumber": 11,
            "mapTerrain": "Default",
        },
    }


def route(path: str, state: dict) -> object:
    """Return the JSON body for a GET path, or None for a 404."""
    base = path.split("?", 1)[0].rstrip("/")
    return {
        "/liveclientdata/allgamedata": lambda: state,
        "/liveclientdata/activeplayer": lambda: state["activePlayer"],
        "/liveclientdata/activeplayername": lambda: state["activePlayer"]["riotId"],
        "/liveclientdata/playerlist": lambda: state["allPlayers"],
        "/liveclientdata/eventdata": lambda: state["events"],
        "/liveclientdata/gamestats": lambda: state["gameData"],
    }.get(base, lambda: None)()


# ---------------------------------------------------------------- TLS


def openssl_path() -> str | None:
    """Return an openssl binary: PATH first, then Git for Windows' copy."""
    found = shutil.which("openssl")
    if found:
        return found
    if sys.platform == "win32":
        for base in (os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMW6432")):
            cand = Path(base or "") / "Git" / "usr" / "bin" / "openssl.exe"
            if base and cand.is_file():
                return str(cand)
    return None


def cert_tool() -> str | None:
    """Return 'cryptography' or 'openssl' (whichever can make a cert), else None."""
    try:
        _mod("cryptography.x509")
    except ImportError:
        return "openssl" if openssl_path() else None
    return "cryptography"


def make_cert(cert_dir: Path) -> tuple:
    """Write a self-signed 127.0.0.1 cert + key into cert_dir; return their paths.

    Raises:
        RuntimeError: neither the cryptography package nor an openssl binary is available.

    """
    cert_dir = Path(cert_dir)
    cert_dir.mkdir(parents=True, exist_ok=True)
    cert, key = cert_dir / "fake_liveclient.crt", cert_dir / "fake_liveclient.key"
    tool = cert_tool()
    if tool == "cryptography":
        x509 = _mod("cryptography.x509")
        hashes = _mod("cryptography.hazmat.primitives.hashes")
        ser = _mod("cryptography.hazmat.primitives.serialization")
        ec = _mod("cryptography.hazmat.primitives.asymmetric.ec")
        name_oid = _mod("cryptography.x509.oid").NameOID
        pk = ec.generate_private_key(ec.SECP256R1())
        subject = x509.Name([x509.NameAttribute(name_oid.COMMON_NAME, "127.0.0.1")])
        now = dt.datetime.now(dt.timezone.utc)
        crt = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(subject)
            .public_key(pk.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(minutes=5))
            .not_valid_after(now + dt.timedelta(days=2))
            .add_extension(
                x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
                critical=False,
            )
            .sign(pk, hashes.SHA256())
        )
        key.write_bytes(pk.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption()))
        cert.write_bytes(crt.public_bytes(ser.Encoding.PEM))
    elif tool == "openssl":
        # A fixed argv; openssl from PATH or Git for Windows.
        subprocess.run(
            [
                str(openssl_path()), "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                "-keyout", str(key), "-out", str(cert), "-days", "2", "-subj", "/CN=127.0.0.1",
            ],
            check=True,
            capture_output=True,
            timeout=60,
            creationflags=_NO_WINDOW if sys.platform == "win32" else 0,
        )
    else:
        msg = "no certificate tool: install the cryptography package or put openssl on PATH"
        raise RuntimeError(msg)
    return cert, key


# ---------------------------------------------------------------- server


def make_handler(state_fn: Callable[[], dict], counter: dict) -> type:
    """Return a request handler class serving route() over state_fn()."""

    class Handler(BaseHTTPRequestHandler):
        server_version = "FakeLiveClient/1"

        def do_GET(self) -> None:
            body = route(self.path, state_fn())
            counter["requests"] = counter.get("requests", 0) + 1
            if body is None:
                self.send_response(404)
                payload = b'{"errorCode":"RESOURCE_NOT_FOUND","httpStatus":404}'
            else:
                self.send_response(200)
                payload = json.dumps(body, ensure_ascii=True).encode("ascii")
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    return Handler


def main(argv: list | None = None) -> int:
    """CLI: serve the fake Live Client for --duration seconds (0 = until killed)."""
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--duration", type=float, default=0.0)
    ap.add_argument("--game-length", type=float, default=DEFAULT_GAME_LENGTH_S)
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--cert-dir", type=Path, default=None)
    ap.add_argument("--plain-http", action="store_true")
    ap.add_argument("--ready-file", type=Path, default=None)
    args = ap.parse_args(argv)
    if args.game_length <= 0 or args.speed <= 0:
        sys.stderr.write("fake_game_loop: --game-length and --speed must be positive\n")
        return EXIT_USAGE
    start = time.monotonic()
    counter: dict = {}
    srv = ThreadingHTTPServer((HOST, args.port), make_handler(
        lambda: game_state((time.monotonic() - start) * args.speed, args.game_length), counter,
    ))
    scheme = "http"
    if not args.plain_http:
        cert_dir = args.cert_dir or Path(tempfile.mkdtemp(prefix="fake_liveclient_"))
        try:
            cert, key = make_cert(cert_dir)
        except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
            srv.server_close()
            sys.stderr.write(f"fake_game_loop: {exc}\n")
            return EXIT_USAGE
        ctx = tls_policy.server_context()  # RM-752: the one TLS floor
        ctx.load_cert_chain(str(cert), str(key))
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
        scheme = "https"
    port = srv.server_address[1]
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    info = {"pid": os.getpid(), "host": HOST, "port": port, "scheme": scheme}
    if args.ready_file is not None:
        polled_json.atomic_write_bytes(args.ready_file, (json.dumps(info) + "\n").encode("ascii"))
    sys.stdout.write(f"fake_game_loop: serving {scheme}://{HOST}:{port}/liveclientdata\n")
    sys.stdout.flush()
    try:
        while args.duration <= 0 or time.monotonic() - start < args.duration:
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        srv.shutdown()
        srv.server_close()
    sys.stdout.write(f"fake_game_loop: served {counter.get('requests', 0)} request(s)\n")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
