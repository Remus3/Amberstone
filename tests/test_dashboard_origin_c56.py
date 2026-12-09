"""s185 C56: RC's own local clients follow the dashboard's REAL scheme.

``tools/hotkey_listener.py`` hard-coded ``https://127.0.0.1:8888`` (and polled
it every 2 s); ``tools/lcu_agent.py`` defaulted to the same. The dashboard
speaks TLS only when the mkcert pair ``ops/tls/rc.pem`` + ``rc-key.pem`` sits
under its app dir (``dashboard/server.py`` ``_build_server``); an installed
app ships no pair, so it serves plain HTTP and every hotkey poll failed - the
decision hotkeys were dead in the packaged profile.

``core/dashboard_origin.py`` answers "where does the dashboard serve", in this
order: ``RC_DASHBOARD_BASE`` (explicit override, the lcu_agent knob), the
``origin`` the service host measured and wrote to
``<state root>/ops/runtime/launcher_status.json`` (the same field the shell
reads), else the dashboard's own cert-pair rule (https with the pair, which is
today's dev behaviour, http without it).

The packaged dashboard also gates control POSTs on ``RC_DASH_TOKEN`` (REL-3),
and ``POST /api/decisions/<id>`` is a control endpoint, so the listener sends
``X-RC-Token`` from that variable when the service host exported one.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import core.dashboard_origin as do  # noqa: E402
from tests._module_view import bind_urlopen  # noqa: E402


def _status(tmp_path: Path, origin: object) -> Path:
    p = tmp_path / "state" / "ops" / "runtime" / "launcher_status.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"schema": 1, "origin": origin}), encoding="utf-8")
    return p


def _app(tmp_path: Path, *, tls: bool) -> Path:
    app = tmp_path / "app"
    (app / "ops" / "tls").mkdir(parents=True, exist_ok=True)
    if tls:
        (app / "ops" / "tls" / "rc.pem").write_text("x", encoding="ascii")
        (app / "ops" / "tls" / "rc-key.pem").write_text("x", encoding="ascii")
    return app


def _env(tmp_path: Path, **extra: str) -> dict[str, str]:
    return {"RC_STATE_ROOT": str(tmp_path / "state"), **extra}


# -- the resolver ------------------------------------------------------------------

def test_the_measured_origin_in_the_status_file_wins(tmp_path):
    _status(tmp_path, "http://127.0.0.1:8888")
    got = do.dashboard_origin(environ=_env(tmp_path), app_root=_app(tmp_path, tls=True))
    assert got == "http://127.0.0.1:8888"


def test_no_status_file_follows_the_cert_pair(tmp_path):
    env = _env(tmp_path)
    assert do.dashboard_origin(environ=env, app_root=_app(tmp_path, tls=True)) == \
        "https://127.0.0.1:8888"
    assert do.dashboard_origin(environ=env, app_root=_app(tmp_path / "b", tls=False)) == \
        "http://127.0.0.1:8888"


@pytest.mark.parametrize("bad", [
    None, 7, "", "ftp://127.0.0.1:8888", "http://example.com:8888",
    "http://127.0.0.1:9999", "http://127.0.0.1:8888/x", "http://u@127.0.0.1:8888",
    "http://127.0.0.1:8888?q=1", "http://127.0.0.1",
])
def test_an_unusable_status_origin_falls_back_to_the_cert_rule(tmp_path, bad):
    _status(tmp_path, bad)
    got = do.dashboard_origin(environ=_env(tmp_path), app_root=_app(tmp_path, tls=False))
    assert got == "http://127.0.0.1:8888"


def test_a_malformed_or_oversize_status_file_is_ignored(tmp_path):
    p = _status(tmp_path, "http://127.0.0.1:8888")
    p.write_text("{not json", encoding="utf-8")
    app = _app(tmp_path, tls=True)
    assert do.dashboard_origin(environ=_env(tmp_path), app_root=app).startswith("https://")
    p.write_text(json.dumps({"origin": "http://127.0.0.1:8888",
                             "pad": "x" * (do.MAX_STATUS_BYTES + 1)}), encoding="utf-8")
    assert do.dashboard_origin(environ=_env(tmp_path), app_root=app).startswith("https://")


def test_the_explicit_override_wins(tmp_path):
    _status(tmp_path, "http://127.0.0.1:8888")
    env = _env(tmp_path, RC_DASHBOARD_BASE="https://127.0.0.1:8888/")
    assert do.dashboard_origin(environ=env, app_root=_app(tmp_path, tls=False)) == \
        "https://127.0.0.1:8888"


def test_the_dashboard_and_the_resolver_share_one_cert_rule(tmp_path):
    from dashboard import server
    app = _app(tmp_path, tls=False)
    srv, scheme = server._build_server(app, object, host="127.0.0.1", port=0)
    try:
        assert scheme == "http"
        assert do.tls_pair_paths(app) == (app / "ops" / "tls" / "rc.pem",
                                          app / "ops" / "tls" / "rc-key.pem")
        assert do.cert_rule_scheme(app) == scheme
    finally:
        if srv is not None:
            srv.server_close()


# -- the hotkey listener -----------------------------------------------------------

# A first-party module: a failed import must FAIL, never skip
# (tests/test_skip_condition_hygiene.py). It is Windows-only, so it loads there.
if sys.platform == "win32":
    from tools import hotkey_listener as hk
else:
    hk = None


class _Resp:
    status = 200

    def __init__(self, body: bytes = b'{"pending": []}'):
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self._body


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 hotkey listener")
def test_the_listener_polls_the_resolved_origin(monkeypatch):
    seen: list[str] = []
    monkeypatch.setattr(hk, "dashboard_origin", lambda: "http://127.0.0.1:8888")
    hk._ORIGIN_CACHE.clear()

    def fake(req, *a, **k):
        seen.append(req.full_url)
        return _Resp()

    bind_urlopen(monkeypatch, hk, fake)
    hk.DecisionCache().refresh()
    assert seen == ["http://127.0.0.1:8888/api/decisions"]


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 hotkey listener")
def test_the_listener_rereads_the_origin_after_its_ttl(monkeypatch):
    answers = iter(["https://127.0.0.1:8888", "http://127.0.0.1:8888"])
    monkeypatch.setattr(hk, "dashboard_origin", lambda: next(answers))
    hk._ORIGIN_CACHE.clear()
    clock = [100.0]
    assert hk.dashboard_base(now=lambda: clock[0]) == "https://127.0.0.1:8888"
    clock[0] += 1.0
    assert hk.dashboard_base(now=lambda: clock[0]) == "https://127.0.0.1:8888"
    clock[0] += hk.ORIGIN_TTL_S
    assert hk.dashboard_base(now=lambda: clock[0]) == "http://127.0.0.1:8888"


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 hotkey listener")
@pytest.mark.parametrize("token", ["tok-123", ""])
def test_the_choice_post_carries_the_dash_token_only_when_set(monkeypatch, token):
    captured: dict[str, object] = {}
    monkeypatch.setattr(hk, "dashboard_origin", lambda: "http://127.0.0.1:8888")
    hk._ORIGIN_CACHE.clear()
    if token:
        monkeypatch.setenv("RC_DASH_TOKEN", token)
    else:
        monkeypatch.delenv("RC_DASH_TOKEN", raising=False)

    def fake(req, *a, **k):
        captured["url"] = req.full_url
        captured["tok"] = req.get_header("X-rc-token")
        return _Resp(b"{}")

    bind_urlopen(monkeypatch, hk, fake)
    assert hk.post_choice("d1", "CONTEST") is True
    assert captured["url"] == "http://127.0.0.1:8888/api/decisions/d1"
    assert captured["tok"] == (token or None)


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 hotkey listener")
def test_the_listener_has_no_hard_coded_dashboard_scheme():
    src = (ROOT / "tools" / "hotkey_listener.py").read_text(encoding="utf-8")
    assert "https://127.0.0.1:8888" not in src
    assert "http://127.0.0.1:8888" not in src


# -- the LCU agent -----------------------------------------------------------------

def test_the_lcu_agent_posts_to_the_resolved_origin(monkeypatch):
    import tools.lcu_agent as agent
    monkeypatch.delenv("RC_DASHBOARD_BASE", raising=False)
    monkeypatch.setattr(agent, "dashboard_origin", lambda: "http://127.0.0.1:8888")
    seen: list[str] = []

    def fake(req, *a, **k):
        seen.append(req.full_url)
        return _Resp(b"")

    bind_urlopen(monkeypatch, agent, fake)
    assert agent.post_team_context_refresh({"queue_id": 1, "roster": []}) == (True, "ok")
    assert agent.post_last_match_ingest("p", {}) == (True, "ok")
    assert seen == ["http://127.0.0.1:8888/api/team-context/refresh",
                    "http://127.0.0.1:8888/api/last-match/ingest"]
