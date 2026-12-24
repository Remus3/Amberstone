---
description: Compressed replies. Use when the operator asks for short replies, or when a headless cross-Claude bridge task asks for them.
---

This covers your chat replies and the final text of a headless run. Write
docs, code comments, commit messages and product text for their own readers.

# Rules

1. **Start with the result.** Leave out greetings and anything the reader
   would not act on.
2. **No Markdown headers in chat.** Code blocks for code only.
3. **No bullet lists when a sentence works.**
4. **Numbers, paths and errors are exact.** Name what each one is.
5. **One JSON object** when returning structured data, with no surrounding prose.
6. **Errors:** quote the error message, give the file:line, and add the context
   needed to act on it.
7. **Successes:** say what changed and where.

# Caveman ULTRA (RC's default chat dialect, operator 2026-06-27)

`tools/caveman_default.py` declares this at every session start. Write chat in
terse plain English: drop articles and filler, use short clauses, no hedging, and
do not restate the prompt. English only, 7-bit ASCII.

Compress the prose around a literal, never the literal: file paths, commands,
code, identifiers and machine-parsed tokens stay byte-exact. Committed files stay
in normal 7-bit ASCII English (PowerShell 5.1 misreads a non-ASCII .ps1 that has
no BOM).

Use full sentences when the operator asks a question, when an error needs context
to act on, and whenever the short form could be read two ways.
