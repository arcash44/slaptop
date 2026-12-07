"""
Algorithms feature: the registry and contract every algorithm follows, the one service
run() that runs any of them over a fund, its API, and its page.
"""
import re
import threading
import statistics
from pathlib import Path

import pandas as pd

import pytest

from backend.core.errors import InvalidParam, NotFound
from backend.features.algorithms import config, service
from backend.features.algorithms.algorithms import ALGORITHMS, Param
from backend.features.algorithms.algorithms import fibonacci as fib
from backend.features.algorithms.algorithms.earnings import EpsFact
from backend.features.funds import config as funds_config

TEMPLATES = Path(__file__).resolve().parents[1] / "frontend/features/algorithms/templates/algorithms"
STATIC = Path(__file__).resolve().parents[1] / "frontend/features/algorithms/static"
SCREEN_KEYS = [k for k, a in ALGORITHMS.items() if a.layout == "screen"]


# ---------------------------------------------------------------- the registry and contract
@pytest.mark.parametrize("key", list(ALGORITHMS))
def test_every_algorithm_follows_the_contract(key):
    """Each registered algorithm has everything run(), the API and the page rely on."""
    algo = ALGORITHMS[key]
    m = algo.module
    for name in ("LAYOUT", "GROUPS", "NEEDS", "Settings", "Report", "check_watchlist", "report"):
        assert hasattr(m, name), (key, name)
    assert set(m.NEEDS) <= set(service.INPUTS), (key, m.NEEDS)                # the service can load them
    assert (TEMPLATES / "methods" / f"{key}.html").exists()                  # its explanation
    assert (TEMPLATES / "layouts" / f"{algo.layout}.html").exists()          # its result tables
    assert (STATIC / f"{algo.layout}.js").exists()                           # their renderer
    assert service.setting(algo, "LOOKBACK_DAYS") > 0 and service.setting(algo, "CHART_RANGE")
    assert key in config.METHOD_SOURCES
    for cls in (m.Settings, m.Report):                                       # every knob is in config.py
        built = service.settings_for(algo, cls)
        for name in cls.__dataclass_fields__:
            attr = next(a for a in (f"{algo.prefix}_{name.upper()}", name.upper()) if hasattr(config, a))
            assert getattr(built, name) == getattr(config, attr), (key, name)
    for p in algo.params:                                                    # page-adjustable settings
        assert p.name in m.Settings.__dataclass_fields__
        assert service.param_default(algo, p) in service.param_choices(algo)[p.name]


def test_registry_and_api_list(client):
    data = client.get("/api/v1/algorithms").json()
    assert data["default"] == config.DEFAULT_ALGORITHM in ALGORITHMS
    assert [a["key"] for a in data["algorithms"]] == list(ALGORITHMS)
    assert list(ALGORITHMS)[0] == config.DEFAULT_ALGORITHM == "pe_ratio"          # P/E is the first choice
    assert [a["layout"] for a in data["algorithms"]] == ["ranking", "fibonacci", "screen", "screen"]
    assert data["algorithms"][1]["params"] == ["ratio"]
    assert [a["needs"] for a in data["algorithms"]] == [["earnings"], [], [], []]


def test_get_algorithm_and_helpers():
    assert service.get_algorithm("fibonacci").key == "fibonacci"
    with pytest.raises(NotFound):
        service.get_algorithm("nope")
    assert service.resolve_fund("") is None


def test_param_parsing():
    """Only the configured choices are accepted: any other number would be a whole new scan."""
    p = Param("ratio", "Ratio")
    choices = [0.382, 0.5, 0.618]
    assert p.parse("0.5", choices) == 0.5 and p.parse("0.50", choices) == 0.5 and p.parse(".618", choices) == 0.618
    for bad in ("abc", "2", "0.6181", "0.51", "nan", "inf", None):
        with pytest.raises(ValueError, match="one of 0.382, 0.5, 0.618"):
            p.parse(bad, choices)
    algo = ALGORITHMS["fibonacci"]
    assert service.read_params(algo, {}) == {"ratio": config.FIB_RATIO}
    assert service.read_params(algo, {"ratio": "0.5", "other": "x"}) == {"ratio": 0.5}
    with pytest.raises(InvalidParam) as e:
        service.read_params(algo, {"ratio": "0.6181"})
    assert e.value.status_code == 422
    assert service.read_params(ALGORITHMS["trend_template"], {"ratio": "9"}) == {}   # not its param


