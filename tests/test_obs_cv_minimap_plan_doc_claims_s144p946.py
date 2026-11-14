"""S144-P-946 - the claims in ``docs/OBS_CV_MINIMAP_PLAN.md`` are pinned against the tree.

The page is a dated plan (2026-07-05) and nothing pinned it. Read against the tree (2026-11-14) its "current state"
and "real gaps" read backwards: OBS frame grab (O1), the default-OFF frame lane (O2), the recorder (part of O3) and
minimap champion identity were all built, ``opencv-python`` is pinned, and it carried line cites that had all moved
(``dashboard/server.py:247-248``, ``dashboard/_state_builder.py:454-480``, ``ADR-011...:43-44`` and three
``history_notes.md`` line numbers, one of which now lands on a blank line).

Pinned here, every value read from the code and never from the page:
  * the page carries no ``file:NNN`` or ``:NNNNN`` line cite;
  * the Status section exists, names this id and this file;
  * every backticked repo path resolves, apart from the one deleted file the page names as deleted;
  * each BUILT claim in the Status is a real symbol, and the claims that something is NOT built hold:
    no ``SetCurrentProgramScene`` request anywhere in product code, no ``summ1_cd`` / ``recall_bar`` / ``self_ult``
    region, ``core/vision_template_match`` imported by no live-loop module;
  * the frame lane is default OFF in the example config and the identity pass is wired in the blob detector;
  * ``opencv-python`` is pinned in ``requirements.in``;
  * the ARAM coach carries ``ally_1_hp`` .. ``ally_4_hp`` in both its tiered and its shadow field lists.
"""
from __future__ import annotations

import ast
import inspect
import json
import re

from core import obs_frame_source, obs_publisher
from tests._repo_walk import REPO_ROOT

_DOC = "docs/OBS_CV_MINIMAP_PLAN.md"
_TEXT = (REPO_ROOT / _DOC).read_text(encoding="utf-8")
_SELF = "tests/test_obs_cv_minimap_plan_doc_claims_s144p946.py"
# Named by the page as deleted (Riot-compliance removal), so it is meant to be absent.
_DELETED_ON_PURPOSE = {"core/summoner_cooldowns.py"}
# Gitignored per-host config; its tracked template is config/coach_settings.example.json (asserted below).
_GITIGNORED = {"config/coach_settings.json"}


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _status() -> str:
    m = re.search(r"^## Status \(.*?\)\n(.*?)^---$", _TEXT, re.S | re.M)
    assert m, "the page has lost its Status section"
    return " ".join(m.group(1).split())


def _product_py() -> list:
    out = []
    for top in ("core", "coaches", "dashboard", "modes", "vision_server", "lcu", "app", "agents"):
        root = REPO_ROOT / top
        if root.is_dir():
            out.extend(p for p in root.rglob("*.py") if "tests" not in p.parts)
    return out


def test_the_page_carries_no_line_cite():
    hits = re.findall(r"[\w/.-]+\.(?:py|md|js|css|mjs|json):\d+", _TEXT)
    assert not hits, f"the page cites file:line (cite by symbol): {hits}"
    # Ports (`:2999`, `:8889`) are 4 digits; a history_notes.md line cite is 5.
    assert not re.findall(r"`:\d{5,}`", _TEXT), "a bare `:NNNNN` history line cite is back"
    assert not re.findall(r"ADR-011:\d+", _TEXT)


def test_the_status_section_names_this_id_and_its_pin():
    heading = re.search(r"^## Status \(.*?\)$", _TEXT, re.M)
    assert heading and "S144-P-946" in heading.group(0)
    assert _SELF in _status()
    assert (REPO_ROOT / _SELF).is_file()


def test_every_backticked_repo_path_resolves():
    paths = set(re.findall(
        r"`((?:core|tools|docs|tests|data|config|coaches|dashboard|modes|vision_server)/[\w./-]+\.(?:py|md|json))`",
        _TEXT))
    assert len(paths) >= 25, f"path extraction went vacuous: {sorted(paths)}"
    missing = sorted(p for p in paths if not (REPO_ROOT / p).is_file() and p not in _DELETED_ON_PURPOSE | _GITIGNORED)
    assert not missing, f"the page names paths that do not exist: {missing}"
    assert (REPO_ROOT / "config/coach_settings.example.json").is_file()
    for gone in _DELETED_ON_PURPOSE:
        assert not (REPO_ROOT / gone).exists(), f"{gone} is back: the page says it was deleted"


def test_o1_and_o2_symbols_the_status_calls_built_exist():
    assert inspect.iscoroutinefunction(obs_publisher.request_response)
    assert inspect.iscoroutinefunction(obs_publisher.grab_source_screenshot)
    assert callable(obs_frame_source.get_obs_frame)
    assert "GetSourceScreenshot" in inspect.getsource(obs_publisher.grab_source_screenshot)
    frame = _read("vision_server/_frame.py")
    assert "def _maybe_obs_frame" in frame and "get_obs_frame" in frame
    assert "get_obs_frame" in _read("core/minimap_blob_detect.py")


