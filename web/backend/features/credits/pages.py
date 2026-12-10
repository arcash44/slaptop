"""
Credits HTML page.

    /credits
"""
from fastapi import APIRouter, Request

from ...core.navigation import Page
from ...templating import page_renderer
from . import config

router = APIRouter(include_in_schema=False)
render_page = page_renderer(__package__, "credits", cfg=config)


@router.get("/credits")
def credits_page(request: Request):
    return render_page(request, Page("credits/credits.html"))
