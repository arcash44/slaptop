"""
Running an algorithm (service.py: Run and RunService) and the JSON API over it.
"""
import threading

import pytest

from backend.core.errors import InvalidParam, NotFound, TooManyRequests, Unavailable, UnknownSymbol
from backend.core.storage import storage
from backend.features.algorithms import config, feature
from backend.features.algorithms.algorithms import ALGORITHMS
from backend.features.algorithms.algorithms import fibonacci as fib
from backend.features.algorithms.catalog_service import CatalogService, catalog
from backend.features.algorithms.input_service import InputService
from backend.features.algorithms.run import Run
from backend.features.algorithms.service import RESULTS_FORMAT, RunService, runs
from backend.features.algorithms.target_service import targets
from backend.sources import SecEdgar
from fakes import copy_config, filled


def loose_fibonacci(**changes) -> RunService:
    """Runs with Fibonacci's filters relaxed: the fake market's swings are mild."""
    cfg = copy_config(config, FIB_MIN_GAIN_PCT=20.0, FIB_MIN_RETRACE=None, FIB_MAX_RALLY_DIP=None,
                      FIB_MAX_TIME_RATIO=None, **changes)
    return RunService(catalog=CatalogService(cfg=cfg))


# ---------------------------------------------------------------- a run
def test_a_run_is_plain_values_with_one_name():
    run = Run.of(catalog.get("fibonacci"), targets.find("spy"), {"ratio": 0.5})
    assert run == Run("fibonacci", targets.find("SPY"), (("ratio", 0.5),))      # equal runs, one cache entry
    assert run.algo_key == "fibonacci" and run.param_values == {"ratio": 0.5}
    assert run.params_text == "ratio=0.5" and run.key == "fibonacci/fund-SPY/ratio=0.5"
    stock = Run.of(catalog.get("pe_ratio"), targets.find("aapl"), {})
    assert stock.params_text == "" and stock.key == "pe_ratio/stock-AAPL"
    assert Run("x", targets.find("SPY"), (("b", 2.0), ("a", 0.25))).params_text == "b=2,a=0.25"


def test_make_reads_a_request():
    assert runs.make("fibonacci", "spy", query={"ratio": "0.5"}) == Run.of(
        catalog.get("fibonacci"), targets.find("SPY"), {"ratio": 0.5})
    assert runs.make("fibonacci", stock="aapl").param_values == {"ratio": config.FIB_RATIO}
    assert runs.make("pe_ratio", "SPY", "AAPL").target == targets.find("AAPL")      # stock= wins
    assert runs.make("pe_ratio").target == targets.find(config.DEFAULT_FUND)       # neither
    with pytest.raises(NotFound, match="No such algorithm"):
        runs.make("nope", "SPY")
    with pytest.raises(UnknownSymbol, match="fund we recognize"):
        runs.make("fibonacci", "AAPL")
    with pytest.raises(UnknownSymbol, match="stock we recognize"):
        runs.make("fibonacci", stock="SPY")                                   # a fund isn't a stock
    with pytest.raises(InvalidParam):
        runs.make("fibonacci", "SPY", query={"ratio": "2"})


# ---------------------------------------------------------------- every algorithm, through the API
@pytest.mark.parametrize("key", list(ALGORITHMS))
def test_results_share_one_shape(client, key):
    algo = ALGORITHMS[key]
    data = client.get(f"/api/v1/algorithms/{key}?fund=spy").json()
    assert data["algorithm"] == key and data["fund"]["symbol"] == "SPY"
    assert data["counts"]["checked"] == len(targets.members(targets.find("SPY"))) <= config.MAX_TICKERS
    assert data["settings"]["lookback_days"] == catalog.setting(algo, "LOOKBACK_DAYS")
    assert data["texts"] == algo.module.TEXTS and data["stale"] is False and data["generated_at"]
    assert all({"symbol", "name", "weight", "reason_text", "rating"} <= set(r) for r in data["top"])


