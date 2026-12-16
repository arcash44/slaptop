"""
Prices for the algorithms (price_service.py): batched downloads per series, cleaned once and
kept in memory, today's volume only once the session closes, and downloads tracked per company
so runs never wait for companies they don't need.
"""
import math
import threading
from datetime import date, timedelta

import pandas as pd
import pytest

from backend.core import clock, storage
from backend.core.errors import UpstreamError
from backend.features.algorithms import config, price_service
from backend.features.algorithms.algorithms import ALGORITHMS, Bar, PriceSeries
from backend.features.algorithms.catalog_service import catalog
from backend.features.algorithms.price_service import DAILY, NO_BARS, WEEKLY_SPLIT, PriceService
from backend.features.algorithms.run import Run
from backend.features.algorithms.service import RunService
from backend.features.algorithms.target_service import targets
from backend.sources.market import market
from fakes import copy_config


class Market:
    """The fake Alpaca's market, counting bars() calls (and where each starts); a download of
    `gated` waits for `go`. The session is over (`closed`) unless told otherwise."""

    def __init__(self, gated=(), fail=False, closed=True):
        self.calls, self.asked, self.gated, self.fail, self.closed = [], [], set(gated), fail, closed
        self.starts = []
        self.started, self.go = threading.Event(), threading.Event()

    def bars(self, symbols, timeframe, start, end=None, adjust="all"):
        self.calls.append(list(symbols))
        self.asked.append((timeframe, adjust))
        self.starts.append(start)
        if self.gated & set(symbols):
            self.started.set()
            assert self.go.wait(5)
            if self.fail:
                raise RuntimeError("Alpaca down")
        return market.bars(symbols, timeframe, start, end, adjust)

    def session_closed(self, day):
        return self.closed

    def __getattr__(self, name):
        return getattr(market, name)


def settings(max_age=60, max_symbols=3):
    return copy_config(config, BARS_CACHE_SECONDS=max_age, BARS_CACHE_MAX_SYMBOLS=max_symbols)


def in_thread(work):
    """Run work() in a thread; the thread's .result is what it returned or raised."""
    def target():
        try:
            thread.result = work()
        except Exception as e:               # noqa: BLE001 - handed back to the test
            thread.result = e
    thread = threading.Thread(target=target)
    thread.start()
    return thread


def test_download_reads_one_or_many_symbols():
    prices = PriceService()
    one = prices.bars(["AAPL"], 30)                                  # single symbol: no symbol level
    assert set(one) == {"AAPL"} and one["AAPL"].close[0] > 0
    many = prices.bars(["MSFT", "NVDA", "ZZZZ"], 30)
    assert many["ZZZZ"] == NO_BARS and len(many["MSFT"]) == len(many["NVDA"]) > 10
    assert prices.bars([], 30) == {}


def test_bars_carry_volume_and_each_series_its_own_bars():
    alpaca = Market()
    prices = PriceService(alpaca)
    daily = prices.bars(["AAPL"], 60)["AAPL"]
    weekly = prices.bars(["AAPL"], 60, WEEKLY_SPLIT)["AAPL"]
    assert alpaca.asked == [("1Day", "all"), ("1Week", "split")]       # its timeframe and adjustment
    assert (daily.volume > 0).all() and len(weekly) < len(daily) / 3
    assert all(weekly.date(i).weekday() == 0 for i in range(len(weekly)))   # a week's bar is on its Monday
    assert prices.bars(["AAPL"], 60, DAILY)["AAPL"] == daily and len(alpaca.calls) == 2   # each kept
    assert set(prices._prices) == {("daily", "AAPL"), ("weekly-split", "AAPL")}
    assert storage.read_json(PriceService._key("AAPL", WEEKLY_SPLIT))["bars"]


@pytest.mark.parametrize("closed", [True, False])
def test_todays_volume_is_known_only_once_the_session_closes(closed):
    """While the market is open, today's volume covers part of the day (and its last minutes come
    from IEX alone): it's None until the close. Earlier days always have theirs."""
    today = clock.market_today()
    earlier, latest = Bar(today - timedelta(days=1), 10, 11, 9, 10, 500.0), Bar(today, 10, 11, 9, 10, 80.0)
    bars = PriceSeries.of([earlier, latest])
    got = PriceService(Market(closed=closed))._partial({"AAPL": bars}, today, DAILY)["AAPL"]
    assert got == PriceSeries.of([earlier, latest if closed else Bar(today, 10, 11, 9, 10, None)])
    downloaded = PriceService(Market(closed=closed)).bars(["AAPL"], 30)["AAPL"]   # every download does it
    known = ~pd.isna(downloaded.volume)
    assert (known == (closed | (downloaded.days < today.toordinal()))).all()


