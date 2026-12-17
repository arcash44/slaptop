"""
What the algorithms pages show (view_service.py): their URLs, the "Run on" tabs and fund
buttons, and the template contexts.
"""
import types

import pytest

from backend.core.errors import NotFound
from backend.features.algorithms import config
from backend.features.algorithms.catalog_service import catalog
from backend.features.algorithms.run import Run
from backend.features.algorithms.target_service import targets
from backend.features.algorithms.view_service import ViewService, views
from backend.features.funds import config as funds_config
from backend.features.funds.service import FundsService
from fakes import copy_config

FIB = catalog.get("fibonacci")


@pytest.fixture
def request_(app):
    """What views need from a request: the app, to build paths."""
    return types.SimpleNamespace(app=app)


# ---------------------------------------------------------------- URLs
def test_page_urls_are_canonical(request_):
    assert views.page_url(request_, FIB) == "/algorithms/fibonacci"
    assert views.page_url(request_, FIB, {"fund": "SPY"}, {"ratio": config.FIB_RATIO}) == "/algorithms/fibonacci?fund=SPY"
    assert views.page_url(request_, FIB, {"stock": "BRK.B"}, {"ratio": 0.5}) == "/algorithms/fibonacci?stock=BRK.B&ratio=0.5"
    assert views.page_url(request_, catalog.get("pe_ratio"), {"fund": "DIA"}, {"ratio": 0.5}) == "/algorithms/pe_ratio?fund=DIA"


def test_api_url_spells_out_every_param(request_):
    run = Run.of(FIB, targets.find("SPY"), {"ratio": config.FIB_RATIO})
    assert views.api_url(request_, run) == "/api/v1/algorithms/fibonacci?fund=SPY&ratio=0.618"


def test_guide_urls_keep_the_target_and_params(request_):
    on = {"fund": "DIA"}
    assert views.guide_url(request_, FIB, None, on, {"ratio": 0.5}) == "/algorithms/fibonacci/info?fund=DIA&ratio=0.5"
    assert views.guide_url(request_, FIB, "rating", None, {}) == "/algorithms/fibonacci/info/rating"


def test_other_pages_link_straight_to_the_canonical_page(request_, client):
    """Feature.link_for: the default algorithm's canonical page, for anything it can run on."""
    assert views.link(request_, "spy") == (f"/algorithms/{config.DEFAULT_ALGORITHM}?fund=SPY", "Run algorithms on SPY")
    assert views.link(request_, "BRK.B") == (f"/algorithms/{config.DEFAULT_ALGORITHM}?stock=BRK.B", "Run algorithms on BRK.B")
    assert views.link(request_, "QQQ") is None and views.link(request_, "ZZZZ") is None   # can't run there
    assert f'href="/algorithms/{config.DEFAULT_ALGORITHM}?stock=AAPL"' in client.get("/stock/AAPL").text   # links_for()
    assert f'href="/algorithms/{config.DEFAULT_ALGORITHM}?fund=DIA"' in client.get("/funds/DIA").text


# ---------------------------------------------------------------- what was asked for
def test_target_in_and_typed():
    assert views.target_in("aapl", "").query == {"stock": "AAPL"}          # the kind it really is
    assert views.target_in("", "spy").query == {"fund": "SPY"}
    assert views.target_in("SPY", "aapl").query == {"stock": "AAPL"}       # stock= wins, as in the API
    assert views.target_in("zzz", "") is None and views.target_in("a b", "") is None
    assert views.typed("", " zzz ") == {"stock": "ZZZ"} and views.typed("x#y", "") is None
    assert views.typed("spy", "zzz") == {"stock": "ZZZ"}


