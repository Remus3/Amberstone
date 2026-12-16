"""True-audit of dashboard/routes_ds_sweep.py (S144-T-2159, lane 8).

GET /api/ds-sweep is a live :8888 route reachable from the tailnet. Four
defects were measured on the route before this slice:

  * a champion token that ``str.isdigit`` calls a digit but ``int`` refuses
    (U+00B2 SUPERSCRIPT TWO) or a 5000-digit token (past the int string
    limit) raised ValueError out of ``_resolve_champion`` and became the
    500; Arabic-Indic digits resolved to a real champion; any other junk
    (markup, a 3000-char string) was echoed back in the no_points reply and
    kept in the response-cache key;
  * ``item_ids`` had no count or shape bound: eight copies of one item came
    back ok:true with an inflated DPS curve no real build can reach, and a
    3000-token list was echoed in full and cached;
  * a cache HIT serialised and wrote the reply to the socket while holding
    the module-wide ``_CACHE_LOCK``, so one slow reader stalled every other
    /api/ds-sweep request;
  * the DDragon id->slug map took a bool ``key`` as champion 1, truncated a
    float key, and stored a non-string ``id`` through ``str()``.
"""
from __future__ import annotations

import json

import pytest

from dashboard import routes_ds_sweep as rt

_OK_ITEMS = ["3031", "3094", "3072", "3036", "3046", "3026"]
# Built with chr() so this file stays 7-bit ASCII.
_SUPERSCRIPT_TWO = chr(0xB2)
_ARABIC_26 = chr(0x0662) + chr(0x0666)


class _Handler:
    def __init__(self, path: str) -> None:
        self.path = path
        self.status: int | None = None
        self.body = b""
        self.sends = 0
        self.lock_free_at_send: bool | None = None

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        got = rt._CACHE_LOCK.acquire(blocking=False)
        if got:
            rt._CACHE_LOCK.release()
        self.lock_free_at_send = got
        self.status = status
        self.body = body
        self.sends += 1

    def parsed(self) -> dict:
        return json.loads(self.body.decode("utf-8"))


@pytest.fixture
def computed(monkeypatch):
    """Replace the engine with a recorder; the snapshot is a patch-less stub."""
    rt._reset_caches()
    seen: list[tuple] = []

    def _fake(champion, axis, item_ids, mode, level, max_v, step):
        seen.append((champion, tuple(item_ids)))
        return {"ok": True, "champion": champion, "axis": axis, "mode": mode,
                "level": level, "item_ids": list(item_ids),
                "points": [{"x": 0.0, "dps": 1.0, "phase": "mid"}],
                "count": 1}

    monkeypatch.setattr(rt, "_compute", _fake)
    monkeypatch.setattr(rt, "_load_snapshot", dict)
    yield seen
    rt._reset_caches()


def _serve(query: str) -> _Handler:
    h = _Handler("/api/ds-sweep?" + query)
    rt._serve_ds_sweep(h)
    return h


_BAD_CHAMPION = {"ok": False, "error": "unsupported champion"}


@pytest.mark.parametrize("token", [
    "%C2%B2",                  # U+00B2: isdigit() True, int() raises
    "9" * 5000,                # past the 4300-digit int string limit
    "%D9%A5%D9%A1",            # Arabic-Indic "51": not an ASCII key
    "A" * 33,                  # longer than any champion id
    "%3Cscript%3E",            # markup
    "Cait%20lyn",              # inner space
])
def test_junk_champion_is_a_fixed_400_never_a_500(computed, token) -> None:
    h = _serve(f"champion={token}&axis=armor")
    assert h.status == 400
    assert h.parsed() == _BAD_CHAMPION
    assert computed == [], "a refused champion never reaches the engine"


@pytest.mark.parametrize(("token", "want"), [
    ("Caitlyn", "Caitlyn"),
    ("NotAChampionXYZ", "NotAChampionXYZ"),
    ("9999999", "9999999"),    # an unresolvable long key stays a no_points slug
    ("A" * 32, "A" * 32),
])
def test_slug_shaped_champion_still_reaches_the_engine(computed, token,
                                                        want) -> None:
    h = _serve(f"champion={token}&axis=armor")
    assert h.status == 200
    assert computed and computed[0][0] == want


