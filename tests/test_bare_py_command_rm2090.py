"""RM-2090 (RC half): a Bash call that runs a .py file AS a shell script is refused.

A .py file with no shebang, named as a command, is read by the shell line by
line, and every backtick span in its docstring runs. Session 160 started an
ungated whole suite that way. The Claude PreToolUse channel of
tools/precommit_gate.py now refuses the shape (tools/bare_py_command.py).
"""

import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import bare_py_command as B  # noqa: E402
import precommit_gate as G  # noqa: E402

# (command, the path the refusal names)
REFUSED = {
    "kit path": ("ops/fleet_kit/x.py status", "ops/fleet_kit/x.py"),
    "dot slash": ("./tools/x.py", "./tools/x.py"),
    "double quoted": ('"tools/my dir/x.py" --flag', "tools/my dir/x.py"),
    "single quoted": ("'./tools/x.py'", "./tools/x.py"),
    "quoted variable": ('"$CLAUDE_PROJECT_DIR/tools/x.py"', "$CLAUDE_PROJECT_DIR/tools/x.py"),
    "escaped space": ("tools/my\\ dir/x.py", "tools/my dir/x.py"),
    "upper case": ("tools/X.PY", "tools/X.PY"),
    "pyw": ("tools/x.pyw", "tools/x.pyw"),
    "after cd": ("cd sub && ./x.py", "./x.py"),
    "after semicolon": ("true; ./x.py", "./x.py"),
    "after newline": ("true\n./x.py\n", "./x.py"),
    "after comment": ("# it's a note\n./x.py", "./x.py"),
    "after pipe": ("echo a | ./x.py", "./x.py"),
    "after background": ("sleep 1 & ./x.py", "./x.py"),
    "before redirect": ("./x.py > out.txt 2>&1", "./x.py"),
    "after redirect": ("2> err.txt ./x.py", "./x.py"),
    "after both redirect": ("&> out.txt ./x.py", "./x.py"),
    "after assignment": ("A=1 B='x y' ./x.py", "./x.py"),
    "after array": ("F=(a.py b.py)\n./x.py", "./x.py"),
    "subshell": ("(cd sub; ./x.py)", "./x.py"),
    "after subshell": ("(cd sub) && ./x.py", "./x.py"),
    "group": ("{ ./x.py; }", "./x.py"),
    "function body": ("f() { ./x.py; }; f", "./x.py"),
    "function keyword": ("function f { ./x.py; }", "./x.py"),
    "function keyword and brackets": ("function f() { ./x.py; }", "./x.py"),
    "empty array": ("F=(); ./x.py", "./x.py"),
    "added array": ("F+=(./a.py); ./x.py", "./x.py"),
    "if body": ("if true; then ./x.py; fi", "./x.py"),
    "negated": ("! ./x.py", "./x.py"),
    "loop body": ("for f in a.py b.py; do ./x.py; done", "./x.py"),
    "case body": ("case $f in\n  *.py) ./x.py ;;\nesac", "./x.py"),
    "after case": ("case $f in (a/b.py|c/d.py) echo ;; esac; ./x.py", "./x.py"),
    "after test": ("[[ $a == b/c.py && -f d/e.py ]] && ./x.py", "./x.py"),
    "after arithmetic": ("(( i << 2 ))\n./x.py", "./x.py"),
    "after arithmetic value": ("n=$((1 << 2))\n./x.py", "./x.py"),
    "substitution": ("out=$(./x.py)", "./x.py"),
    "quoted substitution": ('echo "got $(./x.py) it"', "./x.py"),
    "backtick": ("echo `./x.py`", "./x.py"),
    "quoted backtick": ('echo "a `./x.py` b"', "./x.py"),
    "second backtick": ("echo `ls` `./x.py`", "./x.py"),
    "path split over lines": ("./to\\\nols/x.py", "./tools/x.py"),
    "no spaces": ("true;./x.py>o.txt;(ls)", "./x.py"),
    "subshell without spaces": ("(./x.py)", "./x.py"),
    "redirect without a space": (">o.txt ./x.py", "./x.py"),
    "process substitution": ("diff <(./x.py) b.txt", "./x.py"),
    "after heredoc": ("cat <<'EOF'\nit's\nEOF\n./x.py", "./x.py"),
    "after tab heredoc": ("cat <<-EOF\n\tit's\n\tEOF\n./x.py", "./x.py"),
    "after two heredocs": ("cat <<A 3<<\"B\"\nit's\nA\nit's\nB\n./x.py", "./x.py"),
    "after herestring": ("cat <<< b/c.py\n./x.py", "./x.py"),
    "after bracketed heredoc": ("(cat <<EOF)\nit's\nEOF\n./x.py", "./x.py"),
    "after CRLF heredoc": ("cat <<EOF\nit's\r\nEOF\r\n./x.py", "./x.py"),
    "after escaped brace": ("a=${b#\\}'}; ./x.py", "./x.py"),
    "after parameter": ("a=${b#\\'}; ./x.py", "./x.py"),
    "after ansi quote": ("a=$'it\\'s'; ./x.py", "./x.py"),
    "continued line": ("true && \\\n  ./x.py", "./x.py"),
    "timeout": ("timeout 60 ./x.py", "./x.py"),
    "timeout options": ("timeout -k 5s 1.5m ./x.py", "./x.py"),
    "env": ("env A=1 ./x.py", "./x.py"),
    "nohup": ("nohup ./x.py &", "./x.py"),
    "exec": ("exec ./x.py", "./x.py"),
    "time": ("time ./x.py", "./x.py"),
    "time option": ("time -p ./x.py", "./x.py"),
    "coproc": ("coproc ./x.py", "./x.py"),
    "wrapper options that still run it": ("sudo -nE env -i timeout -v 5 ./x.py", "./x.py"),
    "end of options": ("command -- ./x.py", "./x.py"),
    "command option": ("command -p ./x.py", "./x.py"),
    "nested wrappers": ("nohup nice -n 5 ./x.py", "./x.py"),
    "bash runs it": ("bash tools/x.py", "tools/x.py"),
    "bash full path": ("/usr/bin/bash.exe -e x.py", "x.py"),
    "bash long option": ("bash --norc x.py", "x.py"),
    "bash plus option": ("bash +e x.py", "x.py"),
    "bash option value": ("bash -eo pipefail x.py", "x.py"),
    "sh runs it": ("sh x.py", "x.py"),
    "source": ("source x.py", "x.py"),
    "dot": (". ./x.py", "./x.py"),
    "bash -c": ("bash -lc 'cd a && ./x.py'", "./x.py"),
}

