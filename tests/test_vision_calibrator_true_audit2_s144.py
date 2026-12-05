"""Lane 8 true-audit, second pass (s144): dashboard/routes_vision_calibrator.py.

The first pass (c4ebc1d8f0 era, tests/test_vision_calibrator_true_audit_s144.py)
hardened the WRITE side: a POST can no longer persist a junk box. The READ
side still served whatever the regions file or the active profile held, and
the calibrator page saves back exactly what it loaded. Findings, each pinned
by a test that was red before the fix:

S144-T-2639  GET /api/vision-regions (plain and ?source=profile) forwarded the
    stored regions unchecked. A non-object regions value or one NaN
    coordinate (``json.loads`` reads NaN from the file) made the whole GET a
    500 (``_send_json`` refuses NaN; ``.items()`` on a list raises), and a
    junk box (a string, a 3-list, a bool, an inverted or off-range box) went
    to the page, whose layout() destructures every box and whose save then
    answered 400 for the WHOLE set - one bad row locked the operator out of
    saving any calibration from the page. The legacy-seed path swallowed the
    scale error and forwarded the raw junk box. Now every served box passes
    the same check a save applies; a refused entry is dropped and counted in
    ``invalid_regions`` (absent when zero, so a clean answer is unchanged).
S144-T-2640  The profile ``base`` was forwarded unchecked: a NaN base made the
    GET a 500, a string / zero / negative / short base went to the page.
    Now it passes ``vp.validate_base`` or is served as null (the page then
    maps boxes on the frame's own size, as it already does for a missing
    base).
S144-T-2641  ``validate_regions`` accepted a name with leading or trailing
    spaces. Region names are keys the OCR readers look up exactly, and a save
    replaces the whole set, so a typed " hp" silently replaced the real "hp"
    with a region nothing reads. Such a name is now refused on save and
    dropped on read.
"""
from __future__ import annotations

import json

import pytest

from core import vision_profiles as vp
from dashboard import routes_vision_calibrator as vc


def _strict(body: bytes):
    """Parse a response the way a browser does: NaN / Infinity are errors."""
    def _refuse(tok):
        raise ValueError(f"non-JSON constant {tok}")
    return json.loads(body.decode("utf-8"), parse_constant=_refuse)


class _FakeHandler:
    def __init__(self, path: str = "/api/vision-regions"):
        self.path = path
        self.sent = None

    def _send(self, code, body, ctype):
        self.sent = (code, body, ctype)

    @property
    def code(self):
        return self.sent[0]

    @property
    def payload(self):
        return _strict(self.sent[1])


_GOOD = {"hp": [10, 20, 110, 40], "gold": [200, 5, 260, 25]}

# Junk entries a hand-edited or damaged file can hold. Each is refused by
# validate_regions, so each must never reach the page.
_JUNK_BOXES = [
    "10,20,110,40",
    [10, 20, 110],
    [10, 20, 110, 40, 5],
    [True, 0, 5, 5],
    [10, "20", 110, 40],
    [110, 20, 10, 40],
    [10, 40, 110, 20],
    [-1, 0, 5, 5],
    [0, 0, 5, 10001],
    {"x1": 1, "y1": 2, "x2": 3, "y2": 4},
    None,
    7,
    [float("nan"), 0, 5, 5],
    [0, 0, float("inf"), 5],
]


def _profile(monkeypatch, regions, base=(2560, 1440), source="profile"):
    monkeypatch.setattr(vp, "load_profile", lambda *a, **k: {
        "config_key": "cfg", "base": list(base) if isinstance(base, tuple)
        else base, "regions": regions, "source": source})
    monkeypatch.setattr(vp, "load_reference", lambda *a, **k: {
        "ok": True, "width": 2560, "height": 1440})


def _get(path="/api/vision-regions?source=profile"):
    h = _FakeHandler(path)
    vc._serve_regions_get(h)
    return h


# -- S144-T-2639 junk stored entries ---------------------------------------

@pytest.mark.parametrize("box", _JUNK_BOXES, ids=range(len(_JUNK_BOXES)))
def test_t2639_profile_get_drops_a_junk_box_and_keeps_the_rest(box, monkeypatch):
    _profile(monkeypatch, {**_GOOD, "bad": box})
    h = _get()
    assert h.code == 200
    p = h.payload
    assert p["regions"] == _GOOD
    assert p["invalid_regions"] == 1


@pytest.mark.parametrize("box", _JUNK_BOXES, ids=range(len(_JUNK_BOXES)))
def test_t2639_legacy_seed_get_drops_a_junk_box_and_scales_the_rest(
        box, monkeypatch):
    _profile(monkeypatch, {**_GOOD, "bad": box}, base=(1920, 1080),
             source="legacy_seed")
    h = _get()
    assert h.code == 200
    p = h.payload
    sx, sy = 2560 / 1920, 1440 / 1080
    assert p["regions"] == {
        k: [round(b[0] * sx), round(b[1] * sy), round(b[2] * sx),
            round(b[3] * sy)] for k, b in _GOOD.items()}
    assert p["invalid_regions"] == 1
    assert p["seeded"] is True


def test_t2639_a_legacy_box_that_scaling_collapses_is_dropped(monkeypatch):
    """A 640x360 reference scales the 1080p seed by 1/3: a 1-px box rounds to
    zero area, which a save would refuse, so it is not served."""
    _profile(monkeypatch, {"hp": [0, 0, 300, 300], "tiny": [0, 0, 1, 1]},
             base=(1920, 1080), source="legacy_seed")
    monkeypatch.setattr(vp, "load_reference", lambda *a, **k: {
        "ok": True, "width": 640, "height": 360})
    p = _get().payload
    assert p["regions"] == {"hp": [0, 0, 100, 100]}
    assert p["invalid_regions"] == 1
    assert p["base"] == [640, 360]


