"""core/dashboard_origin.py first true-audit pass (S144-T-2717..2719).

The resolver's module doc says "Never raises: a client calls it on its poll
path", and its callers lean on that: ``tools/hotkey_listener.post_choice`` and
``tools/lcu_agent.post_team_context_refresh`` (documented "Never raises") call
it OUTSIDE their own try blocks.

- S144-T-2717: a status file of deeply nested JSON (well inside the 64 KiB cap)
  raised RecursionError out of ``json.loads`` - not a ValueError, so the
  ``except (OSError, ValueError)`` let it through and the resolver raised.
- S144-T-2718: ``RC_DASHBOARD_BASE`` was returned verbatim whatever it held.
  A scheme-less ``localhost:8888``, a ``ftp://`` URL, a value with a space or a
  control character, userinfo, a query or a fragment each made EVERY request
  the client built from it fail, although the measured origin in the status
  file would have worked. An unusable override is now ignored and the
  resolver falls through to the measured origin, then the cert rule. A usable
  override still wins verbatim (minus trailing ``/``), non-loopback hosts
  included: ``tools/hotkey_listener._dash_headers`` already withholds the
  token from those on purpose (s197), so the knob may name any host.
- S144-T-2719: the override was trimmed with ``str.strip()``, which also eats
  Unicode spaces (U+3000), and a non-str value in a caller-supplied mapping
  raised AttributeError. Only ASCII whitespace pads it now, and a non-str
  value reads as unset.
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

MEASURED = "http://127.0.0.1:8888"


def _status(tmp_path: Path, body: bytes) -> Path:
    p = tmp_path / "state" / "ops" / "runtime" / "launcher_status.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(body)
    return p


def _measured(tmp_path: Path) -> Path:
    return _status(tmp_path, json.dumps({"origin": MEASURED}).encode("ascii"))


def _app(tmp_path: Path) -> Path:
    app = tmp_path / "app"
    (app / "ops" / "tls").mkdir(parents=True, exist_ok=True)
    (app / "ops" / "tls" / "rc.pem").write_bytes(b"x")
    (app / "ops" / "tls" / "rc-key.pem").write_bytes(b"x")
    return app


def _env(tmp_path: Path, **extra: object) -> dict:
    return {"RC_STATE_ROOT": str(tmp_path / "state"), **extra}


# -- S144-T-2717: deep nesting never escapes ----------------------------------

# Both openers overflow the decoder's stack inside the byte cap (measured on
# Python 3.14: '{"a":' * 13107 does NOT - it reaches end of input first).
@pytest.mark.parametrize("opener", [b"[", b'{"":'])
def test_a_deeply_nested_status_file_reads_as_no_origin(tmp_path, opener):
    body = opener * (do.MAX_STATUS_BYTES // len(opener))
    assert len(body) <= do.MAX_STATUS_BYTES
    p = _status(tmp_path, body)
    assert do.status_file_origin(p) is None
    # The resolver falls through to the cert rule (the pair exists: https).
    got = do.dashboard_origin(environ=_env(tmp_path), app_root=_app(tmp_path))
    assert got == "https://127.0.0.1:8888"


def test_a_shallow_valid_status_file_still_wins(tmp_path):
    """Positive control for the nesting guard: a real file is still read."""
    _measured(tmp_path)
    assert do.dashboard_origin(environ=_env(tmp_path), app_root=_app(tmp_path)) == MEASURED


# -- S144-T-2718: an unusable override is ignored ------------------------------

@pytest.mark.parametrize("bad", [
    "localhost:8888",                       # no scheme: "unknown url type"
    "127.0.0.1:8888",
    "ftp://127.0.0.1:8888",
    "garbage",
    "http://",                              # no host
    "http://127.0.0.1:99999",               # port out of range
    "http://127.0.0.1:88a8",                # non-numeric port
    "http://user:pw@127.0.0.1:8888",        # userinfo  rc-credential-scan: allow-fixture
    "http://127.0.0.1:8888?x=1",            # query: f"{base}/api" breaks
    "http://127.0.0.1:8888#frag",           # fragment
    "http://127.0.0.1:8888/a b",            # inner space
    "http://127.0.0.1:8888/\x00",           # control character
    "http://127.0.0.1:8888\r\nX: y",        # CR/LF
    "http://\uff11\uff12\uff17.0.0.1:8888",  # non-ASCII host
    "http://127.0.0.1:8888/" + "a" * 300,   # over the length cap
])
def test_an_unusable_override_falls_through_to_the_measured_origin(tmp_path, bad):
    _measured(tmp_path)
    env = _env(tmp_path, RC_DASHBOARD_BASE=bad)
    assert do.dashboard_origin(environ=env, app_root=_app(tmp_path)) == MEASURED


@pytest.mark.parametrize(("value", "want"), [
    ("https://127.0.0.1:8888/", "https://127.0.0.1:8888"),
    ("  http://localhost:8890//  ", "http://localhost:8890"),
    ("\thttp://127.0.0.1:8888\n", "http://127.0.0.1:8888"),
    ("http://rc-host:8888", "http://rc-host:8888"),           # any host (s197)
    ("https://rc-host", "https://rc-host"),                   # default port
    ("http://127.0.0.1:8888/prefix", "http://127.0.0.1:8888/prefix"),
    ("HTTP://127.0.0.1:8888", "HTTP://127.0.0.1:8888"),       # verbatim
])
def test_a_usable_override_still_wins_verbatim(tmp_path, value, want):
    _measured(tmp_path)
    env = _env(tmp_path, RC_DASHBOARD_BASE=value)
    assert do.dashboard_origin(environ=env, app_root=_app(tmp_path)) == want


def test_an_unusable_override_with_no_status_file_uses_the_cert_rule(tmp_path):
    env = _env(tmp_path, RC_DASHBOARD_BASE="localhost:8888")
    assert do.dashboard_origin(environ=env, app_root=_app(tmp_path)) == \
        "https://127.0.0.1:8888"


# -- S144-T-2719: trimming and a non-str value ---------------------------------

def test_a_unicode_space_padded_override_is_not_trimmed_into_validity(tmp_path):
    _measured(tmp_path)
    env = _env(tmp_path, RC_DASHBOARD_BASE="\u3000https://rc-host:8888\u3000")
    assert do.dashboard_origin(environ=env, app_root=_app(tmp_path)) == MEASURED


def test_a_unicode_space_only_override_reads_as_unset(tmp_path):
    _measured(tmp_path)
    env = _env(tmp_path, RC_DASHBOARD_BASE="\u3000")
    assert do.dashboard_origin(environ=env, app_root=_app(tmp_path)) == MEASURED


@pytest.mark.parametrize("value", [7, b"http://127.0.0.1:8888", ["x"]])
def test_a_non_str_override_reads_as_unset(tmp_path, value):
    _measured(tmp_path)
    env = _env(tmp_path, RC_DASHBOARD_BASE=value)
    assert do.dashboard_origin(environ=env, app_root=_app(tmp_path)) == MEASURED


def test_the_override_validator_is_public_and_pure():
    assert do.valid_override("  https://rc-host:8888/ ") == "https://rc-host:8888"
    assert do.valid_override("localhost:8888") is None
    assert do.valid_override(None) is None
    assert do.valid_override("") is None
