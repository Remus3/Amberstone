"""S144-T-1769 / S144-T-1770 - core/tls_policy.py says only what is true about the TLS floor, and no site lowers it unseen.

Lane 8 true-audit (s144 cycle 476) of ``core/tls_policy.py``. The three factories were already pinned by
``tests/test_tls_floor_rm752.py`` (server + no-verify shape, call-time floor, the bare ``SSLContext(...)`` census) and
``tests/test_public_fetch_tls_verified_s144p24.py`` (the verified client). Two gaps were measured on HEAD:

* S144-T-1769 (docstring): the module header said "Every server or client context RC constructs comes from a factory
  here". Measured: about ten production modules build their own context with ``ssl.create_default_context()`` (the LCU
  and Live Client readers, census ``tests/test_tls_noverify_census_s144p313.py``; ``lib/http/client.py``), and
  ``tools/liveclient_relay.py`` keeps a TLSv1 floor with ``@SECLEVEL=0`` ciphers by recorded decision. The RM-752
  census only covers bare ``ssl.SSLContext(...)`` constructions. The header now scopes the claim to what is enforced,
  names the ``create_default_context`` inheritance, and names the relay exemption.
* S144-T-1770 (guard): nothing stopped a NEW production line from lowering a context's floor - a ``minimum_version`` /
  ``maximum_version`` below TLSv1_2, a ``set_ciphers`` call, or a legacy ``PROTOCOL_TLSv1`` / ``PROTOCOL_SSLv23``
  constant - on a ``create_default_context`` context, which the RM-752 census never sees. This guard pins every such
  statement per file, exactly, so the one floor the module promises has a named, closed exception list. Measured on
  HEAD: three files carry one - the relay, its gated probe, and ``tools/lcu_agent.py`` (``ALL:@SECLEVEL=0`` ciphers on
  the LCU context, which the RM-752 floor tests never looked at; filed live-gated as S144-T-1771).

Static AST census, not a proof about runtime values: a version held in a variable is out of reach, so this is a fence on
written statements (say that, never "no context can go below TLSv1_2").
"""
from __future__ import annotations

import ast
import ssl
from pathlib import Path

import pytest

from core import tls_policy
from tests._repo_walk import iter_repo_files, relative_posix, self_check

# file -> exact count of floor-lowering statements, with the recorded reason. A new site, or a removed one, fails.
_LOWERING_ALLOWED: dict[str, tuple[int, str]] = {
    # RM-752 KEEP decision (docs/OPERATIONS.md "TLS protocol floor (RM-752)"): the :2999 Live Client relay keeps a
    # TLSv1 floor and legacy ciphers until a live in-game probe measures what :2999 negotiates.
    "tools/liveclient_relay.py": (2, "set_ciphers ALL:@SECLEVEL=0 + minimum_version TLSv1 for Riot :2999"),
    # the RM-752 follow-up probe rebuilds the relay context as its measurement CONTROL, plus a TLSv1_2 legacy-cipher arm
    "tools/gated_tls_2999_probe.py": (3, "relay_context() control + floor12_legacy_context() arm, :2999 only"),
    # S144-T-1771 (filed, live-gated): the LCU context keeps the TLSv1_2 floor from client_context_noverify() but sets
    # ALL:@SECLEVEL=0 ciphers. Whether the LCU handshakes at the default security level needs a live client to
    # measure; until then the site is named here, not silently allowed.
    "tools/lcu_agent.py": (1, "set_ciphers ALL:@SECLEVEL=0 on the loopback LCU context (S144-T-1771)"),
}

_LOW_VERSIONS = frozenset({"SSLv3", "TLSv1", "TLSv1_1", "MINIMUM_SUPPORTED"})
_LEGACY_PROTOCOLS = frozenset({"PROTOCOL_TLSv1", "PROTOCOL_TLSv1_1", "PROTOCOL_SSLv23", "PROTOCOL_SSLv3", "PROTOCOL_TLS"})


def _is_test_path(rel: str) -> bool:
    parts = rel.split("/")
    return "tests" in parts[:-1] or parts[-1].startswith("test_") or parts[-1] == "conftest.py"


def _lowering_sites(tree: ast.AST) -> list[str]:
    """Every statement in ``tree`` that can put a context below the RC floor, as short labels."""
    out: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if (isinstance(target, ast.Attribute) and target.attr in ("minimum_version", "maximum_version")
                        and isinstance(node.value, ast.Attribute) and node.value.attr in _LOW_VERSIONS):
                    out.append(f"{target.attr}={node.value.attr}")
        elif isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Attribute) and f.attr == "set_ciphers":
                out.append("set_ciphers")
        elif isinstance(node, ast.Attribute) and node.attr in _LEGACY_PROTOCOLS:
            out.append(node.attr)
    return out


