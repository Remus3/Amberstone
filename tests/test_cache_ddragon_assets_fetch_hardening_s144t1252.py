"""S144-T-1252..1256: scripts/cache_ddragon_assets.py fetch() and main() hardening.

The script mirrors Data Dragon item and champion icons into
web/data/ddragon/<ver>/img/, the static tree the :8888 dashboard serves during
a live match. Findings (true-audit lane, cycle 379):

  S144-T-1252  any 200 body was written as the icon - an HTML error page, a
               captive portal or an empty body landed as ``<name>.png`` - and
               because the cache test was only ``size > 0`` the poisoned file
               was then skipped on every later run, forever. Now a body must
               carry PNG / JPEG magic, and an existing file that does not is
               re-fetched (the backfill of the already-bad state).
  S144-T-1253  ``r.read()`` was unbounded; one icon could be any size. Now at
               most MAX_ICON_BYTES + 1 is read and an oversize body is refused.
  S144-T-1254  only URLError / HTTPError / TimeoutError were caught, so a
               dropped connection mid-body (http.client.IncompleteRead,
               RemoteDisconnected, ConnectionResetError) took down the whole
               run; and a permanent 4xx (a removed icon) was retried with
               backoff sleeps. Now every transport error is one failed icon,
               and a 4xx other than 408 / 429 is not retried.
  S144-T-1255  the filename check let URL-significant characters through:
               ``x.png?y`` / ``x#.png`` fetched one url and wrote another file
               (and ``?`` is not a legal Windows filename). Now the name must
               be a plain ``[A-Za-z0-9][A-Za-z0-9_.-]*.png|jpg|jpeg``.
  S144-T-1256  main() raised KeyError / AttributeError on a malformed
               item.json / champion.json envelope or a non-dict row, printed a
               dead ``splash`` counter, counted nothing that failed and always
               exited 0. Now the envelope is validated (ValueError), a bad row
               is skipped and counted, and main() returns 1 when any icon was
               not mirrored.

No test touches the network: ``open_consented`` is monkeypatched.
"""
from __future__ import annotations

import http.client
import importlib.util
import io
import json
import pathlib
import sys
from urllib.error import HTTPError, URLError

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _load():
    spec = importlib.util.spec_from_file_location(
        "cache_ddragon_assets_s144t1252",
        ROOT / "scripts" / "cache_ddragon_assets.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


CDA = _load()

PNG = b"\x89PNG\r\n\x1a\n" + b"synthetic-icon"
JPEG = b"\xff\xd8\xff\xe0" + b"synthetic-jpeg"
URL = "https://example.invalid/cdn/16.1.1/img/item/1001.png"


class _Resp:
    def __init__(self, body: bytes) -> None:
        self._body = body
        self.asked: list[int] = []

    def read(self, n: int = -1) -> bytes:
        self.asked.append(n)
        return self._body if n is None or n < 0 else self._body[:n]

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        return None


class _Opener:
    """Scripted open_consented: each call pops the next outcome."""

    def __init__(self, *outcomes) -> None:
        self.outcomes = list(outcomes)
        self.calls = 0
        self.last: _Resp | None = None

    def __call__(self, req, timeout=None):
        self.calls += 1
        out = self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]
        if isinstance(out, BaseException):
            raise out
        self.last = _Resp(out)
        return self.last


@pytest.fixture
def sleeps(monkeypatch):
    seen: list[float] = []
    monkeypatch.setattr(CDA.time, "sleep", seen.append)
    return seen


def _http_error(code: int) -> HTTPError:
    return HTTPError(URL, code, "synthetic", {}, io.BytesIO(b""))


# ---------------------------------------------------------------- T-1252

@pytest.mark.parametrize("body", [b"<html>captive portal</html>", b"",
                                  b"GIF89a-not-accepted", b"\x89PN"])
def test_a_non_image_body_is_never_written(tmp_path, monkeypatch, sleeps, capsys, body):
    dest = tmp_path / "1001.png"
    monkeypatch.setattr(CDA, "open_consented", _Opener(body))
    assert CDA.fetch(URL, dest) is False
    assert not dest.exists()
    assert list(tmp_path.iterdir()) == []
    assert "not an image" in capsys.readouterr().err


def test_a_non_image_body_is_not_retried(tmp_path, monkeypatch, sleeps):
    opener = _Opener(b"<html>nope</html>")
    monkeypatch.setattr(CDA, "open_consented", opener)
    assert CDA.fetch(URL, tmp_path / "1001.png") is False
    assert opener.calls == 1 and sleeps == []


@pytest.mark.parametrize("body", [PNG, JPEG])
def test_png_and_jpeg_bodies_land(tmp_path, monkeypatch, sleeps, body):
    dest = tmp_path / "1001.png"
    monkeypatch.setattr(CDA, "open_consented", _Opener(body))
    assert CDA.fetch(URL, dest) is True
    assert dest.read_bytes() == body


@pytest.mark.parametrize("stale", [b"<html>old portal page</html>", b"kept",
                                   b"\x00" * 64])
