---
name: address-review
description: Implement every fix in this branch's code review file (docs/reviews/<branch>.md) in slaptop, by the owner's rules, through to one final commit. Use whenever the user asks to address, fix, implement or work through the code review for this branch.
---

# Address this branch's code review

This is meant to take a long time and be perfect: every finding fixed the best way, not the
quickest.

1. Find the review file at **`docs/reviews/<branch>.md`**, where `<branch>` is
   `git branch --show-current` with any `/` turned into `-` (e.g. `docs/reviews/ui-improvements.md`).
   If it isn't there, list `docs/reviews/` and ask the owner which file to use. Never address
   another branch's review without asking.
2. Read it in full, then `docs/code-review.md` "Addressing a review", `AGENTS.md` and
   `docs/coding-standards.md`, if they aren't already in context.
3. Follow "Addressing a review" exactly:
   - Fix every finding, nits included, in the file's "Order of work".
   - Write each fix with its tests and doc updates.
   - Do a final scan of the whole branch against "Before you finish".
   - Record any future problem you noticed and didn't fix, and anything in the review file
     still waiting for later, in `docs/launch-readiness.md` before the review file is deleted
     (AGENTS.md "Write down future problems").
   - Run the full suite with coverage at 100%, and do the browser check for any changed script.
   - Delete the review file `docs/reviews/<branch>.md` once every finding is addressed (never
     `docs/code-review.md`), then make one final commit (no push) that includes the deletion.
     Check with `git status` that the file is gone.
4. Tell the owner what was fixed, anything answered instead of fixed, the test result, the
   commit, and that the review file was deleted.