def test_resolve_champion_never_raises_on_a_unicode_digit() -> None:
    assert rt._resolve_champion(_SUPERSCRIPT_TWO) is None
    assert rt._resolve_champion("9" * 5000) is None
    assert rt._resolve_champion(_ARABIC_26) is None
    assert rt._resolve_champion("") == ""
    assert rt._resolve_champion("  ") == ""


_BAD_ITEMS = {"ok": False, "error": "unsupported item_ids", "max_items": 6}


@pytest.mark.parametrize("items", [
    ",".join(["3031"] * 7),
    ",".join(["3031"] * 8),
    ",".join(str(i) for i in range(3000)),
    "3031,abc",
    "3031,%D9%A5",             # Arabic-Indic digit
    "3031,123456789",          # nine digits
    "3031,-1",
])
def test_junk_or_oversized_item_list_is_a_fixed_400(computed, items) -> None:
    h = _serve(f"champion=Caitlyn&axis=armor&item_ids={items}")
    assert h.status == 400
    assert h.parsed() == _BAD_ITEMS
    assert computed == [], "a refused build never reaches the engine"


def test_six_items_with_blank_tokens_are_served(computed) -> None:
    raw = ",".join(_OK_ITEMS[:3]) + ",, ," + ",".join(_OK_ITEMS[3:])
    h = _serve(f"champion=Caitlyn&axis=armor&item_ids={raw}")
    assert h.status == 200
    assert computed == [("Caitlyn", tuple(_OK_ITEMS))]


def test_parse_item_ids_stops_at_the_seventh_token() -> None:
    assert rt._parse_item_ids("") == []
    assert rt._parse_item_ids(" , ") == []
    assert rt._parse_item_ids("3031, 3094") == ["3031", "3094"]
    assert rt._parse_item_ids(",".join(["1"] * 7)) is None
    assert rt._parse_item_ids("12345678") == ["12345678"]
    assert rt._parse_item_ids("1e3") is None


def test_a_cache_hit_is_written_outside_the_cache_lock(computed) -> None:
    miss = _serve("champion=Caitlyn&axis=armor")
    assert miss.status == 200
    assert miss.parsed()["cached"] is False
    assert miss.lock_free_at_send is True
    hit = _serve("champion=Caitlyn&axis=armor")
    assert hit.status == 200
    assert hit.parsed()["cached"] is True
    assert hit.lock_free_at_send is True, (
        "the socket write of a cache hit must not hold _CACHE_LOCK")
    assert len(computed) == 1


@pytest.fixture
def champs_file(tmp_path, monkeypatch):
    path = tmp_path / "ddragon_champions.json"
    monkeypatch.setattr(rt, "_DDRAGON_CHAMPIONS", path)
    monkeypatch.setattr(rt, "_ID_TO_SLUG", None)
    monkeypatch.setattr(rt, "_ID_TO_SLUG_SIG", None)
    return path


def test_id_map_skips_junk_keys_and_slugs(champs_file) -> None:
    champs_file.write_text(json.dumps({"data": {
        "Bool": {"key": True, "id": "Boolchamp"},
        "Float": {"key": 51.9, "id": "Caitlyn"},
        "Neg": {"key": -5, "id": "Negchamp"},
        "Dict": {"key": "22", "id": {"x": 1}},
        "Int": {"key": "23", "id": 23},
        "Blank": {"key": "24", "id": "  "},
        "Junk": {"key": "25", "id": "<b>x</b>"},
        "Uni": {"key": _ARABIC_26, "id": "Unichamp"},
        "IntKey": {"key": 103, "id": "Ahri"},
        "Good": {"key": "266", "id": "Aatrox"},
    }}), encoding="utf-8")
    assert rt._load_id_to_slug() == {103: "Ahri", 266: "Aatrox"}


def test_id_map_of_a_non_dict_document_is_empty(champs_file) -> None:
    champs_file.write_text("[1, 2, 3]", encoding="utf-8")
    assert rt._load_id_to_slug() == {}


def test_module_is_ascii() -> None:
    for path in (rt.__file__, __file__):
        with open(path, "rb") as fh:
            fh.read().decode("ascii")
