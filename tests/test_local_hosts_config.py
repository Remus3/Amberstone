"""RC is loopback-only (OPERATOR ORDER 2026-12-08 "remove tailscale as a thing").

``core/local_hosts.py`` no longer reads per-host network identity. The
gitignored ``ops/local_hosts.json`` may still hold tailnet / LAN keys on an
older install; they are inert: no bind address, cert SAN, Host or Origin is
ever taken from them. The template ``ops/local_hosts.example.json`` carries
no tailnet or LAN key at all.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from core import local_hosts  # noqa: E402

LOOPBACK = {"localhost", "127.0.0.1", "::1"}
# Placeholder tailnet / LAN identity in the old ops/local_hosts.json shape.
STALE_CFG = {
    "tailnet_name": "rc-host",
    "tailnet_fqdn": "rc-host.example-tailnet.ts.net",
    "tailnet_ipv4": "100.64.0.1",
    "lan_ipv4": "192.0.2.10",
    "lan_subnet": "192.0.2.0/24",
    "cert_sans": ["rc-host", "rc-host.example-tailnet.ts.net", "100.64.0.1"],
}


def test_loopback_hosts_are_exactly_the_three_loopback_names():
    assert set(local_hosts.LOOPBACK_HOSTS) == LOOPBACK
    assert len(local_hosts.LOOPBACK_HOSTS) == 3


def test_tailnet_ipv4_is_always_none():
    assert local_hosts.tailnet_ipv4() is None
    assert local_hosts.tailnet_ipv4(STALE_CFG) is None
    assert local_hosts.tailnet_ipv4({"tailnet_ipv4": "100.127.255.254"}) is None
    assert local_hosts.tailnet_ipv4("junk") is None


def test_cert_sans_are_loopback_only_whatever_the_config_says():
    assert set(local_hosts.cert_sans()) == LOOPBACK
    assert set(local_hosts.cert_sans(STALE_CFG)) == LOOPBACK
    assert set(local_hosts.cert_sans({})) == LOOPBACK
    assert set(local_hosts.cert_sans(None)) == LOOPBACK


def test_regen_cert_script_sans_are_the_loopback_hosts():
    """tools/regen_rc_cert.ps1 issues the leaf with exactly the loopback SANs
    and never reads the per-host file (whose stale keys would widen it)."""
    src = (REPO / "tools" / "regen_rc_cert.ps1").read_text(encoding="ascii")
    m = re.search(r"^\$SAN_NAMES = @\(([^)]*)\)\s*$", src, re.MULTILINE)
    assert m, "SAN list assignment not found"
    sans = re.findall(r"'([^']*)'", m.group(1))
    assert sans == list(local_hosts.LOOPBACK_HOSTS)
    assert src.count("$SAN_NAMES +=") == 0
    assert "ConvertFrom-Json" not in src
    assert "cert_sans" not in src


def test_cert_sans_returns_a_fresh_list():
    first = local_hosts.cert_sans()
    first.append("rc-host")
    assert "rc-host" not in local_hosts.cert_sans()


def test_module_reads_no_per_host_file():
    src = (REPO / "core" / "local_hosts.py").read_text(encoding="ascii")
    for needle in ("read_bytes", "read_text", "open(", "json.load"):
        assert needle not in src, needle
    assert not hasattr(local_hosts, "load")


def test_example_template_carries_no_tailnet_or_lan_key():
    ex = REPO / "ops" / "local_hosts.example.json"
    doc = json.loads(ex.read_text(encoding="ascii"))
    for key in ("tailnet_name", "tailnet_fqdn", "tailnet_ipv4", "lan_ipv4",
                "lan_subnet", "cert_sans"):
        assert key not in doc, key
    assert set(doc) <= {"_doc"}


def test_real_config_is_gitignored_and_untracked():
    rel = "ops/local_hosts.json"
    ignored = subprocess.run(["git", "-C", str(REPO), "check-ignore", "-q", "--", rel], check=False)
    assert ignored.returncode == 0, "ops/local_hosts.json must be gitignored"
    tracked = subprocess.run(["git", "-C", str(REPO), "ls-files", "--error-unmatch", "--", rel],
                             capture_output=True, check=False)
    assert tracked.returncode != 0, "ops/local_hosts.json must never be tracked"


# ---- mission control binds loopback only ------------------------------------

def test_mc_bind_addresses_are_loopback_only():
    from mc import server
    assert server.bind_addresses({}) == ["127.0.0.1"]
    assert server.bind_addresses(STALE_CFG) == ["127.0.0.1"]
    assert server.bind_addresses({"tailnet_ipv4": "100.64.0.1"}) == ["127.0.0.1"]


def test_mc_bind_addresses_ignore_every_per_host_address():
    # Operator order 2026-12-08: RC is loopback-only, so even a valid
    # tailnet_ipv4 no longer adds a listener (s185 C16).
    from mc import server
    for addr in ("100.64.0.1", "192.0.2.10", "0.0.0.0", "::", "", "10.0.0.5", "rc-host"):
        assert server.bind_addresses({"tailnet_ipv4": addr}) == ["127.0.0.1"], addr
