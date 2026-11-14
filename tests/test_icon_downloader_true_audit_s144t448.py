"""True-audit s144t448 of lib/icons/downloader.py (S144-T-1629..1632).

The module is LATENT for IconDownloader / download_all (re-exported by
lib/icons/__init__.py, called by no production module - see the RM-359
reachability note in tests/test_icon_downloader_rune_path_guard.py), but its
`_safe_basename` / `_looks_like_image` are imported by
scripts/cache_ddragon_assets.py and scripts/data_pipeline.py, which write the
icon dirs the dashboard serves. So the validator half is live.

S144-T-1629 `_safe_basename` accepted Windows-hostile names: an NTFS stream
    name ("Ahri.png:x" writes a hidden stream on Ahri.png, not a new file),
    a ':' anywhere ("ab:c.png"; a posix basename also let "C:x.png" through on
    Linux CI), a reserved DOS device stem ("CON.png", "nul.png", "COM1.png"),
    a trailing dot or space (Win32 strips it, so "Ahri.png." aliases
    "Ahri.png") and the Win32-invalid characters <>"|?*.
S144-T-1630 one malformed DDragon row (a null meta, a string `image`, a null
    tree, a string `slots`, a null rune) raised AttributeError out of
    champions() / spells() / items() / runes() and so out of download_all(),
    losing every other icon of the run.
S144-T-1631 a failed write (PermissionError, a directory where the icon
    should be, disk full) raised out of _download and aborted the whole run;
    and a DIRECTORY at the target was counted as an already-cached icon.
S144-T-1632 an icon name with a non-image extension ("x.exe", "x.html") was
    written into the icon cache when its body carried PNG magic.
"""
from __future__ import annotations

import logging

import pytest

import lib.icons.downloader as dl
from lib.http.client import Response

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


class _Client:
    def __init__(self, body=PNG, status=200):
        self.body, self.status, self.urls = body, status, []

    def get(self, url, timeout=None):
        self.urls.append(url)
        return Response(self.status, {}, self.body, url)


class _DD:
    version = "16.15.1"

    def __init__(self, champions=None, spells=None, items=None, runes=None):
        self._c = champions if champions is not None else {"data": {}}
        self._s = spells if spells is not None else {"data": {}}
        self._i = items if items is not None else {"data": {}}
        self._r = runes if runes is not None else []

    def champions(self):
        return self._c

    def summoner_spells(self):
        return self._s

    def items(self):
        return self._i

    def runes(self):
        return self._r


def _make(monkeypatch, tmp_path, dd, client=None):
    client = client or _Client()
    monkeypatch.setattr(dl, "get_client", lambda: client)
    monkeypatch.setattr(dl, "DDragon", lambda version=None: dd)
    monkeypatch.setattr(dl, "ICONS_ROOT", tmp_path / "icons")
    return dl.IconDownloader(), client


# --- S144-T-1629: Windows-hostile basenames --------------------------------

HOSTILE_WIN = [
    "Ahri.png:x",          # NTFS alternate data stream on Ahri.png
    "Ahri.png:x:$DATA",
    "ab:c.png",            # ':' with no drive shape
    "C:x.png",             # drive-relative (posix basename keeps it)
    "CON.png", "con.png", "PRN.png", "AUX.png", "NUL.png", "nul.tar.png",
    "COM1.png", "lpt9.png", "CON", "CON .png", "COM" + chr(0xB9) + ".png",
    "Ahri.png.", "Ahri.png ", "Ahri.png. ",
    "a<b.png", "a>b.png", 'a"b.png', "a|b.png", "a?b.png", "a*b.png",
]


@pytest.mark.parametrize("bad", HOSTILE_WIN)
def test_safe_basename_rejects_windows_hostile_names(bad):
    assert dl._safe_basename(bad) is None


@pytest.mark.parametrize("good", [
    "Ahri.png", "MonkeyKing.png", "SummonerFlash.png", "1001.png",
    "7200_Domination.png", "Electrocute.png", "Aatrox_0.jpg",
    "CONQ.png", "Console.png", "COM10.png", "LPT.png", "Nunu.png",
])
def test_safe_basename_keeps_legitimate_ddragon_names(good):
    assert dl._safe_basename(good) == good


