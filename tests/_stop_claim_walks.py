"""Share `stop_claim_gate._bypass_targets` walks between a file's tests.

S144-P-1347: one walk of a function-call shape can take seconds, and a test
file asks for the same one several times: once itself, once through
`_bypass_hits_rc`, and again in the next test. `share` gives the file one walk
for each distinct question:

- The answer is keyed by the shape, the caller directory and the value of
  EVERY mode (ContextVar) the gate holds, so a reading with any mode moved is
  its own walk.
- While any other name of the gate is patched, every call walks afresh: the
  shared answer was made by the unpatched gate. (A change inside an object,
  such as a setitem on a dict, is not seen.)
- A call inside an open memo scope walks afresh too: its modes hold a dict,
  which is no key.

The walk looks at the disk, so a file's tests must share one set of
directories (`repos`) and leave them alone.
"""
from __future__ import annotations

import contextvars
import functools

from tools import stop_claim_gate as gate

WALK = gate._bypass_targets
# `share` patches the first; `gate.set_own_codes` rebinds the rest, the patterns
# of a commit CLAIM, which no walk reads.
_NOT_COMPARED = frozenset({
    "_bypass_targets", "_NOT_A_CHANNEL_CODE",
    "CLAIM_COMMIT_CHANNEL_CODE_LEAD", "CLAIM_COMMIT_CHANNEL_CODE_BY"})
_AT_IMPORT = {name: value for name, value in vars(gate).items()
              if name not in _NOT_COMPARED}
_MODES = tuple(value for value in _AT_IMPORT.values()
               if isinstance(value, contextvars.ContextVar))


@functools.cache
def _walk_once(command, cwd, _modes):
    return tuple(WALK(command, cwd))


def walks():
    """How many shared walks have run."""
    return _walk_once.cache_info().misses


def _patched():
    now = vars(gate)
    return any(now.get(name) is not value
               for name, value in _AT_IMPORT.items())


def shared_targets(command, cwd):
    """`_bypass_targets(command, cwd)`, walked once for each question."""
    modes = tuple(mode.get() for mode in _MODES)
    try:
        hash(modes)
    except TypeError:
        return WALK(command, cwd)
    if _patched():
        return WALK(command, cwd)
    return list(_walk_once(command, cwd, modes))


def share(monkeypatch):
    """Answer `_bypass_targets` from the shared walks for one test.

    `_bypass_hits_rc` looks the name up in the gate, so it reads the shared
    answer too while its own rule still runs.
    """
    monkeypatch.setattr(gate, "_bypass_targets", shared_targets)


def repos(tmp_path_factory):
    """(caller, rc's common dir) of one caller / rc / other set of repos."""
    root = tmp_path_factory.mktemp("walks")
    for name in ("caller", "rc", "other"):
        (root / name / ".git").mkdir(parents=True)
    return ((root / "caller").as_posix(),
            gate._git_common_dir((root / "rc").as_posix()))