def test_an_existing_non_image_file_is_refetched_backfill(tmp_path, monkeypatch,
                                                          sleeps, stale):
    dest = tmp_path / "1001.png"
    dest.write_bytes(stale)
    opener = _Opener(PNG)
    monkeypatch.setattr(CDA, "open_consented", opener)
    assert CDA.fetch(URL, dest) is True
    assert opener.calls == 1
    assert dest.read_bytes() == PNG


@pytest.mark.parametrize("cached", [PNG, JPEG])
def test_an_existing_image_is_skipped_without_a_request(tmp_path, monkeypatch, cached):
    dest = tmp_path / "1001.png"
    dest.write_bytes(cached)

    def boom(*a, **k):
        raise AssertionError("a cached icon must not be downloaded again")

    monkeypatch.setattr(CDA, "open_consented", boom)
    assert CDA.fetch(URL, dest) is False
    assert dest.read_bytes() == cached


def test_is_cached_on_a_directory_or_missing_path_is_false(tmp_path):
    assert CDA.is_cached(tmp_path / "missing.png") is False
    d = tmp_path / "dir.png"
    d.mkdir()
    assert CDA.is_cached(d) is False


# ---------------------------------------------------------------- T-1253

def test_the_read_is_bounded(tmp_path, monkeypatch, sleeps):
    opener = _Opener(PNG)
    monkeypatch.setattr(CDA, "open_consented", opener)
    assert CDA.fetch(URL, tmp_path / "1001.png") is True
    assert opener.last.asked == [CDA.MAX_ICON_BYTES + 1]


def test_an_oversize_body_is_refused_and_not_retried(tmp_path, monkeypatch,
                                                     sleeps, capsys):
    monkeypatch.setattr(CDA, "MAX_ICON_BYTES", 32)
    opener = _Opener(PNG + b"x" * 64)
    monkeypatch.setattr(CDA, "open_consented", opener)
    dest = tmp_path / "1001.png"
    assert CDA.fetch(URL, dest) is False
    assert not dest.exists()
    assert opener.calls == 1 and sleeps == []
    assert "too large" in capsys.readouterr().err


def test_a_body_exactly_at_the_cap_lands(tmp_path, monkeypatch, sleeps):
    body = PNG + b"y" * 20
    monkeypatch.setattr(CDA, "MAX_ICON_BYTES", len(body))
    monkeypatch.setattr(CDA, "open_consented", _Opener(body))
    dest = tmp_path / "1001.png"
    assert CDA.fetch(URL, dest) is True
    assert dest.read_bytes() == body


# ---------------------------------------------------------------- T-1254

@pytest.mark.parametrize("exc", [
    http.client.IncompleteRead(b"partial", 100),
    http.client.RemoteDisconnected("closed"),
    ConnectionResetError(10054, "reset"),
    TimeoutError("slow"),
    URLError("dns"),
    _http_error(503),
], ids=["incomplete", "remote-disconnected", "conn-reset", "timeout", "urlerror", "503"])
def test_a_transport_error_is_one_failed_icon_after_retries(tmp_path, monkeypatch,
                                                            sleeps, capsys, exc):
    opener = _Opener(exc)
    monkeypatch.setattr(CDA, "open_consented", opener)
    dest = tmp_path / "1001.png"
    assert CDA.fetch(URL, dest, retries=2) is False
    assert opener.calls == 3
    assert sleeps == [0.5, 1.0]
    assert not dest.exists()
    assert "fail " in capsys.readouterr().err


def test_a_transient_error_then_success_lands(tmp_path, monkeypatch, sleeps):
    opener = _Opener(http.client.IncompleteRead(b"p", 9), PNG)
    monkeypatch.setattr(CDA, "open_consented", opener)
    dest = tmp_path / "1001.png"
    assert CDA.fetch(URL, dest, retries=2) is True
    assert opener.calls == 2 and sleeps == [0.5]
    assert dest.read_bytes() == PNG


@pytest.mark.parametrize("code", [400, 403, 404, 410])
def test_a_permanent_4xx_is_not_retried(tmp_path, monkeypatch, sleeps, capsys, code):
    opener = _Opener(_http_error(code))
    monkeypatch.setattr(CDA, "open_consented", opener)
    assert CDA.fetch(URL, tmp_path / "1001.png", retries=2) is False
    assert opener.calls == 1 and sleeps == []
    assert "fail " in capsys.readouterr().err


@pytest.mark.parametrize("code", [408, 429, 500])
def test_a_retryable_status_is_retried(tmp_path, monkeypatch, sleeps, code):
    opener = _Opener(_http_error(code))
    monkeypatch.setattr(CDA, "open_consented", opener)
    assert CDA.fetch(URL, tmp_path / "1001.png", retries=2) is False
    assert opener.calls == 3


def test_an_unexpected_error_still_raises(tmp_path, monkeypatch, sleeps):
    """The net is transport errors only; a programming error surfaces."""
    monkeypatch.setattr(CDA, "open_consented", _Opener(KeyError("bug")))
    with pytest.raises(KeyError):
        CDA.fetch(URL, tmp_path / "1001.png")


