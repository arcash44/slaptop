# How to do a code review

These are the project owner's standing instructions for every code review of slaptop,
whoever does it. Read [AGENTS.md](../AGENTS.md) first: its five goals and "How we write code"
rules are the bar every finding is measured against.

## What to review

- **The whole branch, not the last commit.** Diff against the master branch
  (`git diff master...HEAD`), and read every changed file in full, not only the hunks.
- **The code the change touches.** Callers, callees, templates, JS, CSS, tests and docs of
  anything that changed. A change is only done when everything around it agrees with it.
- **Don't change code during a review.** The only output is the review file (below).

## Points of emphasis

Check every one of these, and give each its own section in the review file, even when the
answer is "nothing found".

1. **Organization, services and helpers.** Logic lives in service classes and plain helper
   functions, split into packages that read easily (AGENTS.md "How we write code" 1 and 3).
   Point out logic that should move into a service method or a helper, routes or templates
   doing work, and code that should be replaced by an existing shared service.
2. **Professional and precise, as little code as possible.** Find code that is unnecessary,
   too long, does extra work, overlaps with other code or goes in circles (values computed
   twice, data converted back and forth, two functions doing one job). Less code, as long as
   every case is still covered safely.
3. **Built in, not patched on.** New features must read as if they were part of the original
   design. Point out anything that looks bolted on: special cases beside old logic, flags,
   one-off branches for one feature, shapes that differ from their neighbours, anything that
   would make the next feature harder to add.
4. **Styling is separate and themeable.** Every color, font, size and spacing value is a CSS
   variable in `web/frontend/core/static/css/themes/<theme>.css`. Point out raw values, inline
   styles, styling done in Python or JS, class names that describe looks instead of meaning,
   and anything that would make changing the theme hard.
5. **Ready for AWS and a full-scale app.** Cloud, database (RDS), shared cache (Redis),
   storage (S3), several copies, accounts later. Point out anything that only works on one
   machine or one process, state kept in memory that should be shared, settings missing from
   `.env.example` or the AWS checklist, and anything that would break with many users.
6. **Full replacement, nothing lingering.** When a change replaces how something works, the
   old version must be gone: functions, settings, templates, JS, CSS, comments, docs, tests.
   Point out old code, names, flags or comments that survived, and two ways of doing one
   thing.
7. **Tests.** Scan every test touched and the ones around them. Find tests that are out of
   date, test removed behaviour, duplicate each other, or carry unused fixtures, helpers or
   setup. Find behaviour with no test (coverage at 100% doesn't mean the cases are checked).
   Tests should be precise: one behaviour each, clear names, fakes through constructor
   arguments rather than patching.
8. **Navigation.** Every page, menu, link and redirect must fit together: you can go in
   circles through the app (and back/forward in the browser) without anything breaking.
   Check canonical URLs, links built with `core/navigation` and `path_for`, URL state for
   in-page toggles, links that land on the same place search does, and dead or missing links.
9. **Clean sweep.** Anything unprofessional, confusing, unnecessary, or a risk for future
   features. The app must stay easy to build on with many more pages and features.
10. **Performance.** The goal is many users. Find repeated work per request, missing caching
    or batching, Alpaca/SEC calls that scale with visitors, heavy work on the request path,
    memory growth, N+1 database queries, and big payloads. Say which ones matter now and
    which matter at scale.

## The review file

Write it to `docs/reviews/<branch>.md`. It must be complete enough that another agent can
make every fix without asking anything:

- **Summary** at the top: what the branch does, overall verdict, and the most important
  findings in order.
- **One section per point of emphasis** above, in that order.
- **Each finding** has an id (e.g. `N3`), a severity (**must fix** / **should fix** / **nit**),
  the file and line (`path/to/file.py:123`), what is wrong and why it matters, and the
  preferred fix, specific enough to implement (names of functions to add or delete, where
  code moves, which tests change). When there are options, pick one and say why.
- **Order of work** at the end: which findings to do first, which depend on each other, and
  which tests and docs each one changes.
- Line numbers are from the reviewed commit; name the function too so the fix can be found
  after the code moves.
- The review file is temporary. The agent that fixes its last finding deletes it (AGENTS.md
  "Working rules": clean up when the task is done). Before writing a new review, delete any
  older review whose findings are all fixed.
