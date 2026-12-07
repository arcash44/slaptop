"""SEC EDGAR source (backend/sources/sec_edgar.py) against a fake SEC: no network."""
from datetime import date

import pytest
import requests

from backend.sources import SourceError
from backend.sources import sec_edgar as sec
from backend.sources.sec_edgar import Fact

TICKERS = {"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
           "1": {"cik_str": 1067983, "ticker": "BRK-B", "title": "Berkshire Hathaway"}}
DILUTED, BASIC = "EarningsPerShareDiluted", "EarningsPerShareBasic"


class FakeResponse:
    def __init__(self, status=200, body=None, bad_json=False):
        self.status_code, self._body, self._bad = status, body, bad_json

    def json(self):
        if self._bad:
            raise ValueError("not json")
        return self._body


@pytest.fixture
def fake_sec(monkeypatch):
    """Routes the source's HTTP session to canned SEC answers (storage: the tests' throwaway one)."""
    monkeypatch.setattr(sec, "MIN_INTERVAL", 0)
    routes, calls = {}, []

    def get(self, url, headers):
        calls.append((url, headers["User-Agent"]))
        return routes.get(url, FakeResponse(404))

    monkeypatch.setattr(sec.http.Session, "get", get)
    routes[sec.TICKERS_URL] = FakeResponse(body=TICKERS)
    return routes, calls


def frame(concept, period, rows):
    return sec.FRAME_URL.format(concept=concept, period=period), FakeResponse(body={"data": rows})


def client():
    return sec.SecEdgar(user_agent=lambda: "slaptop test@example.com")


def test_frame_periods_cover_two_years():
    assert sec.frame_periods(date(2026, 12, 6)) == [
        "CY2026Q3", "CY2026Q2", "CY2026Q1", "CY2025Q4", "CY2025Q3", "CY2025Q2", "CY2025Q1",
        "CY2024Q4", "CY2024Q3", "CY2026", "CY2025", "CY2024"]
    assert sec.frame_periods(date(2026, 2, 1), quarters=2, years=1) == ["CY2025Q4", "CY2025Q3", "CY2026"]


def test_tickers_use_the_secs_spelling():
    assert sec.sec_ticker("brk.b") == "BRK-B" and sec.sec_ticker("AAPL") == "AAPL"


def test_bulk_facts_from_frames_with_preferred_tags_first(fake_sec):
    routes, calls = fake_sec
    routes.update([
        frame(DILUTED, "CY2026Q3", [{"cik": 320193, "start": "2026-06-28", "end": "2026-09-26", "val": 2.1},
                                    {"cik": 999, "start": "2026-07-01", "end": "2026-09-30", "val": 1.0}]),
        frame(BASIC, "CY2026Q3", [{"cik": 320193, "start": "2026-06-28", "end": "2026-09-26", "val": 2.2}]),
        frame(DILUTED, "CY2025", [{"cik": 320193, "start": "2024-09-29", "end": "2025-09-27", "val": 7.5},
                                  {"cik": 320193, "end": "2025-09-27", "val": 1.0}]),   # an instant: skipped
    ])
    out = client().bulk_facts(["AAPL", "BRK.B", "NOPE"], [DILUTED, BASIC], date(2026, 12, 6), 3600)
    assert out == {"AAPL": [Fact(date(2026, 6, 28), date(2026, 9, 26), 2.1),
                            Fact(date(2024, 9, 29), date(2025, 9, 27), 7.5),
                            Fact(date(2026, 6, 28), date(2026, 9, 26), 2.2)],   # basic after diluted
                   "BRK.B": []}                                                     # known, nothing filed
    assert all(agent == "slaptop test@example.com" for _, agent in calls)
    assert len(calls) == 1 + 2 * 12                                                 # ticker list + frames


def test_downloads_are_kept_in_storage(fake_sec):
    routes, calls = fake_sec
    p = client()
    p.bulk_facts(["AAPL"], [DILUTED], date(2026, 12, 6), 3600)
    first = len(calls)
    p.bulk_facts(["AAPL"], [DILUTED], date(2026, 12, 6), 3600)
    assert len(calls) == first                                                      # all from storage
    p.bulk_facts(["AAPL"], [DILUTED], date(2026, 12, 6), max_age=-1)               # expired: fetched again
    assert len(calls) == 2 * first


