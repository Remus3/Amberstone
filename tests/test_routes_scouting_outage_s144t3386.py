"""S144-T-3386: /api/scouting - an outage is not a rank, and one reply each.

Two defects, both driven through the real core.riot_api outcome path (only
the HTTP call is faked):

* get_summoner_rank returns None for a 404 AND for a 5xx, a refused key, a
  transport failure or a body of the wrong shape. Only a throttle was told
  apart, so every other failure was shown as "Unranked" and cached for five
  minutes.
* The reply was written inside the route's own try, so a client that hung up
  was logged as a route failure and sent a second, 500 reply.
"""
from __future__ import annotations

import json
import logging
import urllib.error
from unittest import mock

import pytest

import core.riot_api as ra
import dashboard.routes_scouting as rs
from tests.test_riot_api_rate_limit_outcome import _Base, _resp, _seq

_PUUID = "synthetic-puuid-outage"
_GOLD = json.dumps([{
    "queueType": "RANKED_SOLO_5x5", "tier": "GOLD", "rank": "II",
    "leaguePoints": 5, "wins": 3, "losses": 1}]).encode("ascii")


def _raise_url_error(_url, _key, timeout_s=None):
    raise urllib.error.URLError("synthetic outage text")


class TestOutageIsNotUnranked(_Base):
    """Runs on _Base: its own key, rate bucket and response cache."""

    def setUp(self):
        super().setUp()
        rs._reset_cache_for_tests()
        self.addCleanup(rs._reset_cache_for_tests)

    def _assert_error_then_recovers(self, http_get):
        with mock.patch.object(ra, "_http_get", http_get):
            got = rs._scout_one(_PUUID, 1000.0)
        assert got.get("error") is True
        assert got["ranked"] is False
        assert got["tier"] is None
        assert got["display"] == "Rank unavailable"
        # The next poll asks Riot again and shows the real rank.
        with mock.patch.object(ra, "_http_get", _seq(_resp(200, _GOLD))):
            again = rs._scout_one(_PUUID, 1001.0)
        assert again["display"] == "GOLD II 5 LP"
        assert again["cached"] is False

    def test_server_error(self):
        self._assert_error_then_recovers(_seq(_resp(503, b"")))

    def test_refused_key_401(self):
        self._assert_error_then_recovers(_seq(_resp(401, b"")))

    def test_refused_key_403(self):
        self._assert_error_then_recovers(_seq(_resp(403, b"")))

    def test_transport_failure(self):
        self._assert_error_then_recovers(_raise_url_error)

    def test_unparsable_body(self):
        self._assert_error_then_recovers(_seq(_resp(200, b"<html>")))

    def test_json_body_of_the_wrong_shape(self):
        self._assert_error_then_recovers(_seq(_resp(200, b'{"a": 1}')))

    def test_key_gone_between_the_check_and_the_call(self):
        with mock.patch.object(ra, "_get_api_key", return_value=None):
            got = rs._scout_one(_PUUID, 1000.0)
        assert got.get("error") is True
        assert rs._cache_get(_PUUID, 1000.0) is None

    def test_empty_list_is_still_a_cached_unranked(self):
        with mock.patch.object(ra, "_http_get", _seq(_resp(200, b"[]"))):
            got = rs._scout_one(_PUUID, 1000.0)
        assert "error" not in got
        assert got["display"] == "Unranked"
        assert rs._cache_get(_PUUID, 1000.0) is not None

    def test_the_log_names_the_outcome_and_not_the_player(self):
        with self.assertLogs("rc.web_dashboard", logging.INFO) as logs, \
             mock.patch.object(ra, "_http_get", _seq(_resp(503, b""))):
            rs._scout_one(_PUUID, 1000.0)
        text = "\n".join(logs.output)
        assert "outcomes=error" in text
        assert _PUUID not in text


# -- one reply per request -----------------------------------------------------

class _HungUp:
    """A handler whose client is gone: every send fails."""

    path = "/api/scouting"

    def __init__(self, exc):
        self.exc = exc
        self.codes = []

    def _send(self, code, _body, _ctype, cache_control=None):
        self.codes.append(code)
        raise self.exc


@pytest.mark.parametrize("configured", [True, False])
@pytest.mark.parametrize("exc", [ConnectionAbortedError("gone"),
                                 BrokenPipeError("gone"),
                                 ValueError("bad header")])
def test_a_failed_send_is_not_answered_twice(exc, configured, caplog):
    h = _HungUp(exc)
    with mock.patch.object(rs.riot_api, "is_configured",
                           return_value=configured), \
         caplog.at_level(logging.DEBUG, logger="rc.web_dashboard"), \
         pytest.raises(type(exc)):
        rs._serve_scouting(h, {"puuids": []})
    assert h.codes == [200]
    assert "request failed" not in caplog.text


def test_a_failed_500_send_reaches_the_handler():
    h = _HungUp(BrokenPipeError("gone"))
    with mock.patch.object(rs.riot_api, "is_configured",
                           side_effect=RuntimeError("boom")), \
         pytest.raises(BrokenPipeError):
        rs._serve_scouting(h, {"puuids": []})
    assert h.codes == [500]
