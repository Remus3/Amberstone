"""S144-P-963 - the Status section of ``docs/ORCHESTRATION_FINDINGS_R145_PRECISION.md`` is pinned against the tree.

The page is the dated record of the 2026-07-20 Precision-tree offensive-rune audit at engine 1.231.0. It called Conqueror
8010 and Legend: Alacrity 9104 "UNCREDITED-REAL-GAP" and said ``burst.py`` is the ONLY offensive rune consumer. Both
moved afterwards (R150 / LEDGER 989 built 8010, R155 / LEDGER 995 built 9104, and ``dps.py`` / ``hybrid.py`` took the
DEFAULT-OFF ``apply_rune_offense_grants`` seam) and the page said none of it.
``tests/test_rune_precision_offense_audit_r145.py`` pins the BURST-path numbers the page measured; this file binds the
Status section to the tree. Every value is read from the tree, never from the page:
  * the Status section exists, names this id and this file;
  * the stat-grant registry holds exactly the five runes the Status names, 8010 and 9104 among them;
  * 8008 sits in the adjudicated set as ROLE-BLOCKED, the open recommendation #3;
  * ``compute_dps``, ``compute_hybrid`` and ``rank_items_by_hybrid`` take ``apply_rune_offense_grants`` (default False);
  * ``rank.py`` and ``ability_dps.py`` still hold no "rune", and ``burst.py`` still skips an adaptive proc;
  * the LEDGER entries and engine versions the Status cites exist, and the engine is past the last of them.
"""
from __future__ import annotations

import inspect
import re

from agents.daemon_slayer import _rune_offense_grants as grants
from agents.daemon_slayer import dps, hybrid
from tests._repo_walk import REPO_ROOT

_DOC = "docs/ORCHESTRATION_FINDINGS_R145_PRECISION.md"
_TEXT = (REPO_ROOT / _DOC).read_text(encoding="utf-8")
_SELF = "tests/test_rune_precision_offense_audit_r145_status_s144p963.py"


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _status() -> str:
    m = re.search(r"^## Status \(.*?\)\n(.*?)^---$", _TEXT, re.S | re.M)
    assert m, "the page has lost its Status section"
    return " ".join(m.group(1).split())


def _engine_tuple() -> tuple[int, ...]:
    text = _read("agents/daemon_slayer/__init__.py")
    m = re.search(r'^ENGINE_VERSION\s*=\s*"(\d+)\.(\d+)\.(\d+)"', text, re.M)
    assert m, "ENGINE_VERSION literal not found"
    return tuple(int(p) for p in m.groups())


def _ledger_entry(number: int) -> str:
    m = re.search(rf"^{number}\. DONE .*$", _read("docs/LEDGER.md"), re.M)
    assert m, f"LEDGER entry {number} is gone"
    return m.group(0)


def test_the_status_section_names_this_id_and_its_pin():
    heading = re.search(r"^## Status \(.*?\)$", _TEXT, re.M)
    assert heading and "S144-P-963" in heading.group(0)
    assert _SELF in _status()
    assert (REPO_ROOT / _SELF).is_file()


def test_the_stat_grant_registry_holds_exactly_the_five_runes_the_status_names():
    registered = set(grants._RUNE_OFFENSE_GRANTS)
    assert registered == {"8010", "8233", "8236", "8316", "9104"}
    status = _status()
    for rune_id in sorted(registered):
        assert rune_id in status, f"the Status stopped naming {rune_id}"
    assert not registered & set(grants._ADJUDICATED_NON_GRANTS), "a rune is both registered and adjudicated"


def test_lethal_tempo_attack_speed_half_is_role_blocked_not_credited():
    assert "8008" not in grants._RUNE_OFFENSE_GRANTS
    assert grants._ADJUDICATED_NON_GRANTS["8008"].startswith("ROLE-BLOCKED")
    assert "ROLE-BLOCKED" in _status() and "8008" in _status()


def test_the_seam_the_status_says_dps_and_hybrid_now_carry_exists_and_is_default_off():
    for fn in (dps.compute_dps, hybrid.compute_hybrid, hybrid.rank_items_by_hybrid):
        param = inspect.signature(fn).parameters.get("apply_rune_offense_grants")
        assert param is not None, f"{fn.__name__} lost apply_rune_offense_grants"
        assert param.default is False, f"{fn.__name__} default is no longer OFF"
    status = _status()
    for name in ("compute_dps", "compute_hybrid", "rank_items_by_hybrid", "apply_rune_offense_grants"):
        assert name in status, f"the Status stopped naming {name}"


def test_what_section_0_still_gets_right_is_still_right():
    for rel in ("agents/daemon_slayer/rank.py", "agents/daemon_slayer/ability_dps.py"):
        assert "rune" not in _read(rel), f"{rel} now holds a rune surface; the Status says it holds none"
    assert 'proc.proc_type == "adaptive"' in _read("agents/daemon_slayer/burst.py")


def test_the_ledger_entries_and_engine_versions_the_status_cites_exist():
    r150 = _ledger_entry(989)
    assert "Conqueror 8010 credited" in r150 and "ENGINE 1.232.0 -> 1.233.0" in r150
    r155 = _ledger_entry(995)
    assert "9104" in r155 and "ENGINE 1.235.0 -> 1.236.0" in r155
    status = _status()
    for token in ("LEDGER 989", "LEDGER 995", "1.232.0 to 1.233.0", "1.235.0 to 1.236.0"):
        assert token in status, f"the Status stopped citing {token}"
    assert _engine_tuple() >= (1, 236, 0), "the engine is behind the version the Status says shipped 9104"


def test_the_page_stays_in_the_citation_audit_exempt_set_the_status_says_it_is_in():
    assert '"docs/ORCHESTRATION_FINDINGS_R145_PRECISION.md"' in _read("tools/citation_audit.py")
    assert "tools/citation_audit.py" in _status()


def test_the_status_probe_sees_a_missing_section():
    stripped = re.sub(r"^## Status \(.*?\)\n.*?^---$", "", _TEXT, count=1, flags=re.S | re.M)
    assert not re.search(r"^## Status \(", stripped, re.M)
