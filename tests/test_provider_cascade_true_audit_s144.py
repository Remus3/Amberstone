"""Lane 8 true-audit of ``core/provider_cascade.py`` (s144, S144-T-2086..2091).

Picked because it is the shared resolution primitive the hand-rolled cascades
(duo-synergy and friends) are meant to move onto, and it had never been
audited: one small test file, no adversarial input. Recorded expectation
before reading: construction accepts junk silently, and the provenance stamp
mutates an object the provider does not own. Both were confirmed; the other
findings below were not expected.

- S144-T-2086: two providers registered under one id collapsed silently - the
  dict kept the LAST one while the default order listed the id twice, so the
  last provider ran twice and the first never ran. A non-Provider entry, a
  blank or non-str id and a non-callable ``call`` were also accepted, and the
  bad ``call`` then read as a provider OUTAGE (TypeError cascaded past) instead
  of a programming error. Construction now refuses all four.
- S144-T-2087: an ``order`` naming an unregistered id silently skipped it (a
  typo disabled a source), a duplicate id in ``order`` ran that provider
  twice, and an EMPTY order (every source switched off) was read as "no order
  given", so every provider ran - the kill switch inverted. Unknown and
  duplicate ids now raise; an empty order means no provider runs.
- S144-T-2088: an unhashable ``selected`` (a list out of a settings file)
  raised TypeError out of ``resolve``; a non-str selection is now ignored like
  any other unknown selection.
- S144-T-2089: the provenance stamp was ``setdefault`` on the provider's OWN
  dict, so a provider serving a shared constant (the documented static-seed
  case) had that constant permanently rewritten, and a reader iterating it on
  another thread could die mid-iteration. The stamp now goes on a shallow copy
  of the same type. A ``source`` of None or blank is not an attribution and is
  stamped over.
- S144-T-2090: ``_is_empty`` knew only seven builtin types, so an empty
  ``bytearray``, ``deque``, ``range`` or read-only mapping counted as an
  answer while an empty ``bytes`` / ``list`` / ``dict`` did not. Any sized
  collection now counts, and a ``__len__`` that raises is not empty.
- S144-T-2091: the failure text recorded in ``attempted`` was ``str(exc)``
  unbounded, and an exception whose ``__str__`` raises escaped ``resolve`` as
  that secondary error instead of cascading. The text is now bounded and safe.
  ``optional`` swallowed its fault with a bare debug line that named nothing;
  it now names the exception type.
"""

from __future__ import annotations

import collections
import logging
import threading
import types

import pytest

from core import provider_cascade as pc


def _provider(pid, value=None, boom=None, calls=None):
    def call(**_kwargs):
        if calls is not None:
            calls.append(pid)
        if boom is not None:
            raise boom
        return value

    return pc.Provider(id=pid, label=pid.upper(), call=call)


# --- S144-T-2086: the registry refuses collisions and junk -----------------


class TestRegistryValidation:
    def test_duplicate_provider_ids_are_refused(self):
        with pytest.raises(ValueError, match="duplicate provider id"):
            pc.ProviderCascade([_provider("a", {"v": "live"}), _provider("a", {"v": "seed"})])

    def test_duplicate_ids_would_have_run_the_last_twice(self):
        """Pins WHY the refusal exists: no construction path may call one twice."""
        calls: list[str] = []
        first = _provider("a", boom=RuntimeError("live down"), calls=calls)
        with pytest.raises(ValueError):
            pc.ProviderCascade([first, _provider("a", None, calls=calls)])
        assert calls == []

    def test_non_provider_entry_is_refused(self):
        with pytest.raises(TypeError, match="Provider"):
            pc.ProviderCascade([{"id": "a", "call": lambda: 1}])

    @pytest.mark.parametrize("bad_id", ["", "   ", None, 7])
    def test_blank_or_non_str_id_is_refused(self, bad_id):
        with pytest.raises(ValueError, match="provider id"):
            pc.ProviderCascade([pc.Provider(id=bad_id, label="x", call=lambda: 1)])

    def test_non_callable_call_is_refused_not_read_as_an_outage(self):
        with pytest.raises(TypeError, match="callable"):
            pc.ProviderCascade([pc.Provider(id="a", label="A", call=None)])

    def test_a_single_string_is_not_a_provider_sequence(self):
        with pytest.raises(TypeError, match="not a string"):
            pc.ProviderCascade("ab")

    def test_empty_registry_still_constructs(self):
        cascade = pc.ProviderCascade([])
        with pytest.raises(pc.AllProvidersFailed):
            cascade.resolve()


