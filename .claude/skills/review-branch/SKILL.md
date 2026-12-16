---
name: review-branch
description: The project owner's full code review of the current branch in slaptop. Use whenever the user asks to complete, do or run a code review of this branch ("complete a code review on this branch", "review this branch", "code review"), instead of the built-in /code-review, /simplify or /security-review skills. Writes docs/reviews/<branch>.md and changes no code.
---

# Review this branch

This is the owner's code review. It is meant to take a long time and be perfect. It does two jobs
with equal weight: hunt hard for anything that breaks the owner's rules, standards and framework,
and read the code itself like a senior engineer, checking that it's correct, safe, clean and
readable.

1. Read `docs/code-review.md` in full now, then `AGENTS.md` and `docs/coding-standards.md`, if
   they aren't already in context.
2. Follow `docs/code-review.md` "Doing a review" exactly:
   - Review `git diff master...HEAD` plus any uncommitted or untracked work.
   - Read every changed file in full, plus the code around it.
   - Run the full suite.
   - Read every changed path as an engineer: trace real inputs, edge cases and failures, and
     look for bugs, security holes and races ("Reading the code as an engineer").
   - Check all 13 points of emphasis.
   - Check every claim before writing it down.
   - Anything you notice that isn't a problem now but will be later (licences, performance at
     scale, AWS, security, cost, dependencies), whether or not the branch caused it: add it to
     `docs/launch-readiness.md` (AGENTS.md "Write down future problems") and list it in the
     review's summary.
3. Write the review to **`docs/reviews/<branch>.md`**, where `<branch>` is
   `git branch --show-current` with any `/` turned into `-` (e.g. `docs/reviews/ui-improvements.md`).
   Use the format it describes, and put the file nowhere else. If that file already exists,
   follow "Where review files live" in `docs/code-review.md`. Change no code.
4. Tell the owner the verdict, the most important findings, and where the file is.
