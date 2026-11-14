"""True-audit of ``coach_integration/_profiles.py`` (s144 true-audit, S144-T-1623..1626).

The module is imported on RC's boot path (``main.py`` imports the
``coach_integration`` package unconditionally) and its constants are read on
every coaching tick: ``CHAMPION_PROFILES`` / ``GENERIC_PROFILE`` by the SR
coach (``coach_integration/_coach.py``) and by the ARAM, Arena and Brawl
coaches, ``get_role_profile`` by the SR coach.

- S144-T-1623: the ``role_profiles`` import sat behind a silent
  ``except Exception``. A genuine import-time bug in ``role_profiles`` (a
  NameError, a bad constant) dropped every role profile for every champion
  without ``CHAMPION_PROFILES`` coverage and left no trace in any log. The
  guard still degrades (raising would take RC down at boot), but an absent
  module now logs a WARNING, any other failure logs an ERROR with its
  traceback, and ``ROLE_PROFILES_ERROR`` names the failure class.
- S144-T-1624: the fallback stubs' parameter names (``champ``, ``e, a, c``)
  had drifted from ``role_profiles``'s real signatures, so a keyword caller
  worked with the module present and raised TypeError on the fallback path.
- S144-T-1625: ``GENERIC_PROFILE`` began "ADC." and told every champion to
  know "where the next wave crashes", yet the ARAM, Arena and Brawl coaches
  hand it to every champion outside the 17 marksman rows (an ARAM Malphite,
  an Arena Leona) and the SR coach uses it as the last resort for any role.
  It is now role- and mode-neutral.
- S144-T-1626: ``GAME_SENSE_VOCAB`` claims to be the approved vocabulary, but
  its two other copies (the words ``core/aftergame_summary.py`` emits and the
  valence map in ``web/js/panels/right_now.js``) were unguarded. A drift guard
  now pins all three together.
"""

import ast
import importlib.util
import inspect
import logging
import re
import sys
import types
from pathlib import Path

import pytest

import role_profiles
from champion_profiles import CHAMPIONS
from coach_integration import _profiles as live_profiles

_ROOT = Path(__file__).resolve().parent.parent
_SRC = _ROOT / "coach_integration" / "_profiles.py"
_SENTINEL = "s144t1623-import-bug-sentinel"


def _load_probe(monkeypatch, role_mod):
    """Execute a fresh copy of _profiles.py with ``role_profiles`` swapped.

    The copy runs under a private module name, so the live
    ``coach_integration._profiles`` (and every name the package already
    re-exported from it) is never touched.
    """
    monkeypatch.setitem(sys.modules, "role_profiles", role_mod)
    spec = importlib.util.spec_from_file_location("_profiles_probe_s144t1623", _SRC)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _ExplodingModule(types.ModuleType):
    """A role_profiles stand-in whose attribute access raises a non-import bug."""

    def __getattr__(self, name):
        raise RuntimeError(_SENTINEL)


def _coach_records(caplog):
    return [r for r in caplog.records if r.name == "coach"]


# -- S144-T-1623: the import guard is loud, and still degrades ----------------


def test_absent_role_profiles_degrades_and_warns(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger="coach")
    mod = _load_probe(monkeypatch, None)  # None in sys.modules = ImportError
    assert mod.HAS_ROLE_PROFILES is False
    assert mod.get_role_profile("Ahri") == ""
    assert mod.aram_item_context([], [], "Ahri") == ""
    assert mod.ARAM_ITEM_RULES == ""
    assert mod.ROLE_PROFILES_ERROR in ("ImportError", "ModuleNotFoundError")
    recs = _coach_records(caplog)
    assert [r.levelno for r in recs] == [logging.WARNING]
    assert "role_profiles" in recs[0].getMessage()


def test_import_time_bug_is_logged_with_traceback_and_degrades(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger="coach")
    mod = _load_probe(monkeypatch, _ExplodingModule("role_profiles"))
    assert mod.HAS_ROLE_PROFILES is False
    assert mod.get_role_profile("Ahri") == ""
    assert mod.ROLE_PROFILES_ERROR == "RuntimeError"
    recs = _coach_records(caplog)
    assert [r.levelno for r in recs] == [logging.ERROR]
    assert recs[0].exc_info is not None
    assert recs[0].exc_info[0] is RuntimeError


