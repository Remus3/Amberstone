"""s144 true-audit: dashboard/_errors.py, the last-resort error path of every route.

`send_error` and `forward_upstream_error` run when something has ALREADY gone
wrong, on both :8888 and :8895 (Mission Control). They must therefore never
raise and never write a reply the HTTP framing cannot carry. Findings pinned
here (provisional ids, the merger mints the RM ids):

- S144-T-779: `send_error` logged the WHOLE `str(exc)`. Several stdlib
  messages quote their operand in full (`float("x" * n)`, a `KeyError` on a
  client key), so one request could write a megabyte-long log line. The cause
  is now capped before it is scrubbed, with a `...[+N chars]` marker.
- S144-T-780: an exception whose `__str__` raises (directly, or a `KeyError`
  whose key's `repr` raises) made `send_error` raise, so the last-resort path
  sent no reply at all. The cause now reads `<unprintable T: ...>`.
- S144-T-781: `fields` that json cannot encode (an object, a tuple key, a
  cycle) raised out of `send_error`, and a non-finite float was written as a
  bare `NaN` token no strict JSON parser accepts. The envelope is now encoded
  with `allow_nan=False` and falls back to `{"error": msg}`. A non-text
  `public_msg` reads as the generic line instead of raising (or being echoed).
- S144-T-782: `forward_upstream_error` sent ANY status with a JSON body. A
  304 / 204 / 1xx must carry no content, so the body bytes stayed in the
  keep-alive stream and framed the next reply; a 2xx / 3xx / out-of-range /
  non-int status was sent as if it were an error. Only 400..599 is forwarded
  now; everything else is sent as 502 with the upstream-error line.
- S144-T-783: a non-bytes upstream body (str, int) raised AttributeError and a
  non-text `lines` value was echoed into the reply. Now the body is only
  decoded when it is bytes-like, and a non-text line falls back.
- S144-T-784: the never-raises claim is SCOPED - real exceptions from an
  except clause, the argument types the routes pass, and junk values of the
  built-in types. Objects built to sabotage the call are out of scope.

Valid input is unchanged: the characterization tests below pin the exact
bytes for the shapes the live callers send.
"""
from __future__ import annotations

import http
import json
import logging
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dashboard import _errors  # noqa: E402
from dashboard._errors import (  # noqa: E402
    GENERIC_ERROR,
    UPSTREAM_ERROR,
    forward_upstream_error,
    send_error,
)


class _Handler:
    def __init__(self) -> None:
        self.sent: tuple | None = None

    def _send(self, status, payload, ctype):
        assert self.sent is None, "a second reply was written"
        self.sent = (status, payload, ctype)

    def body(self) -> dict:
        assert self.sent is not None, "_send was never called"
        return _strict_loads(self.sent[1])


def _no_constant(token):
    raise AssertionError(f"non-standard JSON constant {token!r} on the wire")


def _strict_loads(raw: bytes):
    return json.loads(raw.decode("utf-8"), parse_constant=_no_constant)


class _Cap(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)

    def messages(self) -> list[str]:
        return [r.getMessage() for r in self.records]


@pytest.fixture
def cap():
    handler = _Cap()
    old = _errors.log.level
    _errors.log.addHandler(handler)
    _errors.log.setLevel(logging.DEBUG)
    try:
        yield handler
    finally:
        _errors.log.removeHandler(handler)
        _errors.log.setLevel(old)


# -- characterization: valid input is byte-for-byte unchanged ---------------

def test_send_error_default_reply_bytes(cap):
    h = _Handler()
    send_error(h, ValueError("short cause"))
    assert h.sent == (500, b'{"error": "internal error - see logs"}',
                      "application/json")
    assert cap.messages() == [
        "internal error - see logs: ValueError: short cause"]


def test_send_error_fields_and_public_msg_bytes(cap):
    h = _Handler()
    send_error(h, OSError("x"), 503, public_msg="coaching paused - retrying",
               fields={"ok": False})
    assert h.sent == (
        503, b'{"ok": false, "error": "coaching paused - retrying"}',
        "application/json")
    assert cap.messages() == ["coaching paused - retrying: OSError: x"]


def test_send_error_error_key_in_fields_is_overwritten_in_place():
    h = _Handler()
    send_error(h, ValueError("x"), fields={"error": "LEAK", "ok": False})
    assert h.sent[1] == b'{"error": "internal error - see logs", "ok": false}'


def test_send_error_cause_at_cap_is_not_marked(cap):
    text = "a" * _errors._CAUSE_LOG_CAP
    send_error(_Handler(), ValueError(text))
    assert cap.messages() == [f"{GENERIC_ERROR}: ValueError: {text}"]