def test_the_bar_still_forming_is_todays_or_this_weeks():
    wednesday = date(2026, 12, 9)
    assert DAILY.current_start(wednesday) == wednesday
    assert WEEKLY_SPLIT.current_start(wednesday) == date(2026, 12, 7)            # that week's Monday
    assert WEEKLY_SPLIT.current_start(date(2026, 12, 7)) == date(2026, 12, 7)


class Weeks(Market):
    """Weekly bars stamped on their Mondays (as Alpaca's), the current week's close `latest`."""

    def __init__(self, latest):
        super().__init__(closed=True)
        self.latest = latest

    def bars(self, symbols, timeframe, start, end=None, adjust="all"):
        self.calls.append(list(symbols))
        self.asked.append(start)
        mondays = [date(2026, 11, 23), date(2026, 11, 30), date(2026, 12, 7)]
        if isinstance(start, date):                                    # a refresh: from that day on
            mondays = [m for m in mondays if m >= start]
        index = pd.MultiIndex.from_tuples([("AAPL", pd.Timestamp(m)) for m in mondays], names=["symbol", "timestamp"])
        closes = [100.0, 101.0, self.latest][-len(mondays):]
        return pd.DataFrame({"open": closes, "high": closes, "low": closes, "close": closes,
                             "volume": [1e6] * len(mondays)}, index=index)


def test_the_current_week_is_never_stored_as_final(monkeypatch):
    """On a Wednesday the week's bar (stamped Monday) is still forming: it isn't stored, its
    volume is unknown, and a later refresh asks for the whole week again, not just today."""
    monkeypatch.setattr(price_service.clock, "market_today", lambda: date(2026, 12, 9))
    first = PriceService(Weeks(latest=102.0)).bars(["AAPL"], 30, WEEKLY_SPLIT)["AAPL"]
    stored = storage.read_json(PriceService._key("AAPL", WEEKLY_SPLIT))["bars"]
    assert [date.fromordinal(d) for d, *_ in stored] == [date(2026, 11, 23), date(2026, 11, 30)]
    assert first.date(-1) == date(2026, 12, 7) and math.isnan(first.volume[-1])
    later = Weeks(latest=104.0)                                                    # the week moved on
    again = PriceService(later).bars(["AAPL"], 30, WEEKLY_SPLIT)["AAPL"]
    assert later.asked == [date(2026, 12, 7)] and again.close[-1] == 104.0
    assert again[:-1] == first[:-1]                                                # finished weeks: stored


def test_prices_are_cleaned_once_as_they_are_kept():
    """Algorithms get clean bars (oldest first, one per date, valid prices): the price service
    cleans them as it keeps them (PriceSeries.clean)."""
    day = clock.market_today() - timedelta(days=5)
    good, later = Bar(day, 10, 11, 9, 10, 500.0), Bar(day + timedelta(days=1), 10, 11, 9, 10, 100.0)
    dirty = [Bar(day + timedelta(days=1), 12, 13, 11, 12, 100.0), later, good,   # a repeat: the later one
             Bar(day + timedelta(days=2), math.nan, 0, -1, 10, 1.0),           # missing and invalid prices
             Bar(day + timedelta(days=3), 10, 9, 11, 10, 1.0),                 # high below low
             Bar(day + timedelta(days=4), 10, 11, 9, 10, -5.0)]                # negative volume
    kept = PriceSeries.of(dirty)
    assert [kept.date(i) for i in range(len(kept))] == [day, day + timedelta(days=1)]
    assert kept == PriceSeries.of([good, later])
    unknown = PriceSeries.of([Bar(day, 10, 11, 9, 10, None)])          # today's, while open: kept
    assert len(unknown) == 1 and math.isnan(unknown.volume[0])
    assert kept != unknown and kept != "not a series"


