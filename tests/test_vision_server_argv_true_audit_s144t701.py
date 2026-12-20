"""core/vision_server_argv.py second true-audit pass (s144 cycle 701).

The predicate decides what two killers (vision_server/_reap.py and
dashboard/_vision_watchdog.py) taskkill. Its docstring says True means the
argv LAUNCHES a vision server. Two places where that was not so, each
measured against CPython 3.14 on Windows before the fix:

S144-T-2816: an exit option before the program (-h, -?, -V, --help,
  --version, --help-env, --help-xoptions, --help-all) makes CPython print and
  exit without running the script, so `python -V moon_vision_server.py`
  launches nothing - yet the predicate said True.
S144-T-2817: Win32 path normalisation strips trailing dots and spaces from
  the last path component, so `python "moon_vision_server.py. "` (and an
  interpreter spelled `python.exe.`) RUNS the server - yet the predicate said
  False, so a hung server launched that way could never be reaped or killed.
"""
from __future__ import annotations

import pytest

from core.vision_server_argv import is_vision_server_argv

PY = r"C:\Program Files\Python\python.exe"
SCRIPT = r"C:\r\moon_vision_server.py"


# -- S144-T-2816: exit options launch nothing --------------------------------
@pytest.mark.parametrize("argv", [
    [PY, "-V", SCRIPT],
    [PY, "-VV", SCRIPT],
    [PY, "-h", SCRIPT],
    [PY, "-?", SCRIPT],
    [PY, "-uV", SCRIPT],                       # exit option inside a cluster
    [PY, "-Bh", SCRIPT],
    [PY, "-E", "-V", SCRIPT],
    [PY, "--help", SCRIPT],
    [PY, "--version", SCRIPT],
    [PY, "--help-env", SCRIPT],
    [PY, "--help-xoptions", SCRIPT],
    [PY, "--help-all", SCRIPT],
    [PY, "-V", "-m", "vision_server"],
    [PY, "--version", "-m", "vision_server"],
])
def test_an_exit_option_before_the_program_is_not_a_launch(argv):
    assert is_vision_server_argv(argv) is False


@pytest.mark.parametrize("argv", [
    [PY, SCRIPT, "-V"],                        # after the script: ITS argv
    [PY, SCRIPT, "--help"],
    [PY, "-m", "vision_server", "-h"],         # after -m: the module's argv
    [PY, "-mvision_server", "--version"],
    [PY, "-X", "h", SCRIPT],                   # -X eats "h" as its value
    [PY, "-Xh", SCRIPT],                       # glued -X value, not -h
    [PY, "-W", "V", SCRIPT],
    [PY, "--", SCRIPT, "-V"],
])
def test_an_exit_letter_that_is_not_an_option_still_matches(argv):
    assert is_vision_server_argv(argv) is True


# -- S144-T-2817: Win32 trailing dots and spaces -------------------------------
@pytest.mark.parametrize("argv", [
    [PY, r"C:\r\moon_vision_server.py."],
    [PY, r"C:\r\moon_vision_server.py "],
    [PY, r"C:\r\moon_vision_server.py. ."],
    [PY, r"C:\r\moon_vision_server.pyw.."],
    [PY + ".", SCRIPT],
    [PY + " ", SCRIPT],
    [PY, "--", r"C:\r\moon_vision_server.py."],
])
def test_a_trailing_dot_or_space_still_names_the_server(argv):
    assert is_vision_server_argv(argv) is True


@pytest.mark.parametrize("argv", [
    [PY, r"C:\r\moon_vision_server.p"],        # a trim never invents a name
    [PY, r"C:\r\moon_vision_server"],
    [PY, r"C:\r\.moon_vision_server.py"],      # a LEADING dot is significant
    [PY, r"C:\r\ moon_vision_server.py"],      # so is a leading space
    [PY, r"C:\r\moon_vision_server.py.bak"],
    [PY, r"C:\r\moon_vision_server.py\x"],     # a directory, not the script
    [PY, "-m", "vision_server."],              # -m names a module, no trim
    [PY, "-m", "vision_server "],
    [r"C:\Program Files\Python\pythonx.exe.", SCRIPT],
    ["py.exe.", SCRIPT],                       # the launcher stays unmatched
    [PY, "."],
    [PY, " "],
])
def test_the_trim_matches_nothing_new_but_the_trimmed_name(argv):
    assert is_vision_server_argv(argv) is False


# -- the contract still holds: never raises, bool only -------------------------
@pytest.mark.parametrize("argv", [
    [PY, "-V"], [PY, "--help"], [PY + "."], [PY, "..."], [".", SCRIPT],
    ["", SCRIPT], [PY, ""], [PY, "-"], [PY, "--"],
])
def test_degenerate_argv_never_raises(argv):
    assert is_vision_server_argv(argv) in (True, False)