# -- S144-T-1769: the module header claims only what is enforced --------------------------------------------------------

def test_header_drops_the_universal_factory_claim():
    doc = tls_policy.__doc__ or ""
    assert "Every server or client context RC constructs comes from a factory" not in doc


def test_header_names_the_default_context_inheritance_and_the_relay_exemption():
    doc = " ".join((tls_policy.__doc__ or "").split())
    assert "create_default_context" in doc
    assert "tools/liveclient_relay.py" in doc
    assert "tests/test_tls_floor_rm752.py" in doc


def test_default_context_inherits_the_rc_floor_on_this_interpreter():
    """The premise the header now states: a ``create_default_context`` site sits at TLSv1_2 by the interpreter, not by
    the constant - so it does NOT follow a raised ``TLS_MIN_VERSION``."""
    assert ssl.create_default_context().minimum_version == tls_policy.TLS_MIN_VERSION


def test_default_context_does_not_follow_a_raised_constant(monkeypatch):
    monkeypatch.setattr(tls_policy, "TLS_MIN_VERSION", ssl.TLSVersion.TLSv1_3)
    assert ssl.create_default_context().minimum_version == ssl.TLSVersion.TLSv1_2
    assert tls_policy.client_context_verified().minimum_version == ssl.TLSVersion.TLSv1_3


# -- S144-T-1770: no production statement lowers the floor outside the named list ---------------------------------------

@pytest.mark.parametrize(("src", "labels"), [
    ("import ssl\nc = ssl.create_default_context()\nc.minimum_version = ssl.TLSVersion.TLSv1\n",
     ["minimum_version=TLSv1"]),
    ("import ssl\nc = ssl.create_default_context()\nc.minimum_version = ssl.TLSVersion.TLSv1_1\n",
     ["minimum_version=TLSv1_1"]),
    ("import ssl\nc = ssl.create_default_context()\nc.maximum_version = ssl.TLSVersion.TLSv1\n",
     ["maximum_version=TLSv1"]),
    ("import ssl\nc = ssl.create_default_context()\nc.minimum_version = ssl.TLSVersion.MINIMUM_SUPPORTED\n",
     ["minimum_version=MINIMUM_SUPPORTED"]),
    ("import ssl\nc = ssl.create_default_context()\nc.set_ciphers('ALL:@SECLEVEL=0')\n", ["set_ciphers"]),
    ("import ssl\nc = ssl.SSLContext(ssl.PROTOCOL_TLSv1)\n", ["PROTOCOL_TLSv1"]),
    ("import ssl\nc = ssl.SSLContext(ssl.PROTOCOL_TLS)\n", ["PROTOCOL_TLS"]),
    # raising or restating the floor is not lowering it
    ("import ssl\nc = ssl.create_default_context()\nc.minimum_version = ssl.TLSVersion.TLSv1_3\n", []),
    ("import ssl\nc = ssl.create_default_context()\nc.minimum_version = ssl.TLSVersion.TLSv1_2\n", []),
    ("import ssl\nc = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)\n", []),
])
def test_scanner_control(src, labels):
    """The scanner flags each lowering form and nothing else, so a green census is not a blind one."""
    assert _lowering_sites(ast.parse(src)) == labels


def test_no_production_statement_lowers_the_floor_outside_the_named_list():
    self_check()
    scanned: set[str] = set()
    found: dict[str, int] = {}
    for path in iter_repo_files(patterns=("*.py",)):
        rel = relative_posix(path)
        if _is_test_path(rel) or rel.startswith("ops/fleet_kit/"):
            continue
        scanned.add(rel)
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
        except (SyntaxError, UnicodeDecodeError):
            continue
        n = len(_lowering_sites(tree))
        if n:
            found[rel] = n
    # Anti-vacuity: an empty or partial walk must not read as clean.
    assert len(scanned) > 300, f"walk reached only {len(scanned)} files"
    assert {"core/tls_policy.py", *_LOWERING_ALLOWED} <= scanned
    assert found == {rel: n for rel, (n, _why) in _LOWERING_ALLOWED.items()}, (
        "a production line lowers a TLS context below the core.tls_policy floor; route it through the factory or "
        f"record the exemption with its reason: {found}")


def test_the_factories_themselves_never_lower_the_floor():
    tree = ast.parse(Path(tls_policy.__file__).read_text(encoding="utf-8"))
    assert _lowering_sites(tree) == []
