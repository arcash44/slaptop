"""
Feature packages: how the app grows.

A feature is one page (or set of pages) of the site, or a popup over every page (overlay,
below). It has two halves with the same name, one in each tree, so backend and frontend stay
separate:

    web/backend/features/<name>/           BACKEND (Python)
        __init__.py     feature = Feature(...)          <- required
        config.py       this feature's settings          <- required (one place to edit)
        pages.py        HTML routes            (page_router)
        api.py          JSON routes, auto-prefixed /api/v1  (api_router)
        service.py      the feature's service: a <Name>Service class and its one shared
                        instance (funds = FundsService()); routes only call it. A big feature
                        adds <topic>_service.py files beside it (target_service.py). Only
                        service files use backend/sources/ (market data: sources/market.py).
                        Bigger pure logic: a named subfolder, e.g. algorithms/
        models.py       optional database tables (see core/db.py)

    web/frontend/features/<name>/          FRONTEND (HTML/CSS/JS)
        templates/<name>/   its pages (and its popup's template)
        static/             <name>.css, <name>.js, icon.svg (its home-page panel)
    (core keeps its own site-wide text in core/config.py the same way)

At startup discover_features() imports every backend feature package, and
main.py mounts its routes, templates, and static files, then calls each feature's
startup() (checks and registrations: importing a feature does nothing else). Which features
the banner, the home page and the footer show, and in what order, is core/config.py's
BANNER_FEATURES, HOME_SECTIONS, HOME_PANELS and FOOTER_FEATURES (features_named()). check_named()
stops the app at startup if one of those lists (or TICKER_LINKS) names a feature that doesn't
exist, or one without what its list needs.

A feature can draw a popup over every page (Feature(overlay=Overlay(template, shown))): while
shown(request) is true, the base layout adds its template, styles and scripts to whatever page
is open (features/alpaca_setup: its setup wizard, while there are no Alpaca keys).

Features link to each other without knowing each other: a feature's link_for(request, symbol)
gives its page for a ticker ((url, text), or None), and a page shows the other features'
links with the template helper links_for(symbol) (templating.py), in core/config.py
TICKER_LINKS order.

New feature:  python web/scripts/new_feature.py <name>     (creates both halves)
Turn one off: DISABLED_FEATURES=<name>
"""
from __future__ import annotations

import importlib
import logging
import pkgutil
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any, Callable, List, Optional, Tuple

from fastapi import APIRouter, Request

from ..settings import get_settings
from . import config as site

log = logging.getLogger(__name__)

API_PREFIX = "/api/v1"


@dataclass(frozen=True)
class Overlay:
    """A feature's popup drawn over every page while shown(request) is true (base.html). Its
    template gets the feature's config.py as `cfg`, and the feature's styles and scripts load
    with it."""
    template: str                         # e.g. "alpaca_setup/_wizard.html"
    shown: Callable[[Request], bool]      # asked on every page: keep it cheap


