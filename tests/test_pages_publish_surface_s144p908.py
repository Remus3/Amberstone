"""S144-P-908 - the GitHub Pages publish surface is pinned: exactly ``atlas.html`` and ``riot.txt`` are staged.

Since the 2026-10-25 cutover to the Actions Pages source (``.github/workflows/pages.yml``) the site contains ONLY what
the ``Stage the published set`` step copies into ``_site/``. That step copied ``atlas.html`` alone, but two things are
served from the site root: the codebase atlas (README badge and links) and ``riot.txt``, the Riot developer-portal
domain-verification file (the hand-off says "NEVER delete riot.txt from origin ... served at <site>/riot.txt").
Measured 2026-11-14 with one read-only GET: the site answered 200 for ``atlas.html`` and 404 for ``riot.txt``, because
the legacy branch build served every tracked root file and the Actions artifact does not. No test read ``pages.yml``'s
staging step (``grep -rn 'pages\\.yml' tests`` found only the supply-chain and checkout ratchets, which never look at what is
copied), so the loss was invisible.

What this pins:

- ``_PUBLISHED`` (``atlas.html``, ``riot.txt``) are tracked root files, and ``riot.txt`` is the 37-byte one-line file
  whose sha256 head and tail the hand-off recorded (the body is a product id and is not repeated here);
- the staging step runs only ``mkdir -p _site``, ``cp <file> _site/<file>`` for exactly the published files and
  ``touch _site/.nojekyll`` - no ``cp -r``, no glob, no directory copy, so enabling the site never re-scopes the tree
  (memory ``reference_enabling_pages_republishes_the_whole_tree``);
- the artifact uploaded is ``_site`` and never ``.``;
- the push trigger's ``paths`` list is the published files plus the workflow itself, so a change to a served file
  redeploys it;
- a root ``.nojekyll`` is tracked and empty (it keeps the legacy build, if the setting is ever flipped back, from
  rendering the tree with Jekyll);
- every ``github.io`` URL in the README ends in a published file name.

Known blind spots: the live site is not read by the test (a lane cannot gate on the network); a step added under another
name that copies into ``_site`` is caught only by the single-copy-step check below, which requires exactly one step to
mention ``_site/``. ``test_scanners_are_live`` proves the scanner reports a bad probe, since an empty scan would pass
for any reason.
"""
from __future__ import annotations

import hashlib
import re
import subprocess

import yaml

from tests._repo_walk import REPO_ROOT

_WORKFLOW = ".github/workflows/pages.yml"
_PUBLISHED = ("atlas.html", "riot.txt")
_STAGE_STEP = "Stage the published set"
_RIOT_SHA_HEAD, _RIOT_SHA_TAIL, _RIOT_SIZE = "a2c52fbb", "2218", 37
_SITE_URL = re.compile(r"https://[A-Za-z0-9.-]+\.github\.io/[^\s)>\"`]*")
_CP = re.compile(r"cp (?P<src>[\w.]+) _site/(?P<dst>[\w.]+)")


def _tracked() -> set[str]:
    out = subprocess.run(
        ["git", "ls-files"], cwd=REPO_ROOT, capture_output=True, text=True, check=True
    ).stdout
    return set(out.splitlines())


def _doc() -> dict:
    return yaml.safe_load((REPO_ROOT / _WORKFLOW).read_text(encoding="utf-8"))


def scan_stage(run: str) -> tuple[list[tuple[str, str]], list[str]]:
    """Return (copies as (src, dst) pairs, lines that are not mkdir / cp / touch of the allowed shape)."""
    copies: list[tuple[str, str]] = []
    bad: list[str] = []
    for raw in run.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = _CP.fullmatch(line)
        if m:
            copies.append((m.group("src"), m.group("dst")))
        elif line not in ("mkdir -p _site", "touch _site/.nojekyll"):
            bad.append(line)
    return copies, bad


def _stage_run() -> str:
    steps = [s for s in _doc()["jobs"]["build"]["steps"] if s.get("name") == _STAGE_STEP]
    assert len(steps) == 1, f"expected exactly one step named {_STAGE_STEP!r}, found {len(steps)}"
    return steps[0]["run"]


def test_published_files_are_tracked_root_files():
    tracked = _tracked()
    for name in _PUBLISHED:
        assert name in tracked, f"{name} is staged for Pages but is not a tracked root file"


def test_riot_txt_is_the_recorded_verification_file():
    body = (REPO_ROOT / "riot.txt").read_bytes()
    digest = hashlib.sha256(body).hexdigest()
    assert len(body) == _RIOT_SIZE and body.endswith(b"\n") and body.count(b"\n") == 1
    assert digest.startswith(_RIOT_SHA_HEAD) and digest.endswith(_RIOT_SHA_TAIL), (
        "riot.txt changed: the Riot developer portal verifies the served bytes, so a change needs the portal re-checked"
    )


def test_stage_step_copies_exactly_the_published_files():
    copies, bad = scan_stage(_stage_run())
    assert not bad, f"staging step runs commands outside the pinned shapes: {bad}"
    assert sorted(copies) == sorted((n, n) for n in _PUBLISHED), copies
    assert "touch _site/.nojekyll" in _stage_run()


def test_only_one_step_writes_into_the_site_dir():
    mentioning = [s.get("name") for s in _doc()["jobs"]["build"]["steps"] if "_site/" in str(s.get("run", ""))]
    assert mentioning == [_STAGE_STEP], mentioning


def test_the_uploaded_artifact_is_the_staged_dir_only():
    uploads = [
        s for s in _doc()["jobs"]["build"]["steps"] if str(s.get("uses", "")).startswith("actions/upload-pages-artifact@")
    ]
    assert len(uploads) == 1 and uploads[0]["with"]["path"] == "_site", uploads


def test_push_trigger_paths_are_the_published_files_and_the_workflow():
    doc = _doc()
    on = doc.get(True, doc.get("on"))
    assert on["push"]["branches"] == ["main"]
    assert sorted(on["push"]["paths"]) == sorted([*_PUBLISHED, _WORKFLOW]), on["push"]["paths"]


def test_root_nojekyll_is_tracked_and_empty():
    assert ".nojekyll" in _tracked()
    assert (REPO_ROOT / ".nojekyll").stat().st_size == 0


def test_readme_site_urls_end_in_a_published_file():
    urls = _SITE_URL.findall((REPO_ROOT / "README.md").read_text(encoding="utf-8"))
    assert urls, "README carries no github.io link (the scan found nothing, so it proves nothing)"
    for url in urls:
        assert url.rsplit("/", 1)[-1] in _PUBLISHED, f"README links an unpublished page: {url}"


def test_scanners_are_live():
    good = "mkdir -p _site\ncp atlas.html _site/atlas.html\ncp riot.txt _site/riot.txt\ntouch _site/.nojekyll\n"
    copies, bad = scan_stage(good)
    assert copies == [("atlas.html", "atlas.html"), ("riot.txt", "riot.txt")] and not bad
    # Each bad probe must be reported, never silently accepted.
    for probe in ("cp -r docs _site/docs", "cp *.html _site/", "rsync -a . _site/", "cp docs/x.md _site/x.md"):
        _copies, found = scan_stage(good + probe + "\n")
        assert found == [probe], (probe, found)
    assert scan_stage("# only a comment\n") == ([], [])
    assert _SITE_URL.findall("see https://example.github.io/Repo/atlas.html and nothing else") == [
        "https://example.github.io/Repo/atlas.html"
    ]
