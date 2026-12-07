"""
Algorithms HTML pages. One route serves every algorithm (algorithms/ALGORITHMS).

    /algorithms?fund=SPY                      -> the default algorithm (config.py) on that fund
    /algorithms/<algo>?fund=SPY[&<param>=]    an algorithm over a fund's companies; params are
                                              its page-adjustable settings (fibonacci: ratio)
    /algorithms/<algo>?stock=AAPL[&<param>=]  the same algorithm on one company
    /algorithms/<algo>/search?q=...           the "run on" search: any fund or stock, by ticker
                                              or name -> that algorithm on it

The page loads instantly with a spinner; static/<layout>.js fetches the results from the API.
URLs are canonical (?fund=dia -> ?fund=DIA, ?stock=SPY -> ?fund=SPY, ?fund=AAPL -> ?stock=AAPL,
a default param is left out, one that isn't a choice dropped); an unknown ticker or a search
with no match shows a message (404) instead of quietly showing another fund. Typed text only
goes into a redirect if it could be a ticker, and always URL-encoded.

Other pages link here with algorithms_url(fund=...) / algorithms_url(stock=...), a template
helper giving the canonical URL straight away (no redirect).
"""
from __future__ import annotations

from typing import List, Mapping, Optional
from urllib.parse import quote, urlencode

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse

from ...core.errors import InvalidParam
from ...core.features import API_PREFIX
from ...core.search import clean_query, looks_like_ticker
from ...templating import add_global, page_renderer
from ..funds import service as funds
from . import config, service
from .algorithms import Algorithm

router = APIRouter(include_in_schema=False)
render_page = page_renderer(__package__, "algorithms", cfg=config,
                            algorithms=service.list_algorithms())

Target = Mapping[str, str]          # what a run is on, as URL query values: {"fund": X} or {"stock": X}


def _query(target: Optional[Target], params: Mapping[str, float]) -> str:
    pairs = list((target or {}).items()) + [(name, f"{value:g}") for name, value in params.items()]
    return "?" + urlencode(pairs) if pairs else ""


def page_url(algo: Algorithm, target: Optional[Target] = None,
             params: Optional[Mapping[str, float]] = None) -> str:
    """The canonical page URL: params at their default are left out."""
    params = params or {}
    changed = {p.name: params[p.name] for p in algo.params
               if p.name in params and params[p.name] != service.param_default(algo, p)}
    return f"/algorithms/{quote(algo.key)}" + _query(target, changed)


def api_url(algo: Algorithm, target: Target, params: Mapping[str, float]) -> str:
    """The API URL the page fetches its results from (every param spelled out)."""
    return f"{API_PREFIX}/algorithms/{quote(algo.key)}" + _query(target, params)


def algorithms_url(fund: str = "", stock: str = "") -> str:
    """Template helper: the default algorithm's canonical page on a fund or stock (already
    canonical tickers, e.g. from a page that just showed them)."""
    algo = service.get_algorithm(config.DEFAULT_ALGORITHM)
    return page_url(algo, {"fund": fund} if fund else {"stock": stock} if stock else None)


add_global("algorithms_url", algorithms_url)


def _target(fund: str, stock: str) -> Optional[Target]:
    """The canonical target for ?fund= / ?stock=, whichever kind the ticker really is, or None."""
    symbol = fund or stock
    return service.target_for(symbol) if symbol and looks_like_ticker(symbol) else None


def _as_typed(fund: str, stock: str) -> Optional[Target]:
    """What was asked for, if it could be a ticker (for a redirect that keeps it)."""
    typed = fund or stock
    if not looks_like_ticker(typed):
        return None
    return {"fund" if fund else "stock": typed.strip().upper()}


@router.get("/algorithms")
def algorithms_home(fund: str = "", stock: str = ""):
    algo = service.get_algorithm(config.DEFAULT_ALGORITHM)
    return RedirectResponse(page_url(algo, _target(fund, stock) or _as_typed(fund, stock)), status_code=307)