def test_safe_relpath_rejects_a_stream_segment():
    assert dl._safe_relpath("perk-images/Styles/Electrocute.png:x") is None
    assert dl._safe_relpath("perk-images/CON/Electrocute.png") is None
    ok = "perk-images/Styles/Domination/Electrocute/Electrocute.png"
    assert dl._safe_relpath(ok) == ok


def test_champions_never_writes_a_stream_or_device_name(monkeypatch, tmp_path):
    dd = _DD(champions={"data": {
        "Evil": {"image": {"full": "Ahri.png:x"}},
        "Dev": {"image": {"full": "CON.png"}},
        "Ahri": {"image": {"full": "Ahri.png"}},
    }})
    d, client = _make(monkeypatch, tmp_path, dd)
    assert d.champions() == 1
    assert client.urls == [f"{dl.DDRAGON_CDN}/16.15.1/img/champion/Ahri.png"]
    assert sorted(p.name for p in (tmp_path / "icons" / "champion").iterdir()) == [
        "Ahri.png"]


# --- S144-T-1630: one malformed row must not end the run --------------------

@pytest.mark.parametrize("bad_meta", [
    None, "x", 5, ["image"], {"image": "Ahri.png"}, {"image": ["x"]},
    {"image": {"full": 7}}, {"image": None},
])
@pytest.mark.parametrize("method,kind,attr", [
    ("champions", "champion", "champions"),
    ("spells", "spell", "spells"),
    ("items", "item", "items"),
])
def test_a_malformed_row_is_skipped_not_fatal(monkeypatch, tmp_path, bad_meta,
                                              method, kind, attr):
    payload = {"data": {"Bad": bad_meta, "Good": {"image": {"full": "Good.png"}}}}
    dd = _DD(**{attr: payload})
    d, _client = _make(monkeypatch, tmp_path, dd)
    assert getattr(d, method)() == 1
    assert (tmp_path / "icons" / kind / "Good.png").read_bytes() == PNG


@pytest.mark.parametrize("payload", [None, [], "x", {"data": None},
                                     {"data": []}, {"data": "x"}])
def test_a_non_dict_envelope_yields_zero_not_a_crash(monkeypatch, tmp_path, payload):
    dd = _DD()
    dd._c = payload
    d, client = _make(monkeypatch, tmp_path, dd)
    assert d.champions() == 0
    assert client.urls == []


GOOD_RUNE = "perk-images/Styles/Domination/Electrocute/Electrocute.png"


@pytest.mark.parametrize("bad_tree", [
    None, "x", 5,
    {"icon": 7, "slots": "x"},
    {"slots": 5},
    {"slots": {"runes": []}},
    {"slots": [None, "x", {"runes": "x"}, {"runes": [None, 3, {"icon": 9}]}]},
    {"slots": [{"runes": 5}]},
])
def test_a_malformed_rune_tree_is_skipped_not_fatal(monkeypatch, tmp_path, bad_tree):
    runes = [bad_tree, {"icon": "perk-images/Styles/7200_Domination.png",
                        "slots": [{"runes": [{"icon": GOOD_RUNE}]}]}]
    d, _client = _make(monkeypatch, tmp_path, _DD(runes=runes))
    assert d.runes() == 2
    out = tmp_path / "icons" / "rune"
    assert sorted(p.name for p in out.iterdir()) == [
        "7200_Domination.png", "Electrocute.png"]


@pytest.mark.parametrize("payload", [None, {}, {"data": []}, "x", 5])
def test_a_non_list_rune_payload_yields_zero(monkeypatch, tmp_path, payload):
    d, client = _make(monkeypatch, tmp_path, _DD(runes=payload))
    assert d.runes() == 0
    assert client.urls == []