def test_no_prices_at_all():
    class Empty(Market):
        def bars(self, *a, **k):
            return pd.DataFrame()
    assert PriceService(Empty()).bars(["AAPL"], 30) == {"AAPL": NO_BARS}


def test_keeps_the_longest_history_and_a_size_cap():
    alpaca = Market()
    prices = PriceService(alpaca, settings())
    short = prices.bars(["AAPL", "MSFT"], 30)
    assert len(short["AAPL"]) > 10 and alpaca.calls == [["AAPL", "MSFT"]]
    longer = prices.bars(["AAPL"], 90)                                # more history: reloaded
    assert len(longer["AAPL"]) > len(short["AAPL"]) and alpaca.calls[-1] == ["AAPL"]
    since = clock.market_today() - timedelta(days=30)
    sliced = prices.bars(["AAPL"], 30)["AAPL"]                        # shorter: sliced, no download
    assert sliced == longer["AAPL"].since(since) and len(alpaca.calls) == 2
    prices.bars(["NVDA", "GS"], 30)                                   # 4 companies > cap of 3
    assert set(prices._prices) == {("daily", s) for s in ("AAPL", "NVDA", "GS")}   # least recently used left
    prices.cfg = settings(max_age=0)                                        # everything kept is too old
    prices.bars(["GS"], 30)
    assert alpaca.calls[-1] == ["GS"]
    capped = PriceService(alpaca, settings(max_symbols=1))
    assert capped.bars(["IPO", "ZZZZ"], 30)["ZZZZ"] == NO_BARS   # over the cap: all returned


# ---------------------------------------------------------------- earlier days, in storage
def stored_on(day: date, symbols=("AAPL", "MSFT"), series=DAILY, downloaded: date = None) -> None:
    """Make each company's stored copy look as if it was stored on an earlier `day` (its window
    the same length, ending then), with only the bars that were final then, and last downloaded
    in full on `downloaded` (default: that day)."""
    for symbol in symbols:
        key = PriceService._key(symbol, series)
        kept = storage.read_json(key)
        final = [bar for bar in kept["bars"] if bar[0] < series.current_start(day).toordinal()]
        start = date.fromisoformat(kept["start"]) - (date.fromisoformat(kept["day"]) - day)
        storage.write_json(key, {**kept, "day": day.isoformat(), "start": start.isoformat(),
                                 "downloaded": (downloaded or day).isoformat(), "bars": final})


def test_earlier_days_are_shared_through_storage_for_the_day():
    """Another server copy (or the precompute) reads earlier days from storage and only asks
    Alpaca for today's bar; a longer history downloads again."""
    today = clock.market_today()
    downloaded = PriceService(Market()).bars(["AAPL", "MSFT"], 30)
    kept = storage.read_json(PriceService._key("AAPL", DAILY))
    assert set(kept) == {"day", "start", "downloaded", "bars"}
    assert kept["day"] == kept["downloaded"] == today.isoformat()
    assert kept["start"] == (today - timedelta(days=30)).isoformat()
    assert all(d < today.toordinal() for d, *_ in kept["bars"])                 # earlier days only
    alpaca = Market()
    again = PriceService(alpaca).bars(["AAPL", "MSFT"], 30)
    assert again == downloaded and alpaca.calls == [["AAPL", "MSFT"]] and alpaca.starts == [today]
    PriceService(alpaca).bars(["AAPL"], 90)                          # longer: the stored copy is too short
    assert alpaca.starts[-1] == today - timedelta(days=90)
    assert storage.read_json(PriceService._key("AAPL", DAILY))["start"] == (today - timedelta(days=90)).isoformat()


def test_an_earlier_days_copy_is_extended_with_one_short_request():
    """Stored on an earlier day, with no split or dividend since: one batched request from that
    day on, and the same bars as a full download. The copy is then stored again, as of today,
    still last downloaded in full when it was."""
    today = clock.market_today()
    full = PriceService(Market()).bars(["AAPL", "MSFT"], 30)
    stored_on(today - timedelta(days=3))
    alpaca = Market()
    extended = PriceService(alpaca).bars(["AAPL", "MSFT"], 30)
    assert alpaca.calls == [["AAPL", "MSFT"]] and alpaca.starts == [today - timedelta(days=3)]
    assert extended == full
    kept = storage.read_json(PriceService._key("AAPL", DAILY))
    assert kept["day"] == today.isoformat() and kept["start"] == (today - timedelta(days=30)).isoformat()
    assert kept["downloaded"] == (today - timedelta(days=3)).isoformat()
    assert [d for d, *_ in kept["bars"]] == full["AAPL"].before(today).days.tolist()


