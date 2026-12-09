"""Ruling 2026-12-08: remote LCU control (docs/rulings/2026-12-08-remote-lcu-control.md).

Policy (Overwolf notice 2026-12-03, verbatim): "Riot Games does not allow tools or
features that let players accept queues and operate champ select on mobile."

R0 (operator order): RC is single-machine. The bind and peer halves are pinned in
tests/test_dashboard_bind_profile_pkg.py; this file holds the source guard over the
slice's runtime files.

R1 (distribution build: the DISTRIBUTION_BUILD marker, core/distribution.py; forced
here with RC_DISTRIBUTION=1, which core/distribution.py reads for exactly this):
  * /api/lcu-cmd answers 403 for EVERY verb, loopback included; so do the two
    routes that reach the same LCU queue (/api/loadout/apply, /api/sr-draft/apply);
  * POST /api/lcu/auto-accept answers 403 and writes nothing; GET says enabled false
    even when the saved preference says true;
  * core.auto_accept_pref.is_enabled() is False and set_enabled() is refused;
  * tools/lcu_agent.py execute_command refuses every verb and auto_features does
    nothing.
The own-box (no marker) behaviour is pinned unchanged beside each of them.
"""
from __future__ import annotations

import ast
import http.client
import io
import json
import re
import sys
from pathlib import Path

import pytest

from core import auto_accept_pref
from core import distribution
from dashboard import _dispatch
from dashboard import routes_auto_accept, routes_loadout, routes_sr_draft
from dashboard._handler import Handler
from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

sys.path.insert(0, str(REPO_ROOT / "tools"))
import lcu_agent  # noqa: E402

RULING = REPO_ROOT / "docs" / "rulings" / "2026-12-08-remote-lcu-control.md"
POLICY = ('"Riot Games does not allow tools or\n'
          'features that let players accept queues and operate champ select on mobile."')
REFUSED = (403, {"ok": False, "error": "lcu_writes_disabled"})


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    for name in ("RC_DISTRIBUTION", "RC_DASH_TOKEN", "RC_DASH_BIND", "RC_DASH_CONTROL_NETS"):
        monkeypatch.delenv(name, raising=False)
    # The checkout must not carry the marker, or "own box" below would be a lie.
    assert not distribution.is_distribution()


@pytest.fixture
def dist(monkeypatch):
    monkeypatch.setenv("RC_DISTRIBUTION", "1")
    assert distribution.is_distribution()


@pytest.fixture
def pref_file(tmp_path, monkeypatch):
    path = tmp_path / "auto_accept_pref.json"
    path.write_text('{"enabled": true}', encoding="utf-8")
    monkeypatch.setattr(auto_accept_pref, "_PREF_PATH", path)
    monkeypatch.setattr(auto_accept_pref, "_last_good", None)
    return path


@pytest.fixture
def upstream(monkeypatch):
    """Every outbound hop to the :8889 LCU queue, recorded; none reaches a socket."""
    calls = []

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def read(self):
            return b'{"id": 1}'

    def fake_urlopen(req, timeout=None):
        calls.append(req.full_url)
        return _Resp()

    monkeypatch.setattr(routes_loadout, "_urlopen", fake_urlopen)
    monkeypatch.setattr(routes_loadout, "_post_lcu_cmd", lambda cmd: calls.append(cmd) or b'{"id": 1}')
    monkeypatch.setattr(routes_sr_draft, "_enqueue", lambda cmd, tok: calls.append(cmd) or True)
    return calls


def _headers(pairs):
    msg = http.client.HTTPMessage()
    for k, v in pairs.items():
        msg[k] = v
    return msg


class _Conn:
    def getsockname(self):
        return ("127.0.0.1", 8888)


def _post(path: str, payload: dict):
    """A loopback POST through the real do_POST and the real dispatch table."""
    body = json.dumps(payload).encode("utf-8")
    h = Handler.__new__(Handler)
    h.headers = _headers({"Content-Length": str(len(body))})
    h.path = path
    h.rfile = io.BytesIO(body)
    h.client_address = ("127.0.0.1", 50000)
    h.connection = _Conn()
    h._csrf_ok = lambda: True
    sent = []
    h._send = lambda code, data, ctype=None: sent.append((code, json.loads(data)))
    h.do_POST()
    return sent


