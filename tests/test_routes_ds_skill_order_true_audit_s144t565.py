"""True-audit s144t565: GET /api/ds-skill-order (dashboard/routes_ds_skill_order.py).

One test group per finding (S144-T-2245..2252):

- 2245: only an ASCII digit token reaches ``int()`` - a superscript digit and
  a token past CPython's int-string limit raised into a 500, and Arabic-Indic
  digits resolved to a real champion.
- 2246: a champion token that is not a DDragon id, numeric key or display
  name is a fixed 400 that never echoes the token; it was echoed in the reply
  and kept as a cache key.
- 2247: the champions.json snapshot and the DDragon id map were memoised for
  the process lifetime, so a failed first read stayed empty until a restart
  and a patch bump was never seen. Both are re-read when the file changes; a
  failed read keeps the last good snapshot and is retried.
- 2248: an empty or unreadable snapshot answered ok=false no_skill_order for
  EVERY champion and cached it; it is now a 503 that is never cached.
- 2249: current.txt with a BOM, a non-patch line, no line, or naming a patch
  without champions.json read no snapshot; the shared DS patch fallback
  (core.ds_patch_resolver.fallback_patch) now picks the newest patch that
  holds champions.json.
- 2250: a cache hit replied while holding _CACHE_LOCK, so a slow client
  stalled every other request.
- 2251: an entry stamped in the future (the wall clock stepped back) was
  served past its TTL and survived the write-time sweep.
- 2252: every reply is strict JSON and is serialised before it is cached.
"""
from __future__ import annotations

import json
import os
import pathlib
import threading

import pytest

from dashboard import routes_ds_skill_order as rt

_AATROX = ["Q", "E", "W", "Q", "Q", "R", "Q", "E", "Q", "E",
           "R", "E", "E", "W", "W", "R", "W", "W"]
_LUX = ["E", "Q", "W", "E", "E", "R", "E", "Q", "E", "Q",
        "R", "Q", "Q", "W", "W", "R", "W", "W"]


class _H:
    def __init__(self, path: str, on_send=None) -> None:
        self.path = path
        self.status: int | None = None
        self.body: bytes = b""
        self.sends = 0
        self._on_send = on_send

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        if self._on_send is not None:
            self._on_send()
        self.sends += 1
        self.status = status
        self.body = body

    def parsed(self) -> dict:
        return json.loads(self.body.decode("utf-8"))


def _do(path: str, on_send=None) -> _H:
    h = _H(path, on_send)
    rt._serve_ds_skill_order(h)
    return h


def _write_json(path: pathlib.Path, obj: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(json.dumps(obj).encode("utf-8"))


def _snapshot(champs: dict) -> dict:
    return {"data": {slug: {"lolmath": {"skill_order": so}}
                     for slug, so in champs.items()}}


@pytest.fixture
def fake_data(tmp_path, monkeypatch):
    """A private DS root + DDragon mirror; patch 16.1.1 holds Aatrox."""
    ds_root = tmp_path / "daemon_slayer"
    ds_root.mkdir()
    (ds_root / "current.txt").write_bytes(b"16.1.1\n")
    _write_json(ds_root / "16.1.1" / "champions.json",
                _snapshot({"Aatrox": _AATROX}))
    ddragon = tmp_path / "meta" / "ddragon_champions.json"
    _write_json(ddragon, {"data": {"Aatrox": {"key": "266", "id": "Aatrox"}}})
    monkeypatch.setattr(rt, "_DS_ROOT", ds_root, raising=False)
    monkeypatch.setattr(rt, "_DDRAGON_CHAMPIONS", ddragon, raising=False)
    rt._reset_caches()
    yield {"ds_root": ds_root, "ddragon": ddragon}
    rt._reset_caches()


@pytest.fixture(autouse=True)
def _clean():
    rt._reset_caches()
    yield
    rt._reset_caches()


def _bump_mtime(path: pathlib.Path) -> None:
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))


# --- S144-T-2245: only ASCII digits reach int() ------------------------------

@pytest.mark.parametrize("token", [
    "\u00b2",            # superscript two: isdigit() True, int() refuses
    "9" * 5000,          # past CPython's 4300-digit int-string limit
])
def test_2245_unicode_or_huge_digit_token_is_a_400_not_a_500(token):
    h = _do("/api/ds-skill-order?champion=" + token)
    assert h.status == 400, h.body
    body = h.parsed()
    assert body["ok"] is False
    assert token not in h.body.decode("utf-8")


def test_2245_arabic_indic_digits_do_not_resolve_to_a_champion(fake_data):
    h = _do("/api/ds-skill-order?champion=\u0662\u0666\u0666")  # "266"
    assert h.status == 400, h.body
    assert "Aatrox" not in h.body.decode("utf-8")