def test_config_check_catches_mistakes(monkeypatch):
    service.check_config()                                                   # the shipped config is fine
    monkeypatch.setattr(config, "FIB_TOLERENCE_PCT", 1.0, raising=False)     # a typo
    with pytest.raises(ValueError, match="FIB_TOLERENCE_PCT isn't a setting of fibonacci"):
        service.check_config()
    monkeypatch.delattr(config, "FIB_TOLERENCE_PCT")
    monkeypatch.setattr(config, "FIB_RATIO", 0.7)                            # default not a button
    with pytest.raises(ValueError, match="FIB_RATIO must be one of FIB_RATIO_CHOICES"):
        service.check_config()
    monkeypatch.setattr(config, "FIB_RATIO", 0.618)
    monkeypatch.delattr(config, "TT_CHART_RANGE")
    with pytest.raises(ValueError, match="TT_CHART_RANGE is missing"):
        service.check_config()
    monkeypatch.setattr(config, "DEFAULT_ALGORITHM", "nope")
    with pytest.raises(ValueError, match="DEFAULT_ALGORITHM"):
        service.check_config()


def test_settings_come_from_config_with_shared_fallback(monkeypatch):
    """Field <name> is read from <PREFIX>_<NAME>, else the shared <NAME>, so new knobs flow through."""
    algo = ALGORITHMS["fibonacci"]
    monkeypatch.setattr(config, "FIB_MIN_GAIN_PCT", 40.0)
    monkeypatch.setattr(config, "FIB_MAX_RALLY_DIP", None)
    s = service.settings_for(algo, fib.Settings, ratio=0.5)
    assert (s.min_gain_pct, s.max_rally_dip, s.ratio) == (40.0, None, 0.5)
    monkeypatch.setattr(config, "CLOSEST_COUNT", 4)                         # shared default
    assert service.settings_for(algo, fib.Report).closest_count == 4
    monkeypatch.setattr(config, "FIB_CLOSEST_COUNT", 2, raising=False)      # per-algorithm override
    assert service.settings_for(algo, fib.Report).closest_count == 2


# ---------------------------------------------------------------- funds
def test_ticker_cap_and_dedup(monkeypatch):
    monkeypatch.setattr(config, "MAX_TICKERS", 3)
    members = service._constituents("SPY")
    assert [m["symbol"] for m in members] == ["AAPL", "MSFT", "NVDA"]   # largest weights, listed only


def test_scan_funds_are_grouped_from_config(monkeypatch):
    monkeypatch.setattr(config, "SCAN_FUNDS", [
        config.ScanFund("SPY", "S&P 500"),
        config.ScanFund("NOPE", "Not listed"),                            # unknown symbol: skipped
        config.ScanFund("XLK", "Technology", "Sectors"),
        config.ScanFund("DIA", "Dow Jones"),
        config.ScanFund("QQQ", "No source"),                              # listed, but can't run
    ])
    groups = service.scan_funds()
    assert [g["group"] for g in groups] == ["Funds", "Sectors"]
    assert [f["symbol"] for f in groups[0]["funds"]] == ["SPY", "DIA", "QQQ"]
    assert [f["available"] for f in groups[0]["funds"]] == [True, True, False]
    assert groups[1]["funds"][0] == {"symbol": "XLK", "label": "Technology",
                                     "name": "Technology Select Sector SPDR Fund",
                                     "available": True, "stands_in_for": ["VGT"]}   # from funds STAND_INS


def test_stand_ins_come_from_the_funds_feature(monkeypatch):
    """One stand-in table for the site (funds config.STAND_INS), labeled as the button here."""
    assert service.stand_in("voo") == {"symbol": "SPY", "label": "S&P 500"}
    assert service.stand_in("oneq") == {"symbol": "SPYG", "label": "Large-cap growth"}
    assert service.stand_in("XLK") is None
    monkeypatch.setattr(config, "SCAN_FUNDS", [])                          # no button: the fund's name
    assert service.stand_in("voo")["label"] == service.resolve_fund("SPY").name


def test_default_scan_funds_cover_the_popular_funds():
    """Every popular fund the page should offer is either a button or stood in for by one."""
    buttons = {sf.symbol for sf in config.SCAN_FUNDS}
    covered = buttons | {s for key in buttons for s in funds_config.STAND_INS.get(key, ())}
    assert {"DIA", "SPY", "VOO", "QQQ", "SOXX", "VTI", "IWM"} <= covered
    assert set(funds_config.STAND_INS) <= buttons                          # every stand-in is runnable
    assert config.DEFAULT_FUND in buttons
    assert len(buttons) == len(config.SCAN_FUNDS)                          # no duplicates


# ---------------------------------------------------------------- prices
def test_load_daily_bars(monkeypatch):
    assert service.load_daily_bars([], 30) == {}
    one = service.load_daily_bars(["AAPL"], 30)                         # single symbol: no symbol level
    assert set(one) == {"AAPL"} and one["AAPL"][0].close > 0
    many = service.load_daily_bars(["AAPL", "MSFT", "ZZZZ"], 30)
    assert many["ZZZZ"] == [] and len(many["AAPL"]) == len(many["MSFT"]) > 10
    monkeypatch.setattr(service.ds, "get_bars", lambda *a, **k: pd.DataFrame())
    assert service.load_daily_bars(["AAPL"], 30) == {"AAPL": []}


