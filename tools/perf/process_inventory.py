#!/usr/bin/env python
"""One-shot process-tree and listener inventory for the REL-8 perf gate.

Prints (and with --out writes) one JSON snapshot: every selected process
(--pid / --match / --exe-dir, as tools/perf/sampler.py; a match brings its
descendants) with ppid, name, exe, parent chain and job membership, plus
every listener those processes hold (TCP LISTEN, or a UDP socket bound with
no remote end), each marked loopback or not. --ports P,Q also lists every
listener on those ports machine-wide, whoever holds it.

Checks (exit 1 on any; exit 0 clean; exit 3 usage):
- a selected process listening on a NON-loopback address (0.0.0.0, ::, a
  LAN or tailnet address) - an extra guard for the loopback-only order;
- with --expect-empty (the after-Quit check): any selected process, or any
  listener on --ports, still present;
- with --allow-names a,b (REL-8): a selected process whose image name is not
  in the list (case-insensitive);
- with --require-ports P,Q (REL-8): a port no selected process listens on.

Read-only: it launches nothing and never launches League, the Riot client,
Vanguard or a game.
"""

from __future__ import annotations

import argparse
import importlib
import ipaddress
import json
import operator
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from types import ModuleType

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

# Bound after the sys.path insert above, so a direct `python tools/perf/...` run resolves tools/.
sampler_mod = importlib.import_module("tools.perf.sampler")

EXIT_OK, EXIT_VIOLATION, EXIT_USAGE = 0, 1, 3
_SOCK_DGRAM = 2
_PAIR = 2
CHAIN_MAX = 8


def is_loopback(ip: str) -> bool:
    """Report whether ip is loopback (127.0.0.0/8, ::1, IPv4-mapped loopback).

    A wildcard (0.0.0.0, ::) or anything unparseable is NOT (fails closed).
    """
    text = str(ip or "").split("%", 1)[0]
    try:
        addr = ipaddress.ip_address(text)
    except ValueError:
        return text.lower() == "localhost"
    mapped = getattr(addr, "ipv4_mapped", None)
    if mapped is not None:
        addr = mapped
    return bool(addr.is_loopback)


def _addr(value: object) -> tuple:
    if not value:
        return (None, None)
    ip = getattr(value, "ip", None)
    port = getattr(value, "port", None)
    if ip is None and isinstance(value, (tuple, list)) and len(value) >= _PAIR:
        ip, port = value[0], value[1]
    return (ip, port)


def listeners_from_conns(
    conns: Iterable,
    pids: set | None = None,
    ports: Iterable[int] = (),
) -> list:
    """Return listener rows from psutil-shaped connections.

    Fields read: laddr, raddr, status, type, pid. A row is kept when its pid
    is in pids, or (pids None) always, or its port is in ports.
    """
    port_set = {int(p) for p in ports}
    out = []
    for c in conns:
        ip, port = _addr(getattr(c, "laddr", None))
        if ip is None:
            continue
        status = str(getattr(c, "status", "") or "")
        udp = int(getattr(c, "type", 0) or 0) == _SOCK_DGRAM
        rip, _ = _addr(getattr(c, "raddr", None))
        if not (status == "LISTEN" or (udp and rip is None)):
            continue
        pid = getattr(c, "pid", None)
        if pids is not None and pid not in pids and port not in port_set:
            continue
        out.append(
            {
                "pid": pid,
                "ip": ip,
                "port": port,
                "proto": "udp" if udp else "tcp",
                "loopback": is_loopback(ip),
                "on_watched_port": port in port_set,
            },
        )
    return out


def parent_chain(table: list, pid: int) -> list:
    """Return ["name[ppid]", ...] from pid's parent upward, at most CHAIN_MAX."""
    by_pid = {r["pid"]: r for r in table if r.get("pid") is not None}
    chain, seen, cur = [], set(), by_pid.get(pid, {}).get("ppid")
    while cur is not None and cur not in seen and len(chain) < CHAIN_MAX:
        seen.add(cur)
        row = by_pid.get(cur)
        if row is None:
            chain.append(f"?[{cur}]")
            break
        chain.append(f"{row.get('name') or '?'}[{cur}]")
        cur = row.get("ppid")
    return chain