@pytest.mark.parametrize("regions", [[1, 2], "hp", 5, True])
def test_t2639_a_non_object_regions_value_is_an_empty_set_not_a_500(
        regions, monkeypatch):
    _profile(monkeypatch, regions)
    h = _get()
    assert h.code == 200
    assert h.payload["regions"] == {}
    assert h.payload["invalid_regions"] == 1


def test_t2639_an_empty_or_missing_regions_value_counts_nothing(monkeypatch):
    for regions in ({}, None):
        _profile(monkeypatch, regions)
        p = _get().payload
        assert p["regions"] == {}
        assert "invalid_regions" not in p


def test_t2639_a_clean_profile_answer_is_unchanged(monkeypatch):
    _profile(monkeypatch, dict(_GOOD))
    p = _get().payload
    assert p == {"ok": True, "regions": _GOOD, "base": [2560, 1440],
                 "source": "profile", "seeded": False}


def test_t2639_what_the_page_loads_it_can_save(monkeypatch):
    """The served set always passes the save-side check (the page posts it
    back verbatim), whatever junk the file held."""
    stored = {**_GOOD, **{f"bad{i}": b for i, b in enumerate(_JUNK_BOXES)}}
    for source, base in (("profile", (2560, 1440)),
                         ("legacy_seed", (1920, 1080))):
        _profile(monkeypatch, stored, base=base, source=source)
        p = _get().payload
        ok, err, _clean = vc.validate_regions(p["regions"])
        assert ok, (source, err)
        assert p["invalid_regions"] == len(_JUNK_BOXES)


def test_t2639_plain_get_drops_junk_from_the_regions_file(tmp_path,
                                                          monkeypatch):
    target = tmp_path / "vision_regions.json"
    target.write_text('{"hp": [10, 20, 110, 40], "bad": [NaN, 0, 5, 5], '
                      '"worse": "x"}', encoding="utf-8")
    monkeypatch.setattr(vc, "REGIONS_PATH", target)
    h = _get("/api/vision-regions")
    assert h.code == 200
    assert h.payload == {"ok": True, "regions": {"hp": [10, 20, 110, 40]},
                         "invalid_regions": 2}


def test_t2639_plain_get_of_a_clean_file_is_unchanged(tmp_path, monkeypatch):
    target = tmp_path / "vision_regions.json"
    target.write_text(json.dumps(_GOOD), encoding="utf-8")
    monkeypatch.setattr(vc, "REGIONS_PATH", target)
    assert _get("/api/vision-regions").payload == {"ok": True,
                                                   "regions": _GOOD}


def test_t2639_entries_past_the_count_cap_are_dropped_and_counted(
        monkeypatch):
    stored = {f"r{i}": [0, 0, 5, 5] for i in range(vc._REGIONS_MAX + 3)}
    _profile(monkeypatch, stored)
    p = _get().payload
    assert len(p["regions"]) == vc._REGIONS_MAX
    assert p["invalid_regions"] == 3
    assert vc.validate_regions(p["regions"])[0]


def test_t2639_the_live_shapes_serve_clean(monkeypatch):
    """The tracked legacy regions file serves with nothing dropped."""
    _profile(monkeypatch, vp._load_legacy_regions(), base=(1920, 1080),
             source="legacy_seed")
    p = _get().payload
    assert "invalid_regions" not in p
    assert len(p["regions"]) == len(vp._load_legacy_regions())


# -- S144-T-2640 junk stored base ------------------------------------------

@pytest.mark.parametrize("base", [
    [float("nan"), 1440], [2560, float("inf")], "2560x1440", [0, 1440],
    [2560, -1], [2560], [2560, 1440, 1], None, [True, 1440], [10001, 1440],
    {"w": 2560, "h": 1440}])
@pytest.mark.parametrize("source", ["profile", "resolution_seed"])
def test_t2640_a_junk_profile_base_is_served_as_null(base, source,
                                                     monkeypatch):
    _profile(monkeypatch, dict(_GOOD), base=base, source=source)
    h = _get()
    assert h.code == 200
    p = h.payload
    assert p["base"] is None
    assert p["regions"] == _GOOD
    assert p["source"] == source


def test_t2640_an_integral_float_base_is_still_a_base(monkeypatch):
    _profile(monkeypatch, dict(_GOOD), base=[2560.0, 1440.0])
    assert _get().payload["base"] == [2560, 1440]


# -- S144-T-2641 padded region names ---------------------------------------

@pytest.mark.parametrize("name", [" hp", "hp ", "  ", " gold bar "])
def test_t2641_a_padded_name_is_refused_on_save(name, tmp_path, monkeypatch):
    target = tmp_path / "vision_regions.json"
    monkeypatch.setattr(vc, "REGIONS_PATH", target)
    ok, err, clean = vc.validate_regions({"hp": [0, 0, 5, 5],
                                          name: [0, 0, 5, 5]})
    assert not ok
    assert clean == {}
    assert name not in err
    h = _FakeHandler()
    vc._serve_regions_post(h, {"regions": {name: [0, 0, 5, 5]}})
    assert h.code == 400
    assert not target.exists()


def test_t2641_an_inner_space_is_still_a_valid_name():
    ok, _err, clean = vc.validate_regions({"gold bar": [0, 0, 5, 5]})
    assert ok
    assert clean == {"gold bar": [0, 0, 5, 5]}


def test_t2641_a_padded_stored_name_is_dropped_on_read(monkeypatch):
    _profile(monkeypatch, {**_GOOD, " hp": [0, 0, 5, 5]})
    p = _get().payload
    assert p["regions"] == _GOOD
    assert p["invalid_regions"] == 1
