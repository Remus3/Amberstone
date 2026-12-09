"""s185 C29b - every Riot-ID-shaped token on a public surface is fictional.

The site (site/**/*.html), README.md, atlas.html (its embedded snapshots are
captured from data/demo/) and the demo data itself (data/demo/*.json) are all
public. A real player's Riot ID must never appear on any of them, so every
``Name#TAG`` token found there must be in the fictional allow-list that
data/demo/README.md publishes.

The scan is deliberately conservative: a game name may hold spaces, so only
the last word before ``#`` is taken. A real ``Some One#EUW1`` is read as
``One#EUW1``, which is not on the list and fails. CSS colours, URL fragments
and numeric entities are not Riot IDs and are excluded by shape: the name must
start with a letter that does not follow a word character, ``.``, ``/``,
``#``, ``&``, ``%`` or ``-``.

No real Riot ID is written in this file. ASCII only.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DEMO_README = ROOT / "data" / "demo" / "README.md"

FICTIONAL = frozenset({"Lantern#AMB1", "Demo#AMB1", "Hearth#0001", "Pebble#DEMO"})

# Game name: a letter (any script), then up to 15 word characters. Tag: 3-5
# letters or digits (Riot's tag-line shape).
RIOT_ID = re.compile(r"(?<![\w.#/&%\\-])([^\W\d_]\w{1,15})#([^\W_]{3,5})(?!\w)")


def _surfaces(root: Path) -> list[Path]:
    files = sorted((root / "site").rglob("*.html"))
    files += [root / "README.md", root / "atlas.html"]
    files += sorted((root / "data" / "demo").glob("*.json"))
    return files


def _ids(root: Path) -> dict[str, set[str]]:
    """{relative path: set of Riot-ID-shaped tokens} over the public surfaces."""
    found: dict[str, set[str]] = {}
    for path in _surfaces(root):
        text = path.read_text(encoding="utf-8")
        hits = {m.group(0) for m in RIOT_ID.finditer(text)}
        if hits:
            found[path.relative_to(root).as_posix()] = hits
    return found


def _unknown(root: Path) -> dict[str, list[str]]:
    return {rel: sorted(ids - FICTIONAL) for rel, ids in _ids(root).items() if ids - FICTIONAL}


def test_allow_list_matches_the_published_fictional_set():
    text = DEMO_README.read_text(encoding="utf-8")
    start = text.index("The only player names allowed")
    published = set(re.findall(r"^\s*-\s+`([^`]+#[^`]+)`\s*$", text[start:], re.M))
    assert published == FICTIONAL, sorted(published ^ FICTIONAL)


def test_every_surface_exists_and_the_scan_is_not_vacuous():
    files = _surfaces(ROOT)
    assert all(f.is_file() for f in files), [f for f in files if not f.is_file()]
    assert sum(f.suffix == ".html" for f in files) >= 9, files
    assert any(f.suffix == ".json" for f in files), files
    found = _ids(ROOT)
    # Positive control: the demo data names its fictional player.
    assert any(rel.startswith("data/demo/") for rel in found), found


def test_every_riot_id_on_a_public_surface_is_fictional():
    assert not _unknown(ROOT), _unknown(ROOT)


def _copy_tree(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    shutil.copytree(ROOT / "site", root / "site")
    (root / "data" / "demo").mkdir(parents=True)
    for f in (ROOT / "data" / "demo").glob("*.json"):
        shutil.copy2(f, root / "data" / "demo" / f.name)
    for name in ("README.md", "atlas.html"):
        shutil.copy2(ROOT / name, root / name)
    return root


@pytest.mark.parametrize(
    ("target", "snippet", "expect"),
    [
        ("site/index.html", "<p>Played with Someone#EUW1 last night.</p>", "Someone#EUW1"),
        ("README.md", "\nThanks to Someone#EUW1.\n", "Someone#EUW1"),
        ("atlas.html", "<p>Someone#EUW1</p>", "Someone#EUW1"),
        ("site/features.html", "<p>Duo: Some One#EUW1</p>", "One#EUW1"),
    ],
)
def test_mutation_unknown_riot_id_is_flagged(tmp_path, target, snippet, expect):
    root = _copy_tree(tmp_path)
    page = root / target
    page.write_text(page.read_text(encoding="utf-8") + snippet, encoding="utf-8", newline="\n")
    assert expect in _unknown(root).get(target, []), _unknown(root)


def test_mutation_unknown_riot_id_in_demo_json_is_flagged(tmp_path):
    root = _copy_tree(tmp_path)
    demo = root / "data" / "demo" / "amberstone_app_demo.json"
    raw = demo.read_text(encoding="utf-8")
    assert raw.count("Lantern#AMB1") >= 1
    demo.write_text(raw.replace("Lantern#AMB1", "Someone#EUW1", 1), encoding="utf-8", newline="\n")
    assert _unknown(root) == {"data/demo/amberstone_app_demo.json": ["Someone#EUW1"]}


@pytest.mark.parametrize(
    "text",
    [
        "color:#ffd27a;background:#fff",
        '<a href="index.html#faq">FAQ</a>',
        '<a href="#top">top</a>',
        "&#215; close",
        "https://github.com/x/y#readme",
        "50%#abc",
    ],
)
def test_negative_controls_are_not_riot_ids(text):
    assert not RIOT_ID.search(text), RIOT_ID.search(text)
