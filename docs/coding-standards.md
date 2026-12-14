# How we write code

The project owner's standing expectations for every code change in slaptop: new features,
fixes, refactors and review fixes. **Any agent asked to change code reads this file first**,
then follows it while writing, and checks the finished change against "Before you finish"
before calling it done. Code reviews ([code-review.md](code-review.md)) measure a branch
against the same list.

One idea runs through all of it: **anything you might want to change later is pulled out into
a config file** (rule 6). The app's name, which features the banner shows, page text, limits,
lists: each is set once, in one easy-to-find `config.py`, and every place that uses it reads it
from there. That matters most for values carried around the app. And **a piece of UI used in
more than one place is one reusable component** (rule 7), kept in core and used everywhere,
never copied.

This file is about *how* code is written. [AGENTS.md](../AGENTS.md) has the five project goals,
the layout and how the pieces connect; read both.

## The rules

1. **Build with service classes.** Logic lives in services, not in routes or templates.
   - Each feature's main service is a class in its `service.py` (`FundsService`), with one
     shared instance under a short name (`funds = FundsService()`). A big feature splits into
     more `<topic>_service.py` files at the feature root (`target_service.py` →
     `TargetService` → `targets`). Never a `services/` folder.
   - A service takes what it depends on (market data, sources, other features' services,
     config) as constructor arguments, with the real ones as defaults. Tests build one with
     fakes instead of patching module globals. Services read `config` when called, never
     copying values in `__init__` or at import (`@ttl_cache(seconds=lambda self: self.cfg.X)`).
     A cached method's entries are shared by every instance of its class; an instance built
     with other dependencies sets `cache_scope` (`core/cache.py`).
   - Routes (`pages.py`, `api.py`) stay thin: read the request, call a service, render or
     return. A page route renders the `navigation.Page` its service decided on (a template
     and context, or a redirect). Another feature is used only through its `service.py`
     instance.
   - Code that several places need (URLs and redirects, market time, database sessions,
     Alpaca lookups) goes into one shared service in `core/` or `sources/` and is called
     from everywhere. It is never copied.
   - Not everything is a class. Pure logic (`algorithms/`, formatters), config, models and
     core infrastructure modules (cache, storage, jobs, db) stay plain functions and values.
     Never write a class with no state or dependencies just to have a class, and never a
     method that only forwards to another service.
2. **Replace, don't patch.** A new idea is written as if it had been the original design.
   Change the code it touches until it reads that way: delete the old function, path, flag,
   comment or test, and update every caller. No wrappers kept "for compatibility", no
   second way to do the same thing, no flags or special cases added beside the old logic.
   If a fix needs a workaround, fix the real cause.