@pytest.mark.parametrize("status,line", [
    (400, "bad request"), (401, "unauthorized"), (403, "forbidden"),
    (404, "not found"), (418, UPSTREAM_ERROR), (500, UPSTREAM_ERROR),
    (502, UPSTREAM_ERROR), (599, UPSTREAM_ERROR),
])
def test_forward_valid_error_status_unchanged(status, line, cap):
    h = _Handler()
    forward_upstream_error(h, status, b"upstream body", "proxy /x")
    assert h.sent == (status, json.dumps({"error": line}).encode("utf-8"),
                      "application/json")
    assert cap.messages() == [
        f"proxy /x: upstream HTTPError {status}: upstream body"]


def test_forward_lines_override_kept():
    h = _Handler()
    forward_upstream_error(h, 404, b"", "api/lcu-cmd-result",
                           lines={404: "pending"})
    assert h.sent == (404, b'{"error": "pending"}', "application/json")


def test_forward_http_status_enum_is_sent_as_plain_int():
    h = _Handler()
    forward_upstream_error(h, http.HTTPStatus.NOT_FOUND, b"", "w")
    assert h.sent[0] == 404 and type(h.sent[0]) is int
    assert h.body() == {"error": "not found"}


# -- S144-T-779: the logged cause is bounded --------------------------------

def test_long_cause_is_capped_in_the_log(cap):
    h = _Handler()
    send_error(h, ValueError("A" * 100000 + "TAILMARK"))
    (msg,) = cap.messages()
    assert "TAILMARK" not in msg
    assert len(msg) < 2 * _errors._CAUSE_LOG_CAP
    assert msg.endswith(f" ...[+{100008 - _errors._CAUSE_LOG_CAP} chars]")
    assert ("A" * _errors._CAUSE_LOG_CAP) in msg
    assert h.body() == {"error": GENERIC_ERROR}


def test_real_float_operand_cause_is_capped(cap):
    try:
        float("x" * 50000)
    except ValueError as exc:
        send_error(_Handler(), exc)
    (msg,) = cap.messages()
    assert len(msg) < 2 * _errors._CAUSE_LOG_CAP


def test_cap_is_applied_before_the_scrub_expands(cap):
    send_error(_Handler(), ValueError("\x1b" * 100000))
    (msg,) = cap.messages()
    # each ESC becomes 4 chars once scrubbed; the cap bounds the input side
    assert len(msg) < 5 * _errors._CAUSE_LOG_CAP
    assert "\x1b" not in msg


# -- S144-T-780: a broken __str__ never costs the reply ---------------------

class _BadStr(Exception):
    def __str__(self):
        raise RuntimeError("str blew up")


class _BadRepr:
    def __repr__(self):
        raise RuntimeError("repr blew up")

    def __hash__(self):
        return 1


def test_unprintable_exception_still_replies(cap):
    h = _Handler()
    send_error(h, _BadStr())
    assert h.sent == (500, b'{"error": "internal error - see logs"}',
                      "application/json")
    (msg,) = cap.messages()
    assert "<unprintable _BadStr: __str__ raised RuntimeError>" in msg


def test_keyerror_on_unprintable_key_still_replies(cap):
    h = _Handler()
    send_error(h, KeyError(_BadRepr()), 400, public_msg="bad request")
    assert h.sent[0] == 400
    assert h.body() == {"error": "bad request"}
    assert "unprintable KeyError" in cap.messages()[0]


def test_str_returning_non_text_still_replies():
    class _NonText(Exception):
        def __str__(self):
            return 5  # noqa: PLE0307 - deliberate: str() raises TypeError on this

    h = _Handler()
    send_error(h, _NonText())
    assert h.body() == {"error": GENERIC_ERROR}


# -- S144-T-781: the envelope always encodes, as strict JSON ----------------

@pytest.mark.parametrize("fields", [
    {"ok": False, "x": object()},
    {("t", 1): 1},
    {"v": float("nan")},
    {"v": float("inf")},
    5,
    "ab",
])
def test_unencodable_fields_still_reply(fields, cap):
    h = _Handler()
    send_error(h, ValueError("x"), 503, fields=fields)
    assert h.sent[0] == 503
    assert h.body() == {"error": GENERIC_ERROR}
    assert any("fields dropped" in m for m in cap.messages())


def test_cyclic_fields_still_reply():
    loop: dict = {}
    loop["self"] = loop
    h = _Handler()
    send_error(h, ValueError("x"), fields={"ok": False, "d": loop})
    assert h.body() == {"error": GENERIC_ERROR}


def test_too_deep_fields_still_reply():
    deep: list = []
    for _ in range(100000):
        deep = [deep]
    h = _Handler()
    send_error(h, ValueError("x"), fields={"ok": False, "d": deep})
    assert h.body() == {"error": GENERIC_ERROR}


@pytest.mark.parametrize("public_msg", [123, ValueError("LEAKMARK"),
                                        ["LEAKMARK"], b"LEAKMARK"])
