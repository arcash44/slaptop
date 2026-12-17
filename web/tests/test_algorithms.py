"""
Algorithms pages (pages.py): the results page for every algorithm, what it runs on, and its
messages. URLs and redirects: test_navigation.py; the services behind it: test_algorithm_*.py.
"""
import re
from pathlib import Path

import pytest
from markupsafe import escape

from backend import templating
from backend.features.algorithms import config, feature
from backend.features.credits import config as credits_config
from backend.features.algorithms.algorithms import ALGORITHMS
from fakes import data_texts, main_html

STATIC = Path(__file__).resolve().parents[1] / "frontend/features/algorithms/static"


def test_every_algorithm_brings_its_own_cell_script():
    """The feature loads the shared table's script, then one per algorithm: each must exist."""
    assert feature.scripts == ["algorithms.js", *(f"{key}.js" for key in ALGORITHMS)]
    assert all((STATIC / script).exists() for script in feature.scripts)


@pytest.mark.parametrize("key", list(ALGORITHMS))
def test_every_algorithm_page(client, key):
    algo = ALGORITHMS[key]
    page = client.get(f"/algorithms/{key}?fund=SPY")
    assert page.status_code == 200 and "data-algo-table" in page.text           # the one results table
    assert 'aria-current="page">' + algo.title in page.text             # picker shows it selected
    assert 'aria-current="page">Algorithms' in page.text                 # banner: this section
    assert f'href="/algorithms/{key}?fund=DIA"' in page.text            # fund buttons stay on this page
    assert '<span class="algos__chip-symbol">SPY</span>' in page.text     # buttons show label + ticker
    assert '<link rel="canonical"' in page.text
    assert 'data-logo-url=""' in page.text                               # initials only: no logo host
    assert "a fund we recognize" in client.get(f"/algorithms/{key}?fund=ZZZ").text
    assert "No fund or stock matched" in client.get(f"/algorithms/{key}/search?q=qqqqzzzzxxxx").text
    assert "Type a fund or a stock" in client.get(f"/algorithms/{key}/search?q=").text
    assert 'action="/algorithms/' + key + '/search"' in page.text      # the run-on search, in the panel
    assert 'data-result-base="/algorithms/' + key + '?stock="' in page.text
    assert data_texts(page.text) == config.RESULTS_TEXTS                # algorithms.js's words


def test_fibonacci_page_api_url_and_ratio_buttons(client):
    page = client.get("/algorithms/fibonacci?fund=SPY").text
    assert 'data-api="/api/v1/algorithms/fibonacci?fund=SPY&amp;ratio=0.618"' in page
    assert 'href="/algorithms/fibonacci?fund=SPY&amp;ratio=0.5"' in page  # ratio buttons keep the fund
    assert 'aria-current="true">61.8%</a>' in page
    page = client.get("/algorithms/fibonacci?fund=DIA&ratio=0.5").text
    assert 'aria-current="true">50.0%</a>' in page
    assert 'href="/algorithms/fibonacci?fund=SPY&amp;ratio=0.5"' in page  # fund buttons keep the ratio
    assert "50.0% retracement" in page                                    # explanation follows it


@pytest.mark.parametrize("key,column", [("trend_template", 'data-metric="rs_rating"'),
                                        ("rsi2_pullback", 'data-metric="rsi"'),
                                        ("pe_ratio", 'data-metric="pe"')])
def test_pages_show_their_columns(client, key, column):
    page = client.get(f"/algorithms/{key}?fund=SPY").text
    assert column in page and f'data-api="/api/v1/algorithms/{key}?fund=SPY"' in page


def test_pe_page(client):
    page = client.get("/algorithms/pe_ratio?fund=DIA").text
    for header in ('data-metric="pe" data-format="num">', 'data-cell="pe_range">',
                   'data-metric="growth_pct" data-format="pct">', 'data-metric="peg" data-format="num">',
                   'data-metric="price" data-format="money">', 'data-metric="period_end" data-format="text">'):
        assert header in page, header                                    # its columns, in the rated table
    assert "data-algo-table" in page and "data-ratings-url=" in page
    assert f"more than {config.EARNINGS_MAX_AGE_DAYS}" in page          # explanation follows config
    assert f"last {config.HISTORY_YEARS} years" in page and "aaii.com" in page
    assert "sec.gov" in page                                             # cites where EPS comes from


def test_rsi2_page(client):
    page = " ".join(client.get("/algorithms/rsi2_pullback?fund=DIA").text.split())   # as a browser shows it
    for header in ('data-cell="price">', 'data-metric="rsi" data-format="num">',
                   'data-metric="cum_rsi" data-format="num">', 'data-metric="down_days" data-format="text">',
                   'data-metric="exit_sma" data-format="money">', 'data-metric="above_trend_pct" data-format="pct">'):
        assert header in page, header
    assert f"RSI({config.RSI2_RSI_PERIOD})" in page and f"under ${config.RSI2_MIN_PRICE:g}" in page
    assert "autochartist.com" in page and "connorsrsi" in page