ALLOWED = {
    "python": "python ops/fleet_kit/x.py status",
    "python quoted": 'python "tools/my dir/x.py"',
    "full python": '"$LOCALAPPDATA/Programs/Python/Python314/python.exe" tools/x.py',
    "variable python": '"$PY" tools/x.py',
    "env python": "env A=1 python tools/x.py",
    "timeout python": "timeout 60 python tools/x.py",
    "chained python": "cd tools && python ./x.py; python y/z.py",
    "argument": "ruff check tools/x.py && git add ./tools/x.py",
    "argument lines": "git add \\\n  ./a/x.py \\\n  ./b/y.py",
    "printed": "echo './x.py; ./y.py'",
    "printed double": 'echo "run; ./x.py"',
    "comment": "ls  # then; ./x.py\n# ./x.py",
    "redirect target": "echo a > ./x.py; cat < ./y.py; echo b 2>./z.py",
    "redirect target first": "> ./x.py",
    "escaped quote": 'echo "a \\"; ./x.py"',
    "array comment": "F=(a # it's\n./x.py)",
    "argument after redirect": "python &> o.txt ./x.py",
    "redirect both target": "echo a &> ./x.py",
    "process substitution": "bash <(curl b) ./x.py; diff <(ls ./y.py) >(wc ./z.py)",
    "assignment": "F=./x.py; G=tools/y.py python -V",
    "array": "F=(\n./x.py\n./y.py\n)",
    "loop list": "for f in ./a.py ./b.py; do python $f; done",
    "case patterns": "case $f in\n  a/b.py) ;;\n  c/d.py|e/f.py) echo ;;\n  (g/h.py) echo\nesac",
    "case fall through": "case $f in a/b.py) echo ;& c/d.py) echo ;; esac",
    "test": "[[ -f a && ./x.py == ./y.py || ./z.py ]]",
    "heredoc": "python - <<'EOF'\n./x.py\nEOF",
    "heredoc to file": "cat > a.sh <<EOF\n./x.py\nEOF",
    "commit message": "git commit -m \"$(cat <<'EOF'\nit's \"a\n./x.py b\" `c`\nEOF\n)\"",
    "command lookup": "command -v ./x.py || command -pV ./y.py || env command -p -v ./z.py",
    "syntax check": "bash -n ./x.py; sudo sh -en ./y.py; bash --noexec ./z.py",
    "help text": "env --help ./x.py; bash --version ./y.py; timeout --help ./z.py",
    "sudo list or edit": "sudo -l ./x.py; sudo -e ./y.py",
    "env split string": "env -S 'python ./x.py'; env --split-string='python ./y.py'",
    "extended glob": "ls !(./x.py) @(./y.py|./z.py)",
    "bare name": "x.py --help",
    "other suffix": "./x.pyc; ./x.python; ./x.py.sh",
    "bash script": "bash tools/x.sh tools/y.py",
    "bash -c python": "bash -c 'python ./x.py'",
    "bash -c alone": "echo ./x.py | bash -c",
    "bash -c argument": "bash -c 'echo $0' ./x.py",
    "source env": "source .venv/bin/activate && python ./x.py",
    "parameter": "echo ${f:-a; ./x.py}",
    "empty": "",
}