# --- S144-T-2087: the order is validated and an empty order is honoured -----


class TestOrderValidation:
    def test_unknown_id_in_order_is_refused(self):
        with pytest.raises(ValueError, match="unknown provider id"):
            pc.ProviderCascade([_provider("live", {"v": 1})], order=["live", "seeed"])

    def test_duplicate_id_in_order_is_refused(self):
        with pytest.raises(ValueError, match="duplicate"):
            pc.ProviderCascade([_provider("a", {"v": 1})], order=["a", "a"])

    def test_empty_order_switches_every_provider_off(self):
        calls: list[str] = []
        cascade = pc.ProviderCascade(
            [_provider("a", {"v": 1}, calls=calls), _provider("b", {"v": 2}, calls=calls)],
            order=[],
        )
        with pytest.raises(pc.AllProvidersFailed):
            cascade.resolve()
        assert calls == [], "an empty order must not fall back to registration order"

    def test_empty_tuple_order_is_also_honoured(self):
        cascade = pc.ProviderCascade([_provider("a", {"v": 1})], order=())
        assert cascade.resolve_or_none() is None

    def test_provider_left_out_of_order_is_not_tried(self):
        calls: list[str] = []
        cascade = pc.ProviderCascade(
            [_provider("a", None, calls=calls), _provider("b", {"v": 2}, calls=calls)],
            order=["a"],
        )
        assert cascade.resolve_or_none() is None
        assert calls == ["a"]

    def test_none_order_still_means_registration_order(self):
        cascade = pc.ProviderCascade([_provider("a", None), _provider("b", {"v": 2})], order=None)
        assert cascade.resolve().source == "b"

    def test_order_is_a_string_is_refused(self):
        """A bare string iterates per character - "ab" is not ["ab"]."""
        with pytest.raises(TypeError, match="not a string"):
            pc.ProviderCascade([_provider("ab", {"v": 1})], order="ab")


# --- S144-T-2088: a junk selection never escapes resolve ---------------------


class TestJunkSelection:
    @pytest.mark.parametrize("selected", [["a"], {"a": 1}, {"a"}, 3, b"b"])
    def test_non_str_selection_is_ignored(self, selected):
        cascade = pc.ProviderCascade([_provider("a", {"v": 1}), _provider("b", {"v": 2})], order=["a", "b"])
        result = cascade.resolve(selected=selected)
        assert result.source == "a"
        assert result.fell_back is False

    def test_str_selection_still_wins(self):
        cascade = pc.ProviderCascade([_provider("a", {"v": 1}), _provider("b", {"v": 2})], order=["a", "b"])
        assert cascade.resolve(selected="b").source == "b"

    def test_resolve_or_none_does_not_raise_on_junk_selection(self):
        cascade = pc.ProviderCascade([_provider("a", None)])
        assert cascade.resolve_or_none(selected=["a"]) is None


# --- S144-T-2089: the stamp never mutates the provider's object --------------


_SEED = {"tier": "S", "rows": [1, 2]}


class TestStampDoesNotMutate:
    def test_shared_seed_constant_is_not_rewritten(self):
        before = dict(_SEED)
        cascade = pc.ProviderCascade([pc.Provider("seed", "Seed", lambda: _SEED)])
        result = cascade.resolve()
        assert result.value["source"] == "seed"
        assert _SEED == before, "the provider's own constant gained a source key"
        assert result.value is not _SEED

    def test_one_seed_served_by_two_cascades_is_attributed_per_cascade(self):
        first = pc.ProviderCascade([pc.Provider("seed-a", "A", lambda: _SEED)])
        second = pc.ProviderCascade([pc.Provider("seed-b", "B", lambda: _SEED)])
        assert first.resolve().value["source"] == "seed-a"
        assert second.resolve().value["source"] == "seed-b"

    def test_copy_keeps_the_dict_subclass(self):
        served = collections.OrderedDict([("v", 1)])
        result = pc.ProviderCascade([pc.Provider("a", "A", lambda: served)]).resolve()
        assert type(result.value) is collections.OrderedDict
        assert "source" not in served

    def test_existing_source_is_returned_without_a_copy_or_a_rewrite(self):
        served = {"v": 1, "source": "inner"}
        result = pc.ProviderCascade([pc.Provider("a", "A", lambda: served)]).resolve()
        assert result.value["source"] == "inner"
        assert served == {"v": 1, "source": "inner"}

    @pytest.mark.parametrize("blank", [None, "", "   "])
    def test_blank_source_is_not_an_attribution(self, blank):
        served = {"v": 1, "source": blank}
        result = pc.ProviderCascade([pc.Provider("a", "A", lambda: served)]).resolve()
        assert result.value["source"] == "a"
        assert served["source"] == blank

    def test_concurrent_reader_never_sees_the_dict_change_size(self):
        shared = {f"k{i}": i for i in range(2000)}
        cascade = pc.ProviderCascade([pc.Provider("a", "A", lambda: shared)])
        errors: list[BaseException] = []
        stop = threading.Event()

        def reader():
            while not stop.is_set():
                try:
                    for _ in shared:
                        pass
                except RuntimeError as exc:  # dictionary changed size
                    errors.append(exc)
                    return

        t = threading.Thread(target=reader, name="cascade-reader", daemon=True)
        t.start()
        for _ in range(50):
            cascade.resolve()
        stop.set()
        t.join(timeout=5)
        assert errors == []
        assert "source" not in shared


