"""RM-2164 (docs/AMBERSTONE_PUBLIC_APP.md section 2a RULING E): the own-ult pill is
deleted and the power-spike surfaces are gated out of a distributed build.

* No `web/` source reads `r_cooldown_s` / `r_ready` or names the `ult-pill`, and
  nothing outside tests / archive PRODUCES either key (the ruling's reversal
  condition: a producer at HEAD re-opens the ruling).
* The three named surfaces (right_now.js powerspike_status, spike_markers via
  active_match.js, the level-pill spike highlight in main.js) consult
  web/js/lib/distribution.js, and the DOM rows stay (no reflow).
* The server stamps `data-distribution="1"` on <body> for a distribution build only.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from dashboard import _static, routes_static
from tests._repo_walk import repo_files

REPO = Path(__file__).resolve().parent.parent
WEB = REPO / "web"
NODE = shutil.which("node")

_WEB_SUFFIXES = {".js", ".mjs", ".css", ".html"}


def _web_files() -> list:
    return [p for p in WEB.rglob("*") if p.is_file() and p.suffix in _WEB_SUFFIXES
            and "node_modules" not in p.parts]


def _read(rel: str) -> str:
    return (REPO / rel).read_text(encoding="utf-8")


# --------------------------------------------------------------------------- #
# (1) the own-ult pill is gone
# --------------------------------------------------------------------------- #
def test_web_sources_exist_so_the_scan_is_not_empty():
    assert len(_web_files()) > 100


@pytest.mark.parametrize("token", [r"\br_cooldown_s\b", r"\br_ready\b", r"\bult-pill\b",
                                   r"\bult-val\b"])
def test_no_web_source_names_the_own_ult_pill(token):
    rx = re.compile(token)
    hits = [p.relative_to(REPO).as_posix() for p in _web_files()
            if rx.search(p.read_text(encoding="utf-8", errors="replace"))]
    assert hits == [], hits


def test_nothing_produces_the_own_ult_keys():
    """Ruling E's reversal condition: a producer of either key at HEAD re-opens it.

    Tracked files only (tests/_repo_walk): a gitignored build output or a runtime
    export is not a producer at HEAD.
    """
    rx = re.compile(r"\br_cooldown_s\b|\br_ready\b")
    skip = ("tests/", "docs/", ".claude/", "ops/loop/control/")
    files = repo_files(REPO, patterns=("*.py", "*.js", "*.mjs", "*.json", "*.html", "*.css"))
    assert len(files) > 1000, "the tracked-file walk is empty or truncated"
    hits = []
    for p in files:
        rel = p.relative_to(REPO).as_posix()
        if rel.startswith(skip) or "/node_modules/" in rel:
            continue
        if rx.search(p.read_text(encoding="utf-8", errors="replace")):
            hits.append(rel)
    assert hits == [], hits


def test_the_pill_is_not_in_the_header_markup_so_nothing_reflows():
    html = _read("web/index.html")
    # the other header pills the deleted one sat beside are still there
    for keep in ("vis-pill", "cs-pill", "zone-pill", "win-pill"):
        assert f'id="{keep}"' in html, keep
    assert "ult-pill" not in html


# --------------------------------------------------------------------------- #
# (2) the three power-spike surfaces consult the distribution flag
# --------------------------------------------------------------------------- #
def test_right_now_gates_powerspike_status_and_keeps_the_row():
    js = _read("web/js/panels/right_now.js")
    assert "from '../lib/distribution.js'" in js
    m = re.search(r"const dist = isDistribution\(\);(.+?)setv\(\"st-spike-status\"", js, re.S)
    assert m, "the st-spike-status block does not consult isDistribution()"
    assert "powerspike_status" in m.group(1) and "next_spike" in m.group(1)
    # still painted through setv (the "-" sentinel), never skipped: no reflow
    assert 'setv("st-spike-status", v || "-")' in js
    assert 'setv("st-spike-map",    unlessDistribution(p.power_spike_map))' in js


def test_level_pill_spike_highlight_is_gated():
    js = _read("web/js/main.js")
    assert "import { isDistribution } from './lib/distribution.js';" in js
    assert re.search(r'lvlPill\.classList\.toggle\("spike", !isDistribution\(\)\s*&&\s*'
                     r'\(p\.level === 6 \|\| p\.level === 11 \|\| p\.level === 16\)\);', js)


def test_spike_markers_strip_is_gated_in_active_match():
    js = _read("web/js/panels/active_match.js")
    assert "import { isDistribution } from '../lib/distribution.js';" in js
    assert re.search(r"if \(isDistribution\(\) \|\| !spkMode \|\| !champ \|\| level <= 0\) \{", js)


def test_producer_side_keys_are_still_produced_for_the_personal_tool():
    """The personal tool is unchanged: the payload keys keep flowing."""
    mm = _read("core/match_metrics.py")
    assert '"powerspike_status"' in mm and '"power_spike_map"' in mm


# --------------------------------------------------------------------------- #
# (3) the server stamps the flag
# --------------------------------------------------------------------------- #
class _Handler:
    path = "/"

    def __init__(self) -> None:
        self.sent: list = []

    def _send(self, code, body, ctype, **_kw) -> None:
        self.sent.append((code, body, ctype))


def test_inject_distribution_flag_stamps_only_the_body_tag():
    out = _static.inject_distribution_flag(b'<html><body data-view="home"><p>x</p></body></html>')
    assert b'<body data-distribution="1" data-view="home">' in out
    assert out.count(b'data-distribution="1"') == 1
    # idempotent: a second pass does not double-stamp
    assert _static.inject_distribution_flag(out) == out


def test_inject_distribution_flag_leaves_html_without_a_body_alone():
    assert _static.inject_distribution_flag(b"<html></html>") == b"<html></html>"


def test_index_is_unmarked_on_the_personal_tool(monkeypatch):
    monkeypatch.setattr(routes_static, "is_distribution", lambda: False)
    h = _Handler()
    routes_static._serve_index(h)
    code, body, _ct = h.sent[0]
    assert code == 200 and b"data-distribution" not in body


def test_index_is_marked_in_a_distribution_build(monkeypatch):
    monkeypatch.setattr(routes_static, "is_distribution", lambda: True)
    h = _Handler()
    routes_static._serve_index(h)
    code, body, _ct = h.sent[0]
    assert code == 200 and b'<body data-distribution="1" data-view="home">' in body


# --------------------------------------------------------------------------- #
# (4) the flag reader runs under node
# --------------------------------------------------------------------------- #
def test_distribution_node_suite_passes():
    assert NODE, "node is required: a gate that skips without its runner proves nothing"
    proc = subprocess.run([NODE, "--test", "web/js/lib/distribution.test.mjs"], cwd=str(REPO),
                          capture_output=True, text=True, timeout=120, check=False)
    assert proc.returncode == 0, proc.stdout[-1500:] + proc.stderr[-500:]
    m = re.search(r"pass (\d+)", proc.stdout)
    assert m and int(m.group(1)) >= 4, proc.stdout[-800:]