def test_non_text_public_msg_reads_as_generic(public_msg):
    h = _Handler()
    send_error(h, ValueError("x"), public_msg=public_msg)
    assert h.body() == {"error": GENERIC_ERROR}
    assert b"LEAKMARK" not in h.sent[1]


# -- S144-T-782: only an error status is forwarded --------------------------

@pytest.mark.parametrize("status", [
    100, 101, 200, 204, 299, 300, 301, 304, 307, 399, 600, 999, 0, -404,
    True, False, None, "404", 404.0, [404],
])
def test_non_error_upstream_status_is_sent_as_502(status, cap):
    h = _Handler()
    forward_upstream_error(h, status, b"upstream body", "proxy /x")
    assert h.sent == (502, json.dumps({"error": UPSTREAM_ERROR}).encode(),
                      "application/json")
    assert type(h.sent[0]) is int
    assert len(cap.records) == 1


def test_304_lines_override_not_used_for_a_mapped_status():
    h = _Handler()
    forward_upstream_error(h, 304, b"", "w", lines={304: "not modified"})
    assert h.sent[0] == 502
    assert h.body() == {"error": UPSTREAM_ERROR}


# -- S144-T-783: a non-bytes body or non-text line never raises or echoes ---

@pytest.mark.parametrize("body", ["text body", 5, object(), None,
                                  bytearray(b"ba"), memoryview(b"mv")])
def test_any_upstream_body_never_raises(body):
    h = _Handler()
    forward_upstream_error(h, 404, body, "w")
    assert h.sent == (404, b'{"error": "not found"}', "application/json")


def test_bytes_like_body_is_still_logged(cap):
    forward_upstream_error(_Handler(), 500, bytearray(b"BAMARK"), "w")
    forward_upstream_error(_Handler(), 500, memoryview(b"MVMARK"), "w")
    joined = "\n".join(cap.messages())
    assert "BAMARK" in joined and "MVMARK" in joined


@pytest.mark.parametrize("line", [5, None, "", ["LEAKMARK"], b"LEAKMARK"])
def test_non_text_lines_value_falls_back(line):
    h = _Handler()
    forward_upstream_error(h, 404, b"", "w", lines={404: line})
    assert h.body() == {"error": "not found"}


# -- S144-T-784: the scoped contract - built-in junk never raises -----------
# Objects built to sabotage the call (raising __bool__ / __int__ / metaclass
# slots, __class__ spoofing) are deliberately out of scope: the live callers
# pass real exceptions and built-in values, and each round of hostile objects
# only grew the claim (S144-T-784 root cause, cycle 300).

@pytest.mark.parametrize("status", [10 ** 5000, -(10 ** 5000)],
                         ids=["huge", "neg-huge"])
def test_huge_int_status_never_raises(status, cap):
    h = _Handler()
    forward_upstream_error(h, status, b"", "w")
    assert h.sent == (502, json.dumps({"error": UPSTREAM_ERROR}).encode(),
                      "application/json")
    (msg,) = cap.messages()
    assert msg == "w: upstream HTTPError <int> as 502: "


def test_out_of_range_int_status_is_named_in_the_log(cap):
    forward_upstream_error(_Handler(), 304, b"", "w")
    forward_upstream_error(_Handler(), True, b"", "w")
    assert cap.messages() == ["w: upstream HTTPError 304 as 502: ",
                              "w: upstream HTTPError <bool> as 502: "]


@pytest.mark.parametrize("lines", [[1], "x", 5, (404, "LEAKMARK"),
                                   {"404": "LEAKMARK"}])
def test_non_dict_lines_falls_back(lines):
    h = _Handler()
    forward_upstream_error(h, 404, b"", "w", lines=lines)
    assert h.sent == (404, b'{"error": "not found"}', "application/json")


def test_only_a_bytes_like_body_is_logged(cap):
    # bytes() would happily build b"LEAK" from a list of ints; only the
    # bytes-like body of HTTPError.read() is decoded into the debug line
    forward_upstream_error(_Handler(), 404, [76, 69, 65, 75], "w")
    forward_upstream_error(_Handler(), 404, "LEAK", "w")
    assert cap.messages() == ["w: upstream HTTPError 404: "] * 2


def test_int_enum_lines_key_still_matches():
    h = _Handler()
    forward_upstream_error(h, 404, b"", "w",
                           lines={http.HTTPStatus.NOT_FOUND: "pending"})
    assert h.body() == {"error": "pending"}


@pytest.mark.parametrize("where", [None, 5, b"bytes", object()])
def test_non_text_where_never_raises(where, cap):
    h = _Handler()
    forward_upstream_error(h, 500, b"BODYMARK", where)
    assert h.sent[0] == 500
    (msg,) = cap.messages()
    assert msg.startswith(f"<{type(where).__name__}>: upstream HTTPError 500")