def test_company_facts_keep_the_latest_filing_per_period(fake_sec):
    routes, calls = fake_sec
    url = sec.CONCEPT_URL.format(cik=320193, concept=DILUTED)
    routes[url] = FakeResponse(body={"units": {"USD/shares": [
        {"start": "2025-01-01", "end": "2025-12-31", "val": 9.0, "filed": "2026-02-01"},
        {"start": "2025-01-01", "end": "2025-12-31", "val": 9.5, "filed": "2026-11-01"},   # restated
        {"end": "2025-12-31", "val": 1.0, "filed": "2026-02-01"},                          # instant
    ]}})
    out = client().company_facts(["AAPL", "NOPE"], [DILUTED, BASIC], 3600)
    assert out == {"AAPL": [Fact(date(2025, 1, 1), date(2025, 12, 31), 9.5, filed=date(2026, 11, 1))]}
    assert sec.CONCEPT_URL.format(cik=320193, concept=BASIC) in [u for u, _ in calls]   # 404: just none


def test_without_an_identity_the_sec_is_not_called(fake_sec):
    routes, calls = fake_sec
    with pytest.raises(sec.SecIdentityMissing, match="SEC_USER_AGENT") as e:
        sec.SecEdgar(user_agent=lambda: "").bulk_facts(["AAPL"], [DILUTED], date(2026, 12, 6), 3600)
    assert e.value.status_code == 503 and calls == []


def test_default_identity_comes_from_settings(monkeypatch):
    monkeypatch.setattr(sec, "get_settings", lambda: type("S", (), {"sec_user_agent": "app me@x.org"})())
    assert sec.SecEdgar()._user_agent() == "app me@x.org"


@pytest.mark.parametrize("answer,match", [
    (FakeResponse(403), "HTTP 403"),
    (FakeResponse(bad_json=True), "wasn't JSON"),
])
def test_bad_answers_are_upstream_errors(fake_sec, answer, match):
    routes, _ = fake_sec
    routes[sec.TICKERS_URL] = answer
    with pytest.raises(SourceError, match=match) as e:
        client().company_facts(["AAPL"], [DILUTED], 3600)
    assert e.value.status_code == 502


def test_network_failure_is_an_upstream_error(fake_sec, monkeypatch):
    def down(*a, **k):
        raise requests.ConnectionError("no route")
    monkeypatch.setattr(sec.http.Session, "get", down)
    with pytest.raises(SourceError, match="Couldn't reach the SEC"):
        client().company_facts(["AAPL"], [DILUTED], 3600)


def test_requests_are_paced(monkeypatch):
    """At least MIN_INTERVAL between requests (the SEC allows 10 a second)."""
    clock, slept = [100.0], []
    monkeypatch.setattr(sec.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(sec.time, "sleep", lambda s: slept.append(round(s, 3)))
    p = client()
    p._pace()
    p._pace()                                          # no time passed: waits the full interval
    clock[0] += 1.0
    p._pace()                                          # long enough ago: no wait
    assert slept == [sec.MIN_INTERVAL]


def test_pacing_is_shared_across_copies_when_the_cache_can_count(monkeypatch):
    """With a shared budget (Redis), the SEC's limit is counted for every copy together."""
    from backend.core import budget
    asked, slept, waits = [], [], [0.0, 0.25]
    monkeypatch.setattr(budget, "reserve", lambda name, lanes, window: asked.append((name, lanes, window))
                        or waits.pop(0))
    monkeypatch.setattr(sec.time, "sleep", slept.append)
    p = client()
    p._pace()
    p._pace()
    assert asked == [("sec", [("all", sec.SHARED_PER_SECOND)], 1.0)] * 2 and slept == [0.25]
    assert p._next_slot == 0.0                                     # the local pacing wasn't used