@pytest.mark.parametrize("key", list(ALGORITHMS))
def test_run_on_one_stock(client, key):
    """?stock= runs the same algorithm on just that company; it lands in the same list."""
    data = client.get(f"/api/v1/algorithms/{key}?stock=aapl").json()
    assert data["kind"] == "stock" and data["stock"] == {"symbol": "AAPL", "name": "Apple Inc."}
    assert "fund" not in data and data["counts"]["checked"] == 1
    assert all(r["symbol"] == "AAPL" and r["name"] == "Apple Inc." and r["weight"] is None for r in data["top"])
    fund = client.get(f"/api/v1/algorithms/{key}?fund=SPY").json()
    assert fund["kind"] == "fund" and fund["fund"]["issuer"]
    both = client.get(f"/api/v1/algorithms/{key}?fund=SPY&stock=aapl").json()   # both: the stock wins,
    assert both["kind"] == "stock" and both["stock"]["symbol"] == "AAPL"         # as on the page


def test_one_stock_answers_match_the_fund_run(client):
    """AAPL alone gets the same P/E and rating as AAPL inside SPY (only the weight differs)."""
    [alone] = client.get("/api/v1/algorithms/pe_ratio?stock=AAPL").json()["top"]
    in_spy = next(r for r in client.get("/api/v1/algorithms/pe_ratio?fund=SPY").json()["top"]
                  if r["symbol"] == "AAPL")
    assert {k: v for k, v in alone.items() if k != "weight"} == {k: v for k, v in in_spy.items() if k != "weight"}
    assert alone["weight"] is None and in_spy["weight"]


def test_one_stock_that_doesnt_fit_is_left_out_like_in_a_fund(client):
    data = client.get("/api/v1/algorithms/fibonacci?stock=IPO").json()
    assert data["top"] == [] and data["counts"]["not_enough_data"] == data["counts"]["left_out"] == 1


@pytest.mark.parametrize("key", list(ALGORITHMS))
def test_api_errors(client, key):
    assert client.get(f"/api/v1/algorithms/{key}?fund=QQQ").status_code == 503   # no holdings source
    assert client.get(f"/api/v1/algorithms/{key}?fund=XSD").status_code == 502   # source failed
    r = client.get(f"/api/v1/algorithms/{key}?fund=ZZZ")
    assert r.status_code == 404 and "fund we recognize" in r.json()["detail"]


def test_api_unknown_stock_algorithm_and_bad_param(client):
    r = client.get("/api/v1/algorithms/fibonacci?stock=ZZZ")
    assert r.status_code == 404 and "stock we recognize" in r.json()["detail"]
    assert client.get("/api/v1/algorithms/nope?fund=SPY").status_code == 404
    r = client.get("/api/v1/algorithms/fibonacci?fund=SPY&ratio=0.6181")
    assert r.status_code == 422 and "one of" in r.json()["detail"]


# ---------------------------------------------------------------- Fibonacci
def test_fibonacci_results_are_one_ranked_list(client):
    data = client.get("/api/v1/algorithms/fibonacci?fund=SPY").json()
    c, s = data["counts"], data["settings"]
    assert s["min_gain_pct"] == config.FIB_MIN_GAIN_PCT and s["max_rally_dip"] == config.FIB_MAX_RALLY_DIP
    assert s["always_show_rating"] == config.ALWAYS_SHOW_RATING and s["max_shown"] == config.MAX_SHOWN
    assert s["ratio"] == config.FIB_RATIO
    assert c["checked"] == c["measured"] + c["left_out"]
    assert c["left_out"] == sum(c[reason] for reason in fib.EXCLUDED)    # one reason each
    assert c["not_enough_data"] == 1                                     # the brand-new listing
    assert set(fib.EXCLUDED) <= set(data["texts"]["reasons"])            # the page can label them
    top = data["top"]
    assert c["shown"] == len(top) <= max(config.MAX_SHOWN, sum(data["ratings"][str(n)] for n in (3, 4, 5)))
    assert all(r["eligible"] and r["gain_pct"] >= config.FIB_MIN_GAIN_PCT for r in top)
    order = [(-r["rating"], abs(r["distance_atr"])) for r in top]
    assert order == sorted(order)                                         # best rating, then closest


def test_fibonacci_ratio_param_reaches_the_algorithm(client):
    data = client.get("/api/v1/algorithms/fibonacci?fund=SPY&ratio=0.5").json()
    assert data["settings"]["ratio"] == 0.5
    assert all(r["ratio"] == 0.5 for r in data["top"])


