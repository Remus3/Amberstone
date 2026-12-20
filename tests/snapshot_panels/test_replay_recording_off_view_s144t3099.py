"""The replay recording-off view test (tests/snapshot_panels/test_replay_recording_off_view_s144t3099.py).

S144-T-3099 (s144 true-audit): the view router shows a view through
body[data-view] CSS, and display: none does not stop a media element, so a
Replay recording left playing went on with sound after the operator moved to
another view, where the player hotkeys stand down (review_player.js _visible)
and no control is on the page. The node tests in
web/js/panels/review_player.test.mjs hold the rule on a fake DOM; this one
plays real media (a silent WAV) in Chromium, so it also proves that a hidden
video still ticks, which the pause depends on.

S144-T-3100: the same page, with a recording the browser cannot decode.
"""
import io
import wave

import pytest

from tests.snapshot_panels.test_focus_ring_token_sites import _new_page

VP = (1920, 920)
_MATCH = "SYNTHETIC_1"


def _wav(seconds: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(1)
        w.setframerate(8000)
        w.writeframes(b"\x80" * (8000 * seconds))
    return buf.getvalue()


def _open(pw_browser, mock_server, media: bytes):
    """The Replay view with a recording served for one synthetic match."""
    ctx, page, errors = _new_page(pw_browser, mock_server, VP)
    page.route(
        f"**/api/recordings/{_MATCH}",
        lambda r: r.fulfill(json={
            "has_video": True, "game_time_offset_s": 0, "bookmarks": [],
            "video_url": f"/api/recordings/{_MATCH}/video",
        }),
    )
    page.route(
        f"**/api/recordings/{_MATCH}/video",
        lambda r: r.fulfill(body=media, content_type="audio/wav"),
    )
    page.goto(mock_server.url + "/?ui_mock=1#replay",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_selector("#replay-match-list .replay-match-row", timeout=10_000)
    # The module instance the page runs: the asset-hash query is part of its URL.
    page.evaluate(
        """async (id) => {
          const url = performance.getEntriesByType('resource')
            .map(e => e.name).find(n => n.includes('/panels/review_player.js'));
          const mod = await import(url);
          delete document.body.dataset.uiMock;  // ui_mock never asks
          mod.loadReviewPlayer(id, null);
        }""",
        _MATCH,
    )
    return ctx, page, errors


def _paused(page):
    return page.evaluate("() => document.getElementById('replay-video').paused")


@pytest.mark.parametrize("leave", [False, True], ids=["stays", "leaves"])
def test_a_playing_recording_pauses_when_its_view_is_left(
    mock_server, pw_browser, leave
):
    ctx, page, errors = _open(pw_browser, mock_server, _wav(60))
    try:
        page.wait_for_function(
            "() => document.getElementById('replay-video').readyState >= 2",
            timeout=10_000,
        )
        page.evaluate(
            "() => { const v = document.getElementById('replay-video');"
            " v.muted = true; return v.play(); }"
        )
        page.wait_for_function(
            "() => document.getElementById('replay-video').currentTime > 0.3",
            timeout=10_000,
        )
        assert _paused(page) is False
        if leave:
            page.evaluate("() => { document.body.dataset.view = 'session'; }")
            assert page.evaluate(
                "() => document.getElementById('replay-video-section')"
                ".getClientRects().length"
            ) == 0, "the Replay view is still rendered; the test left nothing"
            page.wait_for_function(
                "() => document.getElementById('replay-video').paused",
                timeout=5_000,
            )
        else:
            # Control: a shown recording plays on through further ticks.
            page.wait_for_function(
                "() => document.getElementById('replay-video').currentTime > 1.5",
                timeout=10_000,
            )
            assert _paused(page) is False
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def test_a_recording_the_browser_cannot_open_hides_the_lane(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, b"not a recording")
    try:
        with page.expect_console_message(
            lambda m: "could not open the recording" in m.text, timeout=10_000
        ):
            pass
        assert page.evaluate(
            "() => document.getElementById('replay-video-section').hidden"
        ) is True
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
