# Code reviews: doing one, and addressing one

These are the project owner's standing instructions for every code review of slaptop,
whoever does it. Read [AGENTS.md](../AGENTS.md) and [coding-standards.md](coding-standards.md)
first: the five goals and the coding rules are the bar every finding is measured against.

Every review does two jobs, and both get full weight:

1. **The owner's standards.** Hunt hard for anything that breaks the five goals, the coding
   rules, the framework (services, features, sources, config, components, themes, URLs) or the
   owner's expectations. These are the owner's own rules, and a generic reviewer would miss
   them.
2. **The code itself.** Read it the way a senior engineer reviews a colleague's pull request:
   is it correct, safe, professional, clean and readable? Trace the logic, try the edge cases,
   follow the failures, and find the bugs. Code that follows every rule but doesn't work, or
   works but is hard to read, fails the review.

A review that only checks the rules, or only hunts bugs, is half a review.

## When this applies

- **"Complete a code review on this branch"**, "review this branch", "do a code review" and
  anything like it: follow [Doing a review](#doing-a-review).
- **"Address the code review for this branch"**, "fix the review", "implement the review" and
  anything like it: follow [Addressing a review](#addressing-a-review).

## Where review files live

**One file per branch: `docs/reviews/<branch>.md`**, where `<branch>` is the output of
`git branch --show-current`, with any `/` turned into `-`. For example, the review of the branch
`ui-improvements` is `docs/reviews/ui-improvements.md`, and the review of `feature/watchlist` is
`docs/reviews/feature-watchlist.md`.

- **After doing a review**, write it there (create `docs/reviews/` if it doesn't exist). Nowhere
  else: not the repo root, not a scratch folder, not only in chat. If the file already exists,
  read it first: replace it if its findings are all fixed, otherwise ask the owner whether to
  replace it or add to it.
- **When addressing a review**, look there first. If it isn't there, list `docs/reviews/` and
  ask the owner which file to use. Never address a review of another branch without asking.
- Writing a review doesn't commit it (the owner decides). The file stays on the branch until
  the final commit that addresses it deletes it, so `docs/reviews/` is always empty on `master`.

A request for a code review always means this process. Never use a built-in or generic
review tool instead (in Claude Code: not the built-in `/code-review`, `/simplify` or
`/security-review` skills). Their checks are not these, and their output is not the review file.

Both jobs are meant to take a long time. The owner wants them done perfectly, not quickly: read
everything, check everything, and never trade depth for speed. If a step is too big for one
pass, do it in several; don't skip it.

## Doing a review

### What to review

- **The whole branch, not the last commit.** The main branch is `master`. Review
  `git diff master...HEAD` **and** any uncommitted or untracked changes (`git status`,
  `git diff`, `git diff --cached`): the review covers the branch as it will be merged. Say in the
  summary which commit was reviewed and whether uncommitted work was included.
- **Every new or edited line**, in code, templates, CSS, JS, tests, docs and config, with no
  exceptions. Read every changed file in full, not only the hunks.
- **The code the change touches.** Callers, callees, templates, JS, CSS, tests and docs of
  anything that changed. A change is only done when everything around it agrees with it.
- **Don't change code during a review.** The only output is the review file (below).

### How deep

- Check every point of emphasis below against every changed file. Don't stop once a few findings
  turn up.
- Check before you claim. Run the full suite (`alpaca/.venv/bin/python -m pytest --cov`) and record
  the result. Search the repo (grep) for every name, setting, class, CSS token or file the branch
  renamed or removed, to prove nothing old survives. Trace each new setting to every place it's
  read. Open each line you cite and check its number before writing it down.
- Look for behaviour the branch changed without meaning to: ordering, defaults, links, what shows
  when data is missing, what a visitor sees without JavaScript or when the market is closed.
- Things that were already wrong before the branch, in the code it touches, are findings too.
  Mark them "(was there before this branch)".
- When unsure whether something is a problem, work it out (read the code, run it) rather than
  guess. A finding you couldn't confirm says so.

### Reading the code as an engineer

Passing tests and following the rules don't prove the code is right. For every changed function,
template, script and query:

- **Trace it by hand.** Follow real inputs through it: the normal case, then the edges (empty,
  `None`, missing data, zero, negative, one item, duplicates, unknown or odd tickers, market
  closed, weekends and holidays, time zones, first run with nothing stored, stale or malformed
  outside data). Check every condition, comparison, loop bound, rounding, unit and sort order.
  Does the result match what the name, docstring and page say it is?
- **Follow every failure.** What happens when Alpaca, the SEC, the cache, storage or the
  database fails, times out or returns something odd? Errors must be raised or handled on
  purpose: nothing silently swallowed, nothing half-written, and nothing that shows a visitor a
  wrong number as if it were right.
- **Look for what's unsafe.** Visitor input reaching URLs, redirects, file paths, SQL, templates
  (`|safe`, attributes, JSON in `data-*`) or logs; secrets leaking; anything a visitor can make
  expensive; shared state that races under threads or across copies (check-then-act, unlocked
  globals, cache keys that collide).
- **Judge the writing: readable and professional** (coding-standards.md rule 4). Could an
  engineer new to the project understand each function on the first read, without running it?
  Look for vague or misleading names, functions doing several things, deep nesting, clever
  one-liners, hidden side effects, and comments or docstrings that aren't true. Equally,
  readable must not mean sloppy: inconsistent style, missing types, half-finished shortcuts or
  anything that wouldn't pass a careful production review is a finding too. Hard-to-follow code
  is at least **should fix**, even when it works.
- **Check the tests check the right thing.** A test that passes for the wrong reason, asserts
  too little, or would still pass if the code were broken is a finding.
- **Prove the bugs you find.** Where you can, show a bug with a quick script in the session
  scratchpad or a failing test case (described in the finding, not added to the repo), and give
  the input that breaks it.

Every real bug, crash, wrong result or security hole is **must fix**.

### Points of emphasis

The checks in [coding-standards.md](coding-standards.md) "Before you finish" are the points
of emphasis. Check every one, and give each its own section in the review file, in this order,
even when the answer is "nothing found". For each, point out where the branch falls short.
Point 1 is the engineering review of the code itself; points 2 to 13 are the owner's standards.
Neither half is lighter than the other: a long list of standards findings never makes up for a
missed bug, and a bug-free branch that breaks the rules isn't ready either.

1. Correct, safe and well written: everything found by
   [Reading the code as an engineer](#reading-the-code-as-an-engineer). Bugs, wrong results,
   unhandled edge cases and failures, security holes, races, and code that's hard to read or
   misleads. Each finding gives the input or situation that breaks it and what happens.
2. Organization, services and helpers
3. Professional and precise, as little code as possible
4. Built in, not patched on
5. Styling is separate and themeable
6. Ready for AWS and a full-scale app
7. Full replacement, nothing lingering
8. Tests
9. Navigation
10. Clean sweep
11. Config, not hard-coded: point out every name, word, number, list or choice written into
    code or a template that someone might want to change later, and every value repeated in
    more than one place (most of all one carried between pages, features, or Python and
    templates). The fix names the `config.py` it moves to (`core/config.py` for site-wide
    values like `APP_NAME`, else the feature's own) and every place that then reads it.
12. Reusable UI components: point out every piece of UI whose markup, CSS or JS is copied
    instead of shared, every widget written inside a page that another page could use, and new
    UI built where an existing component in `core/templates/partials/` or
    `core/static/css/components/` would do. The fix names the component (new or existing), where
    its macro and CSS live, and every page that switches to it.
13. Performance: also say which findings matter now and which matter at scale.

### The review file

Write it to `docs/reviews/<branch>.md` ([Where review files live](#where-review-files-live)). It
must be complete enough that another agent can make every fix without asking anything:

- **Summary** at the top: what the branch does, the commit reviewed, the test result, the overall
  verdict, and the most important findings in order (bugs and security holes first).
- **One section per point of emphasis** above, in that order.
- **Each finding** has an id (e.g. `N3`), a severity (**must fix** / **should fix** / **nit**),
  the file and line (`path/to/file.py:123`), what is wrong and why it matters, and the
  preferred fix, specific enough to implement (names of functions to add or delete, where
  code moves, which tests change). When there are options, pick one and say why.
- A finding that should only change if the owner wants it says **"No change unless the owner
  asks"**. Use this rarely; everything else gets fixed.
- **Order of work** at the end: which findings to do first, which depend on each other, and
  which tests and docs each one changes.
- Line numbers are from the reviewed commit; name the function too so the fix can be found
  after the code moves.
- The review file is temporary. The agent that fixes its last finding deletes it (AGENTS.md
  "Working rules": clean up when the task is done). Before writing a new review, delete any
  older review whose findings are all fixed.

Finish by telling the owner the verdict, the most important findings, and where the file is.

## Addressing a review

Implementing the fixes in `docs/reviews/<branch>.md` ([Where review files
live](#where-review-files-live): look there first; if it's missing, list `docs/reviews/` and ask):

1. Read the whole review file, then AGENTS.md and coding-standards.md again. Follow every
   instruction in the review file, including its "Order of work".
2. Address every finding, nits included. Skip nothing: each one ends fixed, or (only where
   the review itself says "No change unless the owner asks") explicitly answered in your final
   message.
3. Take your time. Every fix is written the best way, by the rules in coding-standards.md, not
   the quickest. Where a fix as written would break a rule or doesn't fit the code as it is now,
   find the fix that does and say what you changed and why.
4. Each fix comes with its tests (the ones the finding names, and any its change needs), and
   updates every doc it affects.
5. When every finding is addressed, do one final scan of the whole branch
   (`git diff master...HEAD`) against coding-standards.md "Before you finish": the branch as a
   whole, not only your fixes. Read your own fixes as an engineer too
   ([Reading the code as an engineer](#reading-the-code-as-an-engineer)): a fix must not bring a
   new bug.
6. Run every check a merge needs: the full suite with coverage at 100%, plus anything else
   the change touches (lock file, `.env.example`, the AWS checklist). Check any changed script in
   the browser (AGENTS.md "Working rules").
7. Leave the branch fully ready to merge to `master` and deploy: every change on it makes sense
   and agrees with the code around it.
8. **Delete the review file.** Once every finding is addressed and the branch is ready to merge,
   delete `docs/reviews/<branch>.md` (`git rm` if it was committed, plain delete if not). Its
   work now lives in the code, and a leftover review would mislead the next agent. Delete only
   this branch's review file: never `docs/code-review.md` (the permanent instructions) and never
   another branch's review. If `docs/reviews/` is then empty, it goes too. The one exception:
   if a finding is still waiting on the owner ("No change unless the owner asks" with no answer
   yet), keep the file, say so, and delete it once the owner answers.
9. Commit all the review's changes, including that deletion, in one final commit on the branch.
   Asking to address a review is the owner asking for this commit. Don't push. Then check
   `git status` and `git show --stat HEAD`: the review file is gone from the working tree and
   the commit shows it deleted.

Finish by telling the owner what was fixed, anything answered instead of fixed, the test result,
the commit, and that the review file was deleted (or why it was kept).
