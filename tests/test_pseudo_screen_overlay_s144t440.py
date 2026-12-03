"""S144-T-1578..1582 - tools/pseudo_screen_overlay.py reports a render as good only when the overlay painted.

The harness renders the in-game overlay offline and exits 0 on success. Five defects, each pinned here with fake
Playwright objects (no browser, no dashboard):

- S144-T-1578: success was ``mean_luma > 8.0``, but the harness paints its OWN backdrop before the capture, and
  that backdrop alone measures 9.28 in headless Chromium (s144t440, an empty page plus BACKDROP_CSS/JS). A page
  where the overlay never readied and painted zero widgets therefore read as a success. A mode is now ``ok`` only
  when it has no error, reached ``ovx-ready``, painted at least one widget and is non-black.
- S144-T-1579: the exit code was ``any(non_black)``, so ``all`` with one good mode and three failed ones exited 0.
  Every requested mode must now be ok.
- S144-T-1580: an unknown mode or a stray extra argument launched Chromium and then exited 1 (a render failure);
  it is now a usage error, exit 2, before any launch.
- S144-T-1581: the browser context was closed only on the goto and screenshot error paths, so a failure anywhere
  else (the output dir, new_page) leaked it and escaped render(), dropping every later mode. The context is now
  closed on every path and a Playwright or OS failure becomes that mode's error; the broad ``except Exception``
  sites are narrowed, so an unexpected bug surfaces instead of reading as "not ready yet".
- S144-T-1582: the PNG was saved in place, so a save that died mid-write replaced the previous good capture with
  a torn file. The PNG is encoded in memory and written with core.polled_json.atomic_write_bytes.
"""
from __future__ import annotations

import io
from pathlib import Path

import pytest
from PIL import Image
from playwright.sync_api import Error as PlaywrightError

import tools.pseudo_screen_overlay as pso

# The harness backdrop's own measured mean luma is 9.28; a solid fill at the backdrop's mid stop reads ~10, so it
# clears the old 8.0 bar with no overlay pixel at all.
BACKDROP_ONLY_RGB = (13, 10, 7)
PAINTED_RGB = (90, 80, 60)


