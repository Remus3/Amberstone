"""Second lane 8 true-audit pass of ``core/liveclient_coerce.py`` (s144 cycle 634).

The first pass (RM-1042, tests/test_liveclient_coerce_true_audit_s144.py)
closed the int-string-limit raise, the repeated-index phantom row and the
silent drop. Three weaknesses it left, each measured on HEAD by calling the
real code:

* S144-T-2596: ``as_list`` documents "It never raises", but a dict that
  changes size while it is being read (another thread adding a key) raised
  ``RuntimeError: dictionary changed size during iteration`` out of it.
* S144-T-2597: the refusal WARNING was de-duplicated per field only, so a
  first transient refusal (a str while the client loads) silenced every later
  refusal of that field in a DIFFERENT shape - exactly the renamed or
  re-nested upstream field the warning exists to surface.
* S144-T-2598: ``as_bool`` trimmed padding with ``str.strip()``, which also
  eats NBSP, ideographic space, NEL and the C0 separators U+001C..U+001F, so
  ``"\\u3000True"`` or ``"True\\x1e"`` read as a real flag although no such
  wire shape is documented (the module already refuses 1/0 for that reason).
"""
from __future__ import annotations

import logging

import pytest

from core import liveclient_coerce as lc


@pytest.fixture(autouse=True)
def _fresh_warn_state():
    lc._reset_warned_for_tests()
    yield
    lc._reset_warned_for_tests()


def _hits(caplog, needle):
    return [r for r in caplog.records
            if r.name == lc._log.name and needle in r.getMessage()]


# -- characterization (green on HEAD and after) -------------------------------

def test_list_is_returned_as_the_same_object():
    src = [1, 2]
    assert lc.as_list(src, "Events") is src


def test_object_shaped_list_reads_in_numeric_key_order():
    assert lc.as_list({"10": "c", "2": "b", "0": "a"}, "Events") == ["a", "b", "c"]


@pytest.mark.parametrize(("raw", "want"), [
    ("True", True), ("false", False), (" TRUE ", True), ("\tFalse\n", False),
    ("\r\nfalse\x0b\x0c", False),
])
def test_as_bool_ascii_padding_and_any_case_still_read(raw, want):
    assert lc.as_bool(raw, None) is want


@pytest.mark.parametrize("raw", [1, 0, "1", "yes", "", "tru e", None, b"True"])
def test_as_bool_undocumented_shapes_return_the_default(raw):
    assert lc.as_bool(raw, None) is None


# -- S144-T-2596: a dict changing size mid-read never raises -----------------

class _GrowsWhileRead(dict):
    """A dict whose items() view adds a key while it is being walked."""

    def items(self):
        for i, (k, v) in enumerate(dict.items(self)):
            if i == 0:
                self["9999"] = "late"
            yield k, v


def test_dict_changing_size_mid_read_does_not_raise():
    src = _GrowsWhileRead({"0": "a", "1": "b"})
    assert lc.as_list(src, "Events") == []


def test_dict_changing_size_mid_read_is_warned_without_the_value(caplog):
    caplog.set_level(logging.WARNING, logger=lc._log.name)
    lc.as_list(_GrowsWhileRead({"0": "PAYLOAD-VALUE"}), "allPlayers")
    hits = _hits(caplog, "allPlayers")
    assert len(hits) == 1
    assert "changed while read" in hits[0].getMessage()
    assert "PAYLOAD-VALUE" not in hits[0].getMessage()


def test_other_errors_from_a_hostile_mapping_still_surface():
    class _Boom(dict):
        def items(self):
            raise KeyError("not a size change")

    with pytest.raises(KeyError):
        lc.as_list(_Boom({"0": 1}), "Events")


# -- S144-T-2597: a later refusal in a NEW shape is still warned --------------

def test_a_new_refused_shape_for_the_same_field_is_warned(caplog):
    caplog.set_level(logging.WARNING, logger=lc._log.name)
    lc.as_list("loading", "Events")
    lc.as_list({"EventName": "x"}, "Events")
    msgs = [r.getMessage() for r in _hits(caplog, "Events")]
    assert len(msgs) == 2
    assert any("(str, not a list or dict)" in m for m in msgs)
    assert any("(dict, non-integer key)" in m for m in msgs)


def test_a_new_refusal_reason_with_the_same_type_is_warned(caplog):
    caplog.set_level(logging.WARNING, logger=lc._log.name)
    lc.as_list({"a": 1}, "items")
    lc.as_list({"1": 1, "01": 2}, "items")
    msgs = [r.getMessage() for r in _hits(caplog, "items")]
    assert len(msgs) == 2


def test_the_same_refused_shape_is_still_warned_once(caplog):
    caplog.set_level(logging.WARNING, logger=lc._log.name)
    for _ in range(5):
        lc.as_list("loading", "Events")
        lc.as_list({"EventName": "x"}, "Events")
    assert len(_hits(caplog, "Events")) == 2


def test_the_warned_set_is_bounded(caplog):
    caplog.set_level(logging.WARNING, logger=lc._log.name)
    kinds = [type(f"T{i}", (), {})() for i in range(lc._WARNED_CAP + 50)]
    for obj in kinds:
        lc.as_list(obj, "Events")
    assert len(lc._warned) <= lc._WARNED_CAP


# -- S144-T-2598: only ASCII whitespace is padding ----------------------------

@pytest.mark.parametrize("raw", [
    "\u00a0True", "True\u3000", "\u0085false", "True\x1e", "\x1cfalse",
    "\u2003TRUE\u2003", "\u200bTrue",
])
def test_as_bool_non_ascii_or_separator_padding_returns_the_default(raw):
    assert lc.as_bool(raw, None) is None


@pytest.mark.parametrize("raw", ["\u0131rue", "tru\u0435", "\uff54rue"])
def test_as_bool_lookalike_letters_return_the_default(raw):
    assert lc.as_bool(raw, None) is None
