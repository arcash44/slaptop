"""
Algorithms logic: loads the data, runs any algorithm from algorithms/, shapes the result.

This is the only file in the feature that touches outside data:
    funds, stand-ins, holdings  -> the Funds feature's service (same answers as the Funds page)
    a single stock's name       -> data_stream's symbol list (no API call)
    daily prices                -> data_stream (Alpaca), batched, kept in memory (BarStore) so
                                   another algorithm, ratio or fund costs no new calls
    anything else an algorithm NEEDS (earnings, ...) -> INPUTS, from backend/sources/
The algorithms in algorithms/ only ever see plain data (Bars, EpsFacts), and they all run
through run().

Results are kept in storage (core/storage.py, S3 on AWS) for RESULTS_CACHE_SECONDS, so every
server copy and the scheduled precompute() share them; if a re-run fails, the last results
come back marked stale.
"""
from __future__ import annotations

import itertools
import logging
import threading
import time
from collections import OrderedDict
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from typing import Callable, Dict, Iterable, List, Mapping, Optional, Tuple

import data_stream as ds
import numpy as np
import pandas as pd

from ... import sources
from ...core.cache import ttl_cache
from ...core.errors import InvalidParam, NotFound, Unavailable
from ...core.search import clean_query
from ...core.storage import cached_download
from ..funds import service as funds
from . import config
from .algorithms import ALGORITHMS, Algorithm, Bar, Param
from .algorithms.earnings import EpsFact, Split, adjust_for_splits, is_current, ttm_eps

log = logging.getLogger(__name__)

MARKET_TZ = "America/New_York"


def market_today() -> date:
    """Today in New York, where the market is (the server's own clock is UTC on AWS)."""
    return pd.Timestamp.now(tz=MARKET_TZ).date()


# ---------------------------------------------------------------- the algorithms
def list_algorithms() -> List[dict]:
    return [a.to_dict() for a in ALGORITHMS.values()]


def get_algorithm(key: str) -> Algorithm:
    """The algorithm with this key. Raises NotFound."""
    algo = ALGORITHMS.get(key)
    if algo is None:
        raise NotFound("No such algorithm.")
    return algo


def setting(algo: Algorithm, name: str):
    """A per-algorithm config value, e.g. setting(algo, "LOOKBACK_DAYS") -> config.RSI2_LOOKBACK_DAYS."""
    return getattr(config, f"{algo.prefix}_{name}")


def settings_for(algo: Algorithm, cls, **overrides):
    """
    A Settings or Report dataclass from config.py: field <name> comes from <PREFIX>_<NAME>,
    else the shared <NAME>, else the dataclass default.
    """
    values = {}
    for name in cls.__dataclass_fields__:
        for attr in (f"{algo.prefix}_{name.upper()}", name.upper()):
            if hasattr(config, attr):
                values[name] = getattr(config, attr)
                break
    return cls(**{**values, **overrides})


def param_default(algo: Algorithm, param: Param):
    return setting(algo, param.name.upper())


def param_choices(algo: Algorithm) -> Dict[str, list]:
    """Each page-adjustable setting's buttons: {name: config <PREFIX>_<NAME>_CHOICES}."""
    return {p.name: list(setting(algo, f"{p.name.upper()}_CHOICES")) for p in algo.params}


def read_params(algo: Algorithm, query: Mapping[str, str]) -> Dict[str, float]:
    """The algorithm's page-adjustable settings from a query string, defaults filled in.
    Raises InvalidParam (HTTP 422) for a value that isn't one of its choices."""
    choices = param_choices(algo)
    try:
        return {p.name: p.parse(query[p.name], choices[p.name]) if query.get(p.name)
                else param_default(algo, p) for p in algo.params}
    except ValueError as e:
        raise InvalidParam(str(e)) from None


def config_names(algo: Algorithm) -> List[str]:
    """Every <PREFIX>_ name config.py may hold for this algorithm."""
    fields = list(algo.module.Settings.__dataclass_fields__) + list(algo.module.Report.__dataclass_fields__)
    names = [f.upper() for f in fields] + ["LOOKBACK_DAYS", "CHART_RANGE"]
    names += [n for p in algo.params for n in (p.name.upper(), f"{p.name.upper()}_CHOICES")]
    return [f"{algo.prefix}_{n}" for n in names]


