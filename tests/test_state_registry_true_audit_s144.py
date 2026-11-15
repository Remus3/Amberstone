# arch: s144 true-audit - web/js/lib/state.js shared state + view registry hardening | section=web | frozen=no
"""True-audit (s144 lane 8) of web/js/lib/state.js, the dashboard's shared
mutable state and view-routing registry (imported by main.js and five
panels).

The module has no DOM dependency, so node imports it directly. Each class
pins one finding (S144-T-1971..1974):

- state.latest is keyed by the SSE envelope's own `mode` string
  (main.js onState: `state.latest[env.mode] = p`), and it and state.spellCds
  were plain objects. A "__proto__" mode re-prototyped the cache onto the
  payload, so every absent slot (lcu, liveclient, coach, mode_key) read the
  payload's field through inheritance - isLiveGame(state.latest) then
  judged a live game from fields nobody wrote - and an Object.prototype key
  read as a cached slot.
- VIEW_IDS is the only gate applyView and _viewFromHash check a view id
  against, and it was a plain mutable array: any importer could push an id
  and register a mountless view at runtime, past the RM-340 static guard.
- VIEW_LABELS and CADENCE were mutable and inherited Object.prototype:
  VIEW_LABELS["constructor"] is the Object function, so
  `(VIEW_LABELS[id] || id).toUpperCase()` threw, and a CADENCE row could be
  rewritten under the 500 ms staleness sweep.
- The _VIEW.gameStarted comment named a "game-start" value no code assigns
  (main.js maps phase GameStart to "in-progress").
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
MODULE = REPO / "web" / "js" / "lib" / "state.js"
MAIN_JS = REPO / "web" / "js" / "main.js"

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _run(script: str) -> dict:
    node = shutil.which("node")
    if not node:  # pragma: no cover - node is present on Legion
        pytest.skip("node not on PATH")
    full = ("import * as M from '__URI__';\nconst out = (o) => console.log(JSON.stringify(o));\n" + script).replace(
        "__URI__", MODULE.resolve().as_uri()
    )
    res = subprocess.run(
        [node, "--input-type=module", "-e", full],
        capture_output=True,
        text=True,
        cwd=str(REPO),
        timeout=30,
        check=False,
        creationflags=_NO_WINDOW,
    )
    assert res.returncode == 0, f"node failed: {res.stderr.strip()}"
    return json.loads(res.stdout.strip().splitlines()[-1])


# -- characterization: the documented shape stays --------------------------


class TestCharacterization:
    def test_state_seed_values(self):
        got = _run(
            "const s = M.state;"
            "out({mode: s.mode, frames: s.frames, logCount: s.logCount,"
            " lastTouch: s.lastTouch, lastSseTs: s.lastSseTs,"
            " lastStateMode: s.lastStateMode, lastStateModeTs: s.lastStateModeTs,"
            " latestKeys: Object.keys(s.latest), cdKeys: Object.keys(s.spellCds)});"
        )
        assert got == {
            "mode": "client",
            "frames": 0,
            "logCount": 0,
            "lastTouch": {"right_now": 0, "item_build": 0},
            "lastSseTs": 0,
            "lastStateMode": "",
            "lastStateModeTs": 0,
            "latestKeys": [],
            "cdKeys": [],
        }

    def test_panels_still_mutate_state_and_view(self):
        # The header contract: panels mutate properties, never the binding.
        got = _run(
            "M.state.mode = 'sr'; M.state.frames += 2;"
            " M.state.lastTouch.right_now = 5;"
            " M.state.latest.sr = {a: 1}; M.state.latest.lcu = {phase: 'Lobby'};"
            " M.state.spellCds['Lux|Flash'] = {remaining: 3, anchor: 1};"
            " M._VIEW.current = 'home'; M._VIEW.manual = 'session';"
            " M._VIEW.gameStarted = 'in-progress'; M._VIEW.bannerDismissed = 'lobby';"
            "out({mode: M.state.mode, frames: M.state.frames,"
            " rn: M.state.lastTouch.right_now, sr: M.state.latest.sr,"
            " lcu: M.state.latest.lcu, cd: M.state.spellCds['Lux|Flash'],"
            " view: M._VIEW, json: JSON.parse(JSON.stringify(M.state.latest)),"
            " vals: Object.values(M.state.latest).length});"
        )
        assert got["mode"] == "sr" and got["frames"] == 2 and got["rn"] == 5
        assert got["sr"] == {"a": 1} and got["lcu"] == {"phase": "Lobby"}
        assert got["cd"] == {"remaining": 3, "anchor": 1}
        assert got["view"] == {
            "current": "home",
            "manual": "session",
            "bannerDismissed": "lobby",
            "gameStarted": "in-progress",
        }
        assert got["json"] == {"sr": {"a": 1}, "lcu": {"phase": "Lobby"}}
        assert got["vals"] == 2

    def test_registry_values(self):
        got = _run(
            "out({ids: M.VIEW_IDS, labels: Object.fromEntries(Object.entries(M.VIEW_LABELS)),"
            " cad: JSON.parse(JSON.stringify(M.CADENCE)),"
            " isArr: Array.isArray(M.VIEW_IDS), inc: M.VIEW_IDS.includes('home')});"
        )
        assert got["ids"] == [
            "home",
            "lobby",
            "champ-select",
            "active-match",
            "last-match",
            "session",
            "history",
            "historical-pgr",
            "replay",
            "user-builds",
            "build-insights",
            "settings",
        ]
        assert sorted(got["labels"]) == sorted(got["ids"])
        assert got["labels"]["last-match"] == "Post Game Review"
        assert got["cad"] == {
            "right_now": {"stale": 4, "severe": 12},
            "item_build": {"stale": 90, "severe": 300},
        }
        assert got["isArr"] is True and got["inc"] is True


# -- S144-T-1971: the per-key caches carry no prototype --------------------


class TestCachesHaveNoPrototype:
    def test_proto_mode_key_does_not_reprototype_latest(self):
        # main.js onState: state.latest[env.mode] = p, env.mode straight
        # off JSON.parse(evt.data).
        got = _run(
            'const env = JSON.parse(\'{"type":"state","mode":"__proto__",'
            '"payload":{"lcu":{"phase":"InProgress"},"mode_key":"sr",'
            '"liveclient":{"x":1}}}\');'
            "M.state.latest[env.mode] = env.payload;"
            "out({lcu: M.state.latest.lcu === undefined,"
            " mk: M.state.latest.mode_key === undefined,"
            " lc: M.state.latest.liveclient === undefined,"
            " protoNull: Object.getPrototypeOf(M.state.latest) === null});"
        )
        assert got == {"lcu": True, "mk": True, "lc": True, "protoNull": True}

    def test_inherited_keys_are_not_cache_slots(self):
        got = _run(
            "Object.prototype.lcu = {phase: 'InProgress'};"
            "Object.prototype['Lux|Flash'] = {remaining: 99, anchor: 0};"
            "const r = {lcu: M.state.latest.lcu, ctor: typeof M.state.latest.constructor,"
            " cd: M.state.spellCds['Lux|Flash'],"
            " cdProto: Object.getPrototypeOf(M.state.spellCds) === null};"
            "delete Object.prototype.lcu; delete Object.prototype['Lux|Flash'];"
            "out({lcu: r.lcu === undefined, ctor: r.ctor, cd: r.cd === undefined,"
            " cdProto: r.cdProto});"
        )
        assert got == {"lcu": True, "ctor": "undefined", "cd": True, "cdProto": True}


# -- S144-T-1972: VIEW_IDS is immutable -----------------------------------


class TestViewIdsFrozen:
    def test_push_and_index_write_throw(self):
        got = _run(
            "const tries = [() => M.VIEW_IDS.push('dev'), () => { M.VIEW_IDS[0] = 'x'; },"
            " () => M.VIEW_IDS.splice(0, 1), () => { M.VIEW_IDS.length = 0; }];"
            "const threw = tries.map((f) => { try { f(); return false; }"
            " catch (e) { return e instanceof TypeError; } });"
            "out({threw, frozen: Object.isFrozen(M.VIEW_IDS), n: M.VIEW_IDS.length,"
            " dev: M.VIEW_IDS.includes('dev')});"
        )
        assert got == {"threw": [True, True, True, True], "frozen": True, "n": 12, "dev": False}


# -- S144-T-1973: VIEW_LABELS / CADENCE are frozen and prototype-free -----


class TestLookupTablesFrozen:
    def test_label_lookup_of_inherited_name_falls_back(self):
        # main.js _viewUpdateTitleLabel / the banner text.
        got = _run(
            "const lab = (id) => { try { return (M.VIEW_LABELS[id] || id).toUpperCase(); }"
            " catch (e) { return 'THREW ' + e.name; } };"
            "out({c: lab('constructor'), t: lab('toString'), h: lab('home'),"
            " p: lab('__proto__')});"
        )
        assert got == {"c": "CONSTRUCTOR", "t": "TOSTRING", "h": "HOME", "p": "__PROTO__"}

    def test_labels_and_cadence_refuse_writes(self):
        got = _run(
            "const t = (f) => { try { f(); return false; }"
            " catch (e) { return e instanceof TypeError; } };"
            "out({lab: t(() => { M.VIEW_LABELS.home = 'X'; }),"
            " labAdd: t(() => { M.VIEW_LABELS.dev = 'Dev'; }),"
            " row: t(() => { M.CADENCE.right_now.stale = 0; }),"
            " rowAdd: t(() => { M.CADENCE.minimap = {stale: 1, severe: 2}; }),"
            " home: M.VIEW_LABELS.home, rn: M.CADENCE.right_now.stale,"
            " cadInh: M.CADENCE.toString === undefined,"
            " labInh: M.VIEW_LABELS.constructor === undefined});"
        )
        assert got == {
            "lab": True,
            "labAdd": True,
            "row": True,
            "rowAdd": True,
            "home": "Home",
            "rn": 4,
            "cadInh": True,
            "labInh": True,
        }


# -- S144-T-1974: the gameStarted comment names only assigned values -------


class TestGameStartedComment:
    def test_comment_values_match_main_js_writes(self):
        src = MODULE.read_text(encoding="utf-8")
        m = re.search(r"``gameStarted``[^\n]*\n[^\n]*\(([^)]*)\)", src)
        assert m, "gameStarted value list not found in the _VIEW comment"
        documented = {v.strip() for v in m.group(1).split("|")}
        written = set(re.findall(r"_VIEW\.gameStarted\s*=\s*\"([^\"]+)\"", MAIN_JS.read_text(encoding="utf-8")))
        assert written, "no _VIEW.gameStarted writes found in main.js"
        assert documented == written | {"null"}