def test_download_all_survives_a_malformed_row_in_every_kind(monkeypatch, tmp_path):
    dd = _DD(
        champions={"data": {"X": None, "Ahri": {"image": {"full": "Ahri.png"}}}},
        spells={"data": {"X": "s", "F": {"image": {"full": "SummonerFlash.png"}}}},
        items={"data": {"X": {"image": "i"}, "1001": {"image": {"full": "1001.png"}}}},
        runes=[None, {"icon": GOOD_RUNE, "slots": None}],
    )
    monkeypatch.setattr(dl, "get_client", lambda: _Client())
    monkeypatch.setattr(dl, "DDragon", lambda version=None: dd)
    monkeypatch.setattr(dl, "ICONS_ROOT", tmp_path / "icons")
    assert dl.download_all() == {"version": "16.15.1", "champions": 1,
                                 "spells": 1, "items": 1, "runes": 1}


# --- S144-T-1631: a failed write is one failed icon -------------------------

def test_a_write_oserror_is_one_failed_icon_not_a_crashed_run(monkeypatch, tmp_path,
                                                             caplog):
    calls = []

    def _flaky_write(path, data):
        calls.append(path.name)
        if path.name == "Ahri.png":
            raise PermissionError(13, "denied", str(path))
        path.write_bytes(data)

    monkeypatch.setattr(dl, "_atomic_write_bytes", _flaky_write)
    dd = _DD(champions={"data": {
        "Ahri": {"image": {"full": "Ahri.png"}},
        "Zed": {"image": {"full": "Zed.png"}},
    }})
    d, _client = _make(monkeypatch, tmp_path, dd)
    with caplog.at_level(logging.WARNING, logger="lib.icons"):
        assert d.champions() == 1
    assert calls == ["Ahri.png", "Zed.png"]
    assert (tmp_path / "icons" / "champion" / "Zed.png").read_bytes() == PNG
    assert any("Ahri.png" in r.getMessage() and "write failed" in r.getMessage()
               for r in caplog.records)


def test_a_directory_at_the_target_is_not_a_cached_icon(monkeypatch, tmp_path, caplog):
    d, client = _make(monkeypatch, tmp_path, _DD())
    target = tmp_path / "Ahri.png"
    target.mkdir()
    with caplog.at_level(logging.WARNING, logger="lib.icons"):
        assert d._download("https://ddragon/Ahri.png", target, force=False) is False
    # It was NOT silently treated as cached: the fetch happened and the
    # failed write was logged, and nothing raised.
    assert client.urls == ["https://ddragon/Ahri.png"]
    assert target.is_dir()
    assert any("write failed" in r.getMessage() for r in caplog.records)


def test_an_existing_file_is_still_skipped_without_a_fetch(monkeypatch, tmp_path):
    d, client = _make(monkeypatch, tmp_path, _DD())
    target = tmp_path / "Ahri.png"
    target.write_bytes(b"old")
    assert d._download("https://ddragon/Ahri.png", target, force=False) is False
    assert client.urls == []
    assert target.read_bytes() == b"old"


def test_a_non_os_error_from_the_writer_still_raises(monkeypatch, tmp_path):
    def _bug(path, data):
        raise TypeError("a real bug")

    monkeypatch.setattr(dl, "_atomic_write_bytes", _bug)
    d, _client = _make(monkeypatch, tmp_path, _DD())
    with pytest.raises(TypeError):
        d._download("https://ddragon/Ahri.png", tmp_path / "Ahri.png", force=True)


# --- S144-T-1632: only image extensions land in the icon cache --------------

@pytest.mark.parametrize("name", ["evil.exe", "evil.html", "evil.svg", "evil",
                                  "desktop.ini", "evil.png.lnk"])
def test_a_non_image_extension_is_never_fetched_or_written(monkeypatch, tmp_path,
                                                          name):
    dd = _DD(items={"data": {"X": {"image": {"full": name}}}})
    d, client = _make(monkeypatch, tmp_path, dd)
    assert d.items() == 0
    assert client.urls == []
    assert list((tmp_path / "icons" / "item").iterdir()) == []


@pytest.mark.parametrize("name", ["Ahri.png", "Ahri.PNG", "Ahri_0.jpg", "x.jpeg"])
def test_image_extensions_are_still_written(monkeypatch, tmp_path, name):
    dd = _DD(champions={"data": {"X": {"image": {"full": name}}}})
    d, _client = _make(monkeypatch, tmp_path, dd)
    assert d.champions() == 1
