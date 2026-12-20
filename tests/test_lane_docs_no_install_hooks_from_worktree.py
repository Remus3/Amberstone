"""No lane doc may tell a worktree lane to run `scripts/install_hooks.py`.

WHY: `scripts/install_hooks.py` runs `git config core.hooksPath .githooks`
(`scripts/install_hooks.py`, `main`). Worktrees share `.git/config`, so a lane
that runs it rewrites the hooks path for EVERY checkout, the main tree
included. Five lane docs already forbid it (1b); `tools/headless-uiux.md` told
the lane to run it first. This guard keeps the instruction from returning.

RULE: in every `tools/headless-*.md` a block (bullet, numbered item or paragraph) that names `install_hooks.py`
must also carry a prohibition (do not / never / not from).
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LANE_DOCS = sorted((ROOT / "tools").glob("headless-*.md"))
_PROHIBIT = re.compile(r"\b(do not|don't|never|must not|not run)\b", re.IGNORECASE)
_MIN_LANE_DOCS = 8  # measured 8 at s202; an empty enumeration must not pass


_BLOCK_START = re.compile(r"^(\s*[-*] |\s*\d+\. |\*\*|#)")


def _paragraphs(text):
    """Blocks (bullet / numbered item / paragraph) that name the script."""
    blocks, cur = [], []
    for line in text.split("\n"):
        if not line.strip() or _BLOCK_START.match(line):
            if cur:
                blocks.append("\n".join(cur))
            cur = [line] if line.strip() else []
        else:
            cur.append(line)
    if cur:
        blocks.append("\n".join(cur))
    return [b for b in blocks if "install_hooks.py" in b]


def test_the_enumeration_is_not_empty():
    assert len(LANE_DOCS) >= _MIN_LANE_DOCS


def test_no_lane_doc_tells_a_worktree_to_run_install_hooks():
    bad = []
    for doc in LANE_DOCS:
        text = doc.read_text(encoding="utf-8")
        for para in _paragraphs(text):
            if not _PROHIBIT.search(para):
                bad.append(f"{doc.name}: {para.strip()[:90]!r}")
    assert not bad, "lane doc runs install_hooks.py from a worktree: " + "; ".join(bad)


def test_the_uiux_lane_forbids_it_like_the_others():
    text = (ROOT / "tools" / "headless-uiux.md").read_text(encoding="utf-8")
    assert "install_hooks.py" in text
    assert re.search(r"Do NOT run `scripts/install_hooks\.py`", text)