def test_an_extended_copy_keeps_its_length_in_storage_and_memory():
    """Extending moves a copy's window forward (its first day by the days since it was stored),
    so neither the stored file nor the kept prices grow by a bar a day."""
    today = clock.market_today()
    PriceService(Market()).bars(["AAPL"], 40)
    stored_on(today - timedelta(days=3), symbols=["AAPL"])
    key = PriceService._key("AAPL", DAILY)
    storage.write_json(key, {**storage.read_json(key), "start": (today - timedelta(days=33)).isoformat()})
    prices = PriceService(Market())
    prices.bars(["AAPL"], 30)
    kept = storage.read_json(key)
    assert kept["start"] == (today - timedelta(days=30)).isoformat()
    assert min(d for d, *_ in kept["bars"]) >= (today - timedelta(days=30)).toordinal()
    assert prices._prices[("daily", "AAPL")].bars.days[0] >= (today - timedelta(days=30)).toordinal()


@pytest.mark.parametrize("action,series,shifted", [
    ("dividend", DAILY, True),                       # dividends adjust the daily bars ("all")...
    ("dividend", WEEKLY_SPLIT, False),               # ...not the split-only weekly ones
    ("split", DAILY, True),
    ("split", WEEKLY_SPLIT, True),
])
def test_a_split_or_dividend_since_the_copy_downloads_that_company_in_full(fake_market, monkeypatch,
                                                                           action, series, shifted):
    today = clock.market_today()
    PriceService(Market()).bars(["AAPL", "MSFT"], 60, series)
    stored_on(today - timedelta(days=3), series=series)
    if action == "dividend":
        monkeypatch.setattr(fake_market.corporate_actions, "market_dividends", [("AAPL", 0.25, today)])
    else:
        monkeypatch.setattr(fake_market.corporate_actions, "market_splits", [("AAPL", 1, 4, today)])
    alpaca = Market()
    PriceService(alpaca).bars(["AAPL", "MSFT"], 60, series)
    extended_from = series.current_start(today - timedelta(days=3))
    if shifted:
        assert alpaca.calls == [["MSFT"], ["AAPL"]]
        assert alpaca.starts == [extended_from, today - timedelta(days=60)]
    else:
        assert alpaca.calls == [["AAPL", "MSFT"]] and alpaca.starts == [extended_from]


def test_an_action_on_the_day_of_the_last_full_download_counts_and_an_older_one_doesnt(fake_market, monkeypatch):
    """Alpaca may adjust a day's prices after that day's download, so an action on the day of the
    copy's last full download downloads in full again; one from before it was already in the copy."""
    today = clock.market_today()
    stored_day = today - timedelta(days=3)
    PriceService(Market()).bars(["AAPL", "MSFT"], 30)
    stored_on(stored_day)
    monkeypatch.setattr(fake_market.corporate_actions, "market_dividends", [
        ("AAPL", 0.25, stored_day), ("MSFT", 0.5, stored_day - timedelta(days=1))])
    alpaca = Market()
    PriceService(alpaca).bars(["AAPL", "MSFT"], 30)
    assert alpaca.calls == [["MSFT"], ["AAPL"]]


def test_an_action_recorded_after_a_later_extension_still_downloads_in_full(fake_market, monkeypatch):
    """Downloaded in full 3 days ago and extended yesterday; then Alpaca records a dividend that
    took effect 2 days ago. It's after the last full download, so the company downloads in full."""
    today = clock.market_today()
    PriceService(Market()).bars(["AAPL", "MSFT"], 30)
    stored_on(today - timedelta(days=1), downloaded=today - timedelta(days=3))
    monkeypatch.setattr(fake_market.corporate_actions, "market_dividends",
                        [("AAPL", 0.25, today - timedelta(days=2))])
    alpaca = Market()
    PriceService(alpaca).bars(["AAPL", "MSFT"], 30)
    assert alpaca.calls == [["MSFT"], ["AAPL"]]
    assert alpaca.starts[-1] == today - timedelta(days=30)
    assert storage.read_json(PriceService._key("AAPL", DAILY))["downloaded"] == today.isoformat()