def evaluate(
    snap: dict,
    *,
    expect_empty: bool,
    allow_names: Iterable[str] | None = None,
    require_ports: Iterable[int] = (),
) -> list:
    """Return the violation strings for a snapshot (empty = clean).

    allow_names (REL-8): every selected process's image name must be in it
    (case-insensitive); None = no name check. require_ports (REL-8): a
    selected process must listen on each of these ports.
    """
    selected = snap.get("_selected", set())
    bad = [
        f"non-loopback listener {r['proto']} {r['ip']}:{r['port']} pid {r['pid']}"
        for r in snap.get("listeners", ())
        if r.get("pid") in selected and not r.get("loopback")
    ]
    if allow_names is not None:
        allowed = {str(n).strip().lower() for n in allow_names if str(n).strip()}
        bad.extend(
            f"unexpected process {p.get('name') or '?'} pid {p.get('pid')}"
            for p in snap.get("processes", ())
            if str(p.get("name") or "").lower() not in allowed
        )
    held = {r.get("port") for r in snap.get("listeners", ()) if r.get("pid") in selected}
    bad.extend(
        f"no listener on required port {port}"
        for port in require_ports
        if int(port) not in held
    )
    if expect_empty:
        if snap.get("processes"):
            bad.append(f"{len(snap['processes'])} selected process(es) still running")
        watched = [r for r in snap.get("listeners", ()) if r.get("on_watched_port")]
        bad.extend(
            f"listener still on port {r['port']} ({r['ip']}, pid {r['pid']})"
            for r in watched
        )
    return bad


def snapshot(
    *,
    ps: ModuleType | None = None,
    root_pid: int | None = None,
    match: Iterable[str] = (),
    exe_dir: str | None = None,
    ports: Iterable[int] = (),
    probe: Callable | None = None,
) -> dict:
    """Return the selected processes and their listeners (ps, probe: test seams)."""
    ps = ps or sampler_mod.load_psutil()
    probe = probe or sampler_mod.win_probe
    table = sampler_mod.process_table(ps)
    selected = sampler_mod.select_pids(table, root_pid, match, exe_dir)
    procs = [
        {
            **row,
            "parent_chain": parent_chain(table, row["pid"]),
            "in_job": probe(row["pid"]).get("in_job"),
        }
        for row in table
        if row["pid"] in selected
    ]
    procs.sort(key=operator.itemgetter("pid"))
    conns = ps.net_connections(kind="inet")
    listeners = listeners_from_conns(conns, selected, ports)
    return {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "process_count": len(procs),
        "processes": procs,
        "listeners": listeners,
        "_selected": selected,
    }


def parse_ports(value: str) -> list:
    """Return the ints of a comma list ('' -> []); ValueError on a non-integer."""
    return [int(p) for p in str(value or "").split(",") if p.strip()]


def main(argv: list | None = None) -> int:
    """CLI: print the snapshot JSON; exit 1 on any violation, 3 on usage."""
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sampler_mod.add_selector_args(ap)
    ap.add_argument(
        "--ports",
        default="",
        help="comma list of ports to watch machine-wide",
    )
    ap.add_argument(
        "--expect-empty",
        action="store_true",
        help="after-Quit check: nothing may remain",
    )
    ap.add_argument(
        "--allow-names",
        default=None,
        help="comma list of image names; any other selected process is a violation",
    )
    ap.add_argument(
        "--require-ports",
        default="",
        help="comma list of ports a selected process must listen on",
    )
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args(argv)
    root = sampler_mod.parse_pid(args.pid)
    match = sampler_mod.split_match(args.match)
    if root is None and not match and not args.exe_dir:
        sys.stderr.write(
            "process_inventory: no selector: give --pid, --match or --exe-dir\n",
        )
        return EXIT_USAGE
    try:
        ports = parse_ports(args.ports)
        required = parse_ports(args.require_ports)
    except ValueError:
        sys.stderr.write("process_inventory: --ports / --require-ports must be integers\n")
        return EXIT_USAGE
    allow = None if args.allow_names is None else sampler_mod.split_match(args.allow_names)
    snap = snapshot(root_pid=root, match=match, exe_dir=args.exe_dir, ports=ports)
    violations = evaluate(
        snap,
        expect_empty=args.expect_empty,
        allow_names=allow,
        require_ports=required,
    )
    snap.pop("_selected", None)
    snap["violations"] = violations
    text = json.dumps(snap, indent=2, ensure_ascii=True) + "\n"
    if args.out is not None:
        importlib.import_module("core.polled_json").atomic_write_bytes(args.out, text.encode("ascii"))
    sys.stdout.write(text)
    return EXIT_VIOLATION if violations else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
