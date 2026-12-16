"""Second true-audit pass on core/lcu_events.py (s144 cycle 633).

The first pass (s144 cycle 14, tests in tests/test_lcu_events.py) closed the
proxy, IPv6, deep-nesting, bad-subscribe and orphaned-read defects. This pass
pins four more, each red against the module as it stood before the fix:

- S144-T-2592: ``dispatch`` iterated a SNAPSHOT of each URI's entries, so an
  observer unsubscribed by an earlier callback in the same dispatch was still
  called once after its unsubscribe returned.
- S144-T-2593: ``_parse_event`` never read the WAMP topic (frame[1]) and
  compared the opcode with ``!=``, so a frame on another topic, or one whose
  opcode was the float 8.0, was dispatched as an OnJsonApiEvent although the
  docstring promises (None, None) for anything that is not one.
- S144-T-2594: the constructor took any host, ``int(port)`` and any password.
  A host such as ``evil.example/@x`` built ``wss://evil.example/@x:...`` and
  sent the Basic header carrying the LCU password to evil.example; a bool
  port became 1, a float port was truncated, 0 / 65536 were kept, and a None
  host or password failed only inside ``run()``, where the broad socket-fault
  catch logged it as a disconnect and retried forever.
- S144-T-2595: ``subscribe`` took any ``prefix``; the string "no" (truthy)
  registered a prefix listener that saw every child URI.
"""

from __future__ import annotations

import json

import pytest

from core import lcu_events

_BUS = lcu_events.LcuEventBus


def _frame(op=8, topic="OnJsonApiEvent", uri="/lol-gameflow/v1/gameflow-phase", data="Lobby"):
    return json.dumps([op, topic, {"uri": uri, "data": data, "eventType": "Update"}])


# --------------------------------------------------------------------------
# S144-T-2592: an observer unsubscribed mid-dispatch is not called afterwards
# --------------------------------------------------------------------------


def test_observer_unsubscribed_by_an_earlier_callback_is_not_called():
    reg = lcu_events.SubscriptionRegistry()
    calls = []
    holder = {}

    def first(_p):
        calls.append("first")
        holder["unsub_second"]()

    reg.subscribe("/x", first)
    holder["unsub_second"] = reg.subscribe("/x", lambda _p: calls.append("second"))

    assert reg.dispatch("/x", 1) == 1
    assert calls == ["first"]


def test_prefix_observer_unsubscribed_mid_dispatch_is_not_called():
    reg = lcu_events.SubscriptionRegistry()
    calls = []
    holder = {}

    def exact(_p):
        calls.append("exact")
        holder["unsub_prefix"]()

    reg.subscribe("/a/b", exact)
    reg.subscribe("/a", lambda _p: calls.append("other"))
    holder["unsub_prefix"] = reg.subscribe("/a/b", lambda _p: calls.append("prefix"), prefix=True)

    assert reg.dispatch("/a/b", 1) == 1
    assert calls == ["exact"]
    assert reg.active_uris() == ("/a/b", "/a")


def test_self_unsubscribe_is_called_once_then_never_again():
    reg = lcu_events.SubscriptionRegistry()
    calls = []
    holder = {}

    def once(p):
        calls.append(p)
        holder["unsub"]()

    holder["unsub"] = reg.subscribe("/x", once)
    assert reg.dispatch("/x", 1) == 1
    assert reg.dispatch("/x", 2) == 0
    assert calls == [1]


def test_a_listener_subscribed_mid_dispatch_waits_for_the_next_event():
    reg = lcu_events.SubscriptionRegistry()
    calls = []

    def adder(p):
        calls.append(("adder", p))
        if p == 1:
            reg.subscribe("/x", lambda q: calls.append(("late", q)))

    reg.subscribe("/x", adder)
    assert reg.dispatch("/x", 1) == 1
    assert reg.dispatch("/x", 2) == 2
    assert calls == [("adder", 1), ("adder", 2), ("late", 2)]


def test_unsubscribe_is_still_idempotent_and_releases_once():
    reg = lcu_events.SubscriptionRegistry()
    released = []
    reg.on_release = released.append
    unsub = reg.subscribe("/x", lambda _p: None)
    unsub()
    unsub()
    assert released == ["/x"]
    assert reg.active_uris() == ()


def test_unsubscribe_of_a_superseded_uri_list_leaves_the_new_one_alone():
    reg = lcu_events.SubscriptionRegistry()
    released = []
    reg.on_release = released.append
    calls = []
    unsub_old = reg.subscribe("/x", lambda _p: calls.append("old"))
    unsub_old()
    reg.subscribe("/x", lambda _p: calls.append("new"))
    unsub_old()
    assert reg.dispatch("/x", 1) == 1
    assert calls == ["new"]
    assert released == ["/x"]


# --------------------------------------------------------------------------
# S144-T-2593: only an OnJsonApiEvent EVENT frame is parsed
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "topic",
    ["OnServiceProxyAsyncResponse", "OnJsonApiEventX", "onjsonapievent", "", None, 5, ["OnJsonApiEvent"]],
)
def test_a_frame_on_another_topic_is_not_an_event(topic):
    assert _BUS._parse_event(_frame(topic=topic)) == (None, None)


@pytest.mark.parametrize("op", [8.0, True, "8", None, [8]])
def test_an_opcode_that_is_not_the_int_8_is_not_an_event(op):
    assert _BUS._parse_event(_frame(op=op)) == (None, None)