def test_a_history_first_downloaded_more_than_the_limit_ago_downloads_in_full_even_if_extended_daily():
    today = clock.market_today()
    PriceService(Market()).bars(["AAPL"], 60)
    limit = config.PRICES_APPEND_MAX_DAYS
    stored_on(today - timedelta(days=1), symbols=["AAPL"], downloaded=today - timedelta(days=limit + 1))
    alpaca = Market()
    PriceService(alpaca).bars(["AAPL"], 60)
    assert alpaca.starts == [today - timedelta(days=60)]
    stored_on(today - timedelta(days=1), symbols=["AAPL"], downloaded=today - timedelta(days=limit))
    PriceService(alpaca).bars(["AAPL"], 60)                                  # at the limit: extended
    assert alpaca.starts[-1] == today - timedelta(days=1)


def test_a_copy_older_than_the_append_limit_downloads_in_full():
    today = clock.market_today()
    PriceService(Market()).bars(["AAPL"], 60)
    stored_on(today - timedelta(days=config.PRICES_APPEND_MAX_DAYS + 1), symbols=["AAPL"])
    alpaca = Market()
    PriceService(alpaca).bars(["AAPL"], 60)
    assert alpaca.starts == [today - timedelta(days=60)]
    stored_on(today - timedelta(days=config.PRICES_APPEND_MAX_DAYS), symbols=["AAPL"])   # at the limit: extended
    PriceService(alpaca).bars(["AAPL"], 60)
    assert alpaca.starts[-1] == today - timedelta(days=config.PRICES_APPEND_MAX_DAYS)


def test_without_corporate_actions_earlier_copies_download_in_full(caplog):
    """Extending needs to know nothing shifted the history: if Alpaca can't say, download in full."""
    class NoActions(Market):
        def adjustments_since(self, start, kinds):
            raise UpstreamError("Market data provider error")
    today = clock.market_today()
    PriceService(Market()).bars(["AAPL", "MSFT"], 30)
    stored_on(today - timedelta(days=1))
    alpaca = NoActions()
    with caplog.at_level("WARNING"):
        got = PriceService(alpaca).bars(["AAPL", "MSFT"], 30)
    assert alpaca.starts == [today - timedelta(days=30)] and got["AAPL"]
    assert "Corporate actions unavailable: downloading 2 companies' daily prices in full" in caplog.text


def test_a_company_with_no_new_bars_keeps_its_history():
    class Halted(Market):
        def bars(self, symbols, timeframe, start, end=None, adjust="all"):
            super().bars(symbols, timeframe, start, end, adjust)
            return pd.DataFrame()
    today = clock.market_today()
    full = PriceService(Market()).bars(["AAPL"], 30)["AAPL"]
    stored_on(today - timedelta(days=3), symbols=["AAPL"])
    kept = PriceService(Halted()).bars(["AAPL"], 30)["AAPL"]
    assert len(kept) > 10 and kept == full.before(today - timedelta(days=3))


@pytest.mark.parametrize("stamp_shift", [0, 1])      # weeks stamped on Monday, or Tuesday after a holiday
def test_weekly_bars_are_extended_across_a_monday_without_a_repeat_or_a_gap(monkeypatch, stamp_shift):
    """Stored on Friday Dec 4 (its week's bar still forming), extended on Wednesday Dec 9: the week
    of Nov 30 is asked for again, and every week appears once."""
    weeks = [date(2026, 11, 23), date(2026, 11, 30), date(2026, 12, 7)]

    class Stamped(Weeks):
        def bars(self, symbols, timeframe, start, end=None, adjust="all"):
            df = super().bars(symbols, timeframe, start, end, adjust)
            return df.set_axis(pd.MultiIndex.from_tuples(
                [(s, t + pd.Timedelta(days=stamp_shift)) for s, t in df.index], names=df.index.names))

    monkeypatch.setattr(price_service.clock, "market_today", lambda: date(2026, 12, 4))
    PriceService(Stamped(latest=102.0)).bars(["AAPL"], 30, WEEKLY_SPLIT)
    monkeypatch.setattr(price_service.clock, "market_today", lambda: date(2026, 12, 9))
    later = Stamped(latest=104.0)
    got = PriceService(later).bars(["AAPL"], 30, WEEKLY_SPLIT)["AAPL"]
    assert later.asked == [date(2026, 11, 30)]
    assert [got.date(i) for i in range(len(got))] == [w + timedelta(days=stamp_shift) for w in weeks]
    assert got.close[-1] == 104.0


