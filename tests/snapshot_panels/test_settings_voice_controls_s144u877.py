"""
tests/snapshot_panels/test_settings_voice_controls_s144u877.py
S144-U-877 (s144 uiux): the Settings view's Voice group drives the same voice
the footer VOICE toggle and picker drive.

Measured at lane/uiux f63ddd3d22 (headless Chromium, ?ui_mock=1#settings):
- `#set-voice-name` (web/index.html, "Voice picker") was an EMPTY select. No
  script in web/ ever filled it; main.js setupVoiceToggle filled only the
  footer `#voice-picker`. Queue section B "Settings: voice picker empty option
  list", LEDGER 913 SHOULD-FIX "dead set-voice-name select".
- `#set-voice-on` ("Voice TTS for Right Now headline") was wired by dev.js
  `cb("set-voice-on", "rc-voice-on")` to the localStorage key only. Voice
  starts OFF on every load (operator 2026-07-11, main.js never reads the key
  back), so ticking it did nothing, and after a footer toggle-on and a reload
  it showed ticked while voice was off.

Now main.js setupVoiceToggle owns both Settings controls: the Settings picker
carries the footer picker's options and selection (a pick in either moves
both and is saved), and the Settings box shows the live on / off state and
toggles it as the footer button does. Where the browser has no speech, both
Settings controls are disabled, as the footer button is.

speechSynthesis is replaced by a stub in each page so the voice list and the
spoken lines are fixed; SpeechSynthesisUtterance stays the browser's own.
"""
import json

from tests.snapshot_panels.conftest import _WS_STUB

_VOICES = [
    {"name": "Voice B", "lang": "fr-FR", "default": False},
    {"name": "Voice A", "lang": "en-US", "default": True},
]


def _speech_stub(voices) -> str:
    if voices is None:
        return (
            "Object.defineProperty(window, 'speechSynthesis',"
            " {configurable: true, get: () => undefined});"
        )
    return (
        "(() => {"
        f" window.__voices = {json.dumps(voices)};"
        " window.__spoken = [];"
        " const synth = {"
        "  getVoices: () => window.__voices.slice(),"
        "  speak: (u) => window.__spoken.push(u.text),"
        "  cancel: () => {},"
        "  onvoiceschanged: null,"
        " };"
        " Object.defineProperty(window, 'speechSynthesis',"
        "  {configurable: true, get: () => synth});"
        "})();"
    )


def _open(pw_browser, mock_server, voices=_VOICES, stored=None, view="settings"):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_speech_stub(voices))
    if stored:
        page.add_init_script(
            "(() => { const s = " + json.dumps(stored) + ";"
            " for (const k in s) { try { localStorage.setItem(k, s[k]); }"
            " catch (_) {} } })();"
        )
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(
        mock_server.url + "/?ui_mock=1#" + view,
        wait_until="domcontentloaded",
        timeout=15_000,
    )
    if view != "settings":
        # Settings opened later, after the voice code has run: the way a
        # user reaches it, and the order the Settings wiring runs in then.
        page.wait_for_function(
            f"document.body.dataset.view === {view!r}", timeout=10_000)
        page.wait_for_timeout(500)
        page.evaluate("location.hash = '#settings'")
    page.wait_for_function(
        "document.body.dataset.view === 'settings' && window.__settingsWired"
        " && document.querySelector('#view-settings .settings-card') !== null",
        timeout=10_000,
    )
    page.wait_for_timeout(300)
    return ctx, page, errors


_OPTS = (
    "(id) => Array.from(document.getElementById(id).options)"
    ".map((o) => [o.value, o.textContent, o.selected])"
)

_STATE = """() => {
  const cb = document.getElementById("set-voice-on");
  const sel = document.getElementById("set-voice-name");
  const btn = document.getElementById("voice-toggle");
  const fp = document.getElementById("voice-picker");
  return {
    checked: cb.checked, cbDisabled: cb.disabled, selDisabled: sel.disabled,
    active: btn.classList.contains("active"), btnDisabled: btn.disabled,
    footerPickerShown: getComputedStyle(fp).display !== "none",
    stored: localStorage.getItem("rc-voice-on"),
  };
}"""


def _set_picker(page, picker_id, value):
    page.evaluate(
        "([id, v]) => { const s = document.getElementById(id); s.value = v;"
        " s.dispatchEvent(new Event('change', {bubbles: true})); }",
        [picker_id, value],
    )


