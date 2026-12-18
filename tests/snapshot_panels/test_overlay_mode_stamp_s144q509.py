"""
tests/snapshot_panels/test_overlay_mode_stamp_s144q509.py
S144-Q-509: every League overlay sweep reads a page whose body[data-mode] is
the mode it claims to sweep.

A live game stamps body[data-mode] from /api/state (web/js/main.js setMode).
A ?ui_mock=1 page served an empty state never gets the League stamp, so a CSS
rule scoped to one mode did not apply and the sweep passed over it. The sweeps
below now serve the mode and wait for the stamp (_mock_mode.py).

Each case runs one sweep's own loader and reads the stamp as the loader closes
its page, so the stamp is the one the sweep's read saw.
"""
import inspect

import pytest
from playwright.sync_api import BrowserContext, Page

from tests.snapshot_panels import (
    test_overlay_aram_balance_contrast as aram_balance,
)
from tests.snapshot_panels import (
    test_overlay_build_delta_contrast as build_delta,
)
from tests.snapshot_panels import test_overlay_build_grown_fit as grown_fit
from tests.snapshot_panels import (
    test_overlay_build_knobs_empty_contrast as knobs_empty,
)
from tests.snapshot_panels import test_overlay_build_refit_live as refit_live
from tests.snapshot_panels import test_overlay_build_rerank_clip as rerank_clip
from tests.snapshot_panels import test_overlay_build_threats_clip as threats_clip
from tests.snapshot_panels import (
    test_overlay_call_objective_contrast as call_objective,
)
from tests.snapshot_panels import (
    test_overlay_hotkey_hint_contrast as hotkey_hint,
)
from tests.snapshot_panels import test_overlay_hotkey_hints as hotkey_hints
from tests.snapshot_panels import (
    test_overlay_hidden_display_contract as hidden_display,
)
from tests.snapshot_panels import test_overlay_league_text_contrast as league_text
from tests.snapshot_panels import (
    test_overlay_widget_content_inside_frame_s144u696 as inside_frame,
)

_FULL_HD = (1920, 1080)
# The loader of each sweep, called for one mode.
_THEMED = {"build_delta": build_delta, "knobs_empty": knobs_empty,
           "rerank_clip": rerank_clip, "call_objective": call_objective,
           "league_text": league_text}
_LOADERS = {
    name: (lambda srv, br, mode, mod=mod: mod._measure(
        srv, br, "hextech", mode))
    for name, mod in _THEMED.items()}
_LOADERS["grown_fit"] = lambda srv, br, mode: grown_fit._measure(
    srv, br, mode, _FULL_HD, "")
_LOADERS["refit_live"] = lambda srv, br, mode: refit_live._run(
    srv, br, mode, _FULL_HD, "", False, lambda page: {"read": True})
_LOADERS["threats_clip"] = lambda srv, br, mode: threats_clip._measure(
    srv, br, mode, 1080)
# mayhem is an ARAM game: the live page stamps "aram".
_CASES = [(name, mode, stamp) for name in sorted(_LOADERS)
          for mode, stamp in (("mayhem", "aram"), ("arena", "arena"))]
_CASES.append(("hotkey_hint", "sr", "sr"))
_LOADERS["hotkey_hint"] = lambda srv, br, mode: hotkey_hint._measure(
    srv, br, "hextech", mode)


@pytest.fixture
def stamps(monkeypatch):
    """The body[data-mode] of each page at the moment it is closed."""
    seen = []

    def read(page):
        seen.append(page.evaluate("() => document.body.dataset.mode || ''"))

    real_page, real_ctx = Page.close, BrowserContext.close

    def page_close(self, *args, **kwargs):
        read(self)
        return real_page(self, *args, **kwargs)

    def ctx_close(self, *args, **kwargs):
        for page in self.pages:
            read(page)
        return real_ctx(self, *args, **kwargs)

    monkeypatch.setattr(Page, "close", page_close)
    monkeypatch.setattr(BrowserContext, "close", ctx_close)
    return seen


@pytest.mark.parametrize(("sweep", "mode", "stamp"), _CASES,
                         ids=[f"{s}-{m}" for s, m, _ in _CASES])
def test_the_sweep_reads_a_page_stamped_with_its_mode(
        sweep, mode, stamp, stamps, mock_server, pw_browser):
    _LOADERS[sweep](mock_server, pw_browser, mode)
    assert stamps == [stamp], (sweep, mode, stamps)


def test_the_hidden_display_sweep_reads_stamped_pages(
        stamps, mock_server, pw_browser):
    hidden_display.test_every_hidden_overlay_element_computes_display_none(
        mock_server, pw_browser)
    assert stamps == ["sr", "aram", "arena", "tft"], stamps


@pytest.mark.parametrize(("mode", "stamp"), [("aram", "aram"),
                                             ("arena_live", "arena"),
                                             ("complete", "sr")])
def test_the_inside_frame_sweep_reads_a_stamped_page(
        mode, stamp, stamps, mock_server, pw_browser):
    inside_frame.test_no_widget_content_overhangs_its_frame(
        mock_server, pw_browser, mode)
    assert stamps == [stamp], (mode, stamps)


@pytest.mark.parametrize(("state", "overlay"), [("loaded", True),
                                                ("unavailable", True),
                                                ("loaded", False)])
def test_the_aram_balance_sweep_reads_a_stamped_page(
        state, overlay, stamps, mock_server, pw_browser):
    aram_balance._measure(mock_server, pw_browser, "hextech", state, overlay)
    assert stamps == ["aram"], (state, overlay, stamps)


@pytest.mark.parametrize("mode", ["sr", "aram", "arena", "tft"])
def test_the_hotkey_hint_field_read_is_stamped(
        mode, stamps, mock_server, pw_browser):
    hotkey_hints.test_every_interactive_widget_shows_its_hotkey(
        mode, mock_server, pw_browser)
    assert stamps == [mode], (mode, stamps)


# Every other page test of that file opens one Summoner's Rift page.
_HINT_PAGE_TESTS = [
    name for name, fn in vars(hotkey_hints).items()
    if name.startswith("test_") and name != "test_hint_audit_capture"
    and list(inspect.signature(fn).parameters) == ["mock_server",
                                                   "pw_browser"]]


def test_the_hotkey_hint_page_tests_were_found():
    assert "test_field_init_hydrates_from_the_shell" in _HINT_PAGE_TESTS
    assert "test_hint_obeys_the_doctrine_tiers" in _HINT_PAGE_TESTS


@pytest.mark.parametrize("name", _HINT_PAGE_TESTS)
def test_the_hotkey_hint_page_tests_read_a_stamped_page(
        name, stamps, mock_server, pw_browser):
    getattr(hotkey_hints, name)(mock_server, pw_browser)
    assert stamps == ["sr"], (name, stamps)


def test_the_hotkey_hint_audit_reads_stamped_pages(
        stamps, mock_server, pw_browser):
    hotkey_hints.test_hint_audit_capture(mock_server, pw_browser)
    assert stamps == ["sr", "aram", "arena", "tft"], stamps


def test_the_hotkey_hint_panel_set_sweep_reads_a_stamped_page(
        stamps, mock_server, pw_browser):
    hotkey_hints.test_panel_sets_change_no_widget(
        "build", mock_server, pw_browser)
    assert stamps == ["sr"], stamps