# ---------------------------------------------------------------- T-1255

@pytest.mark.parametrize("name", ["1001.png", "Aatrox.png", "MonkeyKing.png",
                                  "Item_3a.png", "a-b.jpg", "x.jpeg", "9.PNG"])
def test_plain_icon_names_pass(name):
    assert CDA.icon_name(name) == name


@pytest.mark.parametrize("name", [
    "x.png?y", "x#.png", "x%2F..%2Fy.png", "a b.png", "x.png ", "../x.png",
    "a/b.png", "a\\b.png", ".hidden.png", "C:x.png", "x.gif", "x", "x.png\n",
    "-x.png", "", None, 7, b"x.png", "\u00e9.png",
])
def test_unsafe_icon_names_are_refused(name):
    assert CDA.icon_name(name) is None


# ---------------------------------------------------------------- T-1256

@pytest.fixture
def tree(tmp_path, monkeypatch):
    vdir = tmp_path / "data" / "meta_build" / "ddragon"
    (vdir / "16.1.1").mkdir(parents=True)
    (vdir / "_index.json").write_text(json.dumps({"latest_pulled": "16.1.1"}),
                                      encoding="utf-8")
    monkeypatch.setattr(CDA, "ROOT", tmp_path)
    monkeypatch.setattr(CDA, "VERSION_DIR", vdir)
    return tmp_path, vdir / "16.1.1"


def _write(src: pathlib.Path, items, champs) -> None:
    (src / "item.json").write_text(json.dumps(items), encoding="utf-8")
    (src / "champion.json").write_text(json.dumps(champs), encoding="utf-8")


@pytest.mark.parametrize("bad", [[], {"type": "item"}, {"data": []},
                                 {"data": "x"}, {"data": None}, "data"])
@pytest.mark.parametrize("which", ["item", "champion"])
def test_a_malformed_envelope_raises_valueerror(tree, monkeypatch, bad, which):
    _root, src = tree
    good = {"data": {}}
    _write(src, bad if which == "item" else good, bad if which == "champion" else good)
    monkeypatch.setattr(CDA, "fetch", lambda *a, **k: pytest.fail("no fetch"))
    with pytest.raises(ValueError, match=which):
        CDA.main()


def test_main_skips_bad_rows_counts_failures_and_returns_one(tree, monkeypatch, capsys):
    root, src = tree
    items = {"data": {
        "1001": {"image": {"full": "1001.png"}},
        "1002": "not-a-dict",
        "1003": {"image": {"full": "x.png?y"}},
        "1004": {"image": None},
        "1005": {"image": {"full": "1005.png"}},
    }}
    champs = {"data": {"Aatrox": {"image": {"full": "Aatrox.png"}}}}
    _write(src, items, champs)
    cached = root / "web" / "data" / "ddragon" / "16.1.1" / "img" / "item" / "1005.png"
    cached.parent.mkdir(parents=True)
    cached.write_bytes(PNG)
    calls: list[str] = []

    def fake_fetch(url, dest, **k):
        calls.append(url.rsplit("/", 2)[-2] + "/" + dest.name)
        return dest.name != "Aatrox.png"

    monkeypatch.setattr(CDA, "fetch", fake_fetch)
    assert CDA.main() == 1
    assert calls == ["item/1001.png", "item/1004.png", "champion/Aatrox.png"]
    out = capsys.readouterr()
    assert "splash" not in out.out
    assert "item" in out.out and "skipped=2" in out.out and "cached=1" in out.out
    assert "champion" in out.out and "failed=1" in out.out
    assert "skip item 1002" in out.err and "skip item 1003" in out.err


def test_main_returns_zero_when_every_icon_is_mirrored(tree, monkeypatch, capsys):
    _root, src = tree
    _write(src, {"data": {"1001": {"image": {"full": "1001.png"}}}},
           {"data": {"Aatrox": {"image": {"full": "Aatrox.png"}}}})
    monkeypatch.setattr(CDA, "fetch", lambda url, dest, **k: True)
    assert CDA.main() == 0
    out = capsys.readouterr().out
    assert "version=16.1.1" in out and "new=1" in out


def test_the_url_and_the_file_carry_the_same_name(tree, monkeypatch):
    _root, src = tree
    _write(src, {"data": {"1001": {"image": {"full": "1001.png"}}}},
           {"data": {"Aatrox": {"image": {"full": "Aatrox.png"}}}})
    pairs: list[tuple[str, str]] = []
    monkeypatch.setattr(CDA, "fetch",
                        lambda url, dest, **k: pairs.append((url, dest.name)) or True)
    assert CDA.main() == 0
    assert pairs == [
        ("https://ddragon.leagueoflegends.com/cdn/16.1.1/img/item/1001.png", "1001.png"),
        ("https://ddragon.leagueoflegends.com/cdn/16.1.1/img/champion/Aatrox.png",
         "Aatrox.png"),
    ]


def test_the_script_entry_exits_with_mains_status():
    src = (ROOT / "scripts" / "cache_ddragon_assets.py").read_text(encoding="utf-8")
    assert "sys.exit(main())" in src