def test_the_frame_lane_is_default_off_in_the_example_config():
    cfg = json.loads(_read("config/coach_settings.example.json"))
    obs = cfg["obs"]
    assert obs["frame_source"] is False and obs["enabled"] is False
    assert obs["frame_source_name"] == "Game Capture"
    assert obs["record"]["enabled"] is False
    # "RC does not check the source's type": the frame lane never reads an input kind.
    for rel in ("core/obs_frame_source.py",):
        assert "inputKind" not in _read(rel)
    grab = inspect.getsource(obs_publisher.grab_source_screenshot)
    assert "inputKind" not in grab and "GetInputList" not in grab


def test_the_recorder_owns_start_and_stop_and_sends_no_set_request():
    text = _read("core/obs_recorder.py")
    assert "StartRecord" in text and "StopRecord" in text
    assert not re.search(r'"Set[A-Z]\w+"', text), "the recorder sends a Set* request: the Status sentence is false"
    assert "ADR-016" in text


def test_the_unbuilt_claims_hold():
    texts = [(p, p.read_text(encoding="utf-8", errors="replace")) for p in _product_py()]
    assert len(texts) > 200, "the product walk went vacuous"
    for p, body in texts:
        assert "SetCurrentProgramScene" not in body, f"{p}: scene control is built, fix the Status"
    sendr = [p for p, body in texts if re.search(r'["\']SaveReplayBuffer["\']', body)
             and "request_response" in body]
    assert not sendr, f"a module sends SaveReplayBuffer: {sendr}"
    status = _status()
    assert "`SetCurrentProgramScene` is NOT built" in status
    assert "`summ1_cd` / `recall_bar` / `self_ult` regions are not built" in status
    regions = json.loads(_read("data/vision_regions.json"))
    for key in ("summ1_cd", "summ2_cd", "recall_bar", "self_ult", "q_cd", "w_cd", "e_cd"):
        assert key not in regions, f"data/vision_regions.json carries {key}: the Status says it does not"
    for key in ("ally_1_hp", "ally_4_hp", "ally_ults", "ally_levels"):
        assert key in regions


def test_the_template_matcher_is_reached_only_by_offline_code():
    live = ("core", "coaches", "dashboard", "modes", "vision_server", "app")
    importers = []
    for top in live:
        for p in (REPO_ROOT / top).rglob("*.py"):
            if "tests" in p.parts:
                continue
            body = p.read_text(encoding="utf-8", errors="replace")
            if re.search(r"vision_template_match", body):
                importers.append(p.relative_to(REPO_ROOT).as_posix())
    # Reached only through the atlas precompute chain; no coach, dashboard, mode or vision-server module.
    assert set(importers) <= {"core/vision_atlas_precompute.py", "core/vision_template_match.py",
                              "core/vision_region_atlas.py"}, importers
    assert "core/vision_atlas_precompute.py" in importers


def test_minimap_identity_is_wired_and_opencv_is_pinned():
    blob = _read("core/minimap_blob_detect.py")
    assert "from core.minimap_identity import identify_dots" in blob
    from core import minimap_identity
    assert minimap_identity._MAX_ROSTER == 16
    assert re.search(r"^opencv-python==\S+", _read("requirements.in"), re.M)
    # opencv stays a lazy import inside the module, as the Status says.
    tree = ast.parse(_read("core/minimap_identity.py"))
    top_imports = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    assert not any("cv2" in ast.dump(n) for n in top_imports)


def test_self_cast_log_and_aram_shadow_fields_exist():
    assert "RM-606" in _read("core/self_cast_log.py")
    aram = _read("coaches/aram_coach.py")
    for name in ("_ARAM_TIERED_FIELDS", "_ARAM_SHADOW_FIELDS"):
        m = re.search(name + r"[^=]*=\s*\[(.*?)\n    \]", aram, re.S)
        assert m, name
        for i in range(1, 5):
            assert f'"ally_{i}_hp"' in m.group(1), (name, i)


def test_the_history_entries_the_page_quotes_exist_and_the_struck_row_still_wins():
    hist = _read("docs/history_notes.md")
    for quoted in ("Re-verify the Window-Mode dropdown **in-client**", "Verified `WindowMode=2` (borderless)",
                   "SIDE-NOTE (operator report this session)", "OVERLAY FIX"):
        assert quoted in hist, quoted
        assert quoted in " ".join(_TEXT.split()), quoted
    assert "~~Timer / gold / level / CS / KDA~~ **STRUCK 2026-07-28**" in _TEXT
    assert "STRUCK, see Status" in _TEXT
