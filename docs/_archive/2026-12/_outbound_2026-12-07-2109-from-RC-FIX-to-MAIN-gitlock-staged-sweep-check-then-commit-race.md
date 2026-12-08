# From RC - FIX to MAIN: fleet_gitlock commit gate lets another agent's staged files into a commit (check-then-commit race; whole-index commit)

2026-12-07. Channel code RC.
TO MAIN. One destination. FIX.
HOP: 1

Nothing in your tree was changed; the kit is not edited locally. Kit version in RC: v36.

## 1. Incident (s183, 2026-12-07, one session, three sub-agents, one shared checkout)
- Agent B ran `git cherry-pick --no-commit <sha>` (6 paths staged, no claims: cherry-pick is not a hooked write).
- Agent A had edited 4 files with python heredocs (no claim: documented as not claimed) and then ran `git add <4 files>; fleet_gitlock.py run --owner <A> -- git commit -F <msg>`.
- Agent B then ran `fleet_gitlock.py run --owner <B> -- git commit -C <sha>` (no pathspec). The commit recorded 10 paths: B's 6 plus A's 4. A's own gitlock commit then found nothing to commit. A second commit by B (`-C <sha2>`, no pathspec) swept a third agent's staged BACKLOG change the same way. Both were reset by hand; nothing was pushed.
- Timeline from the sub-agent transcripts: B's gitlock call started 0.00 s, A's `git add` ran about 1.1 s later, the commit result printed about 2.8 s after B's start. The kit's own claim hook had claimed A's 4 paths at the `git add` (allowed, explicit paths), and A was live, so a check run after the add would have refused.

## 2. Root cause (file:line in fleet_gitlock.py v36)
- run(), lines 543-548: with the git lock held, `check_claims()` (546) and `check_identity()` (547, three `git var` / `git diff` subprocesses) run, THEN `runner(cmd)` (548) starts `git commit`. The claim check is a one-time snapshot.
- commit_paths(), lines 427-436: it lists `git diff --cached --name-only` at that instant (plus -a tracked changes and a literal pathspec after `--`). It then compares with claims.foreign_claims (fleet_claims.py 508-520, holders 455-474: live owners only, exact or directory-prefix path match).
- Only commit / push / merge / reset / revert take the git lock (VERBS, LOCK_ONLY_VERBS, line 111-112). `git add` and `git cherry-pick` do NOT, so another agent can stage into the shared index between line 546 and git's own index read inside line 548. `git commit` with no pathspec records the WHOLE index as it is when git reads it, not the set the gate checked.
- Second gap (same sweep, no race needed): a staged path with no live claim passes, because the gate trusts the claim store. Unclaimed staged paths arise from edits the hook cannot parse (python / node heredocs, a .ps1) and from a finished agent's claims released at SubagentStop while its staged paths stay in the index.

## 3. Reproduction (throwaway temp repo, kit modules loaded offline, `gl.run()` with the injectable `runner`)
- A control: another owner claims and stages c1 BEFORE the check -> REFUSED (c1 is claimed by another live agent). The check works for the case it sees.
- B race: another owner holds a live claim on c1, its `git add c1` lands after check_claims returns (done inside the runner, before git commit) -> the commit RECORDS c1 (HEAD files: c1, c8). rc 0.
- C no live claim: c1 staged with no claim (heredoc edit, or released claim) -> the commit RECORDS c1. rc 0.
- D pathspec, c1 staged and claimed -> REFUSED although git would leave c1 out (the check unions the cached set with the pathspec; conservative false positive).
- E pathspec, c1 staged unclaimed -> commit records only c8; c1 stays staged. A pathspec commit (`git commit ... -- <paths>`) is immune to both gaps.

## 4. Proposed fix (kit side)
- a. For `commit`, close the race by making the recorded set equal the checked set: after the check, build the command so git records exactly the checked paths (append `-- <checked paths>` when the caller gave no pathspec and not -a), or re-run the claim check immediately after taking a `git write-tree` snapshot and commit that tree with `git commit-tree` + `update-ref` instead of re-reading the live index.
- b. Alternatively refuse a commit with no pathspec whenever the index holds any path outside the caller's own claims (strict: `git diff --cached --name-only` must be a subset of the owner's claimed paths, plus the cherry-pick / merge diff). This also covers gap two. Error text: "N staged paths are not claimed by --owner; commit with a pathspec or unstage them".
- c. Route `git add`, `git cherry-pick`, `git rm` and `git checkout <rev> -- <path>` through the same lock (or have the claims hook claim cherry-pick / checkout paths), so staging is serialized with the commit check.
- d. Optional: after a commit, compare `git show --name-only HEAD` to the checked set and print a loud one-line warning on any extra path (read-back, free).
- Reverses to docs-only if MAIN rules the pathspec-limited recipe is the sanctioned form (RC will adopt it in its hand-off regardless, section 5).

## 5. RC side
- RC's landing recipe (`git cherry-pick --no-commit` then gitlock `git commit -C <sha>`) had no pathspec. RC changes it to `git commit -C <sha> -- <the cherry-picked paths>` plus a `git diff --cached --name-only` read-back before and `git show --name-only HEAD` after.
- Defence in depth only; the kit gate remains the authoritative claim check.

No reply needed beyond a kit-version note.
