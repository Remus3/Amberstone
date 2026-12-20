"""Find the .py files a Bash command would run as SHELL scripts (RM-2090)."""
# A .py file with no shebang, named as a command (`./x.py`, `bash x.py`,
# `. x.py`), is read by the shell line by line, and every backtick span in its
# docstring runs as a command. In session 160 that started an ungated whole test
# suite from a kit docstring. The right form is always `python <path>`, so
# tools/precommit_gate.py refuses the other one on the Claude Bash channel.
#
# The scan reads quotes, comments, here-documents, redirects, arrays, `case`
# patterns and nested substitutions, so a .py path that is only an argument,
# printed text or data is left alone. Text it cannot balance is no verdict.
#
# Not seen, accepted: a path reached through a variable, `eval`, `trap`, `xargs`,
# `find -exec`, a wrapper not in _WRAPPERS, a wrapper option with a word value
# (`timeout -s KILL 5 x`), a substitution inside `${...}` or inside a
# here-document, and text a shell reads from stdin (`bash < x.py`, a pipe, a
# here-document). A bare `x.py` is left alone: the shell looks on PATH only, and does
# not find it. A file that has a shebang is refused too; `python <path>` runs it.
# Reverses if: one of these shapes is seen to run a .py file as shell text.
from __future__ import annotations

import re

_KEYWORDS = frozenset({
    "!", "{", "}", "if", "then", "elif", "else", "fi", "while", "until", "do",
    "done", "coproc", "time", "-p",  # `time -p`: no command is named -p
})
# Each runs its first operand as a command.
_WRAPPERS = frozenset({
    "builtin", "command", "env", "exec", "nice", "nohup", "sudo", "timeout",
})
_SHELLS = frozenset({"bash", "dash", "sh", "zsh"})
_SOURCERS = frozenset({".", "source"})
# Option letters and long options with which a program does not run its operand:
# `command -v x` prints where x is, `bash -n x` checks its syntax. `env -S` splits
# its one value into a command line of its own.
_IDLE_LETTERS = {
    "command": "vV", "env": "S", "sudo": "elvV", "bash": "n", "dash": "n",
    "sh": "n", "zsh": "n",
}
_IDLE_LONG = re.compile(r"--(help|version|list|edit|noexec|split-string\b.*)")
_ASSIGNMENT = re.compile(r"[A-Za-z_]\w*(\[[^\]]*\])?\+?=")
_DURATION = re.compile(r"\d+(\.\d+)?[smhd]?")
_REDIRECT = re.compile(r"&>>?|<<<|[<>]+[&|]?")
_ESAC = re.compile(r"esac\b")
_BLANK = " \t\r"
_SHOWN_CHARS = 200
_META = _BLANK + "\n;&|<>()"