@pytest.mark.parametrize(
    "topic",
    ["OnJsonApiEvent", "OnJsonApiEvent_lol-gameflow_v1_gameflow-phase"],
)
def test_the_firehose_and_per_endpoint_topics_still_parse(topic):
    assert _BUS._parse_event(_frame(topic=topic)) == ("/lol-gameflow/v1/gameflow-phase", "Lobby")


def test_endpoint_topic_output_is_accepted_by_the_parser():
    topic = lcu_events.endpoint_topic("/lol-champ-select/v1/session")
    raw = _frame(topic=topic, uri="/lol-champ-select/v1/session", data={})
    assert _BUS._parse_event(raw) == ("/lol-champ-select/v1/session", {})


def test_bytes_frame_on_the_firehose_still_parses():
    assert _BUS._parse_event(_frame().encode()) == ("/lol-gameflow/v1/gameflow-phase", "Lobby")


# --------------------------------------------------------------------------
# S144-T-2594: the constructor refuses an endpoint it cannot safely use
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "host",
    [
        None,
        "",
        "   ",
        "evil.example/@x",
        "127.0.0.1@evil.example",
        "127.0.0.1:2999",
        "a b",
        "host\r\nX-Injected: 1",
        "fe80::1%eth0",
        "[::1",
        b"127.0.0.1",
        2130706433,
    ],
)
def test_a_host_that_is_not_a_hostname_or_ip_is_refused(host):
    with pytest.raises((TypeError, ValueError)):
        _BUS(host, 12345, "pw")


@pytest.mark.parametrize(
    ("host", "url"),
    [
        ("LOCALHOST", "wss://localhost:12345/"),
        (" 127.0.0.1 ", "wss://127.0.0.1:12345/"),
        ("rc-host.example-tailnet.ts.net", "wss://rc-host.example-tailnet.ts.net:12345/"),
        ("::1", "wss://[::1]:12345/"),
        ("[::1]", "wss://[::1]:12345/"),
    ],
)
def test_a_valid_host_builds_the_canonical_url(host, url):
    assert _BUS(host, 12345, "pw")._url() == url


@pytest.mark.parametrize("port", [True, False, 12345.0, 12345.9, "12345", None, float("inf"), float("nan")])
def test_a_port_that_is_not_an_int_is_refused(port):
    with pytest.raises(TypeError):
        _BUS("127.0.0.1", port, "pw")


@pytest.mark.parametrize("port", [0, -1, 65536, 10**30])
def test_a_port_outside_1_to_65535_is_refused(port):
    with pytest.raises(ValueError, match=r"1\.\.65535"):
        _BUS("127.0.0.1", port, "pw")


@pytest.mark.parametrize("port", [1, 2999, 65535])
def test_a_port_inside_the_range_is_kept(port):
    assert _BUS("127.0.0.1", port, "pw")._port == port


@pytest.mark.parametrize("password", [None, b"s3cret-bytes", 1234, ["s3cret"]])
def test_a_password_that_is_not_a_str_is_refused(password):
    with pytest.raises(TypeError) as info:
        _BUS("127.0.0.1", 12345, password)
    assert "s3cret" not in str(info.value)
    assert "1234" not in str(info.value)


@pytest.mark.parametrize("password", ["", "   ", "\t\n"])
def test_a_blank_password_is_refused(password):
    with pytest.raises(ValueError, match="non-blank"):
        _BUS("127.0.0.1", 12345, password)


def test_no_refusal_message_carries_the_password():
    secret = "hunter2-lcu-secret"  # rc-credential-scan: allow-fixture
    for host, port in ((None, 12345), ("evil.example/@x", 12345), ("127.0.0.1", 0), ("127.0.0.1", True)):
        with pytest.raises((TypeError, ValueError)) as info:
            _BUS(host, port, secret)
        assert secret not in str(info.value)
        assert secret not in repr(info.value)


def test_a_valid_endpoint_keeps_the_password_for_the_auth_header():
    bus = _BUS("127.0.0.1", 12345, "pw")
    assert bus._auth_header() == "Basic cmlvdDpwdw=="


# --------------------------------------------------------------------------
# S144-T-2595: subscribe's prefix flag must be a bool
# --------------------------------------------------------------------------


@pytest.mark.parametrize("prefix", ["no", "", 1, 0, None, [True]])
def test_a_prefix_that_is_not_a_bool_is_refused_before_registering(prefix):
    reg = lcu_events.SubscriptionRegistry()
    acquired = []
    reg.on_acquire = acquired.append
    with pytest.raises(TypeError, match="prefix"):
        reg.subscribe("/lol-gameflow", lambda _p: None, prefix=prefix)
    assert reg.active_uris() == ()
    assert acquired == []


@pytest.mark.parametrize(("prefix", "child_seen"), [(True, True), (False, False)])
def test_a_bool_prefix_is_kept(prefix, child_seen):
    reg = lcu_events.SubscriptionRegistry()
    seen = []
    reg.subscribe("/lol-gameflow", seen.append, prefix=prefix)
    reg.dispatch("/lol-gameflow/v1/session", 1)
    assert (seen == [1]) is child_seen


def test_the_bus_subscribe_passes_the_prefix_check_through():
    bus = _BUS("127.0.0.1", 12345, "pw")
    with pytest.raises(TypeError, match="prefix"):
        bus.subscribe("/x", lambda _p: None, prefix="yes")
    assert bus.registry.active_uris() == ()
