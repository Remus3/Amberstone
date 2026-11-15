"""Lane 8 true-audit (s144 cycle 475): game_reader/__init__.py, the GameReader facade.

S144-T-1767: both mixin docstrings say their state "is initialized by
`GameReader.__init__`", but the constructor set only 7 attributes while the
mixins write 15. Eight (`_read_error_count`, `_relay_says_no_game`,
`_sr_geometry`, `_sub_deadline`, the three per-game tower / inhibitor
counters and `_first_blood`) existed only after the first tick that happened
to assign them, so every reader had to remember a `getattr(self, name,
default)` fallback, and one plain `self.<name>` read on a fresh reader is an
AttributeError. The constructor now sets every one, to exactly the fallback
the mixins already use, so no behaviour changes.

S144-T-1768: the module docstring named tools/run_phase2_perf.py as a
GameReader instantiator (it only calls the two static factories) and called
the package dependency-free although importing it raises RuntimeError when no
vision token is configured.
"""

import ast
import re
from pathlib import Path

import game_reader
from game_reader import GameReader, poller, snapshot_normalizer

_ROOT = Path(__file__).resolve().parents[1]
_MIXINS = (
    (Path(poller.__file__), "_PollerMixin", poller._PollerMixin),
    (Path(snapshot_normalizer.__file__), "_NormalizerMixin",
     snapshot_normalizer._NormalizerMixin),
)


def _class_node(path: Path, name: str) -> ast.ClassDef:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == name:
            return node
    raise AssertionError(f"{name} not found in {path.name}")


def _self_assigned_names(cls_node: ast.ClassDef) -> set:
    """Every `self.<name>` written (=, +=, annotated) inside the class body."""
    names = set()
    for node in ast.walk(cls_node):
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
            targets = [node.target]
        else:
            continue
        for tgt in targets:
            for sub in ast.walk(tgt):
                if (isinstance(sub, ast.Attribute)
                        and isinstance(sub.value, ast.Name)
                        and sub.value.id == "self"):
                    names.add(sub.attr)
    return names


def _getattr_fallbacks(cls_node: ast.ClassDef) -> dict:
    """`getattr(self, "<name>", <literal>)` -> {name: [literal, ...]}."""
    found: dict = {}
    for node in ast.walk(cls_node):
        if (isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "getattr"
                and len(node.args) == 3
                and isinstance(node.args[0], ast.Name)
                and node.args[0].id == "self"
                and isinstance(node.args[1], ast.Constant)
                and isinstance(node.args[2], ast.Constant)):
            found.setdefault(node.args[1].value, []).append(node.args[2].value)
    return found


def _mixin_instance_state() -> set:
    names = set()
    for path, cls_name, cls in _MIXINS:
        for name in _self_assigned_names(_class_node(path, cls_name)):
            # A name the class itself defines (method, ClassVar) is not
            # per-instance state the constructor owes.
            if name not in vars(cls):
                names.add(name)
    return names


# ---------------------------------------------------------------------------
# S144-T-1767 - the constructor initialises every piece of mixin state
# ---------------------------------------------------------------------------

def test_census_is_anchored_on_known_state():
    """An empty census would pass the subset test below vacuously."""
    names = _mixin_instance_state()
    for known in ("_read_error_count", "_relay_says_no_game", "_sr_geometry",
                  "_sub_deadline", "_order_towers_down", "_first_blood",
                  "_lcu_port", "is_in_game", "raw"):
        assert known in names, known


def test_fresh_reader_initialises_every_mixin_instance_attribute():
    missing = sorted(_mixin_instance_state() - set(vars(GameReader())))
    assert missing == [], (
        "GameReader.__init__ must initialise every attribute the mixins "
        f"write (their docstrings say it does); missing: {missing}")


