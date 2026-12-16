# ADR-005: Cross-Claude bridge uses Tailscale MagicDNS hostnames, not LAN IPs

**Date:** 2026-05-02  
**Status:** Superseded 2026-12-08 by operator order ("remove tailscale as a thing") and the ruling `docs/rulings/2026-12-08-remote-lcu-control.md` R0: RC is single-machine and loopback-only, so no tailnet name is used

## Context

The cross-Claude bridge (Legion <-> Peer; Game-PC retired from the pipeline 2026-06-20, ADR-011) needs stable addressing across reboots and potential network changes. Options:

1. **LAN IPs** (`192.0.2.x`) - static on the home network, but break outside LAN and require manual update if the router changes.
2. **Tailscale IPs** (`100.x.x.x`) - stable across reboots and networks, but numeric and hard to remember.
3. **Tailscale MagicDNS hostnames** (`rc-host`, `peer-host`; `peer-host` retired from the pipeline 2026-06-20, ADR-011) - human-readable, stable, auto-resolve via Tailscale DNS.

## Decision

All cross-machine HTTP calls use Tailscale MagicDNS hostnames. These are configured in the gitignored per-host `ops/local_hosts.json` (template `ops/local_hosts.example.json`, reader `core/local_hosts.py`). Tailnet is `example-tailnet.ts.net`.

## Consequences

**Good:** Readable config, works from anywhere on the tailnet, no manual IP maintenance.  
**Trade-off:** Renaming a node in the Tailscale admin instantly de-registers the old hostname - the tailnet IP is stable but the hostname is not. `tailscale status` is the authoritative source; `nslookup` can mislead (bypasses the Tailscale resolver).  
**Watch for:** Any node rename in Tailscale admin must be followed by updating `ops/local_hosts.json` on Legion (the only box since ADR-011). See `CLAUDE.md` reference_tailscale_magicdns_rename memory.

## Update 2026-11-14 (S144-P-967)

The Decision and Watch-for lines above named `ops/local_paths.json` as the hostname config and a rename as a two-machine update (Legion + Peer). Neither was true when re-read against the tree. `ops/local_paths.json` is the shared-secret file of the decommissioned cross-Claude bridge (ADR-012; its template said so until S144-P-1253 retired that template, since nothing reads the file). The per-host network identity (node name, tailnet name and addresses, LAN address, extra TLS SANs) is the gitignored `ops/local_hosts.json`, read by `core/local_hosts.py`, and Peer left the pipeline with ADR-011, so a rename touches one file on one machine. Both lines are corrected in place; `tests/test_adr005_adr006_claims_s144p967.py` pins them.

## Update 2026-12-08: superseded - RC is loopback-only

Operator order (chat, 2026-12-08): "remove tailscale as a thing". Recorded as R0 of
`docs/rulings/2026-12-08-remote-lcu-control.md`. RC is single-machine: every listener
(dashboard `:8888`, Mission Control `:8895`, the vision server and the agent supervisors)
binds `127.0.0.1`, every Host gate and certificate SAN is loopback only, and
`RC_DASH_BIND`, `RC_DASH_CONTROL_NETS`, `TAILNET_NETS` and `RC_ALLOWED_HOSTS` are removed.
No RC code reads `ops/local_hosts.json` for a live name any more; a stale copy widens
nothing. The decision above (MagicDNS names for cross-machine calls) therefore has no
remaining subject. The Tailscale client on the machine is not uninstalled; this record
covers RC's own posture only. The rule that a host name never enters a tracked file still
binds (`CLAUDE.md` "Topology"). Reverses if: the operator re-orders remote access.
