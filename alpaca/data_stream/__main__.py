"""
Quick command-line access:
    python -m data_stream AAPL MSFT        -> snapshot table
    python -m data_stream --stream AAPL    -> live trades
"""
import sys

import pandas as pd

from . import get_snapshots, is_market_open, stream_prices

args = sys.argv[1:]
if not args:
    print(__doc__)
elif args[0] == "--stream":
    stream_prices(args[1:] or ["SPY"])
else:
    pd.set_option("display.width", 200)
    print(f"Market {'OPEN' if is_market_open() else 'CLOSED'}\n")
    print(get_snapshots(args)[["price", "change", "change_pct", "open", "high", "low", "volume", "prev_close"]])
