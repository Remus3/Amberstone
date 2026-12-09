"""No private-overlay-network literal in the loopback-only runtime files (s185 C16).

Operator order 2026-12-08 ("remove tailscale as a thing"): RC is single-machine
and loopback-only. The phone push is retired, Mission Control binds 127.0.0.1
only, and the loop-control / loop-status routes no longer describe a phone on
a private overlay network. This guard pins that no runtime file of that slice
names one again: no overlay DNS suffix, no CGNAT (100.64.0.0/10) address, no
overlay IPv6 prefix, no push-service name, and no overlay product word.

The needles are assembled at run time so this file does not itself carry them
(the repo's leak and sibling sweeps read test files too). A positive control
injects each needle into a tmp copy of a real runtime file and proves the scan
fires on it.
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

RUNTIME_FILES = (
    "mc/server.py",
    "mc/handler.py",
    "mc/auth.py",
    "mission_control.py",
    "dashboard/routes_loop_control.py",
    "dashboard/routes_loop_status.py",
    "dashboard/routes_loop_monitor.py",
    "core/operator_push.py",
    "core/operator_notify.py",
)

_TS = "ts"
_NEEDLES = (
    ("overlay DNS suffix", re.compile(re.escape("." + _TS + ".net"), re.IGNORECASE)),
    ("CGNAT address", re.compile(r"(?<![0-9])100\." + r"(?:6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7])\.")),
    ("overlay IPv6 prefix", re.compile("fd" + "7a:", re.IGNORECASE)),
    ("push service", re.compile("nt" + "fy", re.IGNORECASE)),
    ("overlay product", re.compile("tail" + "scale", re.IGNORECASE)),
    ("overlay network word", re.compile("tail" + "net", re.IGNORECASE)),
)

_SAMPLES = (
    "https://rc-host.example-tailnet." + _TS + ".net/x",
    "100." + "64.0.1",
    "fd" + "7a:115c:a1e0::1",
    "nt" + "fy",
    "Tail" + "scale",
    "tail" + "net",
)


def scan(path: Path) -> list[str]:
    """Every (kind, line) hit of an overlay-network literal in ``path``."""
    hits = []
    for no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        hits.extend(f"{path.name}:{no}: {kind}" for kind, rx in _NEEDLES if rx.search(line))
    return hits


def test_every_runtime_file_exists():
    missing = [rel for rel in RUNTIME_FILES if not (ROOT / rel).is_file()]
    assert not missing, missing


@pytest.mark.parametrize("rel", RUNTIME_FILES)
def test_runtime_file_names_no_overlay_network_literal(rel):
    hits = scan(ROOT / rel)
    assert not hits, hits


def test_every_needle_has_a_sample():
    assert len(_SAMPLES) == len(_NEEDLES)
    for (kind, rx), sample in zip(_NEEDLES, _SAMPLES, strict=True):
        assert rx.search(sample), kind


@pytest.mark.parametrize("rel", RUNTIME_FILES)
def test_positive_control_scan_fires_on_an_injected_literal(rel, tmp_path):
    """Each needle, injected into a tmp copy of a real file, is caught."""
    for i, sample in enumerate(_SAMPLES):
        copy = tmp_path / f"{i}_{Path(rel).name}"
        shutil.copyfile(ROOT / rel, copy)
        with copy.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(f"# injected: {sample}\n")
        assert scan(copy), f"{rel}: the scan missed {_NEEDLES[i][0]}"


def test_cgnat_needle_spares_loopback_and_documentation_addresses():
    rx = dict(_NEEDLES)["CGNAT address"]
    for fine in ("127.0.0.1", "192.0.2.10", "100.63.0.1", "100.128.0.1", "1100.64.0.1x"):
        assert not rx.search(fine), fine
