"""Lane 8 true-audit (s144 cycle 474, S144-T-1764..1765): dashboard/routes_skins.py.

GET /api/skins?champion=<Slug>[&skin=<id>] answers ``{champion, count,
skins[], chromas[]}`` for ONE champion. Two places where the payload did not
mean what it says:

- S144-T-1764: ``champion`` was the raw query value echoed back verbatim, so
  ``?champion=<img src=x onerror=...>`` came back as a markup string (and a
  5000-character value came back whole) in a field a panel would print next
  to the pick. The echo is now the slug only when it is a valid champion slug
  (core.skins ``_NAME_RE``), else "".
- S144-T-1765: ``chromas`` were looked up for ANY skin id, so
  ``?champion=Foo&skin=<another champion's skin id>`` answered Foo's skin list
  next to the other champion's chroma list. Chromas are now served only for a
  skin that is in this champion's ``skins[]``.

Synthetic fixtures only (no Riot data, no real ids).
"""
from __future__ import annotations

import json

from dashboard import routes_skins


def _detail(tmp_path, slug="Foo"):
    d = tmp_path / "champion_detail"
    d.mkdir(exist_ok=True)
    raw = [
        {"id": "1000", "num": 0, "name": "default", "chromas": False},
        {"id": "1001", "num": 1, "name": "Alpha Foo", "chromas": True},
    ]
    (d / f"{slug}.json").write_text(
        json.dumps({"data": {slug: {"skins": raw}}}), encoding="utf-8")
    return d


def _cache(tmp_path):
    c = tmp_path / "cdragon.json"
    c.write_text(json.dumps({
        "1001": {"name": "Alpha Foo", "chromas": [{"id": 1010, "name": "Ruby"}]},
        "2001": {"name": "Alpha Bar", "chromas": [{"id": 2010, "name": "Jade"}]},
    }), encoding="utf-8")
    return c


class _H:
    def __init__(self, path):
        self.path = path
        self.sent = None

    def _send(self, status, body, ctype):
        self.sent = (status, json.loads(body), ctype)


# S144-T-1764 - the champion echo

def test_markup_champion_is_not_echoed(tmp_path):
    d = _detail(tmp_path)
    out = routes_skins.build_payload({"champion": ["<b>x</b>"]}, detail_dir=d)
    assert out["champion"] == ""
    assert out["skins"] == [] and out["count"] == 0 and out["chromas"] == []


def test_markup_champion_is_not_echoed_over_http():
    h = _H("/api/skins?champion=%3Cimg%20src%3Dx%20onerror%3Dalert(1)%3E")
    routes_skins._serve_skins(h)
    status, body, ctype = h.sent
    assert status == 200 and ctype == "application/json"
    assert body["champion"] == ""
    assert "<" not in json.dumps(body)


def test_oversized_champion_is_not_echoed(tmp_path):
    d = _detail(tmp_path)
    out = routes_skins.build_payload({"champion": ["A" * 5000]}, detail_dir=d)
    assert out["champion"] == ""


def test_path_shaped_champion_is_not_echoed(tmp_path):
    d = _detail(tmp_path)
    for bad in ("../Foo", "Foo.json", "Foo Bar", "Foo\n", ""):
        assert routes_skins.build_payload(
            {"champion": [bad]}, detail_dir=d)["champion"] == "", bad


def test_valid_slug_is_still_echoed(tmp_path):
    """Characterization: a well-formed slug is echoed even when the champion
    is unknown (the UI keys on it); only the skin list is empty."""
    d = _detail(tmp_path)
    assert routes_skins.build_payload(
        {"champion": ["Foo"]}, detail_dir=d)["champion"] == "Foo"
    out = routes_skins.build_payload({"champion": ["Nope"]}, detail_dir=d)
    assert out["champion"] == "Nope" and out["skins"] == []


# S144-T-1765 - chromas belong to a skin of THIS champion

def test_other_champions_skin_gets_no_chromas(tmp_path):
    d, c = _detail(tmp_path), _cache(tmp_path)
    out = routes_skins.build_payload(
        {"champion": ["Foo"], "skin": ["2001"]}, detail_dir=d, cache=c)
    assert [s["id"] for s in out["skins"]] == [1000, 1001]
    assert out["chromas"] == []


def test_skin_without_champion_gets_no_chromas(tmp_path):
    d, c = _detail(tmp_path), _cache(tmp_path)
    out = routes_skins.build_payload({"skin": ["1001"]}, detail_dir=d, cache=c)
    assert out == {"champion": "", "count": 0, "skins": [], "chromas": []}


def test_own_skin_still_gets_its_chromas(tmp_path):
    """Characterization: the champion's own skin, given as digits, keeps its
    chroma list (the s156 contract)."""
    d, c = _detail(tmp_path), _cache(tmp_path)
    out = routes_skins.build_payload(
        {"champion": ["Foo"], "skin": ["1001"]}, detail_dir=d, cache=c)
    assert out["count"] == 1
    assert out["chromas"] == [{"id": 1010, "name": "Ruby"}]


def test_junk_skin_values_get_no_chromas(tmp_path):
    d, c = _detail(tmp_path), _cache(tmp_path)
    for bad in ("", "0", "-1001", "1001.0", " 1001", "abc", "9" * 40):
        out = routes_skins.build_payload(
            {"champion": ["Foo"], "skin": [bad]}, detail_dir=d, cache=c)
        assert out["chromas"] == [], bad