def test_real_import_records_no_error(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger="coach")
    mod = _load_probe(monkeypatch, role_profiles)
    assert mod.HAS_ROLE_PROFILES is True
    assert mod.ROLE_PROFILES_ERROR == ""
    assert mod.get_role_profile is role_profiles.get_role_profile
    assert _coach_records(caplog) == []
    # The live package import took the same path.
    assert live_profiles.HAS_ROLE_PROFILES is True
    assert live_profiles.ROLE_PROFILES_ERROR == ""


# -- S144-T-1624: fallback stubs mirror the real signatures -------------------


def _shape(fn):
    return [(p.name, p.kind, p.default) for p in inspect.signature(fn).parameters.values()]


@pytest.mark.parametrize("name", ["get_role_profile", "aram_item_context"])
def test_fallback_stub_signature_matches_role_profiles(monkeypatch, name):
    mod = _load_probe(monkeypatch, None)
    assert _shape(getattr(mod, name)) == _shape(getattr(role_profiles, name))


def test_fallback_stubs_accept_keyword_calls(monkeypatch):
    mod = _load_probe(monkeypatch, None)
    assert mod.get_role_profile(champion="Ahri", role="mid") == ""
    assert mod.aram_item_context(enemy_champs=[], ally_champs=[], champion="Ahri") == ""


# -- S144-T-1625: GENERIC_PROFILE is role- and mode-neutral -------------------


def test_generic_profile_names_no_role_or_lane():
    text = live_profiles.GENERIC_PROFILE
    assert isinstance(text, str)
    assert text.strip()
    assert text.isascii()
    lowered = text.lower()
    for word in ("adc", "marksman", "support", "jungle", "top lane", "mid lane", "bot lane", "wave"):
        assert word not in lowered, word


def test_champion_profiles_rows_are_well_formed():
    rows = live_profiles.CHAMPION_PROFILES
    assert len(rows) >= 17
    for champ, text in rows.items():
        # Keys are Live Client display names; a key no champion carries is a dead row.
        assert champ in CHAMPIONS, champ
        assert isinstance(text, str)
        assert text.isascii(), champ
        assert text.startswith(champ + ". "), champ


# -- S144-T-1626: the three game-sense vocabulary copies agree ----------------

_VALENCES = {"bad", "warn", "ok", "good"}


def test_game_sense_vocab_shape():
    vocab = live_profiles.GAME_SENSE_VOCAB
    assert len(vocab) == 12
    for word, row in vocab.items():
        assert word.isascii(), word
        assert set(row) == {"valence", "hint"}, word
        assert row["valence"] in _VALENCES, word
        assert row["hint"].strip(), word
        assert row["hint"].isascii(), word


def _aftergame_emitted_words():
    tree = ast.parse((_ROOT / "core" / "aftergame_summary.py").read_text(encoding="utf-8"))
    fn = next(
        n for n in ast.walk(tree)
        if isinstance(n, ast.FunctionDef) and n.name == "_pick_game_sense"
    )
    words = set()
    for node in ast.walk(fn):
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target = node.targets[0]
        if isinstance(target, ast.Tuple) and isinstance(node.value, ast.Tuple):
            pairs = zip(target.elts, node.value.elts)
        else:
            pairs = [(target, node.value)]
        for tgt, val in pairs:
            if (isinstance(tgt, ast.Name) and tgt.id in ("early", "mid", "late")
                    and isinstance(val, ast.Constant) and isinstance(val.value, str)):
                words.add(val.value)
    return words


def test_aftergame_emits_only_vocabulary_words():
    words = _aftergame_emitted_words()
    # Anchor: an empty parse would pass the subset check vacuously.
    assert len(words) >= 8, words
    assert words <= set(live_profiles.GAME_SENSE_VOCAB), words - set(live_profiles.GAME_SENSE_VOCAB)


def test_dashboard_valence_map_matches_vocabulary():
    js = (_ROOT / "web" / "js" / "panels" / "right_now.js").read_text(encoding="utf-8")
    body = re.search(r"const GAME_SENSE_VALENCE = \{(.*?)\};", js, re.S)
    assert body, "GAME_SENSE_VALENCE not found in right_now.js"
    no_comments = re.sub(r"//[^\n]*", "", body.group(1))
    pairs = re.findall(r"""(?:"([^"]+)"|([A-Za-z_]+))\s*:\s*"(v-[a-z]+)\"""", no_comments)
    js_map = {(quoted or bare): cls for quoted, bare, cls in pairs}
    expected = {
        word.lower(): "v-" + row["valence"]
        for word, row in live_profiles.GAME_SENSE_VOCAB.items()
    }
    assert js_map == expected
