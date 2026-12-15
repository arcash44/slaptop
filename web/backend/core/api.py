"""
Core JSON API (mounted under /api/v1).

    /api/v1/search?q=...    autocomplete suggestions for the main search bar
"""
from __future__ import annotations

from fastapi import APIRouter, Query

from . import config as site
from . import search

router = APIRouter(tags=["search"])


@router.get("/search")
def api_search(q: str = Query("", max_length=site.MAX_QUERY_LENGTH)):
    return {"query": q, "results": search.suggest(q)}