def check_config() -> None:
    """Fail loudly at startup on a settings mistake that would otherwise be silently ignored:
    a misspelled <PREFIX>_ name, a missing required one, or a default that isn't a choice."""
    if config.DEFAULT_ALGORITHM not in ALGORITHMS:
        raise ValueError(f"algorithms config: DEFAULT_ALGORITHM {config.DEFAULT_ALGORITHM!r} "
                         f"isn't one of {', '.join(ALGORITHMS)}")
    by_prefix = {a.prefix: a for a in ALGORITHMS.values()}
    for name in dir(config):
        algo = by_prefix.get(name.split("_", 1)[0])
        if algo and name.isupper() and name not in config_names(algo):
            raise ValueError(f"algorithms config: {name} isn't a setting of {algo.key} "
                             f"(known: {', '.join(config_names(algo))})")
    for algo in ALGORITHMS.values():
        for required in ("LOOKBACK_DAYS", "CHART_RANGE"):
            if not hasattr(config, f"{algo.prefix}_{required}"):
                raise ValueError(f"algorithms config: {algo.prefix}_{required} is missing")
        for p in algo.params:
            if param_default(algo, p) not in param_choices(algo)[p.name]:
                raise ValueError(f"algorithms config: {algo.prefix}_{p.name.upper()} must be one of "
                                 f"{algo.prefix}_{p.name.upper()}_CHOICES")


# ---------------------------------------------------------------- what to run on
def resolve_fund(symbol: str):
    return funds.resolve_fund(symbol) if symbol else None


def resolve_stock(symbol: str) -> Optional[dict]:
    """A listed company (not a fund) by ticker: {"symbol", "name"}, or None."""
    company = ds.get_company(symbol) if symbol else None
    if company is None or funds.is_fund_name(company.get("name", "")):
        return None
    return {"symbol": company["symbol"], "name": company["display_name"]}


def target_for(symbol: str) -> Optional[dict]:
    """What a ticker can be run on, as page URL query values: {"fund": X} (its holdings) or
    {"stock": X} (just that company). None for a ticker we don't know."""
    fund = resolve_fund(symbol)
    if fund:
        return {"fund": fund.symbol}
    stock = resolve_stock(symbol)
    return {"stock": stock["symbol"]} if stock else None


def resolve_target(query: str) -> Optional[dict]:
    """
    What the "Run on" search box means (target_for). An exact ticker wins; otherwise the best
    name match, fund or stock (the same search as the site's main search bar). None if nothing
    matches.
    """
    query = clean_query(query)
    if not query:
        return None
    best = ds.resolve_symbol(query)
    return target_for(query) or (target_for(best) if best else None)


def has_holdings(fund) -> bool:
    return funds.has_holdings(fund)


def scan_funds() -> List[dict]:
    """The fund buttons from config.SCAN_FUNDS, grouped: [{"group", "funds": [...]}], in order."""
    groups: Dict[str, List[dict]] = {}
    for sf in config.SCAN_FUNDS:
        f = funds.resolve_fund(sf.symbol)
        if f:
            groups.setdefault(sf.group, []).append({
                "symbol": f.symbol, "label": sf.label, "name": f.name,
                "available": funds.has_holdings(f), "stands_in_for": list(funds.stands_in_for(f.symbol))})
    return [{"group": g, "funds": fs} for g, fs in groups.items()]


def stand_in(symbol: str) -> Optional[dict]:
    """For a popular fund we can't get holdings for (e.g. QQQ), the fund to run instead,
    labeled as its button if it has one: {"symbol", "label"}."""
    alt = funds.stand_in(symbol)
    if alt is None:
        return None
    label = next((sf.label for sf in config.SCAN_FUNDS if sf.symbol == alt.symbol), alt.name)
    return {"symbol": alt.symbol, "label": label}


def _constituents(fund_symbol: str) -> List[dict]:
    """The fund's largest holdings that are tradable stocks, up to MAX_TICKERS, by weight."""
    holdings = funds.get_holdings(fund_symbol)["holdings"]
    seen, out = set(), []
    for h in holdings:
        if h["has_page"] and h["symbol"] and h["symbol"] not in seen:
            seen.add(h["symbol"])
            out.append(h)
        if len(out) >= config.MAX_TICKERS:
            break
    return out


