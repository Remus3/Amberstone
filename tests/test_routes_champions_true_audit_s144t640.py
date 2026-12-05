"""True-audit s144 cycle 640: dashboard/routes_champions.py second pass.

GET /api/champions serves the DDragon championId -> {name, slug} map the
user-build champion datalist reads (web/js/main.js `_ubChampionsList`). The
first pass (cycle 158, tests/test_routes_champions_true_audit_s144t158.py)
fixed the cache and id rules. Findings pinned here, each measured on HEAD by
calling the real route:

- S144-T-2619: a document that parses but carries no usable champion (an
  error body such as {"status": 403}, a missing / non-object "data", or a
  "data" object whose every entry is junk) REPLACED the last good map with {}
  and was cached until the file changed, so one bad refresh emptied the
  datalist - against the contract "a missing or unreadable file degrades to
  the last good map". It is now a failed read: the last good map is served
  and nothing is cached.
- S144-T-2620: the read had no size bound - any file was read whole and
  parsed under the module lock on a request thread. A file past
  `_MAX_BYTES` (8 MiB; the live file is about 237 KB) is now a failed read.
- S144-T-2621: a name was served as given once it was a non-blank string:
  padding, a control or format character (NUL, CR LF, a bidi override) and a
  name of any length reached the datalist. The name is trimmed, and one that
  is longer than 64 characters or holds a control / format / separator
  character falls back to the slug.
- S144-T-2622: the slug (the dict key) was served unchecked and used as the
  name fallback, so an empty, padded, control-carrying or huge slug reached
  the wire. A slug must be 1-64 ASCII letters, digits or underscores (the
  live roster and the Jade_<Champion> throwback rows both fit); any other
  entry is skipped as malformed.
"""
from __future__ import annotations

import json
import os

import pytest

from dashboard import routes_champions as rc


class _FakeHandler:
    def __init__(self) -> None:
        self.sent: list[tuple[int, bytes, str]] = []

    def _send(self, status, body, ctype) -> None:
        self.sent.append((status, body, ctype))


def _get() -> tuple[int, dict]:
    h = _FakeHandler()
    rc._serve_champions(h)
    assert len(h.sent) == 1
    status, body, ctype = h.sent[0]
    assert ctype == "application/json"
    return status, json.loads(body.decode("ascii"))


def _path(app_dir):
    return app_dir / "data" / "meta" / "ddragon_champions.json"


def _write(app_dir, payload, *, bump: int = 0) -> None:
    p = _path(app_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    text = payload if isinstance(payload, str) else json.dumps(payload)
    p.write_bytes(text.encode("utf-8"))
    if bump:
        st = p.stat()
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + bump))


def _entry(key, name="N"):
    return {"key": key, "name": name}


_GOOD = {"data": {"Ahri": _entry("103", "Ahri"),
                  "KSante": _entry("897", "K'Sante")}}
_GOOD_MAP = {"103": {"name": "Ahri", "slug": "Ahri"},
             "897": {"name": "K'Sante", "slug": "KSante"}}


class _JsonSpy:
    """Stands in for the route module's `json` only."""

    def __init__(self) -> None:
        self.calls = 0

    def loads(self, *a, **k):
        self.calls += 1
        return json.loads(*a, **k)

    dumps = staticmethod(json.dumps)


@pytest.fixture
def app_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(rc, "APP_DIR", tmp_path)
    monkeypatch.setattr(rc, "_CACHE", None)
    return tmp_path


# ---- characterization (green at HEAD, held after the rewrite) --------------

def test_good_map_is_served(app_dir):
    _write(app_dir, _GOOD)
    assert _get() == (200, _GOOD_MAP)


def test_throwback_slug_and_band_are_served(app_dir):
    _write(app_dir, {"data": {"Jade_Ahri": _entry("60103", "Ahri")}})
    assert _get()[1] == {"60103": {"name": "Ahri", "slug": "Jade_Ahri"}}


def test_real_name_punctuation_and_accents_are_kept(app_dir):
    _write(app_dir, {"data": {
        "Nunu": _entry("20", "Nunu & Willump"),
        "DrMundo": _entry("36", "Dr. Mundo"),
        "Zed": _entry("238", "Z\u00e9d"),
        "Belveth": _entry("200", "Bel'Veth")}})
    names = {v["name"] for v in _get()[1].values()}
    assert names == {"Nunu & Willump", "Dr. Mundo", "Z\u00e9d", "Bel'Veth"}


def test_malformed_document_before_any_good_read_is_empty(app_dir):
    _write(app_dir, {"status": 403})
    assert _get() == (200, {})


def test_live_size_file_is_under_the_cap():
    assert 1024 * 1024 <= rc._MAX_BYTES <= 16 * 1024 * 1024


# ---- S144-T-2619: an unusable document never replaces the last good map ----

@pytest.mark.parametrize("junk", [
    {"status": {"message": "Forbidden", "status_code": 403}},
    {"data": None},
    {"data": []},
    {"data": {}},
    {"data": {"Ahri": {"key": True}, "Bad": None}},
    [],
])
def test_unusable_document_keeps_the_last_good_map(app_dir, junk):
    _write(app_dir, _GOOD)
    assert _get()[1] == _GOOD_MAP
    _write(app_dir, junk, bump=10_000_000)
    assert _get() == (200, _GOOD_MAP)