def _png(rgb, size=(pso.CANVAS_W // 8, pso.CANVAS_H // 8)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, rgb).save(buf, "PNG")
    return buf.getvalue()


class FakePage:
    def __init__(self, *, ready=True, widgets=("ovx-w-call",), rgb=PAINTED_RGB, ready_exc=None, png=None):
        self.png = png
        self.ready = ready
        self.widgets = list(widgets)
        self.rgb = rgb
        self.ready_exc = ready_exc
        self.gotos = []

    def on(self, _event, _cb):
        return None

    def add_init_script(self, _script):
        return None

    def goto(self, url, **_kw):
        self.gotos.append(url)

    def evaluate(self, script):
        if script == pso.INVENTORY_JS:
            return {
                "ready": self.ready,
                "shell": "",
                "uiMock": "1",
                "widgetCount": len(self.widgets),
                "widgets": list(self.widgets),
            }
        if "ovx-ready" in script:
            if self.ready_exc is not None:
                raise self.ready_exc
            return self.ready
        return None

    def add_style_tag(self, **_kw):
        return None

    def screenshot(self, **_kw):
        return self.png if self.png is not None else _png(self.rgb)


class FakeContext:
    def __init__(self, page=None, new_page_exc=None):
        self.page = page
        self.new_page_exc = new_page_exc
        self.closed = 0

    def new_page(self):
        if self.new_page_exc is not None:
            raise self.new_page_exc
        return self.page

    def close(self):
        self.closed += 1


class FakeBrowser:
    def __init__(self, contexts):
        self._contexts = dict(contexts)
        self.made = []
        self.closed = 0

    def new_context(self, **_kw):
        ctx = self._contexts.pop(len(self.made))
        self.made.append(ctx)
        return ctx

    def close(self):
        self.closed += 1


class FakePW:
    def __init__(self, browser):
        self.launches = 0
        self._browser = browser
        outer = self

        class _Chromium:
            def launch(self, **_kw):
                outer.launches += 1
                return outer._browser

        self.chromium = _Chromium()

    def __enter__(self):
        """Enter the fake playwright context."""
        return self

    def __exit__(self, *_exc):
        """Leave the fake context without swallowing an error."""
        return False


@pytest.fixture(autouse=True)
def _fast(monkeypatch, tmp_path):
    monkeypatch.setattr(pso.time, "sleep", lambda _s: None)
    monkeypatch.setattr(pso, "READY_TIMEOUT_S", 0.05)
    monkeypatch.setattr(pso, "OUT_DIR", tmp_path / "out")


def _run_main(monkeypatch, argv, contexts):
    browser = FakeBrowser(contexts)
    pw = FakePW(browser)
    monkeypatch.setattr(pso, "sync_playwright", lambda: pw)
    return pso.main(["pseudo_screen_overlay.py", *argv]), pw, browser


# -- S144-T-1578: the backdrop alone is not a render -------------------------------------------------------------

def test_backdrop_only_capture_is_not_a_success(monkeypatch):
    page = FakePage(ready=False, widgets=(), rgb=BACKDROP_ONLY_RGB)
    rc, _pw, _b = _run_main(monkeypatch, ["sr"], {0: FakeContext(page)})
    assert rc == 1


def test_painted_ready_overlay_is_a_success(monkeypatch, tmp_path):
    rc, _pw, browser = _run_main(monkeypatch, ["sr"], {0: FakeContext(FakePage())})
    assert rc == 0
    out = tmp_path / "out" / "overlay_sr_2560.png"
    with Image.open(out) as img:
        assert img.size == (pso.CANVAS_W, pso.CANVAS_H)
    assert browser.made[0].closed == 1


@pytest.mark.parametrize(
    "page_kw",
    [
        {"ready": False},
        {"widgets": ()},
        {"rgb": (0, 0, 0)},
    ],
    ids=["not-ready", "zero-widgets", "black"],
)
def test_each_success_condition_is_required(page_kw):
    ctx = FakeContext(FakePage(**page_kw))
    result = pso.render("sr", FakeBrowser({0: ctx}))
    assert result["ok"] is False
    assert ctx.closed == 1


def test_inventory_failure_is_not_a_success():
    class NoInventory(FakePage):
        def evaluate(self, script):
            if script == pso.INVENTORY_JS:
                raise PlaywrightError("context destroyed")
            return super().evaluate(script)

    result = pso.render("sr", FakeBrowser({0: FakeContext(NoInventory())}))
    assert result["ok"] is False
    assert "inventory_error" in result["inventory"]


def test_non_dict_inventory_is_not_a_success():
    class NullInventory(FakePage):
        def evaluate(self, script):
            if script == pso.INVENTORY_JS:
                return None
            return super().evaluate(script)

    result = pso.render("sr", FakeBrowser({0: FakeContext(NullInventory())}))
    assert result["ok"] is False
    assert "inventory_error" in result["inventory"]


@pytest.mark.parametrize("count", [True, "3", None], ids=["bool", "str", "none"])
def test_widget_count_must_be_a_real_int(count):
    class OddCount(FakePage):
        def evaluate(self, script):
            if script == pso.INVENTORY_JS:
                return {"ready": True, "widgetCount": count, "widgets": ["x"]}
            return super().evaluate(script)

    result = pso.render("sr", FakeBrowser({0: FakeContext(OddCount())}))
    assert result["ok"] is False


# -- S144-T-1579: every requested mode must pass -----------------------------------------------------------------

def test_all_fails_when_any_mode_fails(monkeypatch):
    contexts = {
        0: FakeContext(FakePage()),
        1: FakeContext(FakePage(ready=False, widgets=(), rgb=BACKDROP_ONLY_RGB)),
        2: FakeContext(FakePage(ready=False, widgets=(), rgb=BACKDROP_ONLY_RGB)),
        3: FakeContext(FakePage(ready=False, widgets=(), rgb=BACKDROP_ONLY_RGB)),
    }
    rc, _pw, browser = _run_main(monkeypatch, ["all"], contexts)
    assert rc == 1
    assert len(browser.made) == len(pso.MODES)


def test_all_passes_when_every_mode_passes(monkeypatch):
    contexts = {i: FakeContext(FakePage()) for i in range(len(pso.MODES))}
    rc, _pw, _b = _run_main(monkeypatch, ["all"], contexts)
    assert rc == 0


# -- S144-T-1580: usage errors exit 2 before any launch ----------------------------------------------------------

@pytest.mark.parametrize("argv", [[], ["bogus"], ["sr", "extra"]], ids=["none", "unknown", "extra-arg"])
def test_usage_errors_exit_2_without_launching(monkeypatch, capsys, argv):
    rc, pw, _b = _run_main(monkeypatch, argv, {})
    assert rc == 2
    assert pw.launches == 0
    assert "usage" in capsys.readouterr().out


def test_mode_is_case_insensitive(monkeypatch):
    rc, _pw, _b = _run_main(monkeypatch, ["SR"], {0: FakeContext(FakePage())})
    assert rc == 0


# -- S144-T-1581: the context is closed on every path; errors stay per mode --------------------------------------

def test_new_page_failure_is_that_modes_error_and_later_modes_still_run(monkeypatch):
    contexts = {i: FakeContext(FakePage()) for i in range(len(pso.MODES))}
    contexts[0] = FakeContext(new_page_exc=PlaywrightError("target closed"))
    rc, _pw, browser = _run_main(monkeypatch, ["all"], contexts)
    assert rc == 1
    assert len(browser.made) == len(pso.MODES)
    assert all(ctx.closed == 1 for ctx in browser.made)


def test_output_dir_failure_closes_the_context(monkeypatch, tmp_path):
    blocker = tmp_path / "a_file"
    blocker.write_bytes(b"x")
    monkeypatch.setattr(pso, "OUT_DIR", blocker / "out")
    ctx = FakeContext(FakePage())
    result = pso.render("sr", FakeBrowser({0: ctx}))
    assert result["ok"] is False
    assert "error" in result
    assert ctx.closed == 1


def test_unexpected_ready_probe_bug_surfaces():
    page = FakePage(ready_exc=RuntimeError("bug in the harness"))
    with pytest.raises(RuntimeError):
        pso._wait_for_ready(page, timeout_s=0.05)


def test_navigation_error_in_ready_probe_is_retried():
    calls = {"n": 0}

    class Flaky(FakePage):
        def evaluate(self, script):
            calls["n"] += 1
            if calls["n"] == 1:
                raise PlaywrightError("Execution context was destroyed")
            return True

    assert pso._wait_for_ready(Flaky(), timeout_s=5.0) is True


def test_unexpected_render_bug_still_closes_the_context():
    page = FakePage(ready_exc=RuntimeError("bug in the harness"))
    ctx = FakeContext(page)
    with pytest.raises(RuntimeError):
        pso.render("sr", FakeBrowser({0: ctx}))
    assert ctx.closed == 1


# -- S144-T-1582: a failed save keeps the previous capture -------------------------------------------------------

def test_failed_save_keeps_the_previous_png(monkeypatch, tmp_path):
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    previous = out_dir / "overlay_sr_2560.png"
    previous.write_bytes(b"PREVIOUS-GOOD-CAPTURE")
    page = FakePage(png=_png(PAINTED_RGB))
    real_save = Image.Image.save

    def torn_save(self, fp, format=None, **kw):
        if isinstance(fp, (str, bytes)) or hasattr(fp, "__fspath__"):
            with Path(fp).open("wb") as fh:
                fh.write(b"TORN")
        else:
            fp.write(b"TORN")
        raise OSError("disk full")

    monkeypatch.setattr(Image.Image, "save", torn_save)
    ctx = FakeContext(page)
    result = pso.render("sr", FakeBrowser({0: ctx}))
    monkeypatch.setattr(Image.Image, "save", real_save)
    assert result["ok"] is False
    assert "screenshot" in result["error"]
    assert previous.read_bytes() == b"PREVIOUS-GOOD-CAPTURE"
    assert ctx.closed == 1


def test_a_harness_bug_in_main_still_closes_the_browser(monkeypatch):
    page = FakePage(ready_exc=RuntimeError("bug in the harness"))
    browser = FakeBrowser({0: FakeContext(page)})
    pw = FakePW(browser)
    monkeypatch.setattr(pso, "sync_playwright", lambda: pw)
    with pytest.raises(RuntimeError):
        pso.main(["pseudo_screen_overlay.py", "sr"])
    assert browser.closed == 1