# --- S144-T-2090: emptiness covers every sized collection -------------------


class _BadLen:
    def __len__(self):
        raise TypeError("len of unsized object")

    def __iter__(self):
        return iter(())

    def __contains__(self, _item):
        return False


class TestEmptiness:
    @pytest.mark.parametrize(
        "empty",
        [
            bytearray(),
            collections.deque(),
            range(0),
            types.MappingProxyType({}),
            collections.OrderedDict(),
            frozenset(),
            memoryview(b""),
        ],
        ids=["bytearray", "deque", "range", "mappingproxy", "ordereddict", "frozenset", "memoryview"],
    )
    def test_every_empty_collection_cascades(self, empty):
        cascade = pc.ProviderCascade(
            [pc.Provider("a", "A", lambda: empty), _provider("b", {"v": 2})],
            order=["a", "b"],
        )
        assert cascade.resolve().source == "b"

    @pytest.mark.parametrize("value", [0, 0.0, False, bytearray(b"x"), range(1)])
    def test_present_values_are_answers(self, value):
        cascade = pc.ProviderCascade(
            [pc.Provider("a", "A", lambda: value), _provider("b", {"v": 2})],
            order=["a", "b"],
        )
        assert cascade.resolve().source == "a"

    def test_a_len_that_raises_is_not_empty_and_does_not_escape(self):
        bad = _BadLen()
        cascade = pc.ProviderCascade([pc.Provider("a", "A", lambda: bad)])
        result = cascade.resolve()
        assert result.value is bad


# --- S144-T-2091: failure text is bounded and safe; optional names its fault -


class _UnprintableError(Exception):
    def __str__(self):
        raise ValueError("cannot render")


class TestFailureText:
    def test_exception_whose_str_raises_still_cascades(self):
        cascade = pc.ProviderCascade(
            [_provider("a", boom=_UnprintableError()), _provider("b", {"v": 2})],
            order=["a", "b"],
        )
        result = cascade.resolve()
        assert result.source == "b"
        pid, text = result.attempted[0]
        assert pid == "a"
        assert text.startswith("_UnprintableError")

    def test_failure_text_is_bounded(self):
        huge = RuntimeError("x" * 50_000)
        cascade = pc.ProviderCascade([_provider("a", boom=huge)])
        with pytest.raises(pc.AllProvidersFailed) as excinfo:
            cascade.resolve()
        _pid, text = excinfo.value.attempted[0]
        assert len(text) <= pc.MAX_ERROR_TEXT
        assert text.startswith("RuntimeError: xxx")

    def test_short_failure_text_is_kept_whole(self):
        cascade = pc.ProviderCascade([_provider("a", boom=RuntimeError("down"))])
        with pytest.raises(pc.AllProvidersFailed) as excinfo:
            cascade.resolve()
        assert excinfo.value.attempted == [("a", "RuntimeError: down")]

    def test_all_failed_message_names_ids_not_error_text(self):
        cascade = pc.ProviderCascade([_provider("a", boom=RuntimeError("secret-ish detail"))])
        with pytest.raises(pc.AllProvidersFailed) as excinfo:
            cascade.resolve()
        assert "secret-ish" not in str(excinfo.value)
        assert "a" in str(excinfo.value)

    def test_optional_names_the_exception_type_in_its_log(self, caplog):
        def boom():
            raise KeyError("sub-source down")

        with caplog.at_level(logging.DEBUG, logger="core.provider_cascade"):
            assert pc.optional(boom, default=[]) == []
        assert any("KeyError" in rec.getMessage() for rec in caplog.records)

    def test_optional_does_not_swallow_base_exceptions(self):
        def interrupt():
            raise KeyboardInterrupt

        with pytest.raises(KeyboardInterrupt):
            pc.optional(interrupt)
