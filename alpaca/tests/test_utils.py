"""data_stream._utils: time parsing, timeframes, symbol lists, feed windows, DataFrame cleanup."""
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import pytest
from alpaca.data.enums import DataFeed
from alpaca.data.timeframe import TimeFrame, TimeFrameUnit

from data_stream import _utils as u, config
from data_stream_testing import Obj


def close_to_now(t, minutes):
    return abs((u.now_utc() - timedelta(minutes=minutes) - t).total_seconds()) < 5


@pytest.mark.parametrize("text,minutes", [("now", 0), ("30m", 30), ("2h", 120), ("5d", 7200),
                                          ("3w", 30240), ("6mo", 259200), ("1y", 525600), ("10min", 10)])
def test_relative_times(text, minutes):
    assert close_to_now(u.to_utc(text), minutes)


def test_absolute_times_are_new_york_unless_zoned():
    assert u.to_utc("2025-11-03 10:30") == datetime(2025, 11, 3, 15, 30, tzinfo=timezone.utc)
    assert u.to_utc(date(2025, 7, 1)) == datetime(2025, 7, 1, 4, 0, tzinfo=timezone.utc)
    assert u.to_utc(pd.Timestamp("2025-07-01 12:00", tz="UTC")).hour == 12
    aware = datetime(2025, 1, 2, 9, tzinfo=timezone.utc)
    assert u.to_utc(aware) == aware
    today = u.to_utc("today").astimezone(u.ET)
    assert (today.hour, today.minute) == (0, 0) and today.date() == datetime.now(u.ET).date()


def test_sip_cutoff_follows_the_plan(monkeypatch):
    assert close_to_now(u.sip_cutoff(), 15.5)
    monkeypatch.setattr(config, "SIP_DELAY_MINUTES", 0)
    assert close_to_now(u.sip_cutoff(), 0)


@pytest.mark.parametrize("text,amount,unit", [
    ("1Min", 1, TimeFrameUnit.Minute), ("15min", 15, TimeFrameUnit.Minute), ("1Hour", 1, TimeFrameUnit.Hour),
    ("4h", 4, TimeFrameUnit.Hour), ("1Day", 1, TimeFrameUnit.Day), ("day", 1, TimeFrameUnit.Day),
    ("1Week", 1, TimeFrameUnit.Week), ("1Month", 1, TimeFrameUnit.Month), ("2mo", 2, TimeFrameUnit.Month),
])
def test_parse_timeframe(text, amount, unit):
    tf = u.parse_timeframe(text)
    assert (tf.amount_value, tf.unit_value) == (amount, unit)


def test_parse_timeframe_passthrough_and_errors():
    tf = TimeFrame(1, TimeFrameUnit.Day)
    assert u.parse_timeframe(tf) is tf
    with pytest.raises(ValueError, match="Unknown timeframe"):
        u.parse_timeframe("1Decade")


def test_as_list():
    assert u.as_list("aapl, msft,,") == ["AAPL", "MSFT"]
    assert u.as_list(("spy", "qqq")) == ["SPY", "QQQ"]


def test_feeds_and_windows(monkeypatch):
    now = u.now_utc()
    assert u.realtime_feed() == DataFeed.IEX
    old = u.time_windows(now - timedelta(days=2), now - timedelta(days=1))
    assert [w[2] for w in old] == [DataFeed.SIP]
    recent = u.time_windows(now - timedelta(minutes=5), now)
    assert [w[2] for w in recent] == [DataFeed.IEX]
    both = u.time_windows(now - timedelta(days=1), now)
    assert [w[2] for w in both] == [DataFeed.SIP, DataFeed.IEX] and both[0][1] == both[1][0]
    monkeypatch.setattr(config, "IS_PAID", True)
    assert u.realtime_feed() == DataFeed.SIP
    assert [w[2] for w in u.time_windows(now - timedelta(days=1), now)] == [DataFeed.SIP]


def test_tidy():
    assert u.tidy(None, True).empty and u.tidy(pd.DataFrame(), False).empty
    idx = pd.MultiIndex.from_tuples([("B", pd.Timestamp("2025-01-02 15:00", tz="UTC")),
                                     ("A", pd.Timestamp("2025-01-02 14:30", tz="UTC"))],
                                    names=["symbol", "timestamp"])
    multi = u.tidy(pd.DataFrame({"close": [2, 1]}, index=idx), single=False)
    assert list(multi.index.get_level_values("symbol")) == ["A", "B"]
    assert str(multi.index.get_level_values("timestamp").tz) == "America/New_York"
    single = u.tidy(pd.DataFrame({"close": [2, 1]}, index=idx.copy()).iloc[:1], single=True)
    assert single.index.name == "timestamp" and single.index[0].hour == 10
    flat = pd.DataFrame({"close": [1]}, index=pd.DatetimeIndex([pd.Timestamp("2025-01-02 15:00", tz="UTC")]))
    assert u.tidy(flat, single=True).index[0].hour == 10


def test_model_to_dict():
    assert u.model_to_dict(None) == {}
    t = datetime(2025, 1, 2, 15, tzinfo=timezone.utc)
    d = u.model_to_dict(Obj(symbol="X", timestamp=t))
    assert d["symbol"] == "X" and d["timestamp"].hour == 10
    assert u.model_to_dict({"a": 1}) == {"a": 1}                     # plain mappings work too
