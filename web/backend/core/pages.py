"""
Core HTML pages: the landing page, plus the files every site answers at its root.

    /                 search bar in the center, feature bubbles below
    /search?q=...     resolves a search and sends you to that stock's page
    /favicon.ico      the tab icon (browsers ask for it on every site)
    /robots.txt       what search engines may crawl (core/config.py ROBOTS)

Knows nothing about specific features: bubbles come from the feature registry
(templates read the global `features` list).
"""
from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, PlainTextResponse, RedirectResponse

from ..settings import get_settings
from ..templating import render
from . import config, search

router = APIRouter(include_in_schema=False)
ROOT_FILE_CACHE = "public, max-age=86400"       # unversioned URLs: browsers re-check daily


@router.get("/")
def home(request: Request):
    return render(request, "home.html", {"page": "home", "canonical": True})


@router.get("/search")
def search_page(request: Request, q: str = ""):
    result = search.resolve(q)
    if result.found:
        return RedirectResponse(request.app.url_path_for("stock_page", symbol=quote(result.symbol, safe="")),
                                status_code=303)
    return render(request, "home.html", {"page": "home", "search": result})


@router.get("/favicon.ico")
def favicon():
    return FileResponse(get_settings().core_static_dir / "favicon.ico", media_type="image/x-icon",
                        headers={"Cache-Control": ROOT_FILE_CACHE})


@router.get("/robots.txt")
def robots():
    return PlainTextResponse(config.ROBOTS, headers={"Cache-Control": ROOT_FILE_CACHE})