@pytest.mark.parametrize("name", sorted(REFUSED))
def test_a_py_file_run_by_the_shell_is_found(name):
    command, path = REFUSED[name]
    assert B.bare_py_paths(command) == [path]


@pytest.mark.parametrize("name", sorted(ALLOWED))
def test_every_other_use_of_a_py_path_is_left_alone(name):
    """The added last line must still be found: a scan that lost its place, or
    gave up, would otherwise pass this as silently as a correct one."""
    assert B.bare_py_paths(ALLOWED[name]) == []
    assert B.bare_py_paths(ALLOWED[name] + "\n./last.py") == ["./last.py"]


@pytest.mark.parametrize("command", [
    "./x.py; echo 'a", './x.py; echo "a', "(./x.py", "./x.py)", "./x.py; echo $(ls",
    "./x.py; echo ${a", "./x.py; echo `ls", "F=(./x.py", "case a in ./x.py"])
def test_text_that_does_not_balance_is_no_verdict(command):
    assert B.bare_py_paths(command) == []


@pytest.mark.parametrize("before", [
    "if", "elif", "else", "fi", "while", "until", "done", "}",
    "builtin", "command", "sudo", "dash", "zsh"])
def test_the_word_after_each_of_these_is_run(before):
    assert B.bare_py_paths(f"{before} ./x.py") == ["./x.py"]


def test_every_bare_path_in_one_command_is_named_in_order():
    assert B.bare_py_paths("./a.py; python b/c.py; ./d.py") == ["./a.py", "./d.py"]


def test_nesting_past_the_stack_limit_is_no_verdict():
    assert B.bare_py_paths("$(" * 100000 + "./x.py") == []


def _hook(monkeypatch, capsys, payload):
    monkeypatch.setattr("sys.stdin", io.StringIO(
        payload if isinstance(payload, str) else json.dumps(payload)))
    rc = G.safe_main(["precommit_gate.py"])
    cap = capsys.readouterr()
    return rc, cap.out, cap.err


def _payload(command, tool="Bash"):
    return {"tool_name": tool, "tool_input": {"command": command}}


def test_the_hook_blocks_and_says_how_to_run_it(monkeypatch, capsys):
    rc, out, err = _hook(monkeypatch, capsys, _payload("ops/fleet_kit/x.py status"))
    assert (rc, out) == (2, "")
    assert 'python "ops/fleet_kit/x.py"' in err
    assert err.isascii()
    assert len(err.splitlines()) == 1


def test_a_long_or_odd_path_still_prints_one_short_ascii_line(monkeypatch, capsys):
    path = "a\n" + chr(0xE9) + "b" * 5000 + "/x.py"
    rc, _out, err = _hook(monkeypatch, capsys, _payload(f"'{path}'"))
    assert rc == 2
    assert err.isascii()
    assert len(err.splitlines()) == 1
    assert len(err) < 600


def test_the_hook_passes_the_python_form(monkeypatch, capsys):
    assert _hook(monkeypatch, capsys, _payload("python ops/fleet_kit/x.py")) == (0, "", "")


def test_powershell_is_not_read_as_bash(monkeypatch, capsys):
    """PowerShell never reads a .py file as shell text, and its quoting differs."""
    assert _hook(monkeypatch, capsys, _payload("./tools/x.py", "PowerShell")) == (0, "", "")


@pytest.mark.parametrize("payload", [
    "git status ./x.py",
    "./x.py",
    {"tool_name": "Bash"},
    {"tool_name": "Bash", "tool_input": {"command": 7}},
    {"tool_name": 7, "tool_input": {"command": "./x.py"}},
])
def test_a_git_hook_or_a_junk_payload_is_no_finding(payload, monkeypatch, capsys):
    assert _hook(monkeypatch, capsys, payload) == (0, "", "")


def test_a_blocked_command_never_reaches_the_commit_half(monkeypatch, capsys):
    monkeypatch.setattr(G, "_gate_commit", lambda *_a, **_k: pytest.fail("reached"))
    rc, _out, _err = _hook(monkeypatch, capsys, _payload("./x.py && git commit -m a"))
    assert rc == 2


def test_the_wired_script_blocks_end_to_end():
    """The script as the hook line starts it: its own process, its own sys.path."""
    proc = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "precommit_gate.py")],
        input=json.dumps(_payload("cd a && ./tools/x.py")), capture_output=True,
        text=True, encoding="utf-8", timeout=60, check=False, cwd=ROOT,
        env={**os.environ, "PYTHONPATH": ""},
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert proc.returncode == 2, proc.stderr
    assert 'python "./tools/x.py"' in proc.stderr
