"""Queue-map parity between web/js/lib/cs_adaptation.js and core/queue_modes.py.

Lane 8 true-audit s144t508, finding F1. ``CS_ADAPT_MODE`` turns a champ-select
queue id into the dashboard mode tag main.js fetchAdaptation takes (sr / aram
/ arena). It is a hand-kept JS copy of part of ``core.queue_modes``, and it
had drifted: it carried 13 ids while the Python map resolves 27 queue ids to
those three tags, so a Swiftplay, Clash or current bot-game pick fell back
to "aram" and asked for ARAM adaptation data. The JS map is read here by
importing the real module under node (no regex over JS source), and pinned
both ways against the Python map:

* every JS entry agrees with ``QUEUE_ID_TO_MODE_KEY`` for that id, and
* every Python id resolving to sr / aram / arena is in the JS map, except
  the rotating-mode queues listed in ``ROTATING_UNMAPPED``. Those resolve to
  "sr" for the pre-game mode_key flip, but in game they route to MODE_BRAWL
  by gameMode string, so neither sr nor aram adaptation data is theirs; the
  JS map leaves them to the documented fallback on purpose, and this test
  pins that so mapping one is a deliberate act.

Asserts, never skips, when node is absent: a parity gate that excuses itself
reports green over nothing.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from core.queue_modes import QUEUE_ID_TO_MODE_KEY

ROOT = Path(__file__).resolve().parent.parent
MODULE = ROOT / "web" / "js" / "lib" / "cs_adaptation.js"
ADAPT_TAGS = {"sr", "aram", "arena"}
ROTATING_UNMAPPED = {900, 1020, 1400, 1900}


def _js_map() -> dict[int, str]:
    node = shutil.which("node")
    assert node, "node is not on PATH; the CS_ADAPT_MODE parity would run nowhere"
    assert MODULE.is_file(), MODULE
    script = (
        f"const m = await import({json.dumps(MODULE.as_uri())});"
        "process.stdout.write(JSON.stringify(m.CS_ADAPT_MODE));"
    )
    out = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=60, cwd=str(ROOT), check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert out.returncode == 0, out.stderr[-1500:]
    raw = json.loads(out.stdout)
    assert isinstance(raw, dict) and raw, raw
    return {int(k): v for k, v in raw.items()}


def test_every_js_entry_agrees_with_the_core_queue_map():
    js = _js_map()
    for qid, tag in sorted(js.items()):
        assert tag in ADAPT_TAGS, (qid, tag)
        assert QUEUE_ID_TO_MODE_KEY.get(qid) == tag, (qid, tag, QUEUE_ID_TO_MODE_KEY.get(qid))


def test_every_core_sr_aram_arena_queue_is_mapped_except_the_rotating_modes():
    js = _js_map()
    want = {q for q, t in QUEUE_ID_TO_MODE_KEY.items() if t in ADAPT_TAGS}
    # The exemption set must name real core sr ids, or it silently exempts nothing.
    assert ROTATING_UNMAPPED <= want, ROTATING_UNMAPPED - want
    assert all(QUEUE_ID_TO_MODE_KEY[q] == "sr" for q in ROTATING_UNMAPPED)
    missing = sorted(want - ROTATING_UNMAPPED - set(js))
    assert missing == [], f"core sr/aram/arena queue ids absent from CS_ADAPT_MODE: {missing}"
    leaked = sorted(ROTATING_UNMAPPED & set(js))
    assert leaked == [], f"rotating-mode queues mapped without updating this test: {leaked}"