# Raises ValueError when a quote or bracket is not closed: nothing is certain then.
class _Scan:
    def __init__(self, text: str) -> None:
        self.text = text
        self.at = 0
        self.found: list[str] = []
        self.closers: list[str] = []
        self.bodies: list[tuple[str, bool]] = []  # here-documents still to come

    def peek(self, width: int = 1) -> str:
        return self.text[self.at:self.at + width]

    def take(self) -> str:
        char = self.peek()
        if not char:
            raise ValueError
        self.at += 1
        return char

    # ------------------------------------------------------------- one word

    def word(self) -> str:
        """Return the word at the cursor with its quotes removed."""
        out = []
        while self.peek() and self.peek() not in _META:
            if self.peek() == "`" == self.closers[-1]:
                break
            out.append(self.piece())
        return "".join(out)

    def piece(self) -> str:
        char = self.take()
        if char == "\\":
            escaped = self.peek()
            self.at += 1
            return "" if escaped == "\n" else escaped
        if char == "'":
            return self._until("'")
        if char == '"':
            return self.double_quoted()
        if char == "$" and self.peek() == "'":
            self.at += 1
            return self._until("'", escapes=True)
        return self.expansion(char)

    def _until(self, close: str, *, escapes: bool = False) -> str:
        start = self.at
        while self.take() != close:
            if escapes and self.text[self.at - 1] == "\\":
                self.at += 1
        return self.text[start:self.at - 1]

    def double_quoted(self) -> str:
        out = []
        while (char := self.take()) != '"':
            out.append(self.take() if char == "\\" else self.expansion(char))
        return "".join(out)

    def expansion(self, char: str) -> str:
        """Return `char`, or the whole raw text of the expansion it opens."""
        start = self.at - 1
        if char == "`":
            self.commands("`")
        elif char == "$" and self.peek(2) == "((":
            self._brackets("(", ")")
        elif char == "$" and self.peek() == "(":
            self.at += 1
            self.commands(")")
        elif char == "$" and self.peek() == "{":
            self._brackets("{", "}")
        return self.text[start:self.at]

    def _brackets(self, opener: str, closer: str) -> None:
        """Step over a nested bracket pair that holds no commands."""
        depth = 0
        while True:
            char = self.take()
            if char == "\\":
                self.at += 1
            depth += (char == opener) - (char == closer)
            if not depth:
                return

    # --------------------------------------------------- lists of commands

    def commands(self, close: str) -> None:
        # Up to `close` ("" is the end of the text).
        self.closers.append(close)
        words: list[str] = []
        while self.peek() != close:
            char = self.peek()
            if not char:
                raise ValueError
            if char == "\n":
                self.at += 1
                self.finish(words)
                self.here_documents()
            elif not self._blank():
                self.token(char, words)
        self.at += 1
        self.finish(words)
        self.closers.pop()

    def _blank(self) -> bool:
        """Step over a space, a continued line or a comment."""
        if self.peek() in _BLANK:
            self.at += 1
        elif self.peek(2) == "\\\n":
            self.at += 2
        elif self.peek() == "#":
            end = self.text.find("\n", self.at)
            self.at = len(self.text) if end < 0 else end
        else:
            return False
        return True

    def token(self, char: str, words: list[str]) -> None:
        if char in "<>" or self.peek(2) == "&>":
            self.redirect(words)
        elif char in ";&|":
            self.separator(words)
        elif char == "(":
            self.parenthesis(words)
        elif char == ")":
            raise ValueError
        else:
            self.add(self.word(), words)

    def add(self, word: str, words: list[str]) -> None:
        if not words and word in _KEYWORDS:
            return
        words.append(word)
        if words == ["[["]:
            self._skip_words("]]")
        elif words[::2] == ["case", "in"]:
            words.clear()
            self.case_pattern()
        elif words[:1] == ["function"] and word == "{":
            words.clear()

    def separator(self, words: list[str]) -> None:
        self.finish(words)
        ends_clause = self.peek(2) in {";;", ";&"}
        while self.peek() and self.peek() in ";&|":
            self.at += 1
        if ends_clause:
            self.case_pattern()

    def case_pattern(self) -> None:
        """Step over `a|b)`; the `esac` that ends the clauses is a word to read."""
        self._skip_space()
        if not _ESAC.match(self.text, self.at):
            self._skip_words(")")

    def _skip_space(self) -> None:
        while self.peek() and (self.peek() == "\n" or self._blank()):
            self.at += self.peek() == "\n"

    def _skip_words(self, last: str) -> None:
        """Step over words that are data, through `last`."""
        while True:
            self._skip_space()
            if self.peek() and self.peek() in _META:
                word = self.take()
            elif not (word := self.word()):
                self.take()
            if word == last:
                return

    def parenthesis(self, words: list[str]) -> None:
        if self.peek(2) == "()":
            self.at += 2
            words.clear()
        elif words and self.text[self.at - 1] not in _META:
            self.at += 1  # an array, or a pattern such as `!(a|b)`
            self._skip_words(")")
        elif self.peek(2) == "((":
            self._brackets("(", ")")
        else:
            self.at += 1
            self.commands(")")

    # --------------------------------------- redirects and here-documents

    def redirect(self, words: list[str]) -> None:
        if words and words[-1].isdigit():  # `2> err.txt`
            words.pop()
        if self.peek(2) in {"<(", ">("}:
            self.at += 2
            self.commands(")")
            words.append("")
            return
        here = self.peek(2) == "<<" and self.peek(3) != "<<<"
        if here:
            self.at += 2
            tabs = self.peek() == "-"
            self.at += tabs
        else:
            self.at = _REDIRECT.match(self.text, self.at).end()
        while self.peek() and self.peek() in _BLANK:
            self.at += 1
        target = self.word()
        if here:
            self.bodies.append((target, tabs))

    def here_documents(self) -> None:
        for delimiter, tabs in self.bodies:
            while self.at < len(self.text):
                end = self.text.find("\n", self.at)
                end = len(self.text) if end < 0 else end
                line = self.text[self.at:end].rstrip("\r")
                self.at = min(end + 1, len(self.text))
                if (line.lstrip("\t") if tabs else line) == delimiter:
                    break
        self.bodies.clear()

    # ----------------------------------------------- what a command runs

    def finish(self, words: list[str]) -> None:
        """Record the .py file the command just read runs, if any."""
        args = list(words)
        words.clear()
        wrapper = ""
        while args:
            name = args.pop(0)
            if wrapper and _is_idle(wrapper, name):
                return
            if _ASSIGNMENT.match(name) or (wrapper and _is_operand(name)):
                continue
            program = re.split(r"[/\\]", name)[-1].lower().removesuffix(".exe")
            if program in _WRAPPERS:
                wrapper = program
                continue
            if program in _SHELLS or program in _SOURCERS:
                self.shell(args, program)
            elif "/" in name:
                self.note(name)
            return

    def shell(self, args: list[str], program: str) -> None:
        """Record the script a shell (or `source`) was given, or read its -c text."""
        while args:
            arg = args.pop(0)
            if arg[:1] not in {"-", "+"} or program in _SOURCERS:
                self.note(arg)
                return
            if _is_idle(program, arg):
                return
            if arg.startswith("--") or not args:
                continue
            if "c" in arg:
                self.found += bare_py_paths(args[0])
                return
            if arg[-1] in "oO":
                args.pop(0)

    def note(self, path: str) -> None:
        if path.lower().endswith((".py", ".pyw")):
            self.found.append(path)


def _is_idle(program: str, option: str) -> bool:
    """Tell an option with which `program` runs nothing that follows."""
    if option.startswith("--"):
        return bool(_IDLE_LONG.fullmatch(option))
    letters = _IDLE_LETTERS.get(program, "")
    return option.startswith("-") and any(char in option for char in letters)


def _is_operand(word: str) -> bool:
    """Tell a wrapper's own option or duration from the command it runs."""
    return word.startswith("-") or bool(_DURATION.fullmatch(word))


def bare_py_paths(command: str) -> list[str]:
    """Return every .py path `command` runs as a shell script, in order."""
    if ".py" not in command.lower():
        return []
    scan = _Scan(command)
    try:
        scan.commands("")
    except (ValueError, RecursionError):
        return []
    return scan.found


def refusal(paths: list[str]) -> str:
    """Return one ASCII line naming the first path and the form that works."""
    path = " ".join(paths[0].split())
    if len(path) > _SHOWN_CHARS:
        path = "..." + path[-_SHOWN_CHARS:]
    path = path.encode("ascii", "backslashreplace").decode("ascii")
    return (f"BLOCKED: {path} would run as a SHELL script, and the shell executes "
            "the backtick spans in its docstring (RM-2090). Run it as: "
            f'python "{path}"\n')
