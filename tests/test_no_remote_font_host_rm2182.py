"""RM-2182: no RC-served asset names a remote font host.

RC is loopback-only and public. web/css/dashboard.css used to @import Lato
(OFL-1.1) from fonts.googleapis.com, a network fetch on every dashboard load.
Decision (adjudicated): system sans stack, nothing vendored, no fetch.
site/ (public amberstone.lol) is out of scope here (operator Q/A pending).
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCAN_DIRS = ("web", "rc-shell", "dashboard", "overlay")
SCAN_FILES = ("tools/repo_insights.py",)
EXTS = {".css", ".html", ".js", ".mjs", ".py"}
SKIP = {"node_modules", "_archive", ".git", "__pycache__", "dist"}
NEEDLE = re.compile(
    r"fonts\.(googleapis|gstatic)\.com|use\.typekit\.net|fonts\.bunny\.net"
    r"|@import\s+url\(\s*[\"']?https?:|@font-face[^}]*url\(\s*[\"']?https?:",
    re.I | re.S,
)


def _files():
    out = []
    for d in SCAN_DIRS:
        base = ROOT / d
        if not base.is_dir():
            continue
        for p in base.rglob("*"):
            rel = p.relative_to(ROOT).parts
            if p.is_file() and p.suffix in EXTS and not (SKIP & set(rel)):
                out.append(p)
    out += [ROOT / f for f in SCAN_FILES if (ROOT / f).is_file()]
    return out


def test_enumeration_is_not_empty():
    files = _files()
    names = {p.relative_to(ROOT).as_posix() for p in files}
    assert "web/css/dashboard.css" in names
    assert "web/css/panels/base.css" in names
    assert len(files) > 50, len(files)


def test_scanner_flags_a_remote_font():
    assert NEEDLE.search('@import url("https://fonts.googleapis.com/css2?family=X");')
    assert NEEDLE.search('<link href="https://fonts.gstatic.com/s/x.woff2">')
    assert NEEDLE.search("@font-face { src: url(https://cdn.example/x.woff2); }")
    assert not NEEDLE.search("@import './tokens.css';")


def test_no_served_asset_references_a_remote_font_host():
    bad = []
    for p in _files():
        text = p.read_text(encoding="utf-8", errors="replace")
        if NEEDLE.search(text):
            bad.append(p.relative_to(ROOT).as_posix())
    assert not bad, bad


def test_removed_family_is_gone_from_css_stacks():
    for p in (ROOT / "web" / "css").rglob("*.css"):
        text = p.read_text(encoding="utf-8")
        assert not re.search(r"font-family:[^;]*\bLato\b", text), p.name
