"""s197: the two CC graders ask for the mode the page asks for.

tools/gated_g103_cc_pressure.py and tools/gated_g311_cc_blended_chip.py each
keep a copy of champ_select.js `_csvCcMode`. S144-U-908 widened the page's map
(every Rift queue is SR, every Mayhem id is KIWI) while the graders were
written against the old one, so a Ranked Flex champ select would have graded
as a mode mismatch. The page's own function is run here, not read.
"""
from __future__ import annotations

import json
import re
import subprocess

import pytest

from tests._repo_walk import REPO_ROOT
from tools import gated_g103_cc_pressure, gated_g311_cc_blended_chip

_LAST_ID = 7000


def _page_modes() -> list[str]:
    """The page's mode for every queue id from 0 to _LAST_ID."""
    src = (REPO_ROOT / "web/js/panels/champ_select.js").read_text(encoding="utf-8")
    funcs = []
    for name in ("_csvQueueFamily", "_csvCcMode"):
        found = re.search(rf"(?ms)^function {name}\(cs\) \{{.*?^\}}$", src)
        assert found, name
        funcs.append(found.group(0))
    lib = (REPO_ROOT / "web/js/lib").as_uri()
    script = (
        f'import {{ CS_ADAPT_MODE }} from "{lib}/cs_adaptation.js";\n'
        f'import {{ queueIdOf, queueName }} from "{lib}/queue_names.js";\n'
        + "\n".join(funcs)
        + f"\nconst out = []; for (let q = 0; q <= {_LAST_ID}; q++) "
        "out.push(_csvCcMode({ queue_id: q }));\n"
        "console.log(JSON.stringify(out));\n")
    done = subprocess.run(["node", "--input-type=module", "-"], input=script,
                          capture_output=True, text=True, timeout=60, check=False)
    assert done.returncode == 0, done.stderr[-800:]
    return json.loads(done.stdout)


@pytest.mark.parametrize("grader", [gated_g103_cc_pressure, gated_g311_cc_blended_chip],
                         ids=["g103", "g311"])
def test_the_grader_maps_every_queue_as_the_page_does(grader):
    page = _page_modes()
    assert len(page) == _LAST_ID + 1
    assert set(page) == {"ARAM", "KIWI", "ARENA", "SR"}
    wrong = {q: (mode, grader.mode_for_queue(q)) for q, mode in enumerate(page)
             if grader.mode_for_queue(q) != mode}
    assert wrong == {}
    assert grader.mode_for_queue(None) == "ARAM"