@pytest.mark.parametrize("fields,expected", [
    (0, {"error": GENERIC_ERROR}),
    ([], {"error": GENERIC_ERROR}),
    ([("ok", False)], {"ok": False, "error": GENERIC_ERROR}),
    ({}, {"error": GENERIC_ERROR}),
])
def test_builtin_non_dict_fields_still_reply(fields, expected):
    h = _Handler()
    send_error(h, ValueError("x"), fields=fields)
    assert h.body() == expected


def _released_view():
    view = memoryview(b"RELEASED")
    view.release()
    return view


@pytest.mark.parametrize("make", [
    _released_view,
    lambda: memoryview(b"a").cast("B", ()),
    lambda: memoryview(b"abcd").cast("B", [2, 2]),
], ids=["released", "zero-dim", "two-dim"])
def test_unusual_memoryview_body_never_raises(make):
    h = _Handler()
    forward_upstream_error(h, 404, make(), "w")
    assert h.sent == (404, b'{"error": "not found"}', "application/json")


@pytest.mark.parametrize("exc", [None, "a str, not an exception", 5])
def test_non_exception_exc_never_raises(exc, cap):
    h = _Handler()
    send_error(h, exc, log_traceback=True)
    assert h.body() == {"error": GENERIC_ERROR}
    assert cap.messages() == [
        f"{GENERIC_ERROR}: {type(exc).__name__}: {exc}"]


def test_log_traceback_renders_only_when_asked(cap):
    try:
        raise ValueError("y")
    except ValueError as exc:
        raised = exc
        send_error(_Handler(), exc)
        send_error(_Handler(), exc, log_traceback=True)
    assert cap.records[0].exc_info is None
    assert cap.records[1].exc_info is not None
    assert cap.records[1].exc_info[1] is raised


# -- S144-T-782 for send_error: only an error status is sent -----------------

@pytest.mark.parametrize("status", [400, 404, 500, 503, 599])
def test_send_error_valid_status_unchanged(status):
    h = _Handler()
    send_error(h, ValueError("x"), status)
    assert h.sent == (status, b'{"error": "internal error - see logs"}',
                      "application/json")


@pytest.mark.parametrize("status", [
    200, 204, 304, 399, 600, 0, -500, True, False, None, "500", 500.0,
    10 ** 5000,
], ids=lambda s: ("huge" if type(s) is int and s.bit_length() > 64
                  else f"{type(s).__name__}-{s}"))
def test_send_error_non_error_status_is_sent_as_500(status):
    h = _Handler()
    send_error(h, ValueError("x"), status, fields={"ok": False})
    assert h.sent == (500, b'{"ok": false, "error": "internal error - see logs"}',
                      "application/json")
    assert type(h.sent[0]) is int


def test_send_error_http_status_enum_is_sent_as_plain_int():
    h = _Handler()
    send_error(h, ValueError("x"), http.HTTPStatus.SERVICE_UNAVAILABLE)
    assert h.sent[0] == 503 and type(h.sent[0]) is int


@pytest.mark.parametrize("exc", [("a", "b", "c"), (1, 2), "text", 5])
def test_log_traceback_on_a_non_exception_logs_no_traceback(exc, cap):
    # a junk tuple must never be handed to logging as an exc_info triple
    h = _Handler()
    send_error(h, exc, log_traceback=True)
    assert h.body() == {"error": GENERIC_ERROR}
    (record,) = cap.records
    assert record.exc_info is None


# -- verifier round 1 (cycle 301): built-in values in fields / log_traceback --

@pytest.mark.parametrize("fields", [
    lambda: memoryview(b"abcd").cast("B", (2, 2)),
    lambda: memoryview(b"a").cast("B", ()),
    _released_view,
    lambda: NotImplemented,
    lambda: {"v": NotImplemented},
], ids=["two-dim-view", "zero-dim-view", "released-view", "notimpl",
        "notimpl-value"])
def test_builtin_unbuildable_fields_still_reply(fields, cap):
    h = _Handler()
    send_error(h, ValueError("x"), 503, fields=fields())
    assert h.sent[0] == 503
    assert h.body() == {"error": GENERIC_ERROR}
    assert any("fields dropped" in m for m in cap.messages())


@pytest.mark.parametrize("flag", [
    lambda: memoryview(b"a").cast("B", ()),
    _released_view,
    lambda: NotImplemented,
    lambda: 1,
    lambda: "yes",
], ids=["zero-dim-view", "released-view", "notimpl", "one", "str"])
def test_only_bool_true_turns_the_traceback_on(flag, cap):
    try:
        raise ValueError("y")
    except ValueError as exc:
        h = _Handler()
        send_error(h, exc, log_traceback=flag())
    assert h.body() == {"error": GENERIC_ERROR}
    (record,) = cap.records
    assert record.exc_info is None