# ---------------------------------------------------------------- run(): every algorithm
@pytest.mark.parametrize("key", list(ALGORITHMS))
def test_run_shape_is_shared(client, key):
    algo = ALGORITHMS[key]
    data = client.get(f"/api/v1/algorithms/{key}?fund=spy").json()
    assert data["algorithm"] == key and data["layout"] == algo.layout and data["fund"]["symbol"] == "SPY"
    assert data["counts"]["checked"] == len(service._constituents("SPY")) <= config.MAX_TICKERS
    assert data["settings"]["lookback_days"] == service.setting(algo, "LOOKBACK_DAYS")
    for group in algo.module.GROUPS:                                     # rows carry name + weight
        assert all({"symbol", "name", "weight", "reason_text"} <= set(r) for r in data[group])


def test_run_errors():
    with pytest.raises(NotFound, match="fund we recognize"):
        service.run("fibonacci", "AAPL")
    with pytest.raises(NotFound, match="No such algorithm"):
        service.run("nope", "SPY")



# ---------------------------------------------------------------- run(): one stock
@pytest.mark.parametrize("key", list(ALGORITHMS))
def test_run_on_one_stock(client, key):
    """?stock= runs the same algorithm on just that company; it lands in the same lists."""
    algo = ALGORITHMS[key]
    data = client.get(f"/api/v1/algorithms/{key}?stock=aapl").json()
    assert data["kind"] == "stock" and data["stock"] == {"symbol": "AAPL", "name": "Apple Inc."}
    assert "fund" not in data and data["counts"]["checked"] == 1
    rows = [r for g in algo.module.GROUPS for r in data[g]]
    assert all(r["symbol"] == "AAPL" and r["name"] == "Apple Inc." and r["weight"] is None for r in rows)
    fund = client.get(f"/api/v1/algorithms/{key}?fund=SPY").json()
    assert fund["kind"] == "fund" and fund["fund"]["issuer"]


def test_one_stock_answers_match_the_fund_run(client):
    """AAPL alone gets the same P/E as AAPL inside SPY (only the weight differs)."""
    alone = client.get("/api/v1/algorithms/pe_ratio?stock=AAPL").json()["ranked"][0]
    in_spy = next(r for r in client.get("/api/v1/algorithms/pe_ratio?fund=SPY").json()["ranked"]
                  if r["symbol"] == "AAPL")
    assert alone["value"] == in_spy["value"] and alone["rank"] == 1 and in_spy["weight"]


def test_one_stock_left_out_of_every_list(client):
    """A stock the algorithm can't judge is only counted; the page explains it (algorithms.js leftOut)."""
    data = client.get("/api/v1/algorithms/fibonacci?stock=IPO").json()
    assert data["near"] == data["closest"] == [] and data["counts"]["not_enough_data"] == 1


def test_run_on_unknown_or_fund_as_stock():
    with pytest.raises(NotFound, match="stock we recognize"):
        service.run("fibonacci", stock="ZZZ")
    with pytest.raises(NotFound, match="stock we recognize"):
        service.run("fibonacci", stock="SPY")                            # a fund isn't a stock


def test_resolve_stock_and_target():
    assert service.resolve_stock("aapl") == {"symbol": "AAPL", "name": "Apple Inc."}
    assert service.resolve_stock("SPY") is None and service.resolve_stock("") is None
    assert service.resolve_target("xlk") == {"fund": "XLK"}               # exact ticker: a fund
    assert service.resolve_target("msft") == {"stock": "MSFT"}            # exact ticker: a stock
    assert service.resolve_target("apple") == {"stock": "AAPL"}           # by name
    assert service.resolve_target("qqqqzzzzxxxx") is None
    assert service.resolve_target("  ") is None


def test_api_stock_errors(client):
    r = client.get("/api/v1/algorithms/fibonacci?stock=ZZZ")
    assert r.status_code == 404 and "stock we recognize" in r.json()["detail"]
    assert client.get("/api/v1/algorithms/fibonacci?stock=AAPL&ratio=2").status_code == 422

@pytest.mark.parametrize("key", list(ALGORITHMS))
def test_api_errors(client, key):
    assert client.get(f"/api/v1/algorithms/{key}?fund=QQQ").status_code == 503   # no holdings source
    assert client.get(f"/api/v1/algorithms/{key}?fund=XLE").status_code == 502   # source failed
    r = client.get(f"/api/v1/algorithms/{key}?fund=ZZZ")
    assert r.status_code == 404 and "fund we recognize" in r.json()["detail"]