def test_2245_ascii_numeric_key_still_resolves(fake_data):
    body = _do("/api/ds-skill-order?champion=266").parsed()
    assert body["ok"] is True
    assert body["champion"] == "Aatrox"


# --- S144-T-2246: a junk token is a fixed 400 that is never echoed -----------

@pytest.mark.parametrize("token", [
    "<script>x</script>",
    "Aatrox%0AFORGED log line",   # urlsplit drops a raw newline itself
    "A" * 41,
    "Kai\u2019Sa",
    "-Aatrox",
])
def test_2246_invalid_token_is_a_fixed_400_and_never_echoed(token):
    h = _do("/api/ds-skill-order?champion=" + token)
    assert h.status == 400, h.body
    assert h.parsed() == {"ok": False, "error": "invalid champion"}
    assert not rt._CACHE


@pytest.mark.parametrize("token", ["Aatrox", "MonkeyKing", "Kai'Sa",
                                   "Nunu & Willump", "Dr. Mundo", "266"])
def test_2246_valid_token_shapes_pass(token, fake_data):
    h = _do("/api/ds-skill-order?champion=" + token.replace("&", "%26"))
    assert h.status == 200, h.body


# --- S144-T-2247: snapshot + id map re-read on change ------------------------

def test_2247_missing_snapshot_then_appears_is_seen_without_restart(fake_data):
    snap = fake_data["ds_root"] / "16.1.1" / "champions.json"
    saved = snap.read_bytes()
    snap.unlink()
    first = _do("/api/ds-skill-order?champion=Aatrox")
    assert first.status == 503
    snap.write_bytes(saved)
    second = _do("/api/ds-skill-order?champion=Aatrox")
    assert second.status == 200, second.body
    assert second.parsed()["ok"] is True


def test_2247_patch_bump_is_seen_without_restart(fake_data):
    root = fake_data["ds_root"]
    assert _do("/api/ds-skill-order?champion=Aatrox").parsed()["ok"] is True
    _write_json(root / "16.2.1" / "champions.json",
                _snapshot({"Aatrox": _AATROX, "Lux": _LUX}))
    (root / "current.txt").write_bytes(b"16.2.1\n")
    body = _do("/api/ds-skill-order?champion=Lux").parsed()
    assert body["ok"] is True
    assert body["max_order"] == ["E", "Q", "W"]


def test_2247_failed_reread_keeps_last_good_snapshot(fake_data):
    snap = fake_data["ds_root"] / "16.1.1" / "champions.json"
    assert _do("/api/ds-skill-order?champion=Aatrox").parsed()["ok"] is True
    rt._reset_response_cache()
    snap.write_bytes(b"{ torn")
    _bump_mtime(snap)
    h = _do("/api/ds-skill-order?champion=Aatrox")
    assert h.status == 200, h.body
    assert h.parsed()["ok"] is True


def test_2247_transient_read_error_is_retried_on_the_next_miss(
        fake_data, monkeypatch):
    real = pathlib.Path.read_text
    failed = []

    def _flaky(self, *a, **k):
        if self.name == "champions.json" and not failed:
            failed.append(self)
            raise PermissionError(13, "sharing violation")
        return real(self, *a, **k)

    monkeypatch.setattr(pathlib.Path, "read_text", _flaky)
    first = _do("/api/ds-skill-order?champion=Aatrox")
    assert first.status == 503
    assert failed
    second = _do("/api/ds-skill-order?champion=Aatrox")
    assert second.status == 200, second.body
    assert second.parsed()["ok"] is True


def test_2247_unchanged_snapshot_is_not_reread(fake_data, monkeypatch):
    assert _do("/api/ds-skill-order?champion=Aatrox").status == 200
    rt._reset_response_cache()
    reads = []
    real = pathlib.Path.read_text

    def _spy(self, *a, **k):
        if self.name == "champions.json":
            reads.append(self)
        return real(self, *a, **k)

    monkeypatch.setattr(pathlib.Path, "read_text", _spy)
    assert _do("/api/ds-skill-order?champion=Aatrox").status == 200
    assert reads == []


def test_2247_id_map_appearing_later_resolves_numeric_key(fake_data):
    ddragon = fake_data["ddragon"]
    saved = ddragon.read_bytes()
    ddragon.unlink()
    first = _do("/api/ds-skill-order?champion=266").parsed()
    assert first["ok"] is False
    rt._reset_response_cache()
    ddragon.write_bytes(saved)
    second = _do("/api/ds-skill-order?champion=266").parsed()
    assert second["ok"] is True
    assert second["champion"] == "Aatrox"


# --- S144-T-2248: no snapshot is a 503 that is never cached ------------------

