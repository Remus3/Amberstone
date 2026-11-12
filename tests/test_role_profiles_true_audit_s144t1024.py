"""True-audit of ``role_profiles.py`` (s144 true-audit, S144-T-1024..1028).

``get_role_profile`` is read on the live SR coach path
(``coach_integration/_coach.py`` ``_run``: a champion with no
``CHAMPION_PROFILES`` row asks it before the ``champion_profiles`` fallback),
so it must never raise on a junk role or champion, and it must read the role
spellings a producer can actually hand it.

- S144-T-1024: a non-str role (int, list, bool) raised AttributeError on
  ``.lower()`` and an unhashable champion (list, dict) raised TypeError on the
  dict membership test, taking the coaching tick down with it. Both now read
  as "no role profile" (or the default role) and return a str.
- S144-T-1025: the role token was lower-cased but never stripped, and the
  Riot Live Client position vocabulary (``MIDDLE``, ``UTILITY``, ``TOP``,
  ``BOTTOM``) never matched, so a mid or support champion fell through to
  ``""``. Those spellings now map onto the profile tables.
- S144-T-1026: ``aram_item_context`` emitted U+2192 arrows (from ``\\u2192``
  escapes) into the prompt text; it now emits ASCII ``->``.
- S144-T-1027: ``aram_item_context`` caught every exception blindly, and a
  junk damage profile (a str, NaN or missing number) either raised outside the
  try or printed ``nan%``. Only the expected failures fall back now, and junk
  numbers read as the neutral default.
- S144-T-1028: the module docstring claimed marksman coverage this file does
  not carry and named a caller module that no longer exists.
"""

import pytest

import role_profiles as rp

# -- characterization (behaviour that must not move) ---------------------------


@pytest.mark.parametrize(
    ("champion", "role", "table"),
    [
        ("Ahri", "mid", rp.MID_MAGE_PROFILES),
        ("Ziggs", "apc", rp.APC_BOT_PROFILES),
        ("Ziggs", "bot_apc", rp.APC_BOT_PROFILES),
        ("Thresh", "support", rp.TANK_SUPPORT_PROFILES),
        ("Thresh", "sup", rp.TANK_SUPPORT_PROFILES),
        ("Lulu", "support", rp.ENCHANTER_SUPPORT_PROFILES),
        ("Seraphine", "support", rp.ENCHANTER_SUPPORT_PROFILES),
        ("Seraphine", "apc", rp.APC_BOT_PROFILES),
    ],
)
def test_existing_role_lookups_unchanged(champion, role, table):
    assert rp.get_role_profile(champion, role) == table[champion]


def test_vayne_top_profile_is_stripped_text():
    out = rp.get_role_profile("Vayne", "top")
    assert out == rp.VAYNE_TOP_PROFILE.strip()
    assert out.startswith("Vayne Top.")


@pytest.mark.parametrize(
    ("champion", "role"),
    [
        ("Ahri", "bot"),          # default role has no table of its own
        ("Ahri", "support"),      # wrong table
        ("Jinx", "mid"),          # unknown to every table
        ("Vayne", "bot"),         # Vayne special case is top only
        ("Ahri", ""),             # empty role reads as the default
        ("Ahri", None),
    ],
)
def test_non_matches_fall_through_to_empty(champion, role):
    assert rp.get_role_profile(champion, role) == ""


def test_role_case_insensitive_as_before():
    assert rp.get_role_profile("Ahri", "MID") == rp.MID_MAGE_PROFILES["Ahri"]
    assert rp.get_role_profile("Vayne", "Top") == rp.VAYNE_TOP_PROFILE.strip()


def test_default_role_argument_is_bot():
    assert rp.get_role_profile("Ziggs") == ""
    assert rp.get_role_profile("Thresh") == ""


# -- S144-T-1024: junk input never raises ---------------------------------------


@pytest.mark.parametrize("role", [5, 1.5, True, ["mid"], {"mid": 1}, ("mid",), b"mid"])
def test_non_str_role_never_raises(role):
    out = rp.get_role_profile("Ahri", role)
    assert out == ""


@pytest.mark.parametrize("champion", [["Ahri"], {"Ahri": 1}, {"Ahri"}, None, 7, b"Ahri"])
def test_non_str_champion_never_raises(champion):
    assert rp.get_role_profile(champion, "mid") == ""
    assert rp.get_role_profile(champion, "support") == ""
    assert rp.get_role_profile(champion, "top") == ""


# -- S144-T-1025: role spelling normalisation -----------------------------------


@pytest.mark.parametrize(
    ("champion", "role", "expected"),
    [
        ("Ahri", " mid ", rp.MID_MAGE_PROFILES["Ahri"]),
        ("Ahri", "MIDDLE", rp.MID_MAGE_PROFILES["Ahri"]),
        ("Ahri", "middle", rp.MID_MAGE_PROFILES["Ahri"]),
        ("Thresh", "UTILITY", rp.TANK_SUPPORT_PROFILES["Thresh"]),
        ("Lulu", "utility", rp.ENCHANTER_SUPPORT_PROFILES["Lulu"]),
        ("Lulu", "\tsupport\n", rp.ENCHANTER_SUPPORT_PROFILES["Lulu"]),
        ("Vayne", "TOP", rp.VAYNE_TOP_PROFILE.strip()),
        ("Vayne", " top ", rp.VAYNE_TOP_PROFILE.strip()),
    ],
)
def test_role_spellings_map_onto_tables(champion, role, expected):
    assert rp.get_role_profile(champion, role) == expected


