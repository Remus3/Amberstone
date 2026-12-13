# Contributing

Read this first, because the honest answer is unusual: **Amberstone is a
one-maintainer project published as source, not a project seeking
contributors.** It is a Windows companion app in development (see the
[`README`](../README.md)), and much of it cannot be exercised without a Windows
PC running the game client.

So set expectations accordingly:

- **Issues are welcome.** A defect report, a correction, or a question about
  how something works is genuinely useful, and the parts of the codebase that
  are pure computation can be checked by anyone.
- **Pull requests may not be merged**, even good ones. That is not a comment on
  the work - it is that every change here is expected to carry tests, live
  measurements and a ledger entry, and a drive-by patch usually cannot. If you
  want to send one anyway, please open an issue first so the design question
  gets settled before you spend the time.
- **Forks need no permission.** All source code, including `rc-shell/`, is
  Apache-2.0 (see [`LICENSE`](../LICENSE)), and the part most worth lifting -
  the build engine under [`agents/daemon_slayer/`](../agents/daemon_slayer/) -
  is self-contained and carries its own test suite. The licence does not cover
  third-party game data; the README's
  [Legal and license](../README.md#legal-and-license) section says what is
  excluded, and [`NOTICE`](../NOTICE) records each source.

## Before you file an issue

Say what you observed and what you expected, and give the evidence:

- The command you ran, or the endpoint you called, and its output.
- The file and line if you are pointing at code. `path/to/file.py:123` is
  clickable and saves a round trip.
- Whether you measured it or inferred it. Both are useful; conflating them is
  not, and this project has paid for that mistake more than once.

Do NOT include anything from your own machine that you would not publish: API
keys, account identifiers, match ids tied to your account, or absolute paths
carrying your username. Suspected vulnerabilities go through
[`SECURITY.md`](./SECURITY.md), not a public issue.

## If you do send a pull request

The repository's own rules are not negotiable, and CI plus the git hooks
enforce most of them:

1. **Install the hooks first.** A fresh clone runs ZERO hooks, because
   `core.hooksPath` is local config and is not cloned:

   ```
   python scripts/install_hooks.py
   ```

2. **Tests first.** Every behaviour change lands with a failing test that the
   change makes pass. Run the two suites from the repository root, never
   `pytest .`:

   ```
   pytest tests
   pytest agents/daemon_slayer
   ```

3. **7-bit ASCII in authored content.** No em-dashes or en-dashes, no smart
   quotes, anywhere - code, comments, docstrings, Markdown, commit messages.
   Use a spaced hyphen for a clause break. This is enforced by a commit hook
   and it exists because a UTF-8 dash inside a PowerShell string has already
   broken a boot script once.

4. **Keep the diff to one item.** One reviewable change per commit, with a
   message that says what was measured, not only what was edited.

5. **Do not add a `Co-Authored-By: Claude` trailer.** The commit-msg hook
   strips it by policy, so its absence is deliberate rather than an oversight.

6. **Commit messages.** The subject is a Conventional Commit,
   `<type>(<scope>)?: <description>`, checked by the commit-msg hook
   (`scripts/precommit_msg_check.py`). Types: `feat`, `fix`, `docs`, `style`,
   `refactor`, `perf`, `test`, `build`, `ci`, `chore`, `revert`, `merge`. An
   item id may sit in the scope (`fix(RM-123): close the parse cap gap`);
   session detail goes in the body, not the subject.

   **Data refreshes (W50-RC-1).** Generated data under `data/` commits alone,
   one commit per patch, as `chore(data): <patch> <description>` (e.g.
   `chore(data): 16.24.1 DS build tables`); the code half of a patch step is a
   separate commit. `scripts/data_commit_prefix.py` warns (never blocks) from
   the commit-msg hook when a commit breaks this.

   **Merge template.** A merge commit's subject reads `merge: <topic>` (or
   `merge(RM-123): <topic>`) and never names an agent worktree branch: the hook
   refuses a merge subject - the `merge:` form or git's own `Merge branch '...'`
   text - that carries `worktree-agent-<id>` or `agent-<8+ hex>`. Branch, slice
   and session detail go in the body:

   ```
   merge(RM-123): stop-claim gate gaps

   Branch: <slice branch>, merged --no-ff.
   Slices: <what each merged commit did, one line each>.
   Session: <session number>; verifier verdict and test evidence.
   ```

   Recipe: stage the merge without committing, then commit from a message file
   (in RC the commit goes through the git lock):

   ```
   git merge --no-ff --no-commit <branch>
   python ops/fleet_kit/fleet_gitlock.py run --owner <id> -- git commit -F <message file>
   ```

   RM-2118: the message file is UNIQUE per agent (`commitmsg-<session>-<task>.txt`;
   parallel agents share one scratch directory), written in its own step and
   read back with `git diff --cached --stat` before the commit.

   A plain `git merge` of a non-agent branch (for example
   `Merge remote-tracking branch 'origin/main'`) is still accepted as git
   writes it.

**How an accepted pull request lands.** It is never merged on GitHub, in any
mode (merge, squash or rebase; the same holds for Dependabot's PRs). The change
is re-applied locally as a maintainer commit and the PR closes, so `main`
carries one author and committer identity and no `Co-authored-by:` line;
`tools/bot_merge_check.py` checks every new `main` commit for exactly that.

`CLAUDE.md` at the repository root is the full operating context, including the
frozen-file list. It is written for coding agents, but it is the most complete
statement of how this codebase expects to be changed, so it is worth reading
before touching anything under `app/`, `core/` or `ops/`.

## Code of conduct

By taking part you agree to [`CODE_OF_CONDUCT.md`](./CODE_OF_CONDUCT.md).