3. **Organization and separation.** Each feature is as self-contained as possible: its own
   config, services, routes, templates, CSS and JS, and it talks to other features only
   through their services. One file does one job, and its name says what that job is.
   **Words live on the server.** Every word a visitor reads is in a template, a feature's
   `config.py` (page text, `*_TEXTS`) or an algorithm's `TEXTS`. Scripts never write their own: they
   get them from JSON the template renders on their root element (`data-texts='{{ cfg.X_TEXTS |
   tojson }}'`, in single quotes; fetch.js's from `<body data-request-messages>`) or from the API's
   `texts`, and fill in `{name}`s with `format.fill` and `format.plural` (`core/static/js/format.js`).
4. **Readability comes first.** Short functions with plain names, one way of doing each
   thing, docstrings that say why. When a clever version and a plain version both work,
   use the plain one.
5. **Remove repetitive and unnecessary code.** Before finishing any change, audit what you
   touched and what's around it. Remove duplicate logic (merge it into one service), dead
   code, unused settings, CSS, JS and parameters, pass-through wrappers, defensive checks
   for cases that can't happen, stale comments, and anything added "just in case". Leave
   the code smaller and simpler than you found it whenever the feature allows. Clean code
   matters as much as working code.
6. **Everything changeable lives in a config file.** Any value someone might want to change
   later is pulled out into a `config.py`, named once and read from there everywhere it's used,
   so changing it is a one-line edit that's easy to find. The app's name, which features the
   banner links (`core/config.py`: `APP_NAME`, `BANNER_FEATURES`), page text, limits, timings,
   default choices, lists of funds or examples. This matters most for anything carried around
   the app: a value used on several pages, by several features, or in both Python and templates
   is never typed out twice; every place reads the one setting.
   - Site-wide values go in `web/backend/core/config.py`; a feature's own in its
     `features/<name>/config.py`; values that differ between machines (local vs AWS) are
     environment settings (`backend/settings.py`, `.env.example`). Styling values are theme CSS
     variables (goal 3), not config.
   - Lists that decide what shows up (tabs, panels, examples, funds) are config lists, so adding
     an entry is enough to make it appear, with no code change.
   - Each setting has a short comment saying what it controls and where it shows.
7. **Reusable UI components are built once and reused.** A piece of UI that shows up more than
   once, or that a future page could use (a panel, a search bar, a toggle, an info button, a
   page header), is its own component, kept apart from the pages that use it, and every page
   uses that one component. Never copy its markup, CSS or JS into a page.
   - Site-wide components live in core: the markup in
     `web/frontend/core/templates/partials/<name>.html` (a Jinja macro, called with plain
     values such as a link, a title and a description, never tied to one feature), the styles
     in `web/frontend/core/static/css/components/<name>.css` (added to `css/core.css`), any
     script in `web/frontend/core/static/js/<name>.js`. Its comment at the top says how to use it.
   - A component only one feature uses lives in that feature's own `templates/<name>/_<part>.html`
     and its CSS; once a second feature needs it, it moves to core.
   - Pages pass a component its content (often from a config list, rule 6); the component
     decides the layout. Changing how every panel looks is one edit in one place.
   - Before writing new UI, look in `core/templates/partials/` and `core/static/css/components/`
     for a component that already does it, and use or extend that one.

## Before you finish

Go through every check below for the code you wrote and the code around it (callers, callees,
templates, JS, CSS, tests and docs of anything that changed). A change is only done when
everything around it agrees with it. Reviews give each check its own section, in this order.

1. **Organization, services and helpers.** Logic lives in service classes and plain helper
   functions, split into packages that read easily (rules 1 and 3). No routes or templates
   doing work, no logic that belongs in a service method or a helper, no code an existing
   shared service already does.
2. **Professional and precise, as little code as possible.** Nothing unnecessary, too long,
   doing extra work, overlapping other code or going in circles (values computed twice, data
   converted back and forth, two functions doing one job). Less code, as long as every case is
   still covered safely.
3. **Built in, not patched on.** A new feature reads as if it had been part of the original
   design: no special cases beside old logic, flags, one-off branches for one feature, shapes
   that differ from their neighbours, or anything that makes the next feature harder to add.
4. **Styling is separate and themeable.** Every color, font, size and spacing value is a CSS
   variable in `web/frontend/core/static/css/themes/<theme>.css`. No raw values, inline styles,
   or styling done in Python or JS; class names describe meaning, not looks; nothing makes
   changing the theme hard.
5. **Ready for AWS and a full-scale app.** Cloud, database (RDS), shared cache (Redis),
   storage (S3), several copies, accounts later. Nothing that only works on one machine or one
   process, no state kept in memory that should be shared, no setting missing from
   `.env.example` or the AGENTS.md "Moving to AWS" checklist, nothing that breaks with many users.
6. **Full replacement, nothing lingering.** When a change replaces how something works, the old
   version is gone: functions, settings, templates, JS, CSS, comments, docs, tests. No old code,
   names, flags or comments survive, and there are never two ways of doing one thing.
7. **Tests.** Every test touched, and the ones around it, is up to date: none test removed
   behaviour, duplicate each other, or carry unused fixtures, helpers or setup. Every behaviour
   has a test (100% coverage doesn't mean the cases are checked). Tests are precise: one
   behaviour each, clear names, fakes through constructor arguments rather than patching.
8. **Navigation.** Every page, menu, link and redirect fits together: you can go in circles
   through the app (and back/forward in the browser) without anything breaking. Canonical URLs,
   links built with `core/navigation` and `path_for`, URL state for in-page toggles, links that
   land where search does, no dead or missing links.
9. **Clean sweep.** Nothing unprofessional, confusing, unnecessary, or a risk for future
   features. The app stays easy to build on with many more pages and features.
10. **Config, not hard-coded.** No name, word, number, list or choice that someone might want to
    change is written into code or a template. Each lives once in the right `config.py` (rule 6),
    and nothing used in several places is repeated.
11. **Reusable UI components.** Every piece of UI used in more than one place (or built to be)
    is one component in `core/templates/partials/` + `core/static/css/components/` (rule 7),
    called with plain values, and every page uses it. No copied markup, CSS or JS, and no new
    widget written where an existing component would do.
12. **Performance.** The goal is many users. No repeated work per request, missing caching or
    batching, Alpaca/SEC calls that scale with visitors, heavy work on the request path, memory
    growth, N+1 database queries, or big payloads.

Then finish the way AGENTS.md "Working rules" says: the full test suite with coverage at 100%,
a browser check of any changed script, `.env.example` and the AWS checklist for new settings,
and every temporary file deleted.