def test_fresh_reader_defaults_equal_the_mixin_getattr_fallbacks():
    """Initialising must change nothing: each value equals the fallback the
    mixins already read through getattr, and every fallback for one name
    agrees with the others."""
    state = vars(GameReader())
    seen = 0
    for path, cls_name, _cls in _MIXINS:
        for name, defaults in _getattr_fallbacks(
                _class_node(path, cls_name)).items():
            assert name in state, name
            for default in defaults:
                assert state[name] == default, (name, state[name], default)
                assert type(state[name]) is type(default), name
                seen += 1
    assert seen >= 8, seen


def test_fresh_reader_plain_attribute_reads_do_not_raise():
    r = GameReader()
    assert r._read_error_count == 0
    assert r._relay_says_no_game is False
    assert r._sr_geometry is True
    assert r._sub_deadline is None
    assert (r._order_towers_down, r._chaos_towers_down,
            r._inhib_kill_count) == (0, 0, 0)
    assert r._first_blood is False
    assert r.is_in_game is False
    assert r.raw is None
    assert (r._lcu_port, r._lcu_auth) == (None, None)


def test_fresh_reader_budget_is_unarmed():
    """`_sub_deadline = None` keeps the documented inf budget for direct
    helper calls made before any tick armed it (RM-237)."""
    assert GameReader()._sub_budget_left() == float("inf")


def test_fresh_reader_warn_counter_starts_at_one():
    r = GameReader()
    r._warn_once("probe")
    assert r._read_error_count == 1


def test_readers_never_share_tracking_dicts():
    """RM-237 gives each poll generation its OWN reader; a class-level dict
    would quietly re-share the tracking state between them."""
    a, b = GameReader(), GameReader()
    a._enemy_last_seen["Ahri"] = {"zone": "mid"}
    a._enemy_death_time["Ahri"] = 12.0
    assert b._enemy_last_seen == {}
    assert b._enemy_death_time == {}
    assert a._enemy_last_seen is not b._enemy_last_seen
    assert a._enemy_death_time is not b._enemy_death_time


def test_mixins_define_no_shared_name():
    """The MRO puts the poller first; a name defined in both mixins would
    silently shadow the normalizer's copy."""
    shared = {n for n in vars(poller._PollerMixin)
              if not n.startswith("__")} & {
        n for n in vars(snapshot_normalizer._NormalizerMixin)
        if not n.startswith("__")}
    assert shared == set()


def test_tls_context_keeps_the_live_client_contract():
    """Characterisation only: Riot's :2999 and LCU certificates are not
    verifiable from the default store, so the context must not verify.
    Pinning Riot's CA is a live-gated change, not a headless one."""
    import ssl

    ctx = GameReader()._ssl
    assert ctx.verify_mode == ssl.CERT_NONE
    assert ctx.check_hostname is False
    assert GameReader()._ssl is not ctx


# ---------------------------------------------------------------------------
# S144-T-1768 - the module docstring tells the truth about its callers
# ---------------------------------------------------------------------------

def _instantiators_named_in_docstring() -> list:
    doc = game_reader.__doc__ or ""
    m = re.search(r"instantiated by ([^;]*);", doc)
    assert m, "docstring has no 'instantiated by ...;' clause"
    return re.findall(r"[\w./]+\.py", m.group(1))


def test_every_named_instantiator_really_instantiates():
    named = _instantiators_named_in_docstring()
    assert named, "no instantiator named"
    for rel in named:
        src = (_ROOT / rel).read_text(encoding="utf-8")
        assert re.search(r"\bGameReader\(", src), rel


def test_perf_tool_is_not_called_an_instantiator():
    rel = "tools/run_phase2_perf.py"
    src = (_ROOT / rel).read_text(encoding="utf-8")
    assert not re.search(r"\bGameReader\(", src)
    assert rel not in _instantiators_named_in_docstring()
    assert "GameReader.to_rift_snapshot" in src
    assert rel in (game_reader.__doc__ or "")


def test_docstring_names_the_import_time_token_requirement():
    doc = game_reader.__doc__ or ""
    assert "No external dependencies" not in doc
    assert "RuntimeError" in doc
    assert "core.vision_token" in doc


def test_docstring_names_lockfile_before_wmic():
    doc = game_reader.__doc__ or ""
    assert doc.index("lockfile") < doc.index("wmic")