@pytest.mark.parametrize("url,expected", [
    ("/algorithms/pe_ratio?fund=SPY&stock=AAPL", "/algorithms/pe_ratio?stock=AAPL"),      # the API's rule
    ("/algorithms/fibonacci?ratio=0.618", "/algorithms/fibonacci"),                     # a default param
    ("/algorithms/fibonacci?fund=", "/algorithms/fibonacci"),
])
def test_the_page_and_the_api_read_a_url_the_same_way(client, url, expected):
    r = client.get(url, follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == expected


def test_an_unknown_stock_beside_a_fund_is_named_as_a_stock(client):
    r = client.get("/algorithms/pe_ratio?fund=SPY&stock=zzz")
    assert r.status_code == 404 and "ZZZ isn&#39;t a stock we recognize" in r.text


# ---------------------------------------------------------------- the results page
def test_results_page_context(request_):
    spy = targets.find("SPY")
    page = views.results_page(request_, FIB, spy, {"ratio": 0.5})
    assert page["target"] == spy and page["canonical"] is True
    assert page["api_url"] == "/api/v1/algorithms/fibonacci?fund=SPY&ratio=0.5"
    assert page["param_choices"] == {"ratio": config.FIB_RATIO_CHOICES} and page["chart_range"] == config.FIB_CHART_RANGE
    assert page["link"]() == "/algorithms/fibonacci?fund=SPY&ratio=0.5"                     # keeps both
    assert page["link"]({"fund": "DIA"}) == "/algorithms/fibonacci?fund=DIA&ratio=0.5"
    assert page["link"](None, {"ratio": config.FIB_RATIO}) == "/algorithms/fibonacci?fund=SPY"
    assert page["algo_url"](catalog.get("pe_ratio")) == "/algorithms/pe_ratio?fund=SPY"
    assert page["guide_url"]("stage") == "/algorithms/fibonacci/info/stage?fund=SPY&ratio=0.5"
    assert page["guide_columns"] == {c for c, _, _ in config.COLUMN_GUIDES["fibonacci"]}
    assert views.results_page(request_, FIB, spy, {}, landing=True)["canonical"] is False   # ?fund=SPY is
    nothing = views.results_page(request_, FIB, None, {}, query="zzz", message="no")
    assert nothing["api_url"] == "" and nothing["canonical"] is False and nothing["link"]() == "/algorithms/fibonacci"


def test_guide_contexts(request_):
    dia = targets.find("DIA")
    listing = views.guide_list(request_, FIB, dia, {"ratio": 0.5})
    assert listing["texts"] == FIB.module.TEXTS and listing["back_url"] == "/algorithms/fibonacci?fund=DIA&ratio=0.5"
    assert [g["column"] for g in listing["guides"]] == [c for c, _, _ in config.COLUMN_GUIDES["fibonacci"]]
    first = views.guide_page(request_, FIB, "rating", None, {})
    assert first["previous"] is None and first["next"]["column"] == "distance"
    last = views.guide_page(request_, FIB, "signal", None, {})
    assert last["previous"]["column"] == "support" and last["next"] is None
    with pytest.raises(NotFound, match="No such column guide"):
        views.guide_page(request_, FIB, "nope", None, {})


# ---------------------------------------------------------------- tabs, buttons, stand-ins
def test_fund_buttons_are_grouped_from_config():
    buttons = ViewService(cfg=copy_config(config, SCAN_FUNDS={
        "Funds": ["SPY", "NOPE", "DIA", "QQQ"],                           # NOPE unknown: skipped;
        "Sectors": ["XLK"],                                               # QQQ listed, can't run
        "Empty": ["NOPE"],                                                # no funds: no group
    })).fund_buttons()
    assert [g["group"] for g in buttons] == ["Funds", "Sectors"]
    assert [f["symbol"] for f in buttons[0]["funds"]] == ["SPY", "DIA", "QQQ"]
    assert buttons[1]["funds"][0] == {"symbol": "XLK", "label": "Technology",       # funds FUND_LABELS
                                      "name": "Technology Select Sector SPDR Fund",
                                      "stands_in_for": ["VGT"]}            # from funds STAND_INS


def test_default_fund_buttons_cover_the_popular_funds():
    """Every popular fund the page should offer is either a button or stood in for by one."""
    listed = [s for group in config.SCAN_FUNDS.values() for s in group]
    buttons = set(listed)
    covered = buttons | {s for key in buttons for s in funds_config.STAND_INS.get(key, ())}
    assert {"DIA", "SPY", "VOO", "QQQ", "SOXX", "VTI"} <= covered
    assert all(targets.find(s).available for s in funds_config.STAND_INS)   # every stand-in can run,
                                                                           # with or without a button (SPSM)
    assert config.DEFAULT_FUND in buttons
    assert len(buttons) == len(listed)                                     # no duplicates
    assert buttons <= set(funds_config.FUND_LABELS)                        # every button has a label


def test_stand_ins_come_from_the_funds_feature():
    """One stand-in table for the site (funds config.STAND_INS), labeled as the button here."""
    assert views.stand_in(targets.find("voo")) == {"symbol": "SPY", "label": "S&P 500"}
    assert views.stand_in(targets.find("oneq")) == {"symbol": "SPYG", "label": "Large-cap growth"}
    assert views.stand_in(targets.find("XLK")) is None and views.stand_in(targets.find("AAPL")) is None
    assert views.stand_in(None) is None
    unlabeled = ViewService(funds=FundsService(cfg=copy_config(funds_config, FUND_LABELS={})))
    assert unlabeled.stand_in(targets.find("voo"))["label"] == targets.find("SPY").name   # no label: its name


def test_run_on_tabs():
    def lit(target, landing=False):
        return [(t["label"], t["hint"]) for t in views.run_on_tabs(target, landing) if t["selected"]]
    assert lit(targets.find("SPY")) == [("Funds", "S&P 500")]
    assert lit(targets.find("AAPL")) == [(config.SEARCH_TAB, "AAPL")]
    assert lit(targets.find("SPY"), landing=True) == [(config.SEARCH_TAB, config.SEARCH_TAB_HINT)]
    assert lit(None) == [(config.SEARCH_TAB, config.SEARCH_TAB_HINT)]
    tabs = views.run_on_tabs(targets.find("SPY"), landing=True)
    assert tabs[0]["current"] == "SPY" and tabs[config.SEARCH_TAB_POSITION]["chosen"] is None
