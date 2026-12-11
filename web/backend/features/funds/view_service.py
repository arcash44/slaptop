"""
What the funds pages show: their URLs (one per fund), redirects, and the context of the one page
template (templates/funds/page.html). Fund data comes from `funds` (service.py).

One URL per fund: a fund on the toggle bar (config.FUNDS) is /funds?fund=<F>, any other fund
/funds/<F>; every other spelling redirects there. A fund with no holdings source shows why, with
a link to its stand-in, and no holdings panel (so no API request is made).
"""
from __future__ import annotations

from typing import List, Optional, Tuple

from fastapi import Request

from ...core import navigation
from ...core.errors import unknown_symbol_message
from ...core.navigation import Page
from ...core.search import clean_query, looks_like_ticker
from . import config
from .service import Fund, FundsService, funds

TEMPLATE = "funds/page.html"


class FundViewService:
    """The funds pages: /funds?fund=, /funds/<FUND>, /funds/search, and other pages' links."""

    def __init__(self, funds: FundsService = funds, cfg=config):
        self.funds, self.cfg = funds, cfg

    def page_url(self, request: Request, fund: Fund) -> str:
        """The fund's one page: the toggle page with it selected, or its own page."""
        if fund.symbol in self.cfg.FUNDS:
            return navigation.path(request, "funds_page", query={"fund": fund.symbol})
        return navigation.path(request, "fund_page", symbol=fund.symbol)

    def link(self, request: Request, symbol: str) -> Optional[Tuple[str, str]]:
        """Other pages' link to a fund's holdings (Feature.link_for); None if it isn't a fund."""
        fund = self.funds.resolve(symbol)
        if fund is None:
            return None
        return self.page_url(request, fund), self.cfg.LINK_TEXT.format(symbol=fund.symbol)

    # ---------------------------------------------------------------- the pages
    def funds_page(self, request: Request, fund: str) -> Page:
        """/funds?fund=: the toggle bar with that fund selected (none: DEFAULT_FUND). A fund off
        the bar goes to its own page; a misspelled one to the canonical spelling."""
        if not fund:
            return self._page(request, self.funds.default_fund())
        found = self.funds.resolve(fund) if looks_like_ticker(fund) else None
        if found is None:
            return self._unknown_fund(request, fund)
        if found.symbol not in self.cfg.FUNDS:
            return Page.go(navigation.to_result(self.page_url(request, found)))
        if found.symbol != fund:
            return Page.go(navigation.to_canonical(self.page_url(request, found)))
        return self._page(request, found)

    def fund_page(self, request: Request, symbol: str) -> Page:
        """/funds/<FUND>: a fund off the toggle bar (a toggle fund, or another spelling,
        redirects to its one URL)."""
        fund = self.funds.resolve(symbol) if looks_like_ticker(symbol) else None
        if fund is None:
            return self._unknown_fund(request, symbol)
        url = self.page_url(request, fund)
        if fund.symbol != symbol or fund.symbol in self.cfg.FUNDS:
            return Page.go(navigation.to_canonical(url))
        return self._page(request, fund)

    def search_page(self, request: Request, q: str) -> Page:
        """/funds/search?q=: the best matching fund's page, else a message (404 for no match)."""
        query = clean_query(q)
        symbol = self.funds.best_match(query)
        if symbol:
            return Page.go(navigation.to_result(self.page_url(request, self.funds.require(symbol))))
        message = self.cfg.SEARCH_NO_MATCH_MESSAGE.format(query=query) if query else self.cfg.SEARCH_EMPTY_MESSAGE
        return Page(TEMPLATE, self.context(request, None, message=message, query=query),
                    status=404 if query else 200)

    def _unknown_fund(self, request: Request, typed: str) -> Page:
        return Page(TEMPLATE, self.context(request, None, message=unknown_symbol_message(typed, "fund"),
                                           query=typed), status=404)

    def _page(self, request: Request, fund: Optional[Fund]) -> Page:
        return Page(TEMPLATE, self.context(request, fund))

    # ---------------------------------------------------------------- the context
    def context(self, request: Request, fund: Optional[Fund], message: str = "",
                query: str = "") -> dict:
        """
        page.html's context. `fund` None with a message: an unknown fund or a search with no
        match. A toggle fund (on_toggle) gets the toggle bar; any other fund a back link and
        other features' links. A fund with no source gets `unavailable` (why) and its stand-in.
        """
        toggle: List[Fund] = self.funds.toggle_funds()
        on_toggle = fund is not None and fund.symbol in self.cfg.FUNDS
        stand_in = self.funds.stand_in(fund.symbol) if fund and not fund.available else None
        return {
            "toggle": toggle,
            "fund": fund,
            "on_toggle": on_toggle,
            "selected_index": next((i for i, f in enumerate(toggle) if fund and f.symbol == fund.symbol), 0),
            "unavailable": self.funds.unavailable_message(fund) if fund and not fund.available else "",
            "stand_in": stand_in,
            "stand_in_url": self.page_url(request, stand_in) if stand_in else "",
            "message": message,
            "query": query,
            "canonical": not message,
        }


views = FundViewService()