def test_bottom_is_the_default_role_not_apc():
    # BOTTOM is the Riot spelling of the default "bot": it must NOT invent an
    # APC read for a champion whose real lane the caller does not know.
    assert rp.get_role_profile("Ziggs", "BOTTOM") == ""
    assert rp.get_role_profile("Ziggs", "bot") == ""


def test_champion_name_is_stripped_but_not_case_folded():
    assert rp.get_role_profile(" Ahri ", "mid") == rp.MID_MAGE_PROFILES["Ahri"]
    assert rp.get_role_profile("ahri", "mid") == ""


# -- S144-T-1026 / S144-T-1027: aram_item_context -------------------------------


def _profile(ad, ap, tanks=0, sustain=0):
    return {
        "ad": ad,
        "ap": ap,
        "tank_count": tanks,
        "sustain_count": sustain,
    }


def _patch_profile(monkeypatch, value):
    import composition_advisor

    def fake(enemy_champs):
        if isinstance(value, BaseException):
            raise value
        return value

    monkeypatch.setattr(composition_advisor, "enemy_damage_profile", fake)


def test_aram_item_context_output_is_ascii(monkeypatch):
    for prof in (_profile(0.8, 0.2, 3, 2), _profile(0.1, 0.9), _profile(0.5, 0.5)):
        _patch_profile(monkeypatch, prof)
        out = rp.aram_item_context(["A"], [], "Ahri")
        assert out.isascii(), out
        assert "->" in out


def test_aram_item_context_branches(monkeypatch):
    _patch_profile(monkeypatch, _profile(0.8, 0.2, 3, 2))
    out = rp.aram_item_context(["A"], [], "Ahri")
    assert out.splitlines()[0] == "ARAM ITEM GUIDANCE:"
    assert "Enemy 80% AD -> Plated Steelcaps" in out
    assert "3 tanks -> Kraken Slayer" in out
    assert "2 healers -> Grievous Wounds" in out
    assert out.splitlines()[-1].startswith("  ARAM: always build 1 survival item")

    _patch_profile(monkeypatch, _profile(0.2, 0.75))
    out = rp.aram_item_context(["A"], [], "Ahri")
    assert "Enemy 75% AP -> Mercury Treads" in out
    assert "tanks" not in out and "healers" not in out

    _patch_profile(monkeypatch, _profile(0.5, 0.5, 2, 1))
    out = rp.aram_item_context(["A"], [], "Ahri")
    assert "Mixed damage -> versatile boots" in out


def test_aram_item_context_real_advisor_unknown_comp():
    # The real composition_advisor reads an all-unknown comp as 0.0 / 0.0.
    out = rp.aram_item_context(["NotAChampion"], [], "Ahri")
    assert "Mixed damage" in out
    assert out.isascii()


@pytest.mark.parametrize(
    "prof",
    [
        _profile("0.9", 0.1),
        _profile(float("nan"), float("nan"), float("nan"), float("nan")),
        _profile(float("inf"), 0.1, float("inf"), float("-inf")),
        _profile(None, None, None, None),
        _profile(10**400, 0.1, 10**400, 0),
        _profile(True, False, True, True),
        {},
        "not a dict",
        None,
        [0.9, 0.1],
    ],
)
def test_aram_item_context_junk_profile_reads_neutral(monkeypatch, prof):
    _patch_profile(monkeypatch, prof)
    out = rp.aram_item_context(["A"], [], "Ahri")
    assert "Mixed damage" in out
    assert "nan" not in out.lower() and "inf" not in out.lower()
    assert "tanks" not in out and "healers" not in out
    assert out.isascii()


def test_aram_item_context_keeps_good_fields_beside_junk(monkeypatch):
    _patch_profile(monkeypatch, _profile(float("nan"), 0.9, 4, "x"))
    out = rp.aram_item_context(["A"], [], "Ahri")
    assert "Enemy 90% AP" in out
    assert "4 tanks" in out
    assert "healers" not in out

    _patch_profile(monkeypatch, {"ad": 0.9})
    out = rp.aram_item_context(["A"], [], "Ahri")
    assert "Enemy 90% AD" in out


def test_aram_item_context_import_error_falls_back(monkeypatch):
    _patch_profile(monkeypatch, ImportError("gone"))
    out = rp.aram_item_context(["A"], [], "Ahri")
    assert "Mixed damage" in out


def test_aram_item_context_unexpected_error_surfaces(monkeypatch):
    # A real bug in the advisor (not an expected degraded input) is no longer
    # swallowed by a blind ``except Exception``.
    _patch_profile(monkeypatch, ZeroDivisionError("bug"))
    with pytest.raises(ZeroDivisionError):
        rp.aram_item_context(["A"], [], "Ahri")


def test_aram_item_context_clamps_fractions(monkeypatch):
    _patch_profile(monkeypatch, _profile(7.0, -3.0))
    out = rp.aram_item_context(["A"], [], "Ahri")
    assert "Enemy 100% AD" in out
    assert "-300%" not in out and "700%" not in out


# -- S144-T-1028: docstring claims ----------------------------------------------


def test_module_docstring_names_real_callers_and_coverage():
    doc = rp.__doc__ or ""
    assert "coach_integration.py" not in doc
    assert "coach_integration/_coach.py" in doc
    assert "marksman" not in doc.lower() or "not here" in doc.lower()
