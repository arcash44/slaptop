"""
Credits HTML page.

    /credits
"""
from fastapi import APIRouter, Request

from ...templating import page_renderer
from . import config

router = APIRouter(include_in_schema=False)
render_page = page_renderer(__package__, "credits", cfg=config)


@router.get("/credits")
def credits_page(request: Request):
    sections = [("In your browser", config.BROWSER), ("On the server", config.SERVER),
                ("On AWS", config.CLOUD), ("Data", config.DATA), ("Methods", config.METHODS)]
    return render_page(request, "credits/credits.html", {"sections": sections})
