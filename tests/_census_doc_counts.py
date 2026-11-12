"""Find a count a census module's docstring restates instead of naming the dict that holds it.

AST census files under ``tests/`` carry a guard, a module-level ``test_the_docstring_restates_no_count*`` function,
that their module docstring restates no count of the dicts that hold their sites (for example ``_SITES``, or
``_UNLINK_CEILING`` and ``_TREE_SITES`` in ``test_tree_removal_census_s144p343.py``).
``tests/test_census_doc_counts_s144q183.py`` finds every such guard by that name and checks it calls this module. A
lane that moves a site edits the dict and not the prose, so a count restated in the docstring goes stale (the
S144-Q-140 / S144-Q-180 / S144-Q-181 shape). This module is the one detector those guards share, so a widened word list
reaches all of them at once (S144-Q-183: three of the first five guards stopped at "twelve" and passed "seventy
sites"; S144-Q-186 and S144-Q-187 each added the guard to six more censuses, S144-Q-187 slice 2 to four more, its
slice 3 to six more, its slice 4 to seven more and its slice 5 to one more, s144p337, whose "pools" noun is read by a
local pin in that file). S144-Q-194 slice 1 gave the same guard to six ratchet files, whose dict is ``_BASELINE``
(s144p124, p137, p139, p141, p160, p475), its slice 2 to six more (s144p122, p123, p150, p157, p161, p162), its
slice 3 to six more (s144p215, p245, p270, p507, p516, p538), its slice 4 to five more (s144p100, p340, p633,
p639, p642; p639 and p642 hold their baseline in a set), its slice 5 to six more (s144p127, p128, p130, p135,
p143, p147), its slice 6 to six more (s144p153, p158, p188, p189, p211, p213), its slice 7 to five more
(s144p171, p240, p528, p594, p601), its slice 8 to six more (s144p167, p168, p169, p170, p172, p238; each
builds an empty set by calling ``set()``), its slice 9 to four more (s144p152, p239, p643, p644; p152 builds a
frozenset by calling ``frozenset()``) and its slice 10 to one more (s144p246). It makes no claim about any census
or ratchet that carries no such guard.

- ``stale_counts(doc, qualifiers=...)``: every "<count> sites|files|calls|entry|entries" phrase, case-insensitive
  (S144-Q-192 added "entries": "28 entries" restated a dict's size and passed every guard; S144-Q-193 added the
  singular "entry", while "site", "file" and "call" stayed plural only: four guard docstrings held a singular one of
  those that is prose or a dated count, such as "one site" in p342; S144-Q-198: "entry point(s)" is not an entry,
  so "one entry point" is not read, while "two entries point at it" is). S144-Q-206 reads the singular "site",
  "file" and "call" after a count of one ("1", "one", "a single", "the sole") unless "per" follows: "bar one named
  file" restated a ``_BASELINE`` size, and on 2026-11-11 only p342's "one site" (a restated count, dropped) and
  rm443's "one call away" (prose, reworded) were left to read. Reverses if: a guard docstring needs singular prose
  after a count of one that no rewording or kept phrase can carry. The count starts at a regex word boundary
  (the "144" in "S144 sites" is not a count; the "140" in "S144-Q-140 sites" is), not right after a dot (S144-Q-207:
  "1.1 file" read "1 file"; "done. 2 files" is still read), and is a digit run (a comma-grouped one read whole,
  S144-Q-208, below) or a number word: zero to twelve (S144-Q-190 added "zero": "holds zero sites" passed), a word
  with at least one word character before a closing "teen" (thirteen to nineteen, and also "canteen"; a bare
  "teen" is not a count), the tens words twenty to ninety, hundred, dozen, and "a single" / "the sole"
  (S144-Q-193: "the sole exemption" passed; "the only" is not read, it is prose in three guard docstrings), the
  pair words "both", "either", "neither" and "a pair of" (S144-Q-205: "both rows" passed every guard; each
  claims exactly two. A pair word is read only before a noun:
  "both stay in ``_BASELINE``" names none and passes; on 2026-11-11 no guard docstring held a pair word before a
  noun its guard reads, so the change reworded nothing. The conjunction is read too when a counted noun follows:
  "either sites or files" reads "either sites", so such prose is reworded or kept by name. "a couple of" is not
  read, it is not an exact count.
  Reverses if: a guard docstring restates a dict's size with a bare pronoun, as in "both stay", and a reader that
  tells it from prose is measured passing every guard docstring), each optionally followed by "-odd" (S144-Q-187:
  the p324 docstring's "80-odd ... calls" passed). "sixty-eight calls" is caught on "eight", "one hundred calls" on
  "hundred". ``qualifiers`` are optional words allowed between the count and the noun, any number of them in a row
  ("96 production calls", and "7 direct production calls" since S144-Q-188: one qualifier at most let a title's two
  stacked adjectives through). Each qualifier reads both bare and as a code span, whichever way the guard names it
  (S144-Q-189: "2 socket.socket calls" passed a guard that named only the code span ``socket.socket``).
  ``DEFAULT_QUALIFIERS`` ("baseline", "named") are read by every guard, here and in ``local_counts``, whether or
  not it names them (S144-Q-206: "the one baseline entry" and "The one baseline row" passed every guard; once
  S144-Q-194 slice 4 had reworded them, no guard docstring held either word between a count and its noun).
  A noun is not read as the head of a compound, that is when "-" or ":" and a word character follow it, here and in
  ``local_counts`` (S144-Q-207: "one site-wide rule", "one file:line" and "two calls-deep" counted none of those
  nouns; "3 sites: a, b" and "two files - each" are still read). On 2026-11-11 no guard's own reads changed.
  Reverses if: a guard docstring restates a dict's size as a compound head, as in "3 sites-only", and only a
  compound reader can catch it.
  A digit count may carry thousands groups and is then read whole ("1,200 sites", not "200 sites"), and no count is
  read right after a digit and a comma, here and in ``local_counts`` (S144-Q-208: "1,2 files" read "2 files"; "sites
  1, 2 files" and "done,2 files" are still read). On 2026-11-11 no guard's own reads changed. Reverses if: a guard
  docstring restates a dict's size as the last label of a comma list with no space, as in "1,2 files".
  The compound check looks past closing backticks after the noun, for every reader that ends on ``END`` (S144-Q-211:
  "two sites``-wide" read "two sites", and the p337 pin read "one ``pools``-wide"); "two sites``: a" is still read.
  A noun opened by backticks ("two ``sites``") is not read by either reader here, before or after. On 2026-11-11
  no tracked file's reads changed. Reverses if: a guard docstring restates a dict's size as a compound head behind
  closing backticks and only a compound reader can catch it.
- ``beyond_kept(found, kept)``: the phrases in ``found`` that ``kept`` does not cover, each kept phrase covering one
  occurrence. Both sides are whitespace collapsed (S144-Q-190: ``kept`` was not, so a kept phrase that wrapped a line
  covered nothing). A guard names in ``kept`` a dated measurement no dict holds (a total that
  counts sites needing no row, a filing outside the scan), so only a NEW count fails (S144-Q-187).
- ``running_counts(doc)``: every "(<n> since" / "(<n> with" parenthetical, ``<n>`` a digit run, case-sensitive: the
  form the p342 docstring's running count held before the S144-Q-181 follow-up.
- ``local_counts(doc, nouns, qualifiers=...)``: every "<count> [qualifier ...] <noun>" phrase for a guard's OWN nouns
  ("rows?", "opens", "waits?", each a regex fragment), the whole phrase case-insensitive. Between the count and the
  noun: any named qualifier, bare or as a code span, or any code span of word characters and dots (``_ROWS``,
  ``socket.socket``; not ``socket.socket()``). No count is read after a word character, a dot or a hyphen (a date
  or an id is not a count), nor after a digit and a comma (a label list or a decimal comma is not one either;
  S144-Q-208), and no phrase followed by "per" ("one row per function" is a rule). S144-Q-191: eleven guards kept a
  private copy of this shape; "Two NAMED rows" passed nine of them (a case-sensitive or missing "named"),
  "two ``_ROWS`` rows" passed all eleven (a code span stopped the phrase), and nine went red on
  "one row per function". ``read_per=True`` reads a phrase followed by "per" too, for a guard whose nouns no rule
  in its docstring counts per anything (S144-Q-198: p316 and p498, whose private regexes had
  read "four names per module" before S144-Q-193 moved them here). A qualifier the guard passes only to
  ``stale_counts`` is not read here (S144-Q-203: the twelve ratchet guards passed "seven test modules" until their
  ``local_counts`` calls took the same ``("production", "test")``; S144-Q-204 did the same for twelve census
  guards, and ``tests/test_local_count_qualifiers_s144q204.py`` now requires it of every guard).
- ``empty_pins(doc, anchor)``: every "<anchor> <verb> [adverb] empty" pin, case-insensitive, verb tail
  ``EMPTY_VERB``, for the two guards (p373, p433) that read a dict's size as "is empty". A pin whose own clause
  (back to the last . ; : ! ? , or parenthesis) holds if / when / whenever / unless / whether / until is a condition
  and not read (S144-Q-213: a fixed-width "if " lookbehind read "if  it is empty" and "when it is empty").
  Reverses if: a guard docstring restates a dict's size inside a condition clause, as in "unless edited, it is
  empty", and only a clause-aware reader can catch it.
"""

