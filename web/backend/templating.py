"""
The bridge from backend to frontend: finds templates in web/frontend and renders them.

- Core templates: web/frontend/core/templates (base layout, home, partials).
- Feature templates: web/frontend/features/<name>/templates, added at startup.
- render() draws a template. Feature pages use page_renderer(): its render_page() takes the
  Page a service decided on (core/navigation.py) and fills in the feature (so the base layout
  loads its CSS/JS) and shared context, or follows the Page's redirect.
- configure() (called by main.create_app) reads the settings, late, like the rest of the
  backend, so tests and reconfiguration see the current environment.

In every template:
    filters      money, signed, compact, percent
    asset(path)  versioned static URL (core/assets.py), e.g. asset("js/search.js")
    path_for(route_name, query=(), **params)
                 a page's path from its route function's name (core/navigation.path), e.g.
                 path_for("stock_page", symbol="AAPL") -> /stock/AAPL, so URLs live in one place
    path_prefix(route_name)
                 the start of a route ending in a parameter: path_prefix("stock_page") -> /stock/
    api(path)    an API URL: api("/search") -> /api/v1/search
    fill(text, **values)
                 a config text with its {name}s filled in, every value escaped unless it's markup
                 the template built: fill(cfg.ABOUT_TEXTS.stock, symbol=bold_symbol) (scripts:
                 format.fill)
    links_for(symbol)
                 the other features' pages for a ticker (Feature.link_for): [(url, text), ...]
    overlays()   the features whose popup (Feature.overlay) is shown over this page (base.html)
    asset_features(feature, shown_overlays)
                 the features whose own CSS and JS this page loads (base.html)
    feature_named(key)
                 another feature, or None when it's turned off: link to it by its own link and
                 title without naming its words, e.g. {% set credits = feature_named("credits") %}
    site (core/config.py: site.APP_NAME, ...), theme, features,
    banner, home_sections, home_panels, footer, ticker_links
                 (the features each core/config.py list names, in its order)
"""
from __future__ import annotations

import importlib
from typing import List, Optional, Tuple

from fastapi import Request
from fastapi.templating import Jinja2Templates
from jinja2 import pass_context
from markupsafe import Markup, escape

from .core import config as site
from .core import navigation
from .core.assets import asset
from .core.features import API_PREFIX, Feature, features_named
from .core.navigation import Page
from .settings import FRONTEND_DIR, get_settings

# The core templates folder is a fixed path in the repo, not a setting: like every other module,
# templating reads settings late (configure(), called by main.create_app), never at import.
templates = Jinja2Templates(directory=[str(FRONTEND_DIR / "core" / "templates")])
_PARAM_MARK = "__slaptop_param__"       # stands in for a path parameter in path_prefix()


def add_template_dir(path) -> None:
    """Make a feature's frontend templates available to render()."""
    if path.exists() and str(path) not in templates.env.loader.searchpath:
        templates.env.loader.searchpath.append(str(path))


def render(request: Request, template: str, context: Optional[dict] = None,
           feature=None, status_code: int = 200):
    ctx = {"feature": feature, **(context or {})}
    return templates.TemplateResponse(request, template, ctx, status_code=status_code)


def page_renderer(package: str, page: str, **shared):
    """
    What one feature's page routes answer with. In a feature's pages.py:

        render_page = page_renderer(__package__, "funds")
        return render_page(request, views.fund_page(request, symbol))     # a navigation.Page

    Every page then gets its Feature (CSS/JS), body data-page="<page>", the feature's config.py
    as `cfg`, and `shared`.
    """
    def render_page(request: Request, result: Page):
        if result.redirect is not None:
            return result.redirect
        feature = importlib.import_module(package).feature   # looked up late: no circular import
        return render(request, result.template,
                      {"page": page, "cfg": feature.config, **shared, **result.context},
                      feature=feature, status_code=result.status)
    return render_page


# ---------------------------------------------------------------- formatting filters
def money(x: Optional[float]) -> str:
    return "—" if x is None else f"${x:,.2f}"


def signed(x: Optional[float], suffix: str = "") -> str:
    return "—" if x is None else f"{x:+,.2f}{suffix}"


def compact(x: Optional[float]) -> str:
    """1234567 -> 1.23M"""
    if x is None:
        return "—"
    for unit, size in (("T", 1e12), ("B", 1e9), ("M", 1e6), ("K", 1e3)):
        if abs(x) >= size:
            return f"{x / size:.2f}{unit}"
    return f"{x:,.0f}"


def percent(x: Optional[float], digits: int = 2) -> str:
    return "—" if x is None else f"{x:.{digits}f}%"


# ---------------------------------------------------------------- template helpers
def feature_named(key: str) -> Optional[Feature]:
    """The feature with this key, or None when it's turned off (DISABLED_FEATURES)."""
    return next((f for f in templates.env.globals["features"] if f.key == key), None)


def fill(text: str, **values) -> Markup:
    """A config text with its {name}s filled in. The text and every plain value are escaped;
    markup the template built ({% set x %}<strong>..</strong>{% endset %}) is kept."""
    return escape(text).format(**values)


@pass_context
def overlays(context) -> List[Feature]:
    """The features whose popup (Feature.overlay) shows over this page, for this request."""
    return [f for f in templates.env.globals["features"]
            if f.overlay and f.overlay.shown(context["request"])]


def asset_features(feature: Optional[Feature], shown_overlays: List[Feature]) -> List[Feature]:
    """The features whose own CSS and JS (Feature.styles, Feature.scripts) this page loads: the
    current page's feature, if any, then each feature whose popup shows over it. A feature with
    both a page and a popup is listed once, so its files load once."""
    current = [feature] if feature else []
    return current + [f for f in shown_overlays if f is not feature]


@pass_context
def path_for(context, name: str, query=(), **params) -> str:
    """The path of the route function `name` (raises if that feature is turned off)."""
    return navigation.path(context["request"], name, query, **params)


@pass_context
def path_prefix(context, name: str, param: str = "symbol") -> str:
    """The fixed start of a route whose path ends in a parameter, for scripts that add it:
    path_prefix("stock_page") -> /stock/   (asks the router, so it works however routes nest)"""
    return str(context["request"].app.url_path_for(name, **{param: _PARAM_MARK})).split(_PARAM_MARK, 1)[0]


def api(path: str) -> str:
    return API_PREFIX + path


@pass_context
def links_for(context, symbol: str) -> List[Tuple[str, str]]:
    """Every other feature's page for this ticker (Feature.link_for), as (url, text), in
    core/config.py TICKER_LINKS order."""
    current = context.get("feature")
    links = (f.link_for(context["request"], symbol) for f in templates.env.globals["ticker_links"]
             if f is not current)
    return [link for link in links if link]


def configure(features) -> None:
    """Read the settings and the feature list into the template globals (main.create_app)."""
    templates.env.globals.update(theme=get_settings().theme, features=features,
                                 banner=features_named(features, site.BANNER_FEATURES),
                                 home_sections=features_named(features, site.HOME_SECTIONS),
                                 home_panels=features_named(features, site.HOME_PANELS),
                                 footer=features_named(features, site.FOOTER_FEATURES),
                                 ticker_links=features_named(features, site.TICKER_LINKS))


templates.env.filters.update(money=money, signed=signed, compact=compact, percent=percent)
templates.env.globals.update(asset=asset, path_for=path_for, path_prefix=path_prefix, api=api,
                             links_for=links_for, feature_named=feature_named, fill=fill,
                             overlays=overlays, asset_features=asset_features,
                             site=site, theme="default", features=[], banner=[], home_sections=[],
                             home_panels=[], footer=[], ticker_links=[])
