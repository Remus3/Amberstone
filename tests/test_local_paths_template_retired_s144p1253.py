"""S144-P-1253 - the decommissioned bridge's config template is retired, and it stays dead.

``ops/local_paths.example.json`` was the tracked template for ``ops/local_paths.json``, the per-host
secret file of the RC<->Peer cross-Claude bridge that ADR-012 decommissioned (item 615, 2026-06-24).
Measured 2026-12-16 against the tree:

  * no tracked code file read the template's two keys, ``bridge_shared_secret`` and
    ``bridge_remote_url`` (the only tracked bytes holding them were the template itself);
  * the template's ``_doc`` said RC's ``/api/bridge/inbox`` "returns 503" and that ``bridge.send()``
    returns ``(False, 'bridge_not_configured')``; no route, module or function of that shape exists,
    so the template told a reader to put a shared bearer secret into a file nothing reads;
  * the 2026-10-09 repo review (B19-03, filed under RM-708) already named the fix: retire the
    template, keep the ``.gitignore`` line and the ``tools/done.md`` refuse pattern as a safety net.

Pinned here: the template is gone from the index and the disk; ``ops/local_paths.json`` stays
gitignored and stays on the done.md refuse list; no tracked code file names either dead key or the
retired template; ADR-005's dated Update no longer says the template exists.

Not done here (named so it is not read as covered): the gitignored real file in the main checkout
is out of tree for a lane; deleting it is RM-708's operator-gated half. The packaging lists that
name ``ops/local_paths.json`` (``tools/build_portable.py`` ``_HOST_CONFIG``,
``ops/launcher/updater.py`` ``DENY_PATHS``) keep it out of a bundle, which stays correct.
"""
from __future__ import annotations

import subprocess

from tests._repo_walk import REPO_ROOT

_TEMPLATE = "ops/local_paths.example.json"
_REAL = "ops/local_paths.json"
_DEAD_KEYS = ("bridge_shared_secret", "bridge_remote_url")
# Code and config suffixes a reader of the keys would live in. Prose (.md / .txt) is history: the
# LEDGER, BACKLOG and audit docs record the bridge and keep naming it.
_CODE_SUFFIXES = (".py", ".ps1", ".psm1", ".sh", ".bat", ".cmd", ".js", ".mjs", ".cjs", ".ts",
                  ".json", ".toml", ".yml", ".yaml", ".ini", ".cfg", ".ahk")
_SELF = "tests/test_local_paths_template_retired_s144p1253.py"


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, check=False)


def _tracked_code_files() -> list[str]:
    out = _git("ls-files", "-z").stdout
    return sorted(p for p in out.split("\0") if p and p.endswith(_CODE_SUFFIXES) and p != _SELF)


def test_the_template_is_not_tracked_and_not_on_disk():
    assert _git("ls-files", "--error-unmatch", _TEMPLATE).returncode != 0, f"{_TEMPLATE} is still tracked"
    assert not (REPO_ROOT / _TEMPLATE).exists(), f"{_TEMPLATE} is still on disk"


def test_the_real_file_stays_gitignored():
    res = _git("check-ignore", "-v", _REAL)
    assert res.returncode == 0, f"{_REAL} must stay gitignored (it held a shared bearer secret)"
    # A negation match also exits 0; the matching rule must be the plain ignore line.
    rule = res.stdout.split("\t", 1)[0].rsplit(":", 1)[-1]
    assert rule == _REAL, f"unexpected rule {rule!r}"


def test_done_md_still_refuses_to_auto_commit_the_real_file():
    text = (REPO_ROOT / "tools" / "done.md").read_text(encoding="utf-8")
    refuse = [ln for ln in text.splitlines() if "Audit before staging" in ln]
    assert len(refuse) == 1, "tools/done.md lost its single 'Audit before staging' line"
    assert "`local_paths.json`" in refuse[0]


def _scan(root, rels: list[str]) -> list[str]:
    """Every (file, needle) pair where a file under ``root`` names a dead key or the template."""
    needles = (*_DEAD_KEYS, "local_paths.example")
    hits = []
    for rel in rels:
        try:
            text = (root / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        hits.extend(f"{rel}: {n}" for n in needles if n in text)
    return hits


def test_no_tracked_code_file_names_a_dead_key_or_the_template():
    files = _tracked_code_files()
    # Anti-vacuous: the enumeration must see the tree, and must see a file known to hold code.
    assert len(files) > 500, f"only {len(files)} tracked code files enumerated"
    assert "core/local_hosts.py" in files
    hits = _scan(REPO_ROOT, files)
    assert hits == [], "a tracked code file names the retired bridge config:\n" + "\n".join(hits)


def test_the_scanner_trips_on_a_planted_reader_and_template(tmp_path):
    """Positive control: _scan, the function the census uses, flags each needle and nothing else."""
    (tmp_path / "reader.py").write_text('cfg.get("bridge_shared_secret")\n', encoding="utf-8")
    (tmp_path / "loader.ps1").write_text("$u = $c.bridge_remote_url\n", encoding="utf-8")
    (tmp_path / "copy.bat").write_text("copy ops\\local_paths.example.json x\n", encoding="utf-8")
    (tmp_path / "clean.py").write_text('cfg.get("lan_address")\n', encoding="utf-8")
    hits = _scan(tmp_path, ["reader.py", "loader.ps1", "copy.bat", "clean.py", "absent.py"])
    assert hits == ["reader.py: bridge_shared_secret", "loader.ps1: bridge_remote_url",
                    "copy.bat: local_paths.example"]


def test_adr005_update_does_not_say_the_template_exists():
    text = (REPO_ROOT / "docs" / "adr" / "ADR-005-tailscale-magicdns.md").read_text(encoding="utf-8")
    assert "its template says so" not in text
    assert "S144-P-1253" in text
