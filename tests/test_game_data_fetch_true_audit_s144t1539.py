"""True-audit of lib/game_data/fetch.py (s144 lane true-audit, S144-T-1539..1542).

Every client here is an in-process fake; nothing touches the network.

- S144-T-1539: the patch name comes from the DDragon version feed (or the
  caller) and is spliced into the cache path, the source urls and - through
  ``Build.version`` - the build directory. A feed entry such as ``..`` or
  ``x/../../y`` used to write cache bodies OUTSIDE ``cache_dir``. A version
  that is not a plain dotted name is now refused before any source is read,
  and a source id that is not a plain name is a ValueError.
- S144-T-1540: a cached body that no longer parses (a stricter parser, a
  hand-edited cache) used to fail every later run with MissingSourceError
  until someone deleted the cache by hand. It is now re-fetched once and the
  good body replaces the stale one.
- S144-T-1541: a cache entry that exists but cannot be read raised a raw
  OSError out of ``fetch``; it is now a cache miss.
- S144-T-1542: a cache write that fails (disk full, a locked file) raised a
  raw OSError after every source had parsed, losing a complete fetch; it is
  now counted in ``Fetched.cache_write_failures``, logged, and the fetch
  returns.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from lib.game_data import fetch as gd_fetch
from lib.game_data.sources import DDRAGON_VERSIONS_URL, Source, SourceParseError
from lib.http.client import Response


class FakeClient:
    offline = True

    def __init__(self, bodies: dict[str, bytes]) -> None:
        self.bodies = dict(bodies)
        self.calls: list[str] = []

    def get(self, url: str, **_kw) -> Response:
        self.calls.append(url)
        if url not in self.bodies:
            raise LookupError(url)
        return Response(200, {}, self.bodies[url], url)


def _feed(*versions: str) -> bytes:
    return json.dumps(list(versions)).encode("utf-8")


def _parse_ok(bodies):
    body = bodies["main"]
    if body != b"GOOD":
        raise SourceParseError(f"bad body {body!r}")
    return {"champions": {}, "items": {}, "version": None}


def _src(sid: str = "fake", parse=_parse_ok) -> Source:
    return Source(
        id=sid,
        kind="official",
        era_addressable=True,
        terms="test",
        urls=lambda v: {"main": f"https://example.test/{v}/main.json"},
        parse=parse,
    )


def _client(version: str, body: bytes = b"GOOD") -> FakeClient:
    return FakeClient({
        DDRAGON_VERSIONS_URL: _feed(version),
        f"https://example.test/{version}/main.json": body,
    })


def _files_under(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.is_file())


# ----------------------------------------------------------- S144-T-1539


@pytest.mark.parametrize("bad", [
    "..",
    ".",
    "x/../../escaped",
    "..\\..\\escaped",
    "16.19.1/../../escaped",
    "16.19.",
    ".16",
    "16..19",
    "16.19.1?x=1",
    "C:escaped",
    "CON",
    "nul.1",
    "a" * 65,
])
def test_unsafe_feed_version_is_refused_before_any_source_is_read(tmp_path, bad):
    cache = tmp_path / "sandbox" / "cache"
    client = _client(bad)
    with pytest.raises(gd_fetch.MissingSourceError, match="patch name"):
        gd_fetch.fetch(None, client=client, cache_dir=cache, sources=[_src()])
    # Only the version feed was read and nothing was written anywhere.
    assert client.calls == [DDRAGON_VERSIONS_URL]
    assert _files_under(tmp_path) == []


def test_unsafe_requested_patch_present_in_the_feed_is_refused(tmp_path):
    client = FakeClient({DDRAGON_VERSIONS_URL: _feed("16.19.1", "../../escaped")})
    with pytest.raises(gd_fetch.MissingSourceError, match="patch name"):
        gd_fetch.fetch("../../escaped", client=client, cache_dir=tmp_path / "c", sources=[_src()])
    assert _files_under(tmp_path) == []


def test_unsafe_older_feed_entry_does_not_block_the_newest_patch(tmp_path):
    client = FakeClient({
        DDRAGON_VERSIONS_URL: _feed("16.19.1", "../junk"),
        "https://example.test/16.19.1/main.json": b"GOOD",
    })
    out = gd_fetch.fetch(None, client=client, cache_dir=tmp_path / "c", sources=[_src()])
    assert out.version == "16.19.1"
    assert set(out.parsed) == {"fake"}


@pytest.mark.parametrize("good", ["16.19.1", "lolpatch_3.7", "0.151.2", "9.9.9"])
def test_real_feed_shapes_are_accepted_and_cached_under_cache_dir(tmp_path, good):
    cache = tmp_path / "cache"
    out = gd_fetch.fetch(None, client=_client(good), cache_dir=cache, sources=[_src()])
    assert out.version == good
    files = _files_under(tmp_path)
    assert len(files) == 1
    assert files[0].resolve().is_relative_to((cache / good / "fake").resolve())


@pytest.mark.parametrize("bad_id", ["..", "a/b", "a\\b", "", "x/../.."])
def test_unsafe_source_id_is_a_value_error_and_writes_nothing(tmp_path, bad_id):
    with pytest.raises(ValueError, match="source id"):
        gd_fetch.fetch(None, client=_client("16.19.1"), cache_dir=tmp_path / "c",
                       sources=[_src(bad_id)])
    assert _files_under(tmp_path) == []


@pytest.mark.parametrize("version,sid", [("..", "fake"), ("16.19.1", "../.."), ("x/../..", "s")])
def test_cache_path_never_leaves_cache_dir(tmp_path, version, sid):
    """The containment check behind _plain_name, exercised directly."""
    with pytest.raises(ValueError, match="escapes cache_dir"):
        gd_fetch._cache_path(tmp_path / "cache", version, sid, "https://example.test/x")


# ----------------------------------------------------------- S144-T-1540


def test_stale_cached_body_is_refetched_and_replaced(tmp_path):
    cache = tmp_path / "cache"
    client = _client("16.19.1")
    gd_fetch.fetch(None, client=client, cache_dir=cache, sources=[_src()])
    [cached] = _files_under(cache)
    cached.write_bytes(b"STALE")  # what a stricter parser would now refuse

    client.calls.clear()
    out = gd_fetch.fetch(None, client=client, cache_dir=cache, sources=[_src()])
    assert set(out.parsed) == {"fake"}
    assert client.calls == [DDRAGON_VERSIONS_URL, "https://example.test/16.19.1/main.json"]
    assert out.fetched == 1
    assert out.cache_hits == 0
    assert cached.read_bytes() == b"GOOD"


def test_stale_cache_and_bad_upstream_still_fail_loudly_and_keep_nothing(tmp_path):
    cache = tmp_path / "cache"
    gd_fetch.fetch(None, client=_client("16.19.1"), cache_dir=cache, sources=[_src()])
    [cached] = _files_under(cache)
    cached.write_bytes(b"STALE")
    with pytest.raises(gd_fetch.MissingSourceError, match="fake"):
        gd_fetch.fetch(None, client=_client("16.19.1", b"ALSO BAD"), cache_dir=cache,
                       sources=[_src()])
    # The bad network body is never cached over the stale one.
    assert cached.read_bytes() == b"STALE"


def test_fresh_body_that_fails_to_parse_is_not_refetched(tmp_path):
    client = _client("16.19.1", b"BAD")
    with pytest.raises(gd_fetch.MissingSourceError, match="fake"):
        gd_fetch.fetch(None, client=client, cache_dir=tmp_path / "c", sources=[_src()])
    # One request for the feed, one for the body: no retry loop on a fresh body.
    assert client.calls == [DDRAGON_VERSIONS_URL, "https://example.test/16.19.1/main.json"]


def test_good_cache_is_still_served_without_a_request(tmp_path):
    cache = tmp_path / "cache"
    client = _client("16.19.1")
    gd_fetch.fetch(None, client=client, cache_dir=cache, sources=[_src()])
    client.calls.clear()
    out = gd_fetch.fetch(None, client=client, cache_dir=cache, sources=[_src()])
    assert client.calls == [DDRAGON_VERSIONS_URL]
    assert out.cache_hits == 1
    assert out.fetched == 0


# ----------------------------------------------------------- S144-T-1541


def test_unreadable_cache_entry_is_a_cache_miss(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    client = _client("16.19.1")
    gd_fetch.fetch(None, client=client, cache_dir=cache, sources=[_src()])
    [cached] = _files_under(cache)

    real = Path.read_bytes

    def locked(self):
        if self == cached:
            raise PermissionError(13, "locked")
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", locked)
    client.calls.clear()
    out = gd_fetch.fetch(None, client=client, cache_dir=cache, sources=[_src()])
    assert set(out.parsed) == {"fake"}
    assert out.fetched == 1
    assert out.cache_hits == 0


# ----------------------------------------------------------- S144-T-1542


def test_failed_cache_write_keeps_the_fetch_and_is_counted(tmp_path, monkeypatch, caplog):
    def boom(path, data):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(gd_fetch, "_atomic_write_bytes", boom)
    with caplog.at_level(logging.WARNING, logger="rc.game_data.fetch"):
        out = gd_fetch.fetch(None, client=_client("16.19.1"), cache_dir=tmp_path / "c",
                             sources=[_src()])
    assert set(out.parsed) == {"fake"}
    assert out.cache_write_failures == 1
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "fake" in warnings[0].getMessage()


def test_cache_write_failures_defaults_to_zero(tmp_path):
    out = gd_fetch.fetch(None, client=_client("16.19.1"), cache_dir=tmp_path / "c",
                         sources=[_src()])
    assert out.cache_write_failures == 0
