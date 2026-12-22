# arch: regression - RM-827 a key / token file saved with a UTF-8 BOM is read, not refused or sent with the mark | section=tests | frozen=no
"""RM-827: a key or token file saved with a UTF-8 byte-order mark still works.

Windows Notepad ("UTF-8 with BOM") and PowerShell 5.1 (``-Encoding UTF8``)
start the file with EF BB BF. Read as plain ``utf-8`` the mark stays on the
value as U+FEFF, and ``str.strip()`` does not remove it: the ``sk-ant-`` /
``RGAPI-`` prefix check then fails and a good key reads as no key, or a token
goes out with the mark on it and is refused.

- FROZEN, edited under docs/rulings/2026-12-20-frozen-file-grants-s203.md:
  ``main._load_api_key`` and ``GameLifecycleManager._try_read_api_key``.
- Siblings: both Riot key files (core/riot_api.py) and the token readers of
  tools/ds_matchdb_mcp_server.py, tools/phase_watcher.py and
  tools/screen_agent.py.

Not covered on purpose: core/vision_token.py, ops/launcher/first_run.py and
tools/lcu_agent.py refuse a marked token file by a pinned decision
(tests/test_vision_token_true_audit_s144.py).

Every value is invented and every file is under ``tmp_path``.
"""
from __future__ import annotations

import ast
import codecs
import importlib
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
KEY = "sk-ant-TESTONLY000bom"  # rc-credential-scan: allow-fixture
RIOT_KEY = "RGAPI-00000000-0000-0000-0000-000000000827"  # rc-credential-scan: allow-fixture
TOKEN = "TESTONLY-token-827"  # rc-credential-scan: allow-fixture

SAVED_AS = [
    pytest.param(b"", b"", id="plain"),
    pytest.param(codecs.BOM_UTF8, b"", id="bom"),
    pytest.param(codecs.BOM_UTF8, b"\r\n", id="bom-crlf"),
]


def _load_main_api_key(app_dir: Path) -> tuple[str, dict[str, str]]:
    """Run main.py's own ``_load_api_key``; importing main.py starts RC."""
    path = ROOT / "main.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_load_api_key")
    module = compile(ast.Module(body=[fn], type_ignores=[]), str(path), "exec")
    code = next(c for c in module.co_consts if isinstance(c, types.CodeType))
    environ: dict[str, str] = {}
    log = types.SimpleNamespace(info=lambda *_a: None, error=lambda *_a: None)
    scope = {"os": types.SimpleNamespace(environ=environ), "APP_DIR": app_dir, "_log": log}
    return types.FunctionType(code, scope)(), environ


@pytest.mark.parametrize(("mark", "end"), SAVED_AS)
def test_main_exports_the_key(tmp_path, mark, end):
    (tmp_path / "API-Key-Claude.txt").write_bytes(mark + KEY.encode("ascii") + end)
    key, environ = _load_main_api_key(tmp_path)
    assert key == KEY
    assert environ == {"ANTHROPIC_API_KEY": KEY}


@pytest.mark.parametrize(("mark", "end"), SAVED_AS)
def test_game_lifecycle_reads_the_key(tmp_path, monkeypatch, mark, end):
    from app import _game_lifecycle as glc

    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(glc, "SCRIPT_DIR", tmp_path)
    (tmp_path / "API-Key-Claude.txt").write_bytes(mark + KEY.encode("ascii") + end)
    assert object.__new__(glc.GameLifecycleManager).try_read_api_key() == KEY


def test_a_marked_file_without_a_key_is_still_no_key(tmp_path, monkeypatch):
    from app import _game_lifecycle as glc

    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(glc, "SCRIPT_DIR", tmp_path)
    (tmp_path / "API-Key-Claude.txt").write_bytes(codecs.BOM_UTF8 + b"not-a-key\r\n")
    assert object.__new__(glc.GameLifecycleManager).try_read_api_key() == ""
    assert _load_main_api_key(tmp_path) == ("", {})


@pytest.mark.parametrize(("mark", "end"), SAVED_AS)
@pytest.mark.parametrize(("path_attr", "getter"), [
    ("_API_KEY_FILE", "_get_api_key"),
    ("_TFT_API_KEY_FILE", "_get_tft_api_key"),
])
def test_riot_key_files(tmp_path, monkeypatch, path_attr, getter, mark, end):
    from core import riot_api

    key_file = tmp_path / "riot-key.txt"
    key_file.write_bytes(mark + RIOT_KEY.encode("ascii") + end)
    monkeypatch.setattr(riot_api, path_attr, key_file)
    monkeypatch.setattr(riot_api._KEY_OVERRIDE_TLS, "key", None, raising=False)
    riot_api.reload_api_key()
    try:
        assert getattr(riot_api, getter)() == RIOT_KEY
    finally:
        riot_api.reload_api_key()


@pytest.mark.parametrize(("mark", "end"), SAVED_AS)
@pytest.mark.parametrize(("module", "resolver", "env_name"), [
    ("tools.ds_matchdb_mcp_server", "_resolve_token", "RC_MCP_TOKEN"),
    ("tools.phase_watcher", "_resolve_auth_token", "RC_VISION_TOKEN"),
    ("tools.screen_agent", "_resolve_auth_token", "RC_VISION_TOKEN"),
])
def test_tool_token_files(tmp_path, monkeypatch, module, resolver, env_name, mark, end):
    mod = importlib.import_module(module)
    monkeypatch.delenv(env_name, raising=False)
    # Each resolver looks beside its own file.
    monkeypatch.setattr(mod, "__file__", str(tmp_path / "tools" / "tool.py"))
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "vision_token.txt").write_bytes(mark + TOKEN.encode("ascii") + end)
    assert getattr(mod, resolver)() == TOKEN
