"""
Create a new feature (its page, banner tab and home-page panel): both backend and frontend
halves, and its tests (web/tests/test_<name>.py: the page and API, and the service).

    python web/scripts/new_feature.py watchlist --title "Watchlist" --description "Stocks you follow"

Then add its name to core/config.py BANNER_FEATURES and HOME_PANELS for a banner tab and a
home-page panel, and restart ./run.sh. Its page is at /watchlist either way.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent

BACKEND = {
    "__init__.py": '''"""
{title} feature.

    backend/features/{key}/    config.py   <- SETTINGS for this feature
                               service.py  {cls}Service: the feature's logic ({key} = its instance)
                               pages.py, api.py   the routes: read the request, call {key}, answer
    frontend/features/{key}/   templates/{key}/{key}.html, static/ ({key}.css, {key}.js, icon.svg)
"""
from ...core.features import Feature
from . import config
from .api import router as api_router
from .pages import router as page_router

feature = Feature(
    key="{key}",
    title=config.TITLE,
    description=config.DESCRIPTION,
    page_router=page_router,
    api_router=api_router,
    styles=["{key}.css"],
    scripts=["{key}.js"],
)
''',
    "config.py": '''"""
{title} settings: the one file to edit to change this feature.

Plain values only. ./run.sh reloads after you save.
"""

# ---------------------------------------------------------------- the feature
# Its banner tab and home-page panel (which features show: core/config.py BANNER_FEATURES, HOME_PANELS)
TITLE = "{title}"
DESCRIPTION = "{description}"

# ---------------------------------------------------------------- page text
PAGE_TITLE = "{title}"
''',
    "pages.py": '''"""
{title} HTML pages.

    /{key}
"""
from fastapi import APIRouter, Request

from ...templating import page_renderer
from . import config
from .service import {key}

router = APIRouter(include_in_schema=False)
render_page = page_renderer(__package__, "{key}", cfg=config)   # adds this feature's CSS/JS to every page


@router.get("/{key}")
def {key}_page(request: Request):
    return render_page(request, {key}.page())
''',
    "api.py": '''"""
{title} JSON API (mounted under /api/v1).

    /api/v1/{key}
"""
from fastapi import APIRouter

from .service import {key}

router = APIRouter(prefix="/{key}", tags=["{key}"])


@router.get("")
def api_overview():
    return {key}.overview()
''',
    "service.py": '''"""
{title} logic. Only service files use outside data: market data through
backend/sources/market.py, other outside services through their client in backend/sources/.

Raise errors from core/errors.py (NotFound, Unavailable, UpstreamError): the app turns
them into the right HTTP status, JSON for the API and a friendly page for browsers.
"""
from __future__ import annotations

from ...core.navigation import Page
from . import config


class {cls}Service:
    """What the {title} pages show. Takes what it depends on (sources, other features'
    services, config) as arguments with the real ones as defaults, so tests can pass fakes."""

    def __init__(self, cfg=config):
        self.cfg = cfg

    def overview(self) -> dict:
        return {{"message": f"{{self.cfg.PAGE_TITLE}} is ready to build."}}

    def page(self) -> Page:
        """/{key}: the template and what it shows."""
        return Page("{key}/{key}.html", {{"data": self.overview()}})


{key} = {cls}Service()
''',
}

FRONTEND = {
    "templates/{key}/{key}.html": '''{{% extends "base.html" %}}

{{% block title %}}{{{{ cfg.PAGE_TITLE }}}} · {{{{ site.APP_NAME }}}}{{% endblock %}}

{{% block content %}}
<section class="{key}">
  <h1 class="{key}__title">{{{{ cfg.PAGE_TITLE }}}}</h1>
  <p class="muted">{{{{ data.message }}}}</p>
</section>
{{% endblock %}}
''',
    "static/{key}.css": '''/* {title} feature styles. Loaded only on this feature's pages.
   Use theme variables (var(--...)) only, never raw colors. */

.{key}__title {{ font-size: var(--text-xl); }}
''',
    "static/{key}.js": '''// {title} feature script. Loaded only on this feature's pages.
(function () {{
}})();
''',
    "static/icon.svg": '''<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" xmlns="http://www.w3.org/2000/svg"><circle cx="12" cy="12" r="8"/></svg>
''',
}


TESTS = {
    "test_{key}.py": '''"""
{title}: its page and API, and its service.
"""
from backend.features.{key} import config
from backend.features.{key}.service import {cls}Service
from fakes import copy_config


def test_page_and_api(client):
    page = client.get("/{key}")
    assert page.status_code == 200 and "is ready to build." in page.text
    assert client.get("/api/v1/{key}").json()["message"].endswith("is ready to build.")


def test_overview_follows_config():
    service = {cls}Service(cfg=copy_config(config, PAGE_TITLE="Renamed"))
    assert service.overview() == {{"message": "Renamed is ready to build."}}
''',
}


def main(argv=None, web: Path = WEB) -> list:
    """Create both halves of a feature and its tests; returns the files written."""
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("key", help="folder/URL name: lowercase letters, digits, underscores")
    p.add_argument("--title", help="banner tab and home-panel title (default: from key)")
    p.add_argument("--description", default="", help="home-panel text")
    a = p.parse_args(argv)

    if not re.fullmatch(r"[a-z][a-z0-9_]*", a.key):
        sys.exit("Feature name must be lowercase letters/digits/underscores, starting with a letter.")
    values = {"key": a.key, "title": a.title or a.key.replace("_", " ").title(),
              "cls": a.key.title().replace("_", ""), "description": a.description}

    backend = web / "backend" / "features" / a.key
    frontend = web / "frontend" / "features" / a.key
    tests = web / "tests"
    if backend.exists() or frontend.exists() or (tests / f"test_{a.key}.py").exists():
        sys.exit(f"Feature {a.key!r} already exists.")

    written = []
    for root, files in ((backend, BACKEND), (frontend, FRONTEND), (tests, TESTS)):
        for rel, template in files.items():
            path = root / rel.format(**values)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(template.format(**values))
            written.append(path)
            print("created", path.relative_to(web.parent))
    print(f"\nDone. Add {a.key!r} to BANNER_FEATURES and HOME_PANELS in web/backend/core/config.py "
          f"to show it in the banner and on the home page, then restart ./run.sh and open "
          f"http://localhost:8000/{a.key}")
    return written


if __name__ == "__main__":
    main()
