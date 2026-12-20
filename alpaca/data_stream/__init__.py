"""
data_stream: one place to get stock data from Alpaca.

    import data_stream as ds

    ds.get_price("AAPL")                         # live price
    ds.get_snapshots(["AAPL", "MSFT"])           # watchlist table
    ds.get_bars("AAPL", "5Min", start="2d")      # candles for analysis
    ds.get_price_at("AAPL", "2025-11-03 10:30")  # price at a moment
    ds.rsi(ds.get_daily("AAPL", 90))             # indicators
    ds.get_news("AAPL")                          # headlines

Modules (open these to see everything available):
    realtime    current prices, quotes, snapshots
    historical  bars, price-at-time, ticks
    live        WebSocket streaming (PriceStream)
    market      clock, calendar, symbols, movers
    events      news, dividends, splits
    symbols     search: company name or ticker -> ticker
    analysis    returns, moving averages, RSI, MACD, volatility, trend...
    config      keys, plan limits, API clients

Who uses what. The web app (../../web) uses the data functions: prices, bars, symbols, the
calendar and splits, and its setup wizard uses has_keys, keys_work and save_keys. Its
algorithms compute indicators with TA-Lib in their own package
(web/backend/features/algorithms/algorithms/indicators.py), so results there never depend on
this package's pandas versions. `analysis`, `live` (WebSocket) and `events.get_news` are for
notebooks and scripts.

Heavy batch work should run inside `with ds.bulk():` so it leaves room in the rate budget
for quick, interactive calls (see _ratelimit.py). Offline stand-ins for tests:
data_stream_testing (next to this package).
"""
import warnings as _warnings

# macOS's built-in Python uses LibreSSL, which makes urllib3 print a harmless warning.
_warnings.filterwarnings("ignore", message=".*urllib3 v2 only supports OpenSSL.*")

from . import analysis, config, events, historical, live, market, realtime, symbols  # noqa: E402,F401
from .config import MissingKeys, has_keys, keys_work, save_keys  # noqa: E402,F401
from ._ratelimit import (  # noqa: E402,F401
    WINDOW as RATE_WINDOW, RateLimitBusy, bulk, status as rate_limit_status,
    use_quick_wait_limit, use_shared_budget,
)

from .realtime import (  # noqa: E402
    get_price, get_prices, get_last_trades, get_delayed_price,
    get_quote, get_quotes, get_latest_bar,
    get_snapshot, get_snapshots,
)
from .historical import (  # noqa: E402
    get_bars, get_daily, get_intraday, get_closes,
    get_price_at, get_prices_at, get_close_on, get_change,
    get_trades, get_quote_history,
)
from .live import PriceStream, stream_prices  # noqa: E402
from .market import (  # noqa: E402
    is_market_open, get_clock, get_trading_days,
    get_asset, list_symbols, get_most_active, get_top_movers,
)
from .events import get_news, get_corporate_actions, get_dividends, get_splits  # noqa: E402
from .symbols import (  # noqa: E402
    search_symbols, search_funds, resolve_symbol, get_company, is_valid_symbol, is_fund,
    load_assets as load_symbols, is_loaded as symbols_loaded,
)
from .analysis import (  # noqa: E402
    returns, total_return, cumulative_returns,
    sma, ema, vwap, rsi, macd, momentum,
    bollinger, volatility, atr, drawdown, max_drawdown, sharpe,
    trend, crossover, correlation, summary, add_indicators, periods_per_year,
)

__version__ = "0.2.0"