@pytest.mark.parametrize("always_show,shown", [(6, 2), (1, None)])        # None: every measured stock
def test_fibonacci_list_length_comes_from_config(always_show, shown):
    service = loose_fibonacci(ALWAYS_SHOW_RATING=always_show, MAX_SHOWN=2)
    data = service.results(runs.make("fibonacci", "SPY"))
    assert data["counts"]["measured"] > 2 and len(data["top"]) == (shown or data["counts"]["measured"])


# ---------------------------------------------------------------- each algorithm's own settings
def test_trend_template_rates_against_the_reference_fund(client):
    data = client.get("/api/v1/algorithms/trend_template?fund=DIA").json()
    c, top = data["counts"], data["top"]
    assert c["checked"] == c["measured"] + c["not_enough_data"] + c["below_200_day"]
    assert top and all(sorted(r["passed"] + r["failed"]) == sorted(data["texts"]["rules"]) for r in top)
    assert all((r["signal"] == "YES") == (r["rating"] >= 4) == (not r["failed"]) for r in top)
    assert all(r["rs_rating"] is None or 1 <= r["rs_rating"] <= 99 for r in top)


def test_trend_template_settings_follow_config():
    anyone = RunService(catalog=CatalogService(cfg=copy_config(config, TT_MIN_RS=1)))
    data = anyone.results(runs.make("trend_template", "DIA"))         # every RS rating is enough
    assert data["settings"]["min_rs"] == 1 and data["top"]
    assert all("relative_strength" not in r["failed"] for r in data["top"] if r["rs_rating"] is not None)


def test_rsi2_settings_follow_config():
    dear = RunService(catalog=CatalogService(cfg=copy_config(config, RSI2_MIN_PRICE=1e6)))
    data = dear.results(runs.make("rsi2_pullback", "SPY"))            # every stock is "too cheap"
    assert data["settings"]["min_price"] == 1e6 and data["top"] == []
    assert data["counts"]["low_price"] == data["counts"]["checked"] - data["counts"]["not_enough_data"]


def test_pe_ratio_rates_each_stock_against_its_own_history(client):
    data = client.get("/api/v1/algorithms/pe_ratio?fund=SPY").json()
    c, top = data["counts"], data["top"]
    by = {r["symbol"]: r for r in top}
    assert c["checked"] == c["measured"] + c["left_out"] and c["measured"] == len(top)    # all shown
    assert {"no_price": 0, "no_earnings": 2, "stale_earnings": 1, "losing_money": 1,
            "suspect_earnings": 0}.items() <= c.items()                  # BRK.B, IPO; XOM; TSLA
    assert not {"TSLA", "XOM", "BRK.B", "IPO"} & set(by)                  # left out: never listed
    aapl = by["AAPL"]                                                     # price / filed 12-month EPS
    assert aapl["eps"] == 6.0 and aapl["pe"] == round(aapl["price"] / 6.0, 2)
    assert not aapl["young"] and aapl["pe_pct"] is not None and aapl["growth_pct"] == 20.0
    assert by["MSFT"]["eps"] == 11.0 and by["MSFT"]["method"] == "ytd"
    assert by["NVDA"]["eps"] == 3.9 and by["NVDA"]["method"] == "quarters"
    assert by["GS"]["young"] and by["GS"]["reasons"] == ["new_listing"]  # found by the per-company lookup
    assert all(r["rating"] <= config.PE_YOUNG_MAX_RATING for r in top if r["young"])
    keys = [(-r["rating"], r["pe_pct"] is None, r["pe_pct"] or 0, r["symbol"]) for r in top]
    assert keys == sorted(keys)                                           # best rating, cheapest for itself
    assert all(r["name"] for r in top)


def test_pe_settings_follow_config():
    tuned = RunService(catalog=CatalogService(cfg=copy_config(
        config, EARNINGS_MAX_AGE_DAYS=1000, PE_ALWAYS_SHOW_RATING=5, PE_MAX_SHOWN=3)))
    data = tuned.results(runs.make("pe_ratio", "SPY"))                  # nothing counts as stale
    assert data["settings"]["earnings_max_age_days"] == 1000 and data["settings"]["max_shown"] == 3
    assert len(data["top"]) == 3 and data["counts"]["stale_earnings"] == 0


def test_pe_without_an_sec_identity_explains_how_to_fix_it():
    """With the real SEC source and no CONTACT_USER_AGENT: a 503 (Unavailable) that says what to set."""
    no_identity = {config.EARNINGS_SOURCE: SecEdgar(user_agent=lambda: "")}
    service = RunService(inputs=InputService(source=no_identity.get))
    with pytest.raises(Unavailable, match="CONTACT_USER_AGENT") as e:
        service.results(runs.make("pe_ratio", "DIA"))
    assert e.value.status_code == 503


