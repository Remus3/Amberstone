"""S144-P-962 - the claims in ``docs/SIBLING_SWEEP_AND_BOUNDARY.md`` are pinned against the tree.

The page was demoted out of ``CLAUDE.md`` on 2026-10-01 and carried no dated status. Read against the tree
(2026-11-14) four things had moved without the page saying so: the paragraph's old ``CLAUDE.md`` line address is gone
(the rules are now the "Halt boundary and the headless-looping program" section), the pre-push hook now runs the fleet
identity gate BEFORE the sweep (the page only said the sweep sits ahead of ``git lfs pre-push``), the responder it calls
DISARMED has been armed by an expiring agreement record since 2026-10-02, and headless spawns go through the kit.

``tests/test_sibling_sweep_config_fail_open_rm799.py`` already binds the escape-rate phrasing; this file binds the rest.
Pinned here, every value read from the tree and never from the page:
  * the Status section exists, names this id and this file;
  * every backticked repo path in the page resolves (gitignored runtime records excepted);
  * ``.githooks/pre-push`` runs identity, the sweep, the credential-history scan, then ``git lfs pre-push`` as its
    LAST command;
  * ``KNOWN_EXCEPTIONS`` is empty, the bypass names the page recites exist, the NEEDLE-arm docstring says what the
    page quotes, and ``SEV_NAME`` / ``SEV_RESOLUTION`` exist;
  * ``CLAUDE.md`` carries the section the Status names and the rule sentence the page repeats, and the page's
    off-kit spawner is the one ``CLAUDE.md`` names.
"""
from __future__ import annotations

import re

from tests._repo_walk import REPO_ROOT
from tools import sibling_name_sweep as sweep

_DOC = "docs/SIBLING_SWEEP_AND_BOUNDARY.md"
_TEXT = (REPO_ROOT / _DOC).read_text(encoding="utf-8")
_SELF = "tests/test_sibling_sweep_boundary_doc_claims_s144p962.py"
# Gitignored per-host runtime record the page names on purpose (never copied into a tracked file).
_NOT_TRACKED = {"ops/runtime/inbox_responder_agreement.json"}


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _status() -> str:
    m = re.search(r"^## 0\. Status \(.*?\)\n(.*?)^\*\*Demoted out of", _TEXT, re.S | re.M)
    assert m, "the page has lost its Status section"
    return " ".join(m.group(1).split())


def _gate_order(hook_text: str) -> list[str]:
    """The gate commands of a pre-push hook in file order: identity, sweep, credscan, lfs (comments and blanks skipped)."""
    order = []
    for line in hook_text.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if 'fleet_identity.py" pre-push' in s:
            order.append("identity")
        elif 'sibling_name_sweep.py" --pre-push' in s:
            order.append("sweep")
        elif 'credential_history_scan.py" --pre-push' in s:
            order.append("credscan")
        elif s.startswith("git lfs pre-push"):
            order.append("lfs")
    return order


def _last_command(hook_text: str) -> str:
    cmds = [ln.strip() for ln in hook_text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    return cmds[-1]


def test_the_status_section_names_this_id_and_its_pin():
    heading = re.search(r"^## 0\. Status \(.*?\)$", _TEXT, re.M)
    assert heading and "S144-P-962" in heading.group(0)
    assert _SELF in _status()
    assert (REPO_ROOT / _SELF).is_file()


def test_every_backticked_repo_path_resolves():
    paths = set(re.findall(
        r"`((?:core|tools|docs|tests|data|config|ops|web|scripts|\.github)/[\w./*-]+\.(?:py|md|json|js|ps1|yml|html))`",
        _TEXT))
    assert len(paths) >= 10, f"path extraction went vacuous: {sorted(paths)}"
    missing = sorted(p for p in paths if not (REPO_ROOT / p).is_file() and p not in _NOT_TRACKED)
    assert not missing, f"the page names paths that do not exist: {missing}"


def test_the_prepush_hook_runs_identity_then_the_sweep_then_lfs_last():
    hook = _read(".githooks/pre-push")
    assert _gate_order(hook) == ["identity", "sweep", "credscan", "lfs"]
    assert _last_command(hook) == 'git lfs pre-push "$@"'
    status = _status()
    assert "identity gate FIRST" in status and "`git lfs pre-push` LAST" in status
    assert "`tools/credential_history_scan.py --pre-push`" in status


def test_the_hook_order_probe_sees_a_swapped_hook():
    swapped = (
        '# a comment naming git lfs pre-push\n'
        'git lfs pre-push "$@"\n'
        'python "ops/fleet_kit/fleet_identity.py" pre-push "$@"\n'
        '"$PY" "$ROOT/tools/sibling_name_sweep.py" --pre-push "$@"\n'
    )
    assert _gate_order(swapped) == ["lfs", "identity", "sweep"]
    assert _last_command(swapped) != 'git lfs pre-push "$@"'


def test_the_sweep_symbols_the_page_cites_exist():
    assert sweep.KNOWN_EXCEPTIONS == {}
    assert sweep.BYPASS_ENV == "RC_SIBLING_SWEEP_BYPASS"
    assert sweep.BYPASS_LOG_ENV == "RC_SIBLING_SWEEP_BYPASS_LOG"
    assert sweep.SEV_NAME == "NAME" and sweep.SEV_RESOLUTION == "RESOLUTION"
    for token in ("RC_SIBLING_SWEEP_BYPASS", "RC_SIBLING_SWEEP_BYPASS_LOG", "KNOWN_EXCEPTIONS", "`{}`",
                  "SEV_NAME", "SEV_RESOLUTION", "Never matches a code on its own"):
        assert token in _TEXT, f"the page stopped naming {token}"
    needle_runner = [fn for fn in vars(sweep).values()
                     if callable(fn) and "Never matches a code on its own" in (fn.__doc__ or "")]
    assert len(needle_runner) == 1, "exactly one function carries the docstring the page quotes"


def test_claude_md_carries_the_section_and_the_rule_the_page_repeats():
    claude = _read("CLAUDE.md")
    assert "## Halt boundary and the headless-looping program" in claude
    assert "Halt boundary and the headless-looping program" in _status()
    assert f"`{_DOC}`" in claude, "CLAUDE.md stopped pointing at the long form"
    rule = "RC-InboxResponder stays DISARMED until an expiring agreement record arms it"
    assert rule in claude
    assert "`RC-InboxResponder` stays DISARMED until an expiring agreement record arms it" in _TEXT
    assert "ops/runtime/inbox_responder_agreement.json" in claude


def test_the_off_kit_spawner_is_the_one_claude_md_names():
    assert "`tools/inbox_responder_spawn.py`" in _status()
    assert (REPO_ROOT / "tools/inbox_responder_spawn.py").is_file()
    claude = _read("CLAUDE.md")
    assert "Only off-kit path: the DISARMED pre-v8 responder `tools/inbox_responder_spawn.py`" in claude
    assert "spawn()" in _read("docs/FLEET_KIT_ADOPTION.md")