@router.get("/algorithms/{algo_key}/search")
def algorithm_search(request: Request, algo_key: str, q: str = ""):
    algo = service.get_algorithm(algo_key)
    query = clean_query(q)
    target = service.resolve_target(query)
    if target:
        return RedirectResponse(page_url(algo, target), status_code=303)
    return _page(request, algo, None, service.read_params(algo, {}), query=query,
                 message=f'No fund or stock matched "{query}".' if query else "Type a fund or a stock.")


@router.get("/algorithms/{algo_key}")
def algorithm_page(request: Request, algo_key: str, fund: str = "", stock: str = ""):
    algo = service.get_algorithm(algo_key)
    target = _target(fund, stock)
    try:
        params = service.read_params(algo, request.query_params)
    except InvalidParam:                                   # not one of the buttons: drop the params
        return RedirectResponse(page_url(algo, target or _as_typed(fund, stock)), status_code=303)
    if not (fund or stock):
        default = service.resolve_fund(config.DEFAULT_FUND)
        if default is None:                                # symbol list not loaded yet, or a bad setting
            return _page(request, algo, None, params, query="",
                         message="Pick a fund or search for a stock to run this on.")
        return _page(request, algo, {"fund": default.symbol}, params)
    if target is None:
        typed = (fund or stock).strip().upper()
        return _page(request, algo, None, params, query=fund or stock,
                     message=f"{typed} isn't a {'stock' if stock else 'fund'} we recognize.")
    canonical = page_url(algo, target, params)            # uppercase, right kind, defaults left out
    current = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    if canonical != current:
        return RedirectResponse(canonical, status_code=301)
    return _page(request, algo, target, params)


def run_on_tabs(fund, stock) -> List[dict]:
    """
    The "Run on" tabs (algorithms/_run_on.html): one per fund group in config.SCAN_FUNDS, then
    the search for a stock or any other fund. The tab holding the current choice is selected
    and its hint names the choice; a stock, a fund that isn't a button, or nothing chosen yet
    (a failed search) selects the search tab.
    """
    groups = service.scan_funds()
    holder = next((i for i, g in enumerate(groups)
                   if fund and any(f["symbol"] == fund.symbol for f in g["funds"])), len(groups))
    tabs = []
    for i, g in enumerate(groups):
        pick = next((f for f in g["funds"] if f["symbol"] == fund.symbol), None) if i == holder else None
        tabs.append({"kind": "funds", "label": g["group"], "funds": g["funds"], "selected": i == holder,
                     "current": pick and pick["symbol"],
                     "hint": pick["label"] if pick else f"{len(g['funds'])} to choose from"})
    searched = holder == len(groups)
    chosen = (stock or (fund and {"symbol": fund.symbol, "name": fund.name})) if searched else None
    tabs.append({"kind": "search", "label": config.STOCKS_TAB, "selected": searched, "chosen": chosen,
                 "hint": chosen["symbol"] if chosen else config.STOCKS_TAB_HINT})
    return tabs


def _page(request: Request, algo: Algorithm, target: Optional[Target], params: Mapping[str, float],
          query: str = "", message: str = "", status_code: Optional[int] = None):
    fund = service.resolve_fund(target["fund"]) if target and "fund" in target else None
    stock = service.resolve_stock(target["stock"]) if target and "stock" in target else None
    return render_page(request, "algorithms/page.html", {
        "algo": algo,
        "fund": fund,
        "stock": stock,
        "available": bool(stock) or service.has_holdings(fund),
        "supported": funds.supported_examples(),
        "params": params,
        "param_choices": service.param_choices(algo),
        "api_url": api_url(algo, target, params) if target else "",
        "chart_range": service.setting(algo, "CHART_RANGE"),
        "run_on": run_on_tabs(fund, stock),
        "stand_in": service.stand_in(fund.symbol) if fund else None,
        "query": query,
        "message": message,
        "here": _query(target, {}),            # ?fund=X / ?stock=X: keeps the target across algorithms
        "canonical": bool(target) and not message,
        # canonical links for the fund and param buttons: link({"fund": X}, {param: value});
        # target None keeps the current fund or stock
        "link": lambda t=None, changes=None: page_url(algo, target if t is None else t,
                                                      {**params, **(changes or {})}),
    }, status_code=status_code or (404 if query else 200))
