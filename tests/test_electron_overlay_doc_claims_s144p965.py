"""S144-P-965 - the claims in ``docs/ELECTRON_OVERLAY.md`` are pinned against the tree.

The page's section 5 measured notes and its hotkey paragraph cited ``main.js`` and ``overlay_state.js`` by
line (``main.js:982``, ``main.js:994`` / ``:1011``, ``main.js:1234``, ``overlay_state.js:87`` / ``:111`` /
``:293`` / ``:503`` / ``:50``) and ``web/js/main.js:128`` for the WebSocket host. Read against the tree
(2026-11-14) every one had moved (the WebSocket host line is ``WS_HOST`` at a different line, and
``overlay_state.js`` / ``main.js`` have each grown by hundreds of lines). The hotkey paragraph also said
``tools/hotkey_listener.py`` owns the in-game chords through ``RegisterHotKey``; the listener's own header
says it USED RegisterHotKey and replaced it with a ``WH_KEYBOARD_LL`` hook because RegisterHotKey
accelerators are swallowed while League holds focus.

Pinned here, every value read from the code and never from the page:
  * the page carries no ``file:NNN`` line cite;
  * the Status check names this id and this file;
  * every backticked repo path resolves;
  * each symbol the page names exists in the file it is named in, and the defaults it states
    (``keepCompanion`` false, ``clickThrough`` true, the ``Ctrl+Shift+O`` content toggle) are the code's;
  * the hotkey paragraph names ``WH_KEYBOARD_LL`` and no longer credits ``RegisterHotKey`` as the mechanism.
"""
from __future__ import annotations

import re

from tests._repo_walk import REPO_ROOT

_DOC = "docs/ELECTRON_OVERLAY.md"
_TEXT = (REPO_ROOT / _DOC).read_text(encoding="utf-8")
_SELF = "tests/test_electron_overlay_doc_claims_s144p965.py"


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _status() -> str:
    m = re.search(r"^Status check \(S144-P-965.*?\n\n", _TEXT, re.S | re.M)
    assert m, "the page has lost its Status check paragraph"
    return " ".join(m.group(0).split())


def test_the_page_carries_no_line_cite():
    hits = re.findall(r"[\w/.-]+\.(?:py|md|js|css|mjs|json|html):\d+", _TEXT)
    assert not hits, f"the page cites file:line (cite by symbol): {hits}"


def test_the_status_check_names_this_id_and_its_pin():
    assert "S144-P-965" in _status()
    assert _SELF in _status()
    assert (REPO_ROOT / _SELF).is_file()
    assert _TEXT.startswith("# Electron Shell + In-Game Overlay - Architecture")


def test_every_backticked_repo_path_resolves():
    paths = set(re.findall(
        r"`((?:core|tools|docs|tests|data|dashboard|web|rc-shell)/[\w./-]+\.(?:py|md|js|css|html|ps1))`", _TEXT))
    assert len(paths) >= 9, f"path extraction went vacuous: {sorted(paths)}"
    missing = sorted(p for p in paths if not (REPO_ROOT / p).is_file())
    assert not missing, f"the page names paths that do not exist: {missing}"
    assert (REPO_ROOT / "web/data/ui_mock").is_dir(), "the page names the web/data/ui_mock fixtures"


def test_the_symbols_the_page_names_exist_where_it_names_them():
    state = _read("rc-shell/src/overlay_state.js")
    main = _read("rc-shell/src/main.js")
    toggle = _read("rc-shell/src/overlay_toggle.js")
    for sym in ("surfaceForMode", "liveGameFromState", "windowActionsWithPolicy", "OVERLAY_DEFAULTS",
                "OVERLAY_SETTINGS_DEFAULTS", "GAME_MODES"):
        assert re.search(rf"\b{sym}\b", state), f"overlay_state.js lost {sym}"
        assert sym in _TEXT, f"the page stopped naming {sym}"
    for sym in ("applySurface", "startActiveToggleWatch", "startPanelCycleWatch"):
        assert re.search(rf"function {sym}\(", main), f"main.js lost {sym}"
        assert sym in _TEXT, f"the page stopped naming {sym}"
    for sym in ("acceptsToggleInput", "applyContentToggle", "TOGGLE_DEFAULTS"):
        assert re.search(rf"\b{sym}\b", toggle), f"overlay_toggle.js lost {sym}"
        assert sym in _TEXT, f"the page stopped naming {sym}"
    assert re.search(r"^_HOTKEYS = \(", _read("tools/hotkey_listener.py"), re.M)
    assert re.search(r"\bWS_HOST\b", _read("web/js/main.js")) and "WS_HOST" in _TEXT
    assert 'name="viewport" content="width=1920' in _read("web/index.html")


def test_the_defaults_the_page_states_are_the_codes():
    state = _read("rc-shell/src/overlay_state.js")
    assert re.search(r"^\s*keepCompanion: false,", state, re.M), "the keepCompanion default moved"
    assert re.search(r"^\s*clickThrough: true,", state, re.M), "the clickThrough default moved"
    assert re.search(r'hotkeyReset: "Alt\+Shift\+R"', state)
    assert re.search(r'hotkeyToggle: "Alt\+Shift\+O"', state)
    assert re.search(r'hotkey: "Ctrl\+Shift\+O"', _read("rc-shell/src/overlay_toggle.js"))
    assert "default FALSE" in _TEXT and "`Alt+Shift+R`" in _TEXT and "`Ctrl+Shift+O`" in _TEXT


def test_the_state_file_and_origin_precedence_the_status_states_are_the_codes():
    main = _read("rc-shell/src/main.js")
    assert 'path.join(app.getPath("userData"), "rc-shell-state.json")' in main
    config = _read("rc-shell/src/config.js")
    assert re.search(r"env RC_ORIGIN\s*>\s*host-served origin\s*>\s*saved", config), "origin precedence moved"
    status = _status()
    assert "rc-shell-state.json" in status and "RC_ORIGIN" in status


def test_the_in_game_chord_owner_is_the_low_level_hook_not_register_hotkey():
    listener = _read("tools/hotkey_listener.py")
    assert "WH_KEYBOARD_LL" in listener
    # The listener's header says RegisterHotKey was the old mechanism and was swallowed in game.
    assert re.search(r"this used RegisterHotKey", listener)
    assert "WH_KEYBOARD_LL" in _TEXT
    assert "tools/hotkey_listener.py (RegisterHotKey)" not in _TEXT
    assert "`tools/hotkey_listener.py` (RegisterHotKey)" not in _TEXT
    assert not re.search(r"hotkey_listener\.py`?\s*\(RegisterHotKey\)", _TEXT)