# ---------------------------------------------------------------- kept, and run in the background
def test_results_are_kept_in_storage_and_served_stale_when_a_rerun_fails():
    run = runs.make("trend_template", "DIA")
    assert runs.results.peek(run) == (False, None)
    fresh = runs.results(run)
    assert runs.results.peek(run) == (True, fresh) and fresh["stale"] is False
    assert storage().read_text(f"algorithms/results/v{RESULTS_FORMAT}/trend_template/fund-DIA.json")
    runs.results.cache_clear()

    class Failing(RunService):
        def _compute(self, run):
            raise RuntimeError("Alpaca down")
    failing = Failing(cfg=copy_config(config, RESULTS_CACHE_SECONDS=0))   # the stored copy is too old
    stale = failing.results(run)
    assert stale["stale"] is True and stale["counts"] == fresh["counts"]
    with pytest.raises(RuntimeError, match="Alpaca down"):                    # nothing kept: the error
        failing.results(runs.make("trend_template", "XLK"))


# The shape RESULTS_FORMAT stands for: a fund run's fields (beyond these, an algorithm's own)
# and each row's. If this test fails, the shape changed: raise RESULTS_FORMAT in service.py so
# results kept by the old code are never served, then update the pin to match.
PINNED_FORMAT = 1
RESULT_FIELDS = {"algorithm", "compared", "counts", "fund", "generated_at", "kind", "ratings", "settings",
                 "stale", "texts", "top"}
OWN_FIELDS = {"fibonacci": {"stages"}}
ROW_FIELDS = {"eligible", "name", "previous_rating", "price", "price_date", "rating", "rating_label",
              "reason_text", "reasons", "signal", "symbol", "weight"}
OWN_ROW_FIELDS = {
    "pe_ratio": {"earnings_yield_pct", "eps", "growth_pct", "method", "pe", "pe_median", "pe_pct", "peg",
                 "period_end", "young"},
    "fibonacci": {"atr", "confluence", "distance_atr", "distance_pct", "gain_pct", "invalidation", "level",
                  "pullback_days", "pullback_low", "quiet_pullback", "rally_days", "rally_dip", "ratio",
                  "retrace", "scale", "stage", "swing_high", "swing_high_date", "swing_low",
                  "swing_low_date", "touch_high", "trend", "trend_rising", "trend_slope", "zone_high",
                  "zone_low"},
    "trend_template": {"above_low_pct", "atr_ratio", "below_high_pct", "extended_pct", "failed", "high52",
                       "low52", "ma150", "ma200", "ma50", "passed", "quiet_volume", "rising_long",
                       "rs_rating", "tight", "volume_ratio"},
    "rsi2_pullback": {"above_trend_pct", "below_exit", "cum_rsi", "dollar_volume", "down_days", "exit_sma",
                      "intraday", "recently_oversold", "rsi", "trend_rising", "trend_sma"},
}


@pytest.mark.parametrize("key", list(ALGORITHMS))
def test_results_keep_the_shape_their_format_stands_for(key):
    data = loose_fibonacci().results(runs.make(key, "SPY"))      # Fibonacci needs loose filters for rows
    changed = f"{key}'s results changed shape: raise RESULTS_FORMAT, then update this test's pin"
    assert RESULTS_FORMAT == PINNED_FORMAT, "RESULTS_FORMAT was raised: update this test's pin to match"
    assert set(data) == RESULT_FIELDS | OWN_FIELDS.get(key, set()), changed
    assert data["top"] and all(set(r) == ROW_FIELDS | OWN_ROW_FIELDS[key] for r in data["top"]), changed


def test_raising_the_results_format_leaves_older_results_unread(monkeypatch):
    """After a deploy (or a local restart) that raised RESULTS_FORMAT, results kept by the old
    code are neither served nor used as the stale fallback: a failed run is the error."""
    run = runs.make("trend_template", "DIA")
    runs.results(run)
    runs.results.cache_clear()

    class Failing(RunService):
        def _compute(self, run):
            raise RuntimeError("Alpaca down")
    monkeypatch.setattr("backend.features.algorithms.service.RESULTS_FORMAT", RESULTS_FORMAT + 1)
    with pytest.raises(RuntimeError, match="Alpaca down"):
        Failing().results(run)