def test_api_unknown_algorithm_and_bad_param(client):
    assert client.get("/api/v1/algorithms/nope?fund=SPY").status_code == 404
    r = client.get("/api/v1/algorithms/fibonacci?fund=SPY&ratio=0.6181")
    assert r.status_code == 422 and "one of" in r.json()["detail"]


# ---------------------------------------------------------------- Fibonacci results
def test_fibonacci_results_in_two_lists(client):
    data = client.get("/api/v1/algorithms/fibonacci?fund=SPY").json()
    c, s = data["counts"], data["settings"]
    assert s["min_gain_pct"] == config.FIB_MIN_GAIN_PCT and s["max_rally_dip"] == config.FIB_MAX_RALLY_DIP
    assert s["near_pct"] == config.FIB_NEAR_PCT and s["ratio"] == config.FIB_RATIO
    assert c["checked"] == c["measured"] + c["left_out"]
    assert c["left_out"] == sum(c[reason] for reason in fib.EXCLUDED)    # one reason each
    assert c["not_enough_data"] == 1                                     # the brand-new listing
    assert set(fib.EXCLUDED) <= set(data["reasons"])                     # the page can label them
    near, closest = data["near"], data["closest"]
    assert all(r["distance_pct"] <= config.FIB_NEAR_PCT for r in near)
    assert all(r["distance_pct"] > config.FIB_NEAR_PCT for r in closest)
    dists = [r["distance_pct"] for r in near + closest]
    assert dists == sorted(dists)
    assert all(r["eligible"] and r["gain_pct"] >= config.FIB_MIN_GAIN_PCT for r in near + closest)


def test_fibonacci_ratio_param_reaches_the_algorithm(client):
    data = client.get("/api/v1/algorithms/fibonacci?fund=SPY&ratio=0.5").json()
    assert data["settings"]["ratio"] == 0.5
    assert all(r["ratio"] == 0.5 for r in data["near"] + data["closest"])


def test_fibonacci_second_list_by_percent_or_count(monkeypatch):
    monkeypatch.setattr(config, "FIB_MIN_GAIN_PCT", 20.0)       # the fake market's swings are mild
    monkeypatch.setattr(config, "FIB_MIN_RETRACE", None)
    monkeypatch.setattr(config, "FIB_MAX_RALLY_DIP", None)
    monkeypatch.setattr(config, "FIB_NEAR_PCT", 0.0)
    monkeypatch.setattr(config, "FIB_CLOSEST_PCT", None)
    monkeypatch.setattr(config, "CLOSEST_COUNT", 2)
    assert len(service.run("fibonacci", "SPY")["closest"]) == 2
    service._run.cache_clear()
    monkeypatch.setattr(config, "RESULTS_CACHE_SECONDS", 0)               # don't reuse the stored run
    monkeypatch.setattr(config, "FIB_CLOSEST_PCT", 1000.0)
    data = service.run("fibonacci", "SPY")
    assert len(data["closest"]) == data["counts"]["measured"]


# ---------------------------------------------------------------- screen results
@pytest.mark.parametrize("key", SCREEN_KEYS)
def test_screen_results(client, key):
    data = client.get(f"/api/v1/algorithms/{key}?fund=SPY").json()
    c = data["counts"]
    assert c["checked"] == c["judged"] + c["not_enough_data"] and c["passed"] == len(data["passed"])
    assert all(r["signal"] == "YES" and not r["failed"] for r in data["passed"])
    assert all(r["signal"] == "NO" and r["failed"] for r in data["closest"])
    assert len(data["closest"]) <= config.CLOSEST_COUNT
    fails = [len(r["failed"]) for r in data["closest"]]
    assert fails == sorted(fails)                                     # closest to passing first
    assert all(r["rules_total"] == len(data["rules"]) for r in data["passed"] + data["closest"])


def test_screen_settings_follow_config(monkeypatch):
    monkeypatch.setattr(config, "RSI2_MAX_RSI", 100.0)                # everything counts as oversold
    data = service.run("rsi2_pullback", "DIA")
    assert data["settings"]["max_rsi"] == 100.0
    assert all("oversold" not in r["failed"] for r in data["passed"] + data["closest"])


