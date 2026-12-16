"""
Core HTML pages: the landing page, plus the files every site answers at its root.

    /                 a greeting and today's date (the visitor's own clock), the features'
                      home sections, then a stack of feature panels (the search bar is in the
                      banner on every page)
    /search?q=...     resolves a search and sends you to that stock's page (no match: the
                      landing page with suggestions, 404)
    /favicon.ico      the tab icon (browsers ask for it on every site)
    /robots.txt       what search engines may crawl (core/config.py ROBOTS)

Knows nothing about specific features: the home page's sections and panels and the banner's
links are the features core/config.py HOME_SECTIONS, HOME_PANELS and BANNER_FEATURES name
(templates read the globals `home_sections`, `home_panels` and `banner`).
"""
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, PlainTextResponse

from ..settings import get_settings
from ..templating import render
from . import config, navigation, search

router = APIRouter(include_in_schema=False)
ROOT_FILE_CACHE = "public, max-age=86400"       # unversioned URLs: browsers re-check daily


@router.get("/")
def home(request: Request):
    return render(request, "home.html", {"page": "home", "canonical": True})


@router.get("/search")
def search_page(request: Request, q: str = ""):
    return search_or_home(request, q)


def search_or_home(request: Request, text: str):
    """A submitted search: the matching stock's page, else the landing page with suggestions
    (404 when something was typed). Also what /stock/<text that isn't a ticker> shows."""
    result = search.resolve(text)
    if result.found:
        return navigation.to_result(navigation.path(request, "stock_page", symbol=result.symbol))
    return render(request, "home.html", {"page": "home", "search": result},
                  status_code=404 if result.query else 200)


@router.get("/favicon.ico")
def favicon():
    return FileResponse(get_settings().core_static_dir / "favicon.ico", media_type="image/x-icon",
                        headers={"Cache-Control": ROOT_FILE_CACHE})


@router.get("/robots.txt")
def robots():
    return PlainTextResponse(config.ROBOTS, headers={"Cache-Control": ROOT_FILE_CACHE})
