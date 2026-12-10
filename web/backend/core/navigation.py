"""
Page URLs, redirects, and what a page route answers, the same way for every feature. Paths come
from route names (one place for every URL); path parameters are URL-encoded here, once.

    navigation.path(request, "stock_page", symbol="BRK.B", query={"range": "1y"})
                                               -> /stock/BRK.B?range=1y
    navigation.canonical_redirect(request, canonical)   301 if the request isn't spelled that way
    navigation.to_canonical(url)   301: the same page, spelled the canonical way
    navigation.to_result(url)      303: a search or form led here
    navigation.to_default(url)     307: a section's default page (which may change)

    Page("funds/fund.html", {...}, status=404)   what a service decides a page route shows:
    Page.go(navigation.to_canonical(url))        a template and its context, or a redirect.
                                                 The route only hands it to its render_page().

Starlette's url_path_for doesn't encode path parameters ("A B?#" would end up in the path
as is), which is why path() quotes them.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Mapping, Optional, Tuple, Union
from urllib.parse import quote, urlencode

from fastapi import Request
from fastapi.responses import RedirectResponse

Query = Union[Mapping[str, object], Iterable[Tuple[str, object]]]


def path(request: Request, route: str, query: Query = (), **params) -> str:
    """The path of route function `route`, with `query` (a mapping or (name, value) pairs)
    after it. Empty query values are left out."""
    url = request.app.url_path_for(route, **{k: quote(str(v), safe="") for k, v in params.items()})
    pairs = [(k, v) for k, v in (query.items() if isinstance(query, Mapping) else query) if v not in ("", None)]
    return str(url) + ("?" + urlencode(pairs) if pairs else "")


def current(request: Request) -> str:
    """The path and query string as requested."""
    return request.url.path + (f"?{request.url.query}" if request.url.query else "")


def canonical_redirect(request: Request, canonical: str) -> Optional[RedirectResponse]:
    """A 301 to `canonical` if the request was spelled differently, else None."""
    return to_canonical(canonical) if current(request) != canonical else None


def to_canonical(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=301)


def to_result(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def to_default(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=307)


@dataclass(frozen=True)
class Page:
    """What a page route answers, decided by a service: render `template` with `context`
    (and HTTP `status`), or send the visitor to `redirect`."""
    template: str = ""
    context: Mapping = field(default_factory=dict)
    status: int = 200
    redirect: Optional[RedirectResponse] = None

    @classmethod
    def go(cls, redirect: RedirectResponse) -> "Page":
        return cls(redirect=redirect)