@dataclass
class Feature:
    key: str                              # folder name in both trees; also its URL/static name
    title: str                            # its banner tab and home-page panel title
    page_router: Optional[APIRouter] = None   # HTML pages (pages.py)
    api_router: Optional[APIRouter] = None    # JSON API (api.py), mounted under /api/v1
    description: str = ""                 # its home-page panel text
    url: str = ""                         # where its tab and panel link (default /<key>)
    styles: List[str] = field(default_factory=list)   # CSS files in its frontend static/
    scripts: List[str] = field(default_factory=list)  # JS files in its frontend static/
    accent: str = ""                      # theme token for its panel icon, e.g. "--panel-accent-funds"
    home_section: str = ""                # its template shown on the home page under the date
                                          # (core/config.py HOME_SECTIONS), e.g. "funds/_indexes.html"
    img_sources: List[str] = field(default_factory=list)   # outside image URLs its pages show
                                          # (allowed by the Content-Security-Policy, core/security.py)
    jobs: List[Callable[[], None]] = field(default_factory=list)   # precomputing run on a
                                          # schedule by `python -m server.warm` (core/jobs.py)
    startup: Optional[Callable[[], None]] = None   # run once by create_app, after discovery:
                                          # settings checks (a typo stops the app at startup)
    link_for: Optional[Callable[[Request, str], Optional[Tuple[str, str]]]] = None
                                          # its page for a ticker, for other features' pages
    overlay: Optional[Overlay] = None     # its popup over every page, while overlay.shown()
    module: str = ""                      # filled in automatically
    config: Any = None                    # filled in automatically: its config.py (templates
                                          # read it as `cfg`)
    package_dir: Optional[Path] = None    # filled in automatically (backend folder)

    @property
    def link(self) -> str:
        return self.url or f"/{self.key}"

    # ---- frontend half
    @property
    def frontend_dir(self) -> Path:
        return get_settings().features_frontend_dir / self.key

    @property
    def templates_dir(self) -> Path:
        return self.frontend_dir / "templates"

    @property
    def static_dir(self) -> Path:
        return self.frontend_dir / "static"

    @property
    def static_mount(self) -> str:
        """Path this server serves the feature's static files on."""
        return f"/static/features/{self.key}"

    def asset(self, name: str) -> str:
        """Public, versioned URL of one of its static files (follows STATIC_URL, e.g. CloudFront)."""
        from .assets import asset
        return asset(f"features/{self.key}/{name}")

    @cached_property
    def icon_svg(self) -> str:
        """Its static/icon.svg (its home-page panel), inlined so it takes the theme's colors.
        Read once: the file doesn't change while the app runs."""
        path = self.static_dir / "icon.svg"
        return path.read_text() if path.exists() else ""


def discover_features(disabled=()) -> List[Feature]:
    """Import every package in backend/features and return their Features, by key."""
    from .. import features as features_pkg

    found: List[Feature] = []
    for mod in pkgutil.iter_modules(features_pkg.__path__):
        if not mod.ispkg or mod.name in disabled or mod.name.startswith("_"):
            continue
        module = importlib.import_module(f"{features_pkg.__name__}.{mod.name}")
        feature = getattr(module, "feature", None)
        if not isinstance(feature, Feature):
            log.warning("backend/features/%s has no `feature = Feature(...)`; skipped", mod.name)
            continue
        if feature.key != mod.name:
            raise ValueError(f"Feature key {feature.key!r} must match its folder name {mod.name!r}")
        feature.module = module.__name__
        feature.package_dir = Path(module.__file__).resolve().parent
        feature.config = importlib.import_module(f"{module.__name__}.config")
        if not feature.frontend_dir.exists():
            log.warning("Feature %s has no frontend folder at %s", feature.key, feature.frontend_dir)
        found.append(feature)
    log.info("Features loaded: %s", ", ".join(f.key for f in found) or "none")
    return found


def features_named(features: List[Feature], keys: List[str]) -> List[Feature]:
    """The features a core/config.py list names (BANNER_FEATURES, HOME_SECTIONS, ...), in its
    order. A turned-off feature is left out."""
    by_key = {f.key: f for f in features}
    return [by_key[key] for key in keys if key in by_key]


# Each core/config.py list of feature keys, and what a feature in it must have (or None).
NAMED_LISTS = {"BANNER_FEATURES": None, "HOME_SECTIONS": "home_section", "HOME_PANELS": None,
               "FOOTER_FEATURES": None, "TICKER_LINKS": "link_for"}


def check_named(features: List[Feature], disabled=(), cfg=site) -> None:
    """A settings mistake stops the app (main.create_app): every key in cfg's NAMED_LISTS is a
    feature or turned off (DISABLED_FEATURES), and has what its list needs. Otherwise a typo
    would hide a tab or panel without a word, and a home section without a template would
    break the home page."""
    by_key = {f.key: f for f in features}
    for name, needs in NAMED_LISTS.items():
        for key in getattr(cfg, name):
            if key in disabled:
                continue
            if key not in by_key:
                raise ValueError(f"core/config.py {name}: {key!r} isn't a feature")
            if needs and not getattr(by_key[key], needs):
                raise ValueError(f"core/config.py {name}: feature {key!r} has no {needs}")