@pytest.mark.parametrize("content", [
    b"{ not json",
    b"[1, 2]",
    b'{"data": []}',
    b'{"data": {}}',
    b"\xff\xfe junk",
])
def test_2248_unusable_snapshot_is_a_503_never_cached(fake_data, content):
    snap = fake_data["ds_root"] / "16.1.1" / "champions.json"
    snap.write_bytes(content)
    h = _do("/api/ds-skill-order?champion=Aatrox")
    assert h.status == 503, h.body
    assert h.parsed() == {"ok": False, "error": "DS skill-order data unavailable"}
    assert not rt._CACHE


def test_2248_unknown_champion_with_good_snapshot_stays_200(fake_data):
    h = _do("/api/ds-skill-order?champion=NotAChampXYZ")
    assert h.status == 200
    assert h.parsed()["reason"] == "no_skill_order"


# --- S144-T-2249: current.txt fallback ----------------------------------------

@pytest.mark.parametrize("current", [
    b"\xef\xbb\xbf16.1.1\r\n",   # BOM + CRLF: the patch itself is fine
    b"",                          # empty
    b"..\\..\\x\n",               # not a patch name
    b"16.9.1\n",                  # a patch with no champions.json
    None,                         # current.txt missing
])
def test_2249_unusable_current_txt_falls_back_to_newest_snapshot(
        fake_data, current):
    path = fake_data["ds_root"] / "current.txt"
    if current is None:
        path.unlink()
    else:
        path.write_bytes(current)
    (fake_data["ds_root"] / "16.9.1").mkdir()
    h = _do("/api/ds-skill-order?champion=Aatrox")
    assert h.status == 200, h.body
    assert h.parsed()["ok"] is True


# --- S144-T-2250: a cache hit replies outside the lock -----------------------

def test_2250_cache_hit_replies_without_holding_the_cache_lock(fake_data):
    assert _do("/api/ds-skill-order?champion=Aatrox").status == 200
    seen = []
    h = _do("/api/ds-skill-order?champion=Aatrox",
            on_send=lambda: seen.append(rt._CACHE_LOCK.locked()))
    assert h.parsed()["cached"] is True
    assert seen == [False]


def test_2250_miss_replies_without_holding_any_lock(fake_data):
    seen = []
    _do("/api/ds-skill-order?champion=Aatrox",
        on_send=lambda: seen.append((rt._CACHE_LOCK.locked(),
                                     rt._CHAMPIONS_LOCK.locked())))
    assert seen == [(False, False)]


# --- S144-T-2251: a future-stamped entry is expired --------------------------

def test_2251_future_stamped_entry_is_not_served(fake_data):
    import time
    key = ("Aatrox", "SR", rt._load_snapshot()[1])
    rt._CACHE[key] = (time.monotonic() + 3600.0, {"ok": True, "champion": "Aatrox",
                                                  "mode": "SR", "stale": True})
    h = _do("/api/ds-skill-order?champion=Aatrox")
    body = h.parsed()
    assert body["cached"] is False
    assert "stale" not in body


def test_2251_future_stamped_entry_is_swept_on_write(fake_data):
    import time
    rt._CACHE[("Ghost", "SR")] = (time.monotonic() + 3600.0, {"ok": True})
    _do("/api/ds-skill-order?champion=Aatrox")
    assert ("Ghost", "SR") not in rt._CACHE


# --- S144-T-2252: strict JSON, serialised before caching ---------------------

def test_2252_non_finite_payload_is_a_fixed_500_and_never_cached(
        fake_data, monkeypatch):
    monkeypatch.setattr(rt, "_compute", lambda c, m, _champions: {
        "ok": True, "champion": c, "mode": m, "skill_order": [],
        "weird": float("nan")})
    h = _do("/api/ds-skill-order?champion=Aatrox")
    assert h.status == 500, h.body
    assert b"NaN" not in h.body
    assert h.sends == 1
    assert not rt._CACHE


def test_2252_every_reply_is_strict_json(fake_data):
    for path in ("/api/ds-skill-order", "/api/ds-skill-order?champion=%00",
                 "/api/ds-skill-order?champion=Aatrox&mode=XX",
                 "/api/ds-skill-order?champion=Aatrox",
                 "/api/ds-skill-order?champion=Aatrox"):
        h = _do(path)
        json.loads(h.body.decode("utf-8"),
                   parse_constant=lambda c: pytest.fail(f"non-strict {c}"))


# --- concurrency smoke: parallel misses on a fresh process -------------------

def test_parallel_first_requests_all_answer_ok(fake_data):
    results = []

    def _one():
        results.append(_do("/api/ds-skill-order?champion=Aatrox").status)

    threads = [threading.Thread(target=_one, name=f"sso-{i}") for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert results == [200] * 8


def test_this_file_is_ascii_lf():
    raw = pathlib.Path(__file__).read_bytes()
    assert all(b < 0x80 for b in raw)
    assert b"\r\n" not in raw