def test_fund_without_holdings(client):
    soxx = client.get("/algorithms/fibonacci?fund=SOXX").text             # not a button: own chip
    assert re.search(r'class="algos__chip" aria-current="true"[^>]*>\s*[^<]*<span class="algos__chip-symbol">SOXX', soxx)
    texts = config.NOTICE_TEXTS
    assert f"<strong>{escape(texts['unavailable'].format(symbol='SOXX'))}</strong>" in soxx
    assert "data-algo-results" not in soxx
    assert texts["stand_in"] in soxx and 'href="/algorithms/fibonacci?fund=XSD"' in soxx
    no_source = escape(texts["no_source"]).split("{supported}")[0].format(name="iShares Semiconductor ETF")
    assert no_source + "SPDR funds (" in soxx                              # names the funds that work


def test_one_stock_page(client):
    page = client.get("/algorithms/fibonacci?stock=AAPL&ratio=0.5").text
    assert 'data-api="/api/v1/algorithms/fibonacci?stock=AAPL&amp;ratio=0.5"' in page
    assert "Checks <strong>AAPL</strong> (Apple Inc.) on its own." in page and "Running on AAPL" in page
    assert "<title>Fibonacci golden ratio · AAPL" in page
    assert re.search(r'class="algos__chip" aria-current="true"[^>]*>\s*Apple Inc\.', page)   # selected chip
    assert 'href="/stock/AAPL"' in page and 'href="/funds/' not in page   # header: its chart
    assert 'href="/algorithms/pe_ratio?stock=AAPL"' in page               # picker keeps the stock
    assert 'href="/algorithms/fibonacci?stock=AAPL"' in page              # ratio button back to default
    assert 'href="/algorithms/fibonacci?fund=DIA&amp;ratio=0.5"' in page  # fund buttons switch to a fund
    assert 'data-algo-left-out' in page
    assert 'aria-current="true"' not in page.split('role="tabpanel"')[1]          # no fund button lit


def test_fund_page_links_to_its_holdings(client):
    page = client.get("/algorithms/fibonacci?fund=DIA").text
    stock = client.get("/algorithms/fibonacci?stock=AAPL").text            # a stock: its chart, no holdings
    assert 'href="/stock/AAPL"' in stock and 'href="/funds' not in main_html(stock)
    assert 'href="/funds?fund=DIA"' in page and "Running on up to" in page
    assert 'href="/algorithms/pe_ratio?fund=DIA"' in page                 # picker keeps the fund


def tabs(page: str):
    """The "Run on" tabs as (label, hint, selected), and which panels are shown."""
    found = re.findall(r'role="tab"[^>]*aria-selected="(true|false)"[^>]*>\s*'
                       r'<span class="toggle__label">([^<]*)</span>\s*<span class="toggle__sublabel">([^<]*)</span>', page)
    shown = re.findall(r'role="tabpanel" id="run-on-panel-(\d)"\s+aria-labelledby="[^"]*"\s*(hidden)?', page)
    return [(label, hint, on == "true") for on, label, hint in found], [i for i, hidden in shown if not hidden]


@pytest.mark.parametrize("url,lit,hint,index", [
    ("/algorithms/pe_ratio?fund=SPY", "Funds", "S&amp;P 500", 0),
    ("/algorithms/pe_ratio?fund=XLK", "Sectors", "Technology", 2),
    ("/algorithms/pe_ratio?stock=AAPL", "Search", "AAPL", 1),
    ("/algorithms/pe_ratio?fund=SOXX", "Search", "SOXX", 1),                 # a fund that isn't a button
    ("/algorithms/pe_ratio/search?q=qqqqzzzzxxxx", "Search", config.SEARCH_TAB_HINT, 1),   # failed search
])
def test_run_on_tabs_light_up_the_current_choice(client, url, lit, hint, index):
    page = client.get(url).text
    found, shown = tabs(page)
    assert [label for label, _, _ in found] == ["Funds", config.SEARCH_TAB, "Sectors"]   # search in the middle
    assert [(label, h) for label, h, on in found if on] == [(lit, hint)]       # exactly one lit
    assert shown == [str(index + 1)]                                         # only its panel shown
    assert f'data-toggle-count="3" data-toggle-index="{index}"' in page
    assert "toggle--accent" in page and "data-tabs" in page
    others = [h for label, h, on in found if not on]
    assert all(h.endswith("to choose from") or h == config.SEARCH_TAB_HINT for h in others)