def test_copies_in_an_older_format_are_never_read():
    """Stored files are kept under PRICES_FORMAT: an older version's file (the first format's
    place and shape, and v2's, without "downloaded") is simply not there for this code, so the
    company is downloaded in full once and stored in today's format."""
    today = clock.market_today()
    storage.write_json("algorithms/prices/daily/AAPL.json", {"day": today.isoformat(), "days": 30, "bars": []})
    storage.write_json("algorithms/prices/v2/daily/AAPL.json", {
        "day": today.isoformat(), "start": (today - timedelta(days=30)).isoformat(), "bars": []})
    alpaca = Market()
    assert PriceService(alpaca).bars(["AAPL"], 30)["AAPL"]
    assert alpaca.starts == [today - timedelta(days=30)]
    assert set(storage.read_json(PriceService._key("AAPL", DAILY))) == {"day", "start", "downloaded", "bars"}


def test_kept_prices_never_wait_for_another_download():
    alpaca = Market(gated={"MSFT"})
    prices = PriceService(alpaca)
    prices.bars(["AAPL"], 30)
    big_scan = in_thread(lambda: prices.bars(["MSFT"], 30))
    assert alpaca.started.wait(5)                                           # MSFT is downloading
    assert prices.bars(["AAPL"], 30)["AAPL"]                          # answered meanwhile
    alpaca.go.set()
    big_scan.join(5)
    assert big_scan.result["MSFT"]


def test_two_runs_needing_one_company_download_it_once():
    alpaca = Market(gated={"AAPL"})
    prices = PriceService(alpaca)
    first = in_thread(lambda: prices.bars(["AAPL"], 30))
    assert alpaca.started.wait(5)
    second = in_thread(lambda: prices.bars(["AAPL", "MSFT"], 30))    # MSFT its own, AAPL theirs
    second.join(0.2)
    assert second.is_alive()                                                # waiting for the AAPL download
    alpaca.go.set()
    first.join(5), second.join(5)
    assert sorted(alpaca.calls) == [["AAPL"], ["MSFT"]]
    assert first.result["AAPL"] == second.result["AAPL"] and second.result["MSFT"]
    assert prices._loading == {}


def test_a_failed_download_fails_everyone_waiting_and_leaves_nothing_in_flight():
    alpaca = Market(gated={"AAPL"}, fail=True)
    prices = PriceService(alpaca)
    first = in_thread(lambda: prices.bars(["AAPL"], 30))
    assert alpaca.started.wait(5)
    second = in_thread(lambda: prices.bars(["AAPL"], 30))
    second.join(0.2)
    alpaca.go.set()
    first.join(5), second.join(5)
    assert all(isinstance(t.result, RuntimeError) for t in (first, second))
    assert prices._loading == {} and prices._prices == {}
    with pytest.raises(RuntimeError, match="Alpaca down"):                  # nothing kept: tried again
        prices.bars(["AAPL"], 30)


def test_prices_are_downloaded_once_for_every_algorithm_ratio_and_fund():
    """Changing the algorithm, the ratio or the fund costs no new Alpaca calls."""
    alpaca = Market()
    runs = RunService(prices=PriceService(alpaca))
    spy, dia, xlk = (targets.find(s) for s in ("SPY", "DIA", "XLK"))
    runs.results(Run.of(ALGORITHMS["fibonacci"], spy, {"ratio": 0.618}))   # 5 years of prices
    assert len(alpaca.calls) == 1
    for algo, target, params in [("fibonacci", spy, {"ratio": 0.5}), ("trend_template", spy, {}),
                                 ("rsi2_pullback", dia, {}), ("pe_ratio", xlk, {})]:
        assert "counts" in runs.results(Run.of(catalog.get(algo), target, params))
    assert len(alpaca.calls) == 1                                           # all from memory