def test_unusable_document_is_not_cached(app_dir, monkeypatch):
    _write(app_dir, _GOOD)
    _get()
    _write(app_dir, {"data": {}}, bump=10_000_000)
    _get()
    spy = _JsonSpy()
    monkeypatch.setattr(rc, "json", spy)
    assert _get()[1] == _GOOD_MAP
    assert spy.calls == 1


def test_good_document_after_junk_is_picked_up(app_dir):
    _write(app_dir, _GOOD)
    _get()
    _write(app_dir, {"data": {}}, bump=10_000_000)
    _get()
    _write(app_dir, {"data": {"Zed": _entry("238", "Zed")}}, bump=20_000_000)
    assert _get()[1] == {"238": {"name": "Zed", "slug": "Zed"}}


def test_partly_junk_document_serves_the_good_entries(app_dir):
    _write(app_dir, _GOOD)
    _get()
    _write(app_dir, {"data": {"Zed": _entry("238", "Zed"), "Bad": None}},
           bump=10_000_000)
    assert _get()[1] == {"238": {"name": "Zed", "slug": "Zed"}}


# ---- S144-T-2620: the read is bounded ---------------------------------------

def test_oversized_file_is_a_failed_read(app_dir, monkeypatch):
    monkeypatch.setattr(rc, "_MAX_BYTES", 4096)
    _write(app_dir, _GOOD)
    assert _get()[1] == _GOOD_MAP
    big = json.dumps({"data": {"Zed": _entry("238", "Zed")}}) + " " * 5000
    _write(app_dir, big, bump=10_000_000)
    assert _get() == (200, _GOOD_MAP)


def test_oversized_file_before_any_good_read_is_empty(app_dir, monkeypatch):
    monkeypatch.setattr(rc, "_MAX_BYTES", 4096)
    _write(app_dir, json.dumps(_GOOD) + " " * 5000)
    assert _get() == (200, {})


def test_file_exactly_at_the_cap_is_read(app_dir, monkeypatch):
    text = json.dumps(_GOOD)
    monkeypatch.setattr(rc, "_MAX_BYTES", len(text.encode("utf-8")))
    _write(app_dir, text)
    assert _get()[1] == _GOOD_MAP


def test_oversized_file_is_never_parsed(app_dir, monkeypatch):
    monkeypatch.setattr(rc, "_MAX_BYTES", 4096)
    _write(app_dir, json.dumps(_GOOD) + " " * 5000)
    spy = _JsonSpy()
    monkeypatch.setattr(rc, "json", spy)
    _get()
    assert spy.calls == 0


# ---- S144-T-2621: a served name is a short visible label ---------------------

def test_padded_name_is_trimmed(app_dir):
    _write(app_dir, {"data": {"Ahri": _entry("103", "  Ahri\t")}})
    assert _get()[1] == {"103": {"name": "Ahri", "slug": "Ahri"}}


@pytest.mark.parametrize("name", [
    "Ah\x00ri",
    "Ahri\r\n<forged>",
    "\u202eirhA",
    "Ah\u200bri",
    "Ahri\u2028x",
    "Ah\x7fri",
    "A" * 65,
])
def test_unsafe_name_falls_back_to_the_slug(app_dir, name):
    _write(app_dir, {"data": {"Ahri": _entry("103", name)}})
    assert _get()[1] == {"103": {"name": "Ahri", "slug": "Ahri"}}


def test_name_at_the_length_cap_is_kept(app_dir):
    _write(app_dir, {"data": {"Ahri": _entry("103", "A" * 64)}})
    assert _get()[1]["103"]["name"] == "A" * 64


# ---- S144-T-2622: a slug is a DDragon id -------------------------------------

@pytest.mark.parametrize("slug", [
    "",
    " Ahri",
    "Ahri\n",
    "Ah ri",
    "Ah-ri",
    "Ah\u00efri",
    "<b>",
    "A" * 65,
])
def test_junk_slug_entry_is_skipped(app_dir, slug):
    _write(app_dir, {"data": {slug: _entry("103", "Ahri"),
                              "Zed": _entry("238", "Zed")}})
    assert _get()[1] == {"238": {"name": "Zed", "slug": "Zed"}}


def test_slug_at_the_length_cap_is_kept(app_dir):
    _write(app_dir, {"data": {"A" * 64: _entry("103", "Ahri")}})
    assert _get()[1]["103"]["slug"] == "A" * 64


class _ReadSpyPath:
    """A path whose open() records the byte count each read() asks for."""

    def __init__(self, real) -> None:
        self._real = real
        self.asked: list = []

    def stat(self):
        return self._real.stat()

    def open(self, mode):
        spy = self
        fh = self._real.open(mode)

        class _Fh:
            def __enter__(self):
                return self

            def __exit__(self, *exc) -> None:
                fh.close()

            def read(self, n=-1):
                spy.asked.append(n)
                return fh.read(n)

        return _Fh()


def test_read_asks_for_at_most_one_byte_past_the_cap(app_dir, monkeypatch):
    monkeypatch.setattr(rc, "_MAX_BYTES", 4096)
    _write(app_dir, json.dumps(_GOOD) + " " * 50000)
    spy = _ReadSpyPath(_path(app_dir))
    monkeypatch.setattr(rc, "_champions_path", lambda: spy)
    assert _get() == (200, {})
    assert spy.asked
    assert all(isinstance(n, int) and 0 <= n <= 4097 for n in spy.asked)
