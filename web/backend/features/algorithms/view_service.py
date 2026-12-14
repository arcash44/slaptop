"""
What the algorithms pages and column guides show: their URLs, and the Page each route answers
(a template and its context, or a redirect). Built from the feature's other services; each
route calls one method here and renders what it returns.
"""
from __future__ import annotations

from typing import Callable, Dict, List, Mapping, Optional, Tuple, Union

from fastapi import Request

from ...core import navigation
from ...core.errors import InvalidParam, NotFound, unknown_symbol_message
from ...core.navigation import Page
from ...core.search import clean_query, looks_like_ticker
from ..funds.service import FundsService, funds
from . import config
from .algorithms import Algorithm
from .catalog_service import CatalogService, catalog
from .run import Run
from .target_service import Target, TargetService, targets

PageUrl = Callable[[Optional[Mapping[str, str]], Mapping[str, float]], str]   # url(on, params)


class ViewService:
    """URLs and template contexts for the results page and the column guides."""

    def __init__(self, catalog: CatalogService = catalog, targets: TargetService = targets,
                 funds: FundsService = funds, cfg=config):
        self.catalog, self.targets, self.funds, self.cfg = catalog, targets, funds, cfg

    # ---------------------------------------------------------------- URLs
    def page_url(self, request: Request, algo: Algorithm, on: Optional[Mapping[str, str]] = None,
                 params: Optional[Mapping[str, float]] = None) -> str:
        """The canonical results page: what it runs on, then the params not at their default."""
        return navigation.path(request, "algorithm_page", self._query(algo, on, params), algo_key=algo.key)

    def api_url(self, request: Request, run: Run) -> str:
        """The API URL the page fetches its results from (every param spelled out)."""
        query = [*run.target.query.items(), *((k, f"{v:g}") for k, v in run.params)]
        return navigation.path(request, "api_run", query, algo_key=run.algo_key)

    def guide_url(self, request: Request, algo: Algorithm, column: Optional[str],
                  on: Optional[Mapping[str, str]], params: Mapping[str, float]) -> str:
        """A column's guide (None: the list of guides), keeping what the results ran on and with."""
        query = self._query(algo, on, params)
        if column is None:
            return navigation.path(request, "column_guides_page", query, algo_key=algo.key)
        return navigation.path(request, "column_guide_page", query, algo_key=algo.key, column=column)

    def link(self, request: Request, symbol: str) -> Optional[Tuple[str, str]]:
        """Other pages' link to the default algorithm on a ticker (Feature.link_for): its canonical
        page straight away, no redirect. None if it can't run there (unknown, or a fund with no
        holdings source)."""
        target = self.targets.find(symbol)
        if target is None or not target.available:
            return None
        algo = self.catalog.get(self.cfg.DEFAULT_ALGORITHM)
        return self.page_url(request, algo, target.query), self.cfg.LINK_TEXT.format(symbol=target.symbol)

    def _query(self, algo: Algorithm, on: Optional[Mapping[str, str]],
               params: Optional[Mapping[str, float]]) -> list:
        params = params or {}
        changed = [(p.name, f"{params[p.name]:g}") for p in algo.params
                   if p.name in params and params[p.name] != self.catalog.param_default(algo, p)]
        return [*(on or {}).items(), *changed]

    # ---------------------------------------------------------------- what was asked for
    def target_in(self, fund: str, stock: str) -> Optional[Target]:
        """The ticker asked for (TargetService.asked), as the kind it really is; None if unknown."""
        symbol, _ = self.targets.asked(fund, stock)
        return self.targets.find(symbol) if looks_like_ticker(symbol) else None

    def typed(self, fund: str, stock: str) -> Optional[Dict[str, str]]:
        """What was typed, as URL query values, if it could be a ticker (a redirect keeps it)."""
        symbol, kind = self.targets.asked(fund, stock)
        return {kind: symbol.strip().upper()} if looks_like_ticker(symbol) else None

    def _asked(self, request: Request, algo: Algorithm, fund: str, stock: str, url: PageUrl,
               unknown: Callable[[str, str, Dict[str, float]], Page],
               ) -> Union[Page, Tuple[Optional[Target], Dict[str, float]]]:
        """
        What an algorithms page's query asks for, read one way for every page: (the target, None
        if nothing was asked for; the params). Or the Page to answer instead: params that aren't
        choices are dropped (303), an unknown ticker gets the page's own `unknown(symbol, kind,
        params)`, and any other spelling is made canonical (301). `url(on, params)` is the
        page's URL for a target's query and params.
        """
        target = self.target_in(fund, stock)
        try:
            params = self.catalog.read_params(algo, request.query_params)
        except InvalidParam:                               # not one of the buttons: drop the params
            return Page.go(navigation.to_result(url(target.query if target else self.typed(fund, stock), {})))
        symbol, kind = self.targets.asked(fund, stock)
        if symbol and target is None:
            return unknown(symbol, kind, params)
        redirect = navigation.canonical_redirect(request, url(target.query if target else None, params))
        return Page.go(redirect) if redirect else (target, params)

    # ---------------------------------------------------------------- the pages
    def home_page(self, request: Request, fund: str, stock: str) -> Page:
        """/algorithms[?fund=|?stock=]: the default algorithm, on what was asked for."""
        target = self.target_in(fund, stock)
        algo = self.catalog.get(self.cfg.DEFAULT_ALGORITHM)
        query = target.query if target else self.typed(fund, stock)
        return Page.go(navigation.to_default(self.page_url(request, algo, query)))

    def algorithm_page(self, request: Request, algo_key: str, fund: str, stock: str) -> Page:
        """
        /algorithms/<algo>[?fund=|?stock=][&<param>=]: the results page. Nothing chosen: the
        landing page, running DEFAULT_FUND. An unknown ticker: a message (404), never quietly
        another fund. Params that aren't choices are dropped; spellings made canonical (_asked).
        """
        algo = self.catalog.get(algo_key)

        def unknown(symbol: str, kind: str, params: Dict[str, float]) -> Page:
            return self._results(request, algo, None, params, query=symbol,
                                 message=unknown_symbol_message(symbol, kind), status=404)

        asked = self._asked(request, algo, fund, stock,
                            lambda on, params: self.page_url(request, algo, on, params), unknown)
        if isinstance(asked, Page):
            return asked
        target, params = asked
        if target:
            return self._results(request, algo, target, params)
        default = self.targets.default()                   # the page just opened
        return self._results(request, algo, default, params, landing=True,
                             message="" if default else self.cfg.NO_DEFAULT_MESSAGE)

    def search_page(self, request: Request, algo_key: str, q: str) -> Page:
        """/algorithms/<algo>/search?q=: the algorithm on the fund or stock that best matches
        (the "Run on" search box), else a message (404 for no match)."""
        algo = self.catalog.get(algo_key)
        query = clean_query(q)
        target = self.targets.search(query)
        if target:
            return Page.go(navigation.to_result(self.page_url(request, algo, target.query)))
        message = self.cfg.SEARCH_NO_MATCH_MESSAGE.format(query=query) if query else self.cfg.SEARCH_EMPTY_MESSAGE
        return self._results(request, algo, None, self.catalog.read_params(algo, {}), query=query,
                             message=message, status=404 if query else 200)

    def guides_page(self, request: Request, algo_key: str, column: Optional[str], fund: str, stock: str) -> Page:
        """/algorithms/<algo>/info[/<column>]: the list of column guides (column None), or one
        column's guide, read like the results page (_asked). A guide needs no target, so an
        unknown ticker is left out (301). Raises NotFound (no such guide)."""
        algo = self.catalog.get(algo_key)

        def url(on: Optional[Mapping[str, str]], params: Mapping[str, float]) -> str:
            return self.guide_url(request, algo, column, on, params)

        def unknown(symbol: str, kind: str, params: Dict[str, float]) -> Page:
            return Page.go(navigation.to_canonical(url(None, params)))

        asked = self._asked(request, algo, fund, stock, url, unknown=unknown)
        if isinstance(asked, Page):
            return asked
        target, params = asked
        if column is None:
            return Page("algorithms/guides/index.html", self.guide_list(request, algo, target, params))
        return Page(f"algorithms/guides/{algo.key}/{column}.html",
                    self.guide_page(request, algo, column, target, params))

    def _results(self, request: Request, algo: Algorithm, target: Optional[Target],
                 params: Mapping[str, float], status: int = 200, **context) -> Page:
        return Page("algorithms/page.html", self.results_page(request, algo, target, params, **context),
                    status=status)

    # ---------------------------------------------------------------- page contexts
    def results_page(self, request: Request, algo: Algorithm, target: Optional[Target],
                     params: Mapping[str, float], *, query: str = "", message: str = "",
                     landing: bool = False) -> dict:
        """
        algorithms/page.html's context. `landing`: the page just opened, running on DEFAULT_FUND
        with the Search tab shown; not canonical, since ?fund=<DEFAULT_FUND> is.
        """
        on = target.query if target else None

        def link(other: Optional[Mapping[str, str]] = None, changes: Optional[Mapping[str, float]] = None) -> str:
            """This page with another target and/or other params (None keeps the current target)."""
            return self.page_url(request, algo, on if other is None else other, {**params, **(changes or {})})

        return {
            "algo": algo,
            "target": target,
            "params": params,
            "param_choices": self.catalog.param_choices(algo),
            "api_url": self.api_url(request, Run.of(algo, target, params)) if target else "",
            "chart_range": self.catalog.setting(algo, "CHART_RANGE"),
            "run_on": self.run_on_tabs(target, landing),
            "stand_in": self.stand_in(target),
            "supported": self.funds.supported_examples(),
            "query": query,
            "message": message,
            "canonical": bool(target) and not message and not landing,
            "link": link,
            "algo_url": lambda other: self.page_url(request, other, on),
            "guide_url": lambda column=None: self.guide_url(request, algo, column, on, params),
            "guide_columns": {column for column, _, _ in self.cfg.COLUMN_GUIDES[algo.key]},
        }

    def guide_list(self, request: Request, algo: Algorithm, target: Optional[Target],
                   params: Mapping[str, float]) -> dict:
        """algorithms/guides/index.html's context (canonical: guides_page redirects any other spelling)."""
        on = target.query if target else None
        return {
            "algo": algo,
            "guides": self._guides(algo),
            "params": params,
            "texts": algo.module.TEXTS,
            "guide_url": lambda column=None: self.guide_url(request, algo, column, on, params),
            "back_url": self.page_url(request, algo, on, params),
            "canonical": True,
        }

    def guide_page(self, request: Request, algo: Algorithm, column: str, target: Optional[Target],
                   params: Mapping[str, float]) -> dict:
        """One column guide's context (guides/<algo>/<column>.html). Raises NotFound."""
        context = self.guide_list(request, algo, target, params)
        guides = context["guides"]
        at = next((i for i, g in enumerate(guides) if g["column"] == column), None)
        if at is None:
            raise NotFound("No such column guide.")
        return {**context, "guide": guides[at],
                "previous": guides[at - 1] if at > 0 else None,
                "next": guides[at + 1] if at + 1 < len(guides) else None}

    def _guides(self, algo: Algorithm) -> List[dict]:
        """The algorithm's column guides, in table order (every algorithm has them: catalog.check)."""
        return [{"column": c, "title": t, "summary": s} for c, t, s in self.cfg.COLUMN_GUIDES[algo.key]]

    # ---------------------------------------------------------------- pieces of the results page
    def run_on_tabs(self, target: Optional[Target], landing: bool) -> List[dict]:
        """
        The "Run on" tabs (algorithms/_run_on.html): one per fund group in config.SCAN_FUNDS, and
        the search for a stock or any other fund at config.SEARCH_TAB_POSITION. The tab holding the
        current choice is selected and its hint names the choice; a stock, a fund that isn't a
        button, or nothing chosen (a failed search) selects the search. So does `landing`: the
        default fund's button is still marked.
        """
        fund = target.symbol if target and target.kind == "fund" else None
        tabs = []
        for group in self.fund_buttons():
            pick = next((f for f in group["funds"] if f["symbol"] == fund), None)
            tabs.append({"kind": "funds", "label": group["group"], "funds": group["funds"],
                         "selected": bool(pick) and not landing, "current": pick and pick["symbol"],
                         "hint": pick["label"] if pick else f"{len(group['funds'])} to choose from"})
        searched = not any(t["selected"] for t in tabs)
        chosen = target if searched and not landing else None
        tabs.insert(self.cfg.SEARCH_TAB_POSITION, {
            "kind": "search", "label": self.cfg.SEARCH_TAB, "selected": searched, "chosen": chosen,
            "hint": chosen.symbol if chosen else self.cfg.SEARCH_TAB_HINT})
        return tabs

    def fund_buttons(self) -> List[dict]:
        """The fund buttons from config.SCAN_FUNDS, grouped: [{"group", "funds": [...]}], in
        order, each labeled as the Funds feature labels it. Funds not in the symbol list are skipped."""
        groups = []
        for group, symbols in self.cfg.SCAN_FUNDS.items():
            found = [f for f in map(self.funds.resolve, symbols) if f]
            groups.append({"group": group, "funds": [
                {"symbol": f.symbol, "label": f.label, "name": f.name,
                 "stands_in_for": list(self.funds.stands_in_for(f.symbol))} for f in found]})
        return [g for g in groups if g["funds"]]

    def stand_in(self, target: Optional[Target]) -> Optional[dict]:
        """For a popular fund we can't get holdings for (e.g. QQQ), the fund to run instead:
        {"symbol", "label"}."""
        alt = self.funds.stand_in(target.symbol) if target and target.kind == "fund" else None
        return {"symbol": alt.symbol, "label": alt.label} if alt else None


views = ViewService()