def _get(path: str):
    h = Handler.__new__(Handler)
    h.path = path
    sent = []
    h._send = lambda code, data, ctype=None: sent.append((code, json.loads(data)))
    assert _dispatch.dispatch_get(h)
    return sent


VERBS = sorted(routes_loadout._LCU_ALLOWED_CMDS)


# -- R1: the HTTP surface -------------------------------------------------------

def test_the_verb_enumeration_is_not_empty():
    assert len(VERBS) > 20 and "accept_ready" in VERBS and "lock_pick" in VERBS


@pytest.mark.parametrize("verb", VERBS)
def test_distribution_refuses_every_lcu_cmd_verb_from_loopback(verb, dist, upstream):
    assert _post("/api/lcu-cmd", {"cmd": verb}) == [REFUSED]
    assert upstream == []


def test_distribution_refuses_an_unknown_verb_the_same_way(dist, upstream):
    assert _post("/api/lcu-cmd", {"cmd": "no_such_verb"}) == [REFUSED]


def test_own_box_lcu_cmd_still_forwards(upstream):
    sent = _post("/api/lcu-cmd", {"cmd": "accept_ready"})
    assert sent[-1][0] == 200
    assert upstream == ["http://127.0.0.1:8889/lcu-cmd"]


@pytest.mark.parametrize(("path", "payload"), [
    ("/api/loadout/apply", {"champion": "Ahri", "variant": "core"}),
    ("/api/sr-draft/apply", {"champion": "Ahri", "key": "a"}),
])
def test_distribution_refuses_the_queue_writing_siblings(path, payload, dist, upstream):
    assert _post(path, payload) == [REFUSED]
    assert upstream == []


def test_distribution_refuses_the_auto_accept_post(dist, pref_file):
    before = pref_file.read_bytes()
    assert _post("/api/lcu/auto-accept", {"enabled": True}) == [REFUSED]
    assert _post("/api/lcu/auto-accept", {"enabled": False}) == [REFUSED]
    assert pref_file.read_bytes() == before


def test_distribution_auto_accept_get_says_disabled_over_a_true_file(dist, pref_file):
    assert _get("/api/lcu/auto-accept") == [(200, {"ok": True, "enabled": False})]


def test_own_box_auto_accept_get_reads_the_file(pref_file):
    assert _get("/api/lcu/auto-accept") == [(200, {"ok": True, "enabled": True})]


def test_own_box_auto_accept_post_still_saves(pref_file):
    assert _post("/api/lcu/auto-accept", {"enabled": False}) == [(200, {"ok": True, "enabled": False})]
    assert json.loads(pref_file.read_text(encoding="utf-8")) == {"enabled": False}


# -- R1: the preference module ---------------------------------------------------

def test_distribution_pref_is_disabled_and_set_is_refused(dist, pref_file):
    assert auto_accept_pref.is_enabled() is False
    before = pref_file.read_bytes()
    for value in (True, False):
        with pytest.raises(auto_accept_pref.AutoAcceptRefusedError):
            auto_accept_pref.set_enabled(value)
    assert pref_file.read_bytes() == before


def test_the_refusal_is_not_an_oserror():
    # The route maps OSError to a 503 "retry"; a refusal must never read as one.
    assert not issubclass(auto_accept_pref.AutoAcceptRefusedError, OSError)


def test_own_box_pref_reads_the_file(pref_file):
    assert auto_accept_pref.is_enabled() is True


# -- R1: the LCU agent -----------------------------------------------------------

@pytest.mark.parametrize("verb", VERBS)
def test_distribution_agent_refuses_every_command(verb, dist, monkeypatch):
    assert "set_config" in VERBS
    lcu_calls = []
    monkeypatch.setattr(lcu_agent, "lcu_request", lambda *a, **k: lcu_calls.append(a) or (None, None))
    before = dict(lcu_agent.CONFIG)
    result = lcu_agent.execute_command({"cmd": verb, "auto_accept": True})
    assert result["ok"] is False
    assert lcu_calls == []
    assert before == lcu_agent.CONFIG