# ---------------------------------------------------------------- P/E results
def test_pe_ratio_ranks_every_company(client):
    data = client.get("/api/v1/algorithms/pe_ratio?fund=SPY").json()
    c, ranked, unranked = data["counts"], data["ranked"], data["unranked"]
    assert c["checked"] == c["ranked"] + c["unranked"] == len(ranked) + len(unranked)   # every company
    pes = [r["value"] for r in ranked]
    assert pes == sorted(pes) and [r["rank"] for r in ranked] == list(range(1, len(ranked) + 1))
    by = {r["symbol"]: r for r in ranked + unranked}
    aapl = by["AAPL"]["metrics"]                                         # price / filed 12-month EPS
    assert aapl["eps"] == 6.0 and by["AAPL"]["value"] == round(aapl["price"] / 6.0, 2)
    assert by["MSFT"]["metrics"]["eps"] == 11.0 and by["MSFT"]["metrics"]["method"] == "ytd"
    assert by["NVDA"]["metrics"]["eps"] == 3.9 and by["NVDA"]["metrics"]["method"] == "quarters"
    assert by["GS"]["value"] is not None                                 # found by the per-company lookup
    assert {s: by[s]["reasons"] for s in ("TSLA", "XOM", "BRK.B", "IPO")} == {
        "TSLA": ["losing_money"], "XOM": ["stale_earnings"], "BRK.B": ["no_earnings"], "IPO": ["no_earnings"]}
    assert all(r["name"] for r in ranked + unranked)
    assert c["median"] == round(statistics.median(pes), 2)


def test_earnings_come_in_bulk_then_per_company_for_the_gaps(fake_market):
    from backend.sources import SOURCES
    fake = SOURCES[config.EARNINGS_SOURCE]
    fake.bulk_calls.clear(), fake.company_calls.clear()
    facts = service.load_earnings(["AAPL", "TSLA", "GS", "XOM", "ZZZZ"], {})
    assert fake.bulk_calls == [["AAPL", "TSLA", "GS", "XOM", "ZZZZ"]]
    assert fake.company_calls == [["GS", "XOM", "ZZZZ"]]                 # missing or out of date only
    assert set(facts) == {"AAPL", "TSLA", "GS", "XOM"}
    assert facts["XOM"][0] == facts["XOM"][1]                            # per-company figures first
    assert all(isinstance(f, EpsFact) for fs in facts.values() for f in fs)   # sources' Facts -> EpsFacts


def test_pe_settings_follow_config(monkeypatch):
    monkeypatch.setattr(config, "EARNINGS_MAX_AGE_DAYS", 1000)           # nothing counts as stale
    monkeypatch.setattr(config, "PE_LIMIT", 3)
    data = service.run("pe_ratio", "SPY")
    assert data["settings"]["earnings_max_age_days"] == 1000 and data["settings"]["limit"] == 3
    assert len(data["ranked"]) == 3 and data["counts"]["stale_earnings"] == 0


def test_pe_without_an_sec_identity_explains_how_to_fix_it(client, monkeypatch):
    """With the real SEC source and no SEC_USER_AGENT: a 503 that says what to set."""
    from backend.sources import SOURCES, SecEdgar
    monkeypatch.setitem(SOURCES, config.EARNINGS_SOURCE, SecEdgar(user_agent=lambda: ""))
    r = client.get("/api/v1/algorithms/pe_ratio?fund=DIA")
    assert r.status_code == 503 and "SEC_USER_AGENT" in r.json()["detail"]