# ---------------------------------------------------------------- prices
def load_daily_bars(symbols: List[str], days: int) -> Dict[str, List[Bar]]:
    """Daily bars for many symbols in one batched request (about 1 API call per 40 stocks-years)."""
    if not symbols:
        return {}
    df = ds.get_bars(symbols, "1Day", start=f"{days}d")
    out: Dict[str, List[Bar]] = {s: [] for s in symbols}
    if df.empty:
        return out
    if "symbol" not in df.index.names:          # single symbol: no symbol level
        df = df.assign(symbol=symbols[0]).set_index("symbol", append=True).swaplevel()
    for (sym, ts), o, h, l, c in zip(df.index, df["open"], df["high"], df["low"], df["close"]):
        out.setdefault(sym, []).append(Bar(ts.date(), float(o), float(h), float(l), float(c)))
    return out


@dataclass(frozen=True)
class _Prices:
    """One company's daily bars, compact: day numbers and an (n, 4) open/high/low/close array."""
    loaded: float                   # time.monotonic() when downloaded
    days: int                       # calendar days of history asked for
    ordinals: np.ndarray
    ohlc: np.ndarray

    @classmethod
    def pack(cls, bars: List[Bar], days: int) -> "_Prices":
        return cls(time.monotonic(), days, np.array([b.date.toordinal() for b in bars], dtype=np.int32),
                   np.array([[b.open, b.high, b.low, b.close] for b in bars], dtype=np.float64).reshape(-1, 4))

    def bars(self, since: date) -> List[Bar]:
        first = int(np.searchsorted(self.ordinals, since.toordinal()))
        return [Bar(date.fromordinal(int(d)), *map(float, row))
                for d, row in zip(self.ordinals[first:], self.ohlc[first:])]


class BarStore:
    """
    Daily prices per company, kept in this server's memory for max_age seconds. Each company is
    kept once, at the longest history asked for; shorter requests get the recent end of it. So
    after one Fibonacci run on SPTM (5 years), every other algorithm, ratio or fund among those
    1,500 companies costs no Alpaca calls. Holds at most max_symbols companies (oldest dropped).
    """

    def __init__(self, load: Callable[[List[str], int], Dict[str, List[Bar]]],
                 max_age: float, max_symbols: int):
        self._load, self.max_age, self.max_symbols = load, max_age, max_symbols
        self._prices: "OrderedDict[str, _Prices]" = OrderedDict()
        self._lock = threading.Lock()           # guards _prices
        self._loading = threading.Lock()        # one download at a time: a second run waits, then
                                                # finds most of its companies already here

    def _missing(self, symbols: Iterable[str], days: int) -> List[str]:
        now = time.monotonic()
        with self._lock:
            return [s for s in symbols if s not in self._prices or self._prices[s].days < days
                    or now - self._prices[s].loaded > self.max_age]

    def get(self, symbols: List[str], days: int) -> Dict[str, List[Bar]]:
        with self._loading:
            missing = self._missing(symbols, days)
            if missing:
                loaded = self._load(missing, days)
                with self._lock:
                    for s in missing:
                        self._prices[s] = _Prices.pack(loaded.get(s, []), days)
            with self._lock:
                for s in symbols:
                    self._prices.move_to_end(s)
                wanted = set(symbols)
                for s in [s for s in self._prices if s not in wanted][:max(0, len(self._prices) - self.max_symbols)]:
                    del self._prices[s]
                kept = {s: self._prices[s] for s in symbols}
        since = market_today() - timedelta(days=days)
        return {s: p.bars(since) for s, p in kept.items()}

    def clear(self) -> None:
        with self._lock:
            self._prices.clear()


bar_store = BarStore(lambda symbols, days: load_daily_bars(symbols, days),
                     config.BARS_CACHE_SECONDS, config.BARS_CACHE_MAX_SYMBOLS)


# ---------------------------------------------------------------- other inputs (NEEDS)
@ttl_cache(seconds=config.SPLITS_REFRESH_HOURS * 3600, prefix="algorithms.splits")
def recent_splits() -> Dict[str, List[list]]:
    """Every company's stock splits in the last SPLITS_LOOKBACK_DAYS: {symbol: [[ex_date, ratio]]}.
    One market-wide request (splits are rare)."""
    df = ds.get_splits(None, start=f"{config.SPLITS_LOOKBACK_DAYS}d")
    out: Dict[str, List[list]] = {}
    if df.empty:
        return out
    for sym, ex, ratio in zip(df["symbol"], df["ex_date"], df["ratio"]):
        out.setdefault(str(sym), []).append([pd.Timestamp(ex).date().isoformat(), float(ratio)])
    return out