def test_explanation_is_behind_the_info_button(client):
    """The explanation and method sources sit in the info panel at the end of the picker."""
    page = client.get("/algorithms/pe_ratio?stock=NVDA").text
    picker = page.split('class="algos__picker"')[1].split("</nav>")[0]
    assert 'class="info__button"' in picker and 'aria-controls="algo-about"' in picker
    assert f'aria-label="{config.ABOUT_TEXTS["title"].format(title="P/E ratio")}"' in picker
    panel = picker.split('id="algo-about"')[1]
    assert "Checks <strong>NVDA</strong>" in panel and config.ABOUT_TEXTS["method"] in panel and "sec.gov" in panel
    assert page.count("Checks <strong>") == 1                                   # nowhere else
    assert "algo-about" not in client.get("/algorithms/pe_ratio?stock=ZZZ").text   # nothing to explain
    assert "/js/info.js" in page and "/css/core.css" in page              # info.css is in the core bundle


def test_page_words_come_from_config(client):
    page = client.get("/algorithms/fibonacci?fund=SPY").text
    assert f'class="algos__picker" aria-label="{config.PICKER_LABEL}"' in page
    assert f'role="tablist" aria-label="{config.RUN_ON_LABEL}"' in page
    assert config.PAGE_TEXTS["running_fund"].format(max=config.MAX_TICKERS, symbol="SPY") in page
    assert escape(config.PAGE_TEXTS["stale"]) in page and f">{config.PAGE_TEXTS['top']}</h2>" in page
    headers = re.findall(r'<th scope="col"[^>]*>(?:<a [^>]*>)?([^<]*)', page)
    assert [headers[0], headers[1], headers[-1]] == list(config.COLUMN_LABELS.values())
    guide = config.PAGE_TEXTS["column_guide"].format(label=config.COLUMN_LABELS["rating"])
    assert f'title="{guide}">{config.COLUMN_LABELS["rating"]}</a>' in page
    tooltip = config.STANDS_IN_TEXT.format(name="SPDR Series Trust State Street SPDR Portfolio Nasdaq 100 ETF",
                                           funds="QQQ, QQQM")
    assert f'title="{escape(tooltip)}"' in page                            # QNDX stands in for QQQ
    assert config.ABOUT_TEXTS["fund"].format(symbol="<strong>SPY</strong>", name="SPDR S&amp;P 500 ETF Trust",
                                             max=config.MAX_TICKERS) in page


def test_about_links_to_credits_by_its_own_title(client, monkeypatch):
    about = client.get("/algorithms/pe_ratio?stock=NVDA").text.split('id="algo-about"')[1]
    assert f'<a href="/credits">{escape(credits_config.PAGE_TITLE)}</a>' in about
    without = [f for f in templating.templates.env.globals["features"] if f.key != "credits"]
    monkeypatch.setitem(templating.templates.env.globals, "features", without)   # credits turned off
    about = client.get("/algorithms/pe_ratio?stock=NVDA").text.split('id="algo-about"')[1]
    assert 'href="/credits"' not in about.split("</nav>")[0]


def test_page_opens_on_the_search_while_running_the_default_fund(client):
    page = client.get("/algorithms/fibonacci").text
    assert 'data-api="/api/v1/algorithms/fibonacci?fund=SPY&amp;ratio=0.618"' in page   # SPY runs
    found, _ = tabs(page)
    assert [label for label, _, on in found if on] == [config.SEARCH_TAB]          # Search is shown
    assert 'aria-current="true">\n        S&amp;P 500' in page                   # SPY's button still marked
    assert '<link rel="canonical"' not in page                                    # ?fund=SPY is canonical
    assert "/js/tabs.js" in page


def test_page_without_the_default_fund_explains_instead_of_failing(client, monkeypatch):
    monkeypatch.setattr(config, "DEFAULT_FUND", "ZZZZ")
    page = client.get("/algorithms/pe_ratio")
    assert page.status_code == 200 and config.NO_DEFAULT_MESSAGE in page.text


def test_unknown_algorithm_page_is_404(client):
    assert client.get("/algorithms/nope").status_code == 404
    assert client.get("/algorithms/nope/search?q=x").status_code == 404


def test_trend_template_page(client):
    page = client.get("/algorithms/trend_template?fund=DIA").text
    for header in ('data-metric="rs_rating" data-format="rank">', 'data-metric="below_high_pct" data-format="pct">',
                   'data-cell="base">', 'data-cell="rules">'):
        assert header in page, header                                    # its columns, in the rated table
    assert f"{config.TT_MIN_RS}+" in page and f"against the {config.RS_REFERENCE_FUND}" in page   # follows config
    assert "tradingview.com" in page                                      # cites its sources
