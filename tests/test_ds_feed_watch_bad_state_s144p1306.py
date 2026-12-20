"""S144-P-1306: tools/ds_feed_watch.py never hides an entry behind a bad date.

The changelog compare is a string compare. "20261004" and "2026-W40-7" sort above
every later YYYY-MM-DD date of 2026, and the "None" read from a null sorts above
every date, so the run printed "new entries: none" over real ones. `--ack` stored
the first two as typed, because date.fromisoformat takes both. A file the tool
cannot use now ends the run with one error line, before any request.

Every test drives a fake HTTP layer; nothing here touches the network.
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import ds_feed_watch as fw

ORIGIN = "https://upstream.example.test"
CHUNK = ORIGIN + "/_next/static/chunks/aaa.js"
BLOCKS_KEY = "refl" + fw.DATA_BLOCKS_SUFFIX
# Deep enough that json.loads raises RecursionError (CPython 3.14: 15000 does).
TOO_DEEP = "[" * 200_000 + "]" * 200_000


class FakeHttp:
    """Serve one chunk and a changelog with one entry, and count the calls."""

    def __init__(self):
        self.calls = []
        self.routes = {CHUNK: b"chunk", ORIGIN + fw.CHANGELOG_PATH: b"2026-10-05"}

    def head(self, url):
        self.calls.append(url)
        return 200 if url in self.routes else 404

    def get(self, url):
        self.calls.append(url)
        body = self.routes.get(url)
        return (200, body) if body else (404, b"")


def _manifest_doc():
    return {"engine": "daemon_slayer", "sources": {BLOCKS_KEY: {"a": CHUNK}}}


@pytest.fixture
def files(tmp_path):
    manifest, watch_file = tmp_path / "manifest.json", tmp_path / "watch.json"
    manifest.write_bytes(json.dumps(_manifest_doc()).encode("ascii"))
    watch_file.write_bytes(b'{"changelog_high_water": "2026-10-01", "_note": "n"}')
    return manifest, watch_file


def _run(files, http, *argv):
    return fw.run(list(argv), http=http, manifest=files[0], watch_file=files[1])


def _refused(files, capsys, bad, *argv):
    """Assert exit 2, one error line naming the bad file, and nothing touched."""
    before, http = [f.read_bytes() for f in files], FakeHttp()
    with pytest.raises(SystemExit) as exc:
        _run(files, http, *argv)
    err = capsys.readouterr().err
    assert exc.value.code == 2
    assert str(bad) in err.strip().splitlines()[-1]
    assert http.calls == []
    assert [f.read_bytes() for f in files] == before


@pytest.mark.parametrize("typed", ["20261004", "2026-W40-7", "2026-10-04"])
def test_ack_stores_the_iso_form_so_a_later_entry_is_still_new(files, capsys, typed):
    assert _run(files, FakeHttp(), "--ack", typed) == 0
    assert "high-water -> 2026-10-04" in capsys.readouterr().out
    assert json.loads(files[1].read_bytes()) == {
        "changelog_high_water": "2026-10-04", "_note": "n"}
    assert _run(files, FakeHttp()) == 0
    assert "new entries: 2026-10-05" in capsys.readouterr().out


def test_a_stored_compact_date_is_read_as_its_iso_form(files, capsys):
    files[1].write_bytes(b'{"changelog_high_water": "20261004"}')
    assert _run(files, FakeHttp()) == 0
    assert "new entries: 2026-10-05" in capsys.readouterr().out


NOT_DATES = [b"null", b"20261004", b'"soon"', b'""', b'["2026-10-04"]']


@pytest.mark.parametrize("value", NOT_DATES)
def test_a_high_water_that_is_not_a_date_is_refused(files, capsys, value):
    files[1].write_bytes(b'{"changelog_high_water": ' + value + b"}")
    _refused(files, capsys, files[1])


BAD_BODIES = [b"{", b"[]", b"null", b"\xff\xfe", TOO_DEEP.encode("ascii")]
BAD_IDS = ["truncated", "list", "null", "not-utf8", "too-deep"]


@pytest.mark.parametrize("argv", [(), ("--ack", "2026-10-04")], ids=["report", "ack"])
@pytest.mark.parametrize("body", BAD_BODIES, ids=BAD_IDS)
def test_an_unusable_watch_file_is_one_error_line(files, capsys, body, argv):
    files[1].write_bytes(body)
    _refused(files, capsys, files[1], *argv)


def test_a_watch_file_without_the_key_is_refused(files, capsys):
    files[1].write_bytes(b"{}")
    _refused(files, capsys, files[1])


@pytest.mark.parametrize("argv", [(), ("--record",)], ids=["report", "record"])
@pytest.mark.parametrize("body", BAD_BODIES, ids=BAD_IDS)
def test_an_unusable_manifest_is_one_error_line(files, capsys, body, argv):
    files[0].write_bytes(body)
    _refused(files, capsys, files[0], *argv)


def test_a_missing_manifest_is_one_error_line(files, capsys, tmp_path):
    missing = tmp_path / "absent" / "manifest.json"
    with pytest.raises(SystemExit) as exc:
        _run((missing, files[1]), FakeHttp())
    assert exc.value.code == 2
    assert str(missing) in capsys.readouterr().err.strip().splitlines()[-1]


def test_files_saved_with_a_bom_are_read_whole(files, capsys):
    for f in files:
        f.write_bytes(b"\xef\xbb\xbf" + f.read_bytes())
    assert _run(files, FakeHttp(), "--record") == 0
    assert "new entries: 2026-10-05" in capsys.readouterr().out
    src = json.loads(files[0].read_bytes())["sources"]
    assert src[fw.HASHES_KEY]["a"]["status"] == 200


@pytest.mark.parametrize("prior", [["x"], "x", 3])
def test_a_prior_hash_table_of_the_wrong_shape_counts_as_none(files, prior):
    doc = _manifest_doc()
    doc["sources"][fw.HASHES_KEY] = prior
    files[0].write_bytes(json.dumps(doc).encode("ascii"))
    assert _run(files, FakeHttp(), "--record") == 0
    assert list(json.loads(files[0].read_bytes())["sources"][fw.HASHES_KEY]) == ["a"]