def load_earnings(symbols: List[str], bars: Mapping[str, List[Bar]]) -> Dict[str, List[EpsFact]]:
    """
    Filed EPS for each company (config.EARNINGS_SOURCE), in today's shares. The cheap bulk
    download first; companies it can't give a current twelve-month EPS for (as of their price
    date) are then looked up one by one, and both sets of figures are kept (per-company first:
    it's complete and has the latest restatements). Companies that split recently are always
    looked up one by one: only those figures say when they were filed, which is what tells
    whether a figure is in pre- or post-split shares (earnings.adjust_for_splits).
    """
    source = sources.get_source(config.EARNINGS_SOURCE)
    if source is None:
        raise Unavailable(f"P/E needs an earnings source, and EARNINGS_SOURCE "
                          f"({config.EARNINGS_SOURCE!r}) isn't one.")
    today, max_age = market_today(), config.EARNINGS_REFRESH_HOURS * 3600
    wanted = set(symbols)
    splits = {sym: [Split(date.fromisoformat(d), r) for d, r in rows]
              for sym, rows in recent_splits().items() if sym in wanted}

    def eps(found: Dict[str, list]) -> Dict[str, List[EpsFact]]:
        return {sym: [EpsFact(f.start, f.end, f.value, f.filed) for f in fs] for sym, fs in found.items()}

    def as_of(sym: str) -> date:
        return bars[sym][-1].date if bars.get(sym) else today

    facts = eps(source.bulk_facts(symbols, config.EARNINGS_CONCEPTS, today, max_age))
    gaps = [s for s in symbols if s in splits or not is_current(
        ttm_eps(facts.get(s, [])), as_of(s), config.EARNINGS_MAX_AGE_DAYS)]
    for sym, more in eps(source.company_facts(gaps, config.EARNINGS_CONCEPTS, max_age)).items():
        facts[sym] = more if sym in splits else more + facts.get(sym, [])
    for sym in splits:
        if sym in facts:
            facts[sym] = adjust_for_splits(facts[sym], splits[sym])
    return facts


# What an algorithm can list in NEEDS: name -> loader(symbols, bars) -> {symbol: data}.
INPUTS: Dict[str, Callable[[List[str], Mapping[str, List[Bar]]], Dict[str, list]]] = {
    "earnings": load_earnings,
}


# ---------------------------------------------------------------- run
@dataclass(frozen=True)
class Universe:
    """The companies one run checks: a fund's holdings, or a single stock."""
    kind: str                       # "fund" or "stock"
    symbol: str
    name: str
    members: Dict[str, dict]        # symbol -> {"name", "weight"} (weight: in the fund; None for a stock)
    issuer: str = ""

    def to_dict(self) -> dict:
        info = {"symbol": self.symbol, "name": self.name}
        return {"kind": self.kind, self.kind: {**info, **({"issuer": self.issuer} if self.kind == "fund" else {})}}


def target(fund_symbol: str = "", stock: str = "") -> Tuple[str, str]:
    """("fund", SYMBOL) or ("stock", SYMBOL), canonical, without loading anything slow.
    stock= wins. Raises NotFound for an unknown ticker."""
    if stock:
        company = resolve_stock(stock)
        if company is None:
            raise NotFound(f"{stock.upper()} isn't a stock we recognize.")
        return "stock", company["symbol"]
    fund = funds.resolve_fund(fund_symbol)
    if fund is None:
        raise funds.not_a_fund(fund_symbol)
    return "fund", fund.symbol


def universe(fund_symbol: str = "", stock: str = "") -> Universe:
    """A fund's largest holdings, or just one stock. Raises NotFound for an unknown ticker."""
    kind, symbol = target(fund_symbol, stock)
    if kind == "stock":
        company = resolve_stock(symbol)
        return Universe("stock", company["symbol"], company["name"],
                        {company["symbol"]: {"name": company["name"], "weight": None}})
    fund = funds.resolve_fund(symbol)
    members = {h["symbol"]: {"name": h["name"], "weight": h["weight"]} for h in _constituents(fund.symbol)}
    return Universe("fund", fund.symbol, fund.name, members, fund.issuer)


def run_key(algo_key: str, fund_symbol: str = "", stock: str = "", **params) -> str:
    """A name for one run (algorithm, target, settings): its background job and stored results."""
    kind, symbol = target(fund_symbol, stock)
    return f"{algo_key}/{kind}-{symbol}" + "".join(f"-{k}={v:g}" for k, v in sorted(params.items()))