def test_distribution_agent_auto_features_do_nothing(dist, monkeypatch):
    lcu_calls = []
    monkeypatch.setattr(lcu_agent, "lcu_request", lambda *a, **k: lcu_calls.append(a) or (None, None))
    monkeypatch.setitem(lcu_agent._lcu, "port", "1234")
    monkeypatch.setitem(lcu_agent.CONFIG, "auto_accept", True)
    monkeypatch.setitem(lcu_agent.CONFIG, "summoner_override", True)
    lcu_agent.auto_features()
    assert lcu_calls == []


def test_own_box_agent_auto_accept_still_polls(monkeypatch):
    """Positive control for the test above: the same setup does reach the LCU."""
    lcu_calls = []
    monkeypatch.setattr(lcu_agent, "lcu_request", lambda *a, **k: lcu_calls.append(a) or (None, None))
    monkeypatch.setitem(lcu_agent._lcu, "port", "1234")
    monkeypatch.setitem(lcu_agent.CONFIG, "auto_accept", True)
    monkeypatch.setitem(lcu_agent.CONFIG, "summoner_override", False)
    lcu_agent.auto_features()
    assert lcu_calls and lcu_calls[0][:2] == ("GET", "/lol-matchmaking/v1/ready-check")


# -- the ruling file ---------------------------------------------------------------

def test_the_ruling_is_committed_ascii_lf_and_quotes_the_policy():
    raw = RULING.read_bytes()
    assert raw.isascii() and b"\r" not in raw
    text = raw.decode("ascii")
    assert POLICY in text
    for heading in ("R0 Operator order", "R1 Distribution", "R3 Auto-accept", "R4 No DevRel"):
        assert heading in text, heading
    assert text.count("Reverses if:") == 4


# -- R0 source guard: the slice's runtime files ---------------------------------

SCOPE = frozenset({
    "dashboard/server.py", "dashboard/_handler.py",
    "ops/launcher/services.json", "ops/launcher/service_host.py",
    "dashboard/routes_loadout.py", "dashboard/routes_auto_accept.py",
    "dashboard/routes_sr_draft.py", "core/auto_accept_pref.py",
    "tools/lcu_agent.py", "rc-shell/src/launcher.js", "tools/run_packaged_smoke.py",
})
FORBIDDEN = re.compile(r"100\.64|fd7a|CONTROL_NETS|TAILNET|RC_DASH_BIND|tailnet|tailscale", re.IGNORECASE)
_WILDCARDS = {"0.0.0.0", "::", "[::]", "::0"}


def _scoped_files() -> list[Path]:
    files = [p for p in repo_files(REPO_ROOT, ("*.py", "*.js", "*.json"))
             if relative_posix(p) in SCOPE]
    return files


def _wildcard_literals(text: str) -> list[int]:
    return [n.lineno for n in ast.walk(ast.parse(text))
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.strip() in _WILDCARDS]


def test_the_scope_walk_reaches_every_scoped_file():
    """Anchor: an empty or partial enumeration would pass the guard below."""
    reached = {relative_posix(p) for p in _scoped_files()}
    assert reached == SCOPE, sorted(SCOPE - reached)


@pytest.mark.parametrize("rel", sorted(SCOPE))
def test_no_tailnet_or_remote_bind_text_in_the_runtime_file(rel):
    text = (REPO_ROOT / rel).read_text(encoding="utf-8")
    hits = [(i, m.group(0)) for i, line in enumerate(text.splitlines(), 1)
            for m in [FORBIDDEN.search(line)] if m]
    assert hits == [], f"{rel}: {hits}"
    if rel.endswith(".py"):
        assert _wildcard_literals(text) == [], f"{rel}: a wildcard host literal"


def test_the_guard_fires_on_each_forbidden_shape():
    for sample in ("TAILNET_NETS = 1", "100.64.0.0/10", "fd7a:115c:a1e0::/48",
                   "RC_DASH_CONTROL_NETS", "RC_DASH_BIND", "the Tailnet view", "Tailscale Funnel"):
        assert FORBIDDEN.search(sample), sample
    assert _wildcard_literals('HOST = "::"\n') == [1]
    assert _wildcard_literals('srv.bind(("0.0.0.0", 0))\n') == [1]
    assert _wildcard_literals('HOST = "127.0.0.1"\nx = s.split("::1")\n') == []