from __future__ import annotations

import re
from collections import Counter

COUNT = (
    r"(?:\d{1,3}(?:,\d{3})+|\d+|zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\w+teen"
    r"|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|dozen|both|either|neither|a\s+pair\s+of"
    r"|a\s+single\b|the\s+sole\b)(?:-odd)?"
)
NOUNS = r"(?:sites|files|calls|entr(?:y(?!\s+points?\b)|ies))"
ONE = r"(?:1|one|a\s+single|the\s+sole)"
SINGULAR = r"(?:site|file|call)"
END = r"\b(?!`*[-:]\w)"
NOT_AFTER_DIGIT_COMMA = r"(?<!\d,)"
DEFAULT_QUALIFIERS = ("baseline", "named")
# The verb tail of a local "<anchor> is empty" pin (S144-Q-212, S144-Q-213): is / are / was / were / remain(s|ed) /
# stay(s|ed) / has|have|had been or the contraction 's / 're, one optional adverb, then an "empty" that heads no
# hyphen compound ("empty-handed"). "is not empty" and "became empty" are not read.
EMPTY_VERB = (
    r"(?:\s+(?:is|are|was|were|remain(?:s|ed)?|stay(?:s|ed)?|(?:has|have|had)\s+been)|'s|'re)"
    r"(?:\s+(?:now|all|both|still|already|also))?\s+empty\b(?!-\w)"
)
_CONDITION = re.compile(r"\b(?:if|when|whenever|unless|whether|until)\b", re.IGNORECASE)
_CLAUSE_BREAK = re.compile(r"[.;:!?,()]")
_RUNNING = re.compile(r"\(\s*\d+\s+(?:since|with)\b")


