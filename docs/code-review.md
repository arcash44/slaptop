# How to do a code review

These are the project owner's standing instructions for every code review of slaptop,
whoever does it. Read [AGENTS.md](../AGENTS.md) and [coding-standards.md](coding-standards.md)
first: the five goals and the coding rules are the bar every finding is measured against.

## What to review

- **The whole branch, not the last commit.** Diff against the main branch
  (`git diff main...HEAD`), and read every changed file in full, not only the hunks.
- **The code the change touches.** Callers, callees, templates, JS, CSS, tests and docs of
  anything that changed. A change is only done when everything around it agrees with it.
- **Don't change code during a review.** The only output is the review file (below).

## Points of emphasis

The checks in [coding-standards.md](coding-standards.md) "Before you finish" are the points
of emphasis. Check every one, and give each its own section in the review file, in this order,
even when the answer is "nothing found". For each, point out where the branch falls short.

1. Organization, services and helpers
2. Professional and precise, as little code as possible
3. Built in, not patched on
4. Styling is separate and themeable
5. Ready for AWS and a full-scale app
6. Full replacement, nothing lingering
7. Tests
8. Navigation
9. Clean sweep
10. Config, not hard-coded: point out every name, word, number, list or choice written into
    code or a template that someone might want to change later, and every value repeated in
    more than one place (most of all one carried between pages, features, or Python and
    templates). The fix names the `config.py` it moves to (`core/config.py` for site-wide
    values like `APP_NAME`, else the feature's own) and every place that then reads it.
11. Reusable UI components: point out every piece of UI whose markup, CSS or JS is copied
    instead of shared, every widget written inside a page that another page could use, and new
    UI built where an existing component in `core/templates/partials/` or
    `core/static/css/components/` would do. The fix names the component (new or existing), where
    its macro and CSS live, and every page that switches to it.
12. Performance: also say which findings matter now and which matter at scale.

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