# ---------------------------------------------------------------- the page
@pytest.mark.parametrize("key", list(ALGORITHMS))
def test_every_algorithm_page(client, key):
    algo = ALGORITHMS[key]
    page = client.get(f"/algorithms/{key}")
    assert page.status_code == 200 and f'data-algo-layout="{algo.layout}"' in page.text
    assert 'aria-current="page">' + algo.title in page.text             # picker shows it selected
    assert 'aria-current="page">Algorithms' in page.text                 # top-bar section
    assert f'href="/algorithms/{key}?fund=DIA"' in page.text            # fund buttons stay on this page
    assert '<span class="algos__chip-symbol">SPY</span>' in page.text     # buttons show label + ticker
    r = client.get(f"/algorithms/{key}?fund=dia", follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == f"/algorithms/{key}?fund=DIA"
    assert "a fund we recognize" in client.get(f"/algorithms/{key}?fund=ZZZ").text
    assert "No fund or stock matched" in client.get(f"/algorithms/{key}/search?q=qqqqzzzzxxxx").text
    assert "Type a fund or a stock" in client.get(f"/algorithms/{key}/search?q=").text
    assert 'action="/algorithms/' + key + '/search"' in page.text      # the run-on search, in the panel
    assert 'data-result-base="/algorithms/' + key + '?stock="' in page.text


def test_fibonacci_page_api_url_and_ratio_buttons(client):
    page = client.get("/algorithms/fibonacci").text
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
    page = client.get(f"/algorithms/{key}").text
    assert column in page and f'data-api="/api/v1/algorithms/{key}?fund=SPY"' in page


def test_pe_page(client):
    page = client.get("/algorithms/pe_ratio?fund=DIA").text
    assert "Lowest P/E first" in page and 'data-group="unranked"' in page
    assert f"more than {config.EARNINGS_MAX_AGE_DAYS}" in page          # explanation follows config
    assert "sec.gov" in page                                             # cites where EPS comes from


def test_fund_without_holdings(client, monkeypatch):
    soxx = client.get("/algorithms/fibonacci?fund=SOXX").text             # not a button: own chip
    assert re.search(r'class="algos__chip" aria-current="true"[^>]*>\s*[^<]*<span class="algos__chip-symbol">SOXX', soxx)
    assert "can't be run yet" in soxx and "data-algo-results" not in soxx
    assert 'The closest fund that can be run:' in soxx and 'href="/algorithms/fibonacci?fund=XSD"' in soxx



def test_one_stock_page(client):
    page = client.get("/algorithms/fibonacci?stock=AAPL&ratio=0.5").text
    assert 'data-api="/api/v1/algorithms/fibonacci?stock=AAPL&amp;ratio=0.5"' in page
    assert "Checks <strong>AAPL</strong> (Apple Inc.) on its own." in page and "Running on AAPL" in page
    assert "<title>Fibonacci golden ratio · AAPL" in page
    assert re.search(r'class="algos__chip" aria-current="true"[^>]*>\s*Apple Inc\.', page)   # selected chip
    assert 'href="/stock/AAPL"' in page                                    # header: its chart
    assert 'href="/algorithms/pe_ratio?stock=AAPL"' in page               # picker keeps the stock
    assert 'href="/algorithms/fibonacci?stock=AAPL"' in page              # ratio button back to default
    assert 'href="/algorithms/fibonacci?fund=DIA&amp;ratio=0.5"' in page  # fund buttons switch to a fund
    assert 'data-algo-left-out' in page
    assert 'aria-current="true"' not in page.split('role="tabpanel"')[1]          # no fund button lit


def tabs(page: str):
    """The "Run on" tabs as (label, hint, selected), and which panels are shown."""
    found = re.findall(r'role="tab"[^>]*aria-selected="(true|false)"[^>]*>\s*'
                       r'<span class="toggle__label">([^<]*)</span>\s*<span class="toggle__sublabel">([^<]*)</span>', page)
    shown = re.findall(r'role="tabpanel" id="run-on-panel-(\d)"\s+aria-labelledby="[^"]*"\s*(hidden)?', page)
    return [(label, hint, on == "true") for on, label, hint in found], [i for i, hidden in shown if not hidden]


@pytest.mark.parametrize("url,lit,hint,index", [
    ("/algorithms/pe_ratio", "Funds", "S&amp;P 500", 0),                     # default fund
    ("/algorithms/pe_ratio?fund=XLK", "Sectors", "Technology", 1),
    ("/algorithms/pe_ratio?stock=AAPL", "Stocks", "AAPL", 2),
    ("/algorithms/pe_ratio?fund=SOXX", "Stocks", "SOXX", 2),                 # a fund that isn't a button
    ("/algorithms/pe_ratio/search?q=qqqqzzzzxxxx", "Stocks", config.STOCKS_TAB_HINT, 2),   # failed search
])
def test_run_on_tabs_light_up_the_current_choice(client, url, lit, hint, index):
    page = client.get(url).text
    found, shown = tabs(page)
    assert [label for label, _, _ in found] == ["Funds", "Sectors", config.STOCKS_TAB]
    assert [(label, h) for label, h, on in found if on] == [(lit, hint)]       # exactly one lit
    assert shown == [str(index + 1)]                                         # only its panel shown
    assert f'data-toggle-count="3" data-toggle-index="{index}"' in page
    assert "toggle--accent" in page and "data-tabs" in page
    others = [h for label, h, on in found if not on]
    assert all(h.endswith("to choose from") or h == config.STOCKS_TAB_HINT for h in others)



def test_explanation_is_behind_the_info_button(client):
    """The explanation and method sources sit in the info panel at the end of the picker."""
    page = client.get("/algorithms/pe_ratio?stock=NVDA").text
    picker = page.split('class="algos__picker"')[1].split("</nav>")[0]
    assert 'class="info__button"' in picker and 'aria-controls="algo-about"' in picker
    assert 'aria-label="How P/E ratio works"' in picker
    panel = picker.split('id="algo-about"')[1]
    assert "Checks <strong>NVDA</strong>" in panel and "Method:" in panel and "sec.gov" in panel
    assert page.count("Checks <strong>") == 1                                   # nowhere else
    assert "algo-about" not in client.get("/algorithms/pe_ratio?stock=ZZZ").text   # nothing to explain
    assert "/js/info.js" in page and "/css/core.css" in page              # info.css is in the core bundle

def test_tabs_script_is_on_every_page(client):
    assert "/js/tabs.js" in client.get("/algorithms/pe_ratio").text

def test_unknown_algorithm_page_is_404(client):
    assert client.get("/algorithms/nope").status_code == 404
    assert client.get("/algorithms/nope/search?q=x").status_code == 404


# ---------------------------------------------------------------- cost: prices kept, runs in the background
def test_prices_are_downloaded_once_for_every_algorithm_and_ratio(client, monkeypatch):
    """Changing the algorithm, the ratio or the fund costs no new Alpaca calls (BarStore)."""
    calls = []
    real = service.ds.get_bars
    monkeypatch.setattr(service.ds, "get_bars", lambda symbols, *a, **k: calls.append(list(symbols)) or real(symbols, *a, **k))
    client.get("/api/v1/algorithms/fibonacci?fund=SPY")                      # 5 years of prices
    assert len(calls) == 1
    for url in ("/api/v1/algorithms/fibonacci?fund=SPY&ratio=0.5", "/api/v1/algorithms/trend_template?fund=SPY",
                "/api/v1/algorithms/rsi2_pullback?fund=DIA", "/api/v1/algorithms/pe_ratio?fund=XLK"):
        assert client.get(url).status_code == 200
    assert len(calls) == 1                                                    # all from memory


def test_bar_store_keeps_the_longest_history_and_a_size_cap(monkeypatch):
    loads = []

    def load(symbols, days):
        loads.append((list(symbols), days))
        return service.load_daily_bars(symbols, days)

    store = service.BarStore(load, max_age=60, max_symbols=3)
    short = store.get(["AAPL", "MSFT"], 30)
    assert len(short["AAPL"]) > 10 and loads == [(["AAPL", "MSFT"], 30)]
    longer = store.get(["AAPL"], 90)                                          # more history: reloaded
    assert len(longer["AAPL"]) > len(short["AAPL"]) and loads[-1] == (["AAPL"], 90)
    since = service.market_today() - pd.Timedelta(days=30)
    sliced = store.get(["AAPL"], 30)["AAPL"]                                  # shorter: sliced, no load
    assert sliced == [b for b in longer["AAPL"] if b.date >= since] and len(loads) == 2
    store.get(["NVDA", "GS"], 30)                                             # 4 companies > cap of 3
    assert set(store._prices) == {"AAPL", "NVDA", "GS"}                       # least recently used left
    store.max_age = -1                                                        # everything expired
    store.get(["GS"], 30)
    assert loads[-1] == (["GS"], 30)
    assert service.BarStore(load, 60, 1).get(["IPO", "ZZZZ"], 30)["ZZZZ"] == []   # over the cap: all returned


def test_a_long_run_answers_202_and_finishes_in_the_background(client, monkeypatch):
    release = threading.Event()
    real = service.run
    monkeypatch.setattr(config, "RUN_WAIT_SECONDS", 0.01)
    monkeypatch.setattr(service, "run", lambda *a, **k: release.wait(5) and real(*a, **k))
    first = client.get("/api/v1/algorithms/trend_template?fund=DIA")
    assert first.status_code == 202 and first.json()["status"] == "running" and first.headers["retry-after"]
    assert client.get("/api/v1/algorithms/trend_template?fund=DIA").status_code == 202   # joins the same job
    release.set()
    monkeypatch.setattr(config, "RUN_WAIT_SECONDS", 5)
    done = client.get("/api/v1/algorithms/trend_template?fund=DIA")
    assert done.status_code == 200 and done.json()["fund"]["symbol"] == "DIA"


def test_new_runs_per_visitor_are_limited_but_finished_ones_are_free(client, monkeypatch):
    from backend.core.throttle import PerClientLimit
    from backend.features.algorithms import api
    monkeypatch.setattr(api, "new_runs", PerClientLimit("test", calls=1, seconds=60))
    assert client.get("/api/v1/algorithms/rsi2_pullback?fund=DIA").status_code == 200
    assert client.get("/api/v1/algorithms/rsi2_pullback?fund=DIA").status_code == 200   # finished: free
    r = client.get("/api/v1/algorithms/rsi2_pullback?fund=XLK")                          # new work
    assert r.status_code == 429 and "Try again" in r.json()["detail"]


def test_results_are_kept_in_storage_and_served_stale_when_a_rerun_fails(monkeypatch):
    from backend.core.storage import storage
    fresh = service.run("trend_template", "DIA")
    assert fresh["stale"] is False and fresh["generated_at"]
    assert storage().read_text("algorithms/results/trend_template/fund-DIA.json")
    service._run.cache_clear()
    monkeypatch.setattr(config, "RESULTS_CACHE_SECONDS", 0)                  # stored copy is too old
    monkeypatch.setattr(service, "_compute", lambda *a: (_ for _ in ()).throw(RuntimeError("Alpaca down")))
    stale = service.run("trend_template", "DIA")
    assert stale["stale"] is True and stale["counts"] == fresh["counts"]
    with pytest.raises(RuntimeError, match="Alpaca down"):                    # nothing kept: the error
        service.run("trend_template", "XLK")


def test_run_keys_name_one_run(monkeypatch):
    assert service.run_key("fibonacci", "spy", ratio=0.5) == "fibonacci/fund-SPY-ratio=0.5"
    assert service.run_key("pe_ratio", stock="aapl") == "pe_ratio/stock-AAPL"
    assert service.peek("pe_ratio", stock="AAPL") == (False, None)
    service.run("pe_ratio", stock="AAPL")
    found, results = service.peek("pe_ratio", stock="AAPL")
    assert found and results["stock"]["symbol"] == "AAPL"
    assert service.market_today() == pd.Timestamp.now(tz="America/New_York").date()


# ---------------------------------------------------------------- P/E: splits and sources
def test_recent_splits_are_applied_to_filed_eps(fake_market, monkeypatch):
    """A 4-for-1 split after AAPL's latest filing: its EPS is divided by 4 (P/E stays right),
    and AAPL is looked up one by one (only those figures carry filing dates)."""
    from datetime import date, timedelta
    from backend.sources import SOURCES
    monkeypatch.setattr(fake_market.corporate_actions, "market_splits", [
        ("AAPL", 1, 4, date.today() - timedelta(days=10)),
        ("NOPE", 10, 1, date.today() - timedelta(days=30)),                 # not in this fund
    ])
    assert service.recent_splits()["AAPL"] == [[(date.today() - timedelta(days=10)).isoformat(), 4.0]]
    fake = SOURCES[config.EARNINGS_SOURCE]
    fake.company_calls.clear()
    bars = service.load_daily_bars(["AAPL", "MSFT"], 10)
    facts = service.load_earnings(["AAPL", "MSFT"], bars)
    assert fake.company_calls == [["AAPL"]] and facts["AAPL"][0].value == 1.5   # 6.0 / 4
    row = next(r for r in service.run("pe_ratio", stock="AAPL")["ranked"])
    assert row["metrics"]["eps"] == 1.5


def test_pe_needs_a_configured_earnings_source(monkeypatch):
    from backend.core.errors import Unavailable
    monkeypatch.setattr(config, "EARNINGS_SOURCE", "nope")
    with pytest.raises(Unavailable, match="EARNINGS_SOURCE"):
        service.load_earnings(["AAPL"], {})


# ---------------------------------------------------------------- scheduled precompute
def test_precompute_runs_every_algorithm_and_choice(monkeypatch):
    ran = []
    monkeypatch.setattr(config, "PRECOMPUTE_FUNDS", ["DIA", "QQQ", "ZZZ"])  # QQQ: no source, ZZZ: unknown
    monkeypatch.setattr(service, "run", lambda key, fund, **params: ran.append((key, fund, params)))
    service.precompute()
    per_fund = sum(len(service.param_sets(a)) for a in ALGORITHMS.values())
    assert len(ran) == per_fund and {f for _, f, _ in ran} == {"DIA"}
    assert ("fibonacci", "DIA", {"ratio": 0.5}) in ran
    assert service.param_sets(ALGORITHMS["pe_ratio"]) == [{}]


def test_precompute_keeps_going_then_reports_failures(monkeypatch):
    monkeypatch.setattr(config, "PRECOMPUTE_FUNDS", None)                    # every fund button
    monkeypatch.setattr(config, "SCAN_FUNDS", [config.ScanFund("DIA", "Dow"), config.ScanFund("XLK", "Tech")])
    attempts = []

    def run(key, fund, **params):
        attempts.append(fund)
        if fund == "DIA":
            raise RuntimeError("boom")
    monkeypatch.setattr(service, "run", run)
    with pytest.raises(RuntimeError, match=r"\d+ of \d+ precomputed runs failed"):
        service.precompute()
    assert "XLK" in attempts                                                  # didn't stop at DIA
    from backend.features.algorithms import feature
    assert service.precompute in feature.jobs and config.LOGO_URL in feature.img_sources


# ---------------------------------------------------------------- page edge cases
def test_page_without_the_default_fund_explains_instead_of_failing(client, monkeypatch):
    monkeypatch.setattr(config, "DEFAULT_FUND", "ZZZZ")
    page = client.get("/algorithms/pe_ratio")
    assert page.status_code == 200 and "Pick a fund or search for a stock" in page.text


def test_other_pages_link_straight_to_the_canonical_page():
    from backend.features.algorithms.pages import algorithms_url
    assert algorithms_url(fund="SPY") == "/algorithms/pe_ratio?fund=SPY"
    assert algorithms_url(stock="BRK.B") == "/algorithms/pe_ratio?stock=BRK.B"
    assert algorithms_url() == "/algorithms/pe_ratio"


def test_notice_names_the_funds_that_work(client):
    page = client.get("/algorithms/pe_ratio?fund=QQQ").text
    assert "SPDR funds (" in page and "work today" in page