def _both_spellings(qualifiers: tuple[str, ...]) -> list[str]:
    """Each qualifier bare and wrapped in double backticks, whichever way the guard named it (S144-Q-189 (a))."""
    bare = [q[2:-2] if len(q) > 4 and q.startswith("``") and q.endswith("``") else q for q in qualifiers]
    return sorted({form for word in bare for form in (word, f"``{word}``")}, key=len, reverse=True)


def stale_counts(doc: str, qualifiers: tuple[str, ...] = ()) -> list[str]:
    """Return every "<count> [qualifier ...] sites|files|calls|entry|entries" phrase in DOC, case-insensitive.

    After a count of one ("1", "one", "a single", "the sole") the singular "site", "file" and "call" are read too,
    unless "per" follows (S144-Q-206).
    """
    words = _both_spellings((*DEFAULT_QUALIFIERS, *qualifiers))
    between = rf"(?:(?:{'|'.join(map(re.escape, words))})\s+)*"
    plural = rf"{COUNT}\s+{between}{NOUNS}{END}"
    singular = rf"{ONE}\s+{between}{SINGULAR}{END}(?!\s+per\b)"
    return re.findall(rf"\b(?<!\.){NOT_AFTER_DIGIT_COMMA}(?:{plural}|{singular})", doc, flags=re.IGNORECASE)


def beyond_kept(found: list[str], kept: tuple[str, ...]) -> list[str]:
    """Return the phrases in FOUND that KEPT does not cover, each kept phrase covering one occurrence."""
    left = Counter(" ".join(phrase.split()) for phrase in found)
    left.subtract(" ".join(phrase.split()) for phrase in kept)
    return sorted((+left).elements())


def running_counts(doc: str) -> list[str]:
    """Return every "(<n> since" / "(<n> with" running-count parenthetical in DOC."""
    return _RUNNING.findall(doc)


def empty_pins(doc: str, anchor: str) -> list[str]:
    """Return every "<ANCHOR> <EMPTY_VERB>" pin in DOC, case-insensitive, unless its own clause is a condition."""
    found = []
    for match in re.finditer(rf"(?:{anchor}){EMPTY_VERB}", doc, flags=re.IGNORECASE):
        if not _CONDITION.search(_CLAUSE_BREAK.split(doc[: match.start()])[-1]):
            found.append(match.group(0))
    return found


def local_counts(
    doc: str, nouns: tuple[str, ...], qualifiers: tuple[str, ...] = (), *, read_per: bool = False
) -> list[str]:
    """Return every "<count> [qualifier ...] <noun>" phrase in DOC for a guard's own NOUNS, case-insensitive."""
    between = "|".join([*map(re.escape, _both_spellings((*DEFAULT_QUALIFIERS, *qualifiers))), r"``[\w.]+``"])
    tail = "" if read_per else r"(?!\s+per\b)"
    shape = rf"(?<![\w.-]){NOT_AFTER_DIGIT_COMMA}{COUNT}\s+(?:(?:{between})\s+)*(?:{'|'.join(nouns)}){END}{tail}"
    return re.findall(shape, doc, flags=re.IGNORECASE)