def test_a_long_run_keeps_going_in_the_background():
    """Not done within RUN_WAIT_SECONDS: the visitor gets the running job (the API answers 202,
    core/replies.py), and asking again joins it instead of starting another."""
    release = threading.Event()

    class Slow(RunService):
        def _compute(self, run):
            assert release.wait(5)
            return super()._compute(run)
    slow = Slow(cfg=copy_config(config, RUN_WAIT_SECONDS=0.01))
    run = slow.make("trend_template", "DIA")
    first = slow.answer(run, "1.2.3.4")
    assert not first.done and slow.answer(run, "1.2.3.4") is first           # joins the same job
    release.set()
    assert first.future.result(5)["fund"]["symbol"] == "DIA"


def test_new_runs_per_visitor_are_limited_but_finished_ones_are_free(client, monkeypatch):
    monkeypatch.setattr(config, "NEW_RUNS_PER_MINUTE", 1)
    assert client.get("/api/v1/algorithms/rsi2_pullback?fund=DIA").status_code == 200
    assert client.get("/api/v1/algorithms/rsi2_pullback?fund=DIA").status_code == 200   # finished: free
    r = client.get("/api/v1/algorithms/rsi2_pullback?fund=XLK")                          # new work
    assert r.status_code == 429 and filled(config.BUSY_TEXT, r.json()["detail"])          # its own words


# ---------------------------------------------------------------- scheduled precompute
class Pruned:
    """Ratings that only count prune() calls."""

    def __init__(self):
        self.pruned = 0

    def prune(self):
        self.pruned += 1


class Recording(RunService):
    """Records the runs asked for instead of running them; fails the ones on `failing` funds."""

    def __init__(self, failing=(), **kw):
        super().__init__(ratings=Pruned(), **kw)
        self.ran, self.failing = [], failing

    def results(self, run):
        self.ran.append(run)
        if run.target.symbol in self.failing:
            raise RuntimeError("boom")


def test_precompute_runs_every_algorithm_and_choice():
    service = Recording(cfg=copy_config(config, PRECOMPUTE_FUNDS=["DIA", "QQQ", "ZZZ"]))   # QQQ: no source,
    service.precompute()                                                                   # ZZZ: unknown
    assert len(service.ran) == sum(len(catalog.param_sets(a)) for a in catalog.all())
    assert {r.target.symbol for r in service.ran} == {"DIA"}
    assert runs.make("fibonacci", "DIA", query={"ratio": "0.5"}) in service.ran
    assert service.ratings.pruned == 1                                    # once per run, not per save


def test_precompute_keeps_going_then_reports_failures():
    buttons = {"Market": ["DIA"], "Sectors": ["XLK"]}
    service = Recording(failing={"DIA"}, cfg=copy_config(config, PRECOMPUTE_FUNDS=None, SCAN_FUNDS=buttons))
    with pytest.raises(RuntimeError, match=r"\d+ of \d+ precomputed runs failed"):
        service.precompute()
    assert "XLK" in {r.target.symbol for r in service.ran}                   # didn't stop at DIA
    assert service.ratings.pruned == 1                                       # pruned all the same


def test_the_feature_registers_its_job_and_no_outside_image_host():
    """Initials only (LOGO_URL ""): the page CSP lets visitors' browsers load no outside image."""
    assert runs.precompute in feature.jobs and config.LOGO_URL == "" and feature.img_sources == []


def test_results_another_copy_finished_are_free_too(monkeypatch):
    """Fresh results in storage (another copy or the precompute ran it) are answered at once,
    without counting as a new run, even when this copy's memory doesn't have them."""
    run = runs.make("rsi2_pullback", "DIA")
    computed = runs.results(run)
    runs.results.cache_clear()                                               # this copy forgot
    monkeypatch.setattr(config, "NEW_RUNS_PER_MINUTE", 1)
    runs.answer(runs.make("rsi2_pullback", "XLK"), "1.2.3.4")               # the visitor's one new run
    job = runs.answer(run, "1.2.3.4")
    assert job.done and job.result()["counts"] == computed["counts"]        # free
    with pytest.raises(TooManyRequests):
        runs.answer(runs.make("trend_template", "XLK"), "1.2.3.4")          # really new: counted