def run(algo_key: str, fund_symbol: str = "", stock: str = "", **params) -> dict:
    """
    Run an algorithm over a fund's companies, or (stock=) on one company. `params` are its
    page-adjustable settings (read_params; e.g. ratio=0.5 for Fibonacci). The result lists are
    the algorithm's GROUPS, each row with the company's name and fund weight added; "stale"
    is True when the latest re-run failed and these are the last results kept.

    Raises NotFound (unknown algorithm, fund or stock), HoldingsUnavailable, SourceError,
    or an input's own error (e.g. the SEC unreachable for earnings), when nothing is kept.
    """
    algo = get_algorithm(algo_key)
    kind, symbol = target(fund_symbol, stock)
    return _run(algo.key, kind, symbol, **params)


def peek(algo_key: str, fund_symbol: str = "", stock: str = "", **params) -> Tuple[bool, Optional[dict]]:
    """(True, results) if this run's results are in memory right now, else (False, None)."""
    kind, symbol = target(fund_symbol, stock)
    return _run.peek(algo_key, kind, symbol, **params)


@ttl_cache(seconds=config.RESULTS_MEMORY_SECONDS, prefix="algorithms.run", wait=config.RUN_TIMEOUT_SECONDS)
def _run(algo_key: str, kind: str, symbol: str, **params) -> dict:
    key = f"algorithms/results/{run_key(algo_key, **{('stock' if kind == 'stock' else 'fund_symbol'): symbol}, **params)}.json"
    got = cached_download(key, config.RESULTS_CACHE_SECONDS, lambda: _compute(algo_key, kind, symbol, params))
    return {**got.value, "stale": got.stale}


def _compute(algo_key: str, kind: str, symbol: str, params: Mapping[str, float]) -> dict:
    algo = ALGORITHMS[algo_key]
    target_ = universe(**{("stock" if kind == "stock" else "fund_symbol"): symbol})
    settings = settings_for(algo, algo.module.Settings, **params)
    options = settings_for(algo, algo.module.Report)
    lookback = setting(algo, "LOOKBACK_DAYS")

    symbols = list(target_.members)
    with ds.bulk():                              # its own share of the Alpaca budget: stock pages
        bars = bar_store.get(symbols, lookback)  # stay quick while a big scan downloads
        inputs = {need: INPUTS[need](symbols, bars) for need in algo.module.NEEDS}
    results = algo.module.check_watchlist(bars, settings, **inputs)
    body = algo.module.report(results, options)
    for group in algo.module.GROUPS:
        body[group] = [{**row, "name": target_.members.get(row["symbol"], {}).get("name", row["symbol"]),
                        "weight": target_.members.get(row["symbol"], {}).get("weight")} for row in body[group]]
    return {
        "algorithm": algo.key,
        "layout": algo.layout,
        **target_.to_dict(),
        "settings": {**asdict(settings), **asdict(options),
                     "max_tickers": config.MAX_TICKERS, "lookback_days": lookback},
        "generated_at": pd.Timestamp.now(tz=MARKET_TZ).isoformat(timespec="seconds"),
        **body,
    }


# ---------------------------------------------------------------- scheduled precompute
def param_sets(algo: Algorithm) -> List[Dict[str, float]]:
    """Every combination of the algorithm's page buttons (one run each)."""
    choices = param_choices(algo)
    names = [p.name for p in algo.params]
    return [dict(zip(names, combo)) for combo in itertools.product(*(choices[n] for n in names))]


def precompute() -> None:
    """Run every algorithm, at every setting choice, on the PRECOMPUTE_FUNDS (default: every
    fund button), so visitors find results ready. Scheduled by `python -m server.warm`.
    Keeps going past a failure; raises at the end if anything failed."""
    symbols = config.PRECOMPUTE_FUNDS or [sf.symbol for sf in config.SCAN_FUNDS]
    failed = total = 0
    for symbol in symbols:
        fund = funds.resolve_fund(symbol)
        if fund is None or not funds.has_holdings(fund):
            continue
        for algo in ALGORITHMS.values():
            for params in param_sets(algo):
                total += 1
                try:
                    run(algo.key, fund.symbol, **params)
                except Exception:  # noqa: BLE001 - one fund's failure mustn't stop the others
                    failed += 1
                    log.exception("Precompute of %s on %s %s failed", algo.key, fund.symbol, params)
    if failed:
        raise RuntimeError(f"{failed} of {total} precomputed runs failed")