def test_settings_picker_lists_the_footer_voices(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        settings = page.evaluate(_OPTS, "set-voice-name")
        footer = page.evaluate(_OPTS, "voice-picker")
        assert settings == footer
        # (default) first, then en-* voices before the rest.
        assert [o[0] for o in settings] == ["", "Voice A", "Voice B"]
        assert settings[0][1] == "(default)"
        assert settings[0][2] is True
        assert not errors
    finally:
        ctx.close()


def test_settings_picker_is_never_an_empty_list(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, voices=[])
    try:
        assert page.evaluate(_OPTS, "set-voice-name") == [
            ["", "(no voices loaded yet)", True]
        ]
        # The browser loads its voices late: both pickers refill together.
        page.evaluate(
            "(v) => { window.__voices = v;"
            " window.speechSynthesis.onvoiceschanged(); }",
            _VOICES,
        )
        settings = page.evaluate(_OPTS, "set-voice-name")
        assert [o[0] for o in settings] == ["", "Voice A", "Voice B"]
        assert settings == page.evaluate(_OPTS, "voice-picker")
        assert not errors
    finally:
        ctx.close()


def test_a_pick_in_either_picker_moves_both(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        _set_picker(page, "set-voice-name", "Voice B")
        assert page.evaluate(
            "document.getElementById('voice-picker').value") == "Voice B"
        assert page.evaluate(
            "localStorage.getItem('rc-voice-name')") == "Voice B"
        _set_picker(page, "voice-picker", "Voice A")
        assert page.evaluate(
            "document.getElementById('set-voice-name').value") == "Voice A"
        assert page.evaluate(
            "localStorage.getItem('rc-voice-name')") == "Voice A"
        _set_picker(page, "set-voice-name", "")
        assert page.evaluate(
            "document.getElementById('voice-picker').value") == ""
        assert page.evaluate("localStorage.getItem('rc-voice-name')") == ""
        assert not errors
    finally:
        ctx.close()


def test_a_saved_voice_shows_in_the_settings_picker(mock_server, pw_browser):
    ctx, page, errors = _open(
        pw_browser, mock_server, stored={"rc-voice-name": "Voice B"})
    try:
        assert page.evaluate(
            "document.getElementById('set-voice-name').value") == "Voice B"
        assert page.evaluate(
            "document.getElementById('voice-picker').value") == "Voice B"
        assert not errors
    finally:
        ctx.close()


def test_settings_box_shows_voice_off_on_load(mock_server, pw_browser):
    # A footer toggle-on left rc-voice-on = 1; voice still starts off.
    ctx, page, errors = _open(
        pw_browser, mock_server, stored={"rc-voice-on": "1"})
    try:
        st = page.evaluate(_STATE)
        assert st["active"] is False
        assert st["checked"] is False
        assert st["cbDisabled"] is False and st["selDisabled"] is False
        assert not errors
    finally:
        ctx.close()


def test_settings_opened_later_shows_voice_off(mock_server, pw_browser):
    # The same, with Settings opened from Home after the page loaded.
    ctx, page, errors = _open(
        pw_browser, mock_server, stored={"rc-voice-on": "1"}, view="home")
    try:
        st = page.evaluate(_STATE)
        assert st["active"] is False
        assert st["checked"] is False
        assert not errors
    finally:
        ctx.close()


def test_settings_box_turns_voice_on_and_off(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        page.click("#set-voice-on")
        st = page.evaluate(_STATE)
        assert st["checked"] is True
        assert st["active"] is True
        assert st["footerPickerShown"] is True
        assert st["stored"] == "1"
        assert page.evaluate("window.__spoken") == ["voice on"]
        page.click("#set-voice-on")
        st = page.evaluate(_STATE)
        assert st["checked"] is False
        assert st["active"] is False
        assert st["footerPickerShown"] is False
        assert st["stored"] == "0"
        assert not errors
    finally:
        ctx.close()


def test_footer_toggle_moves_the_settings_box(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        page.evaluate("document.getElementById('voice-toggle').click()")
        assert page.evaluate(_STATE)["checked"] is True
        page.evaluate("document.getElementById('voice-toggle').click()")
        assert page.evaluate(_STATE)["checked"] is False
        assert not errors
    finally:
        ctx.close()


def test_no_speech_disables_the_settings_voice_controls(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, voices=None)
    try:
        st = page.evaluate(_STATE)
        assert st["btnDisabled"] is True
        assert st["cbDisabled"] is True
        assert st["checked"] is False
        assert st["selDisabled"] is True
        # The disabled picker says why, never an empty list.
        assert page.evaluate(_OPTS, "set-voice-name") == [
            ["", "(voice not supported in this browser)", True]
        ]
        assert not errors
    finally:
        ctx.close()
