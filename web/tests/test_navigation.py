"""
How pages connect: canonical URLs, redirects, and links between features.
Every link should land on the same canonical URL the search bar would.
"""
import re


def go(client, url):
    r = client.get(url, follow_redirects=False)
    return r.status_code, r.headers.get("location", "")


def test_search_and_links_reach_the_same_stock_page(client):
    assert go(client, "/search?q=AAPL") == (303, "/stock/AAPL")
    assert go(client, "/search?q=apple") == (303, "/stock/AAPL")
    assert go(client, "/stock/aapl") == (301, "/stock/AAPL")
    assert go(client, "/stock/BRK-B") == (301, "/stock/BRK.B")
    # The algorithms page links each company to /stock/<symbol>: that must be the
    # page search lands on, with no further redirect.
    data = client.get("/api/v1/algorithms/fibonacci?fund=DIA").json()
    for row in data["top"][:8]:
        assert go(client, f"/search?q={row['symbol']}") == (303, f"/stock/{row['symbol']}")
        assert client.get(f"/stock/{row['symbol']}", follow_redirects=False).status_code == 200


def test_funds_urls_are_canonical(client):
    assert go(client, "/funds?fund=dia") == (301, "/funds?fund=DIA")
    assert go(client, "/funds?fund=XLF") == (303, "/funds/XLF")       # not a toggle fund
    assert client.get("/funds?fund=ZZZ").status_code == 404             # friendly message, no redirect
    assert client.get("/funds/ZZZ").status_code == 404
    assert go(client, "/funds/spy") == (301, "/funds?fund=SPY")          # one URL per fund: on the bar
    assert go(client, "/funds/SPY") == (301, "/funds?fund=SPY")
    assert go(client, "/funds/xlf") == (301, "/funds/XLF")               # off the bar
    assert go(client, "/funds/search?q=dow") == (303, "/funds?fund=DIA")


def test_algorithms_urls_are_canonical(client):
    assert go(client, "/algorithms") == (307, "/algorithms/pe_ratio")
    # /algorithms?fund=X (or ?stock=X): the default algorithm on it. (The site's own links
    # use links_for() and go straight to the canonical page.)
    assert go(client, "/algorithms?fund=xlk") == (307, "/algorithms/pe_ratio?fund=XLK")
    assert go(client, "/algorithms?stock=aapl") == (307, "/algorithms/pe_ratio?stock=AAPL")
    assert go(client, "/algorithms?stock=zzz") == (307, "/algorithms/pe_ratio?stock=ZZZ")
    # Typed text only reaches a redirect if it could be a ticker, and always URL-encoded.
    assert go(client, "/algorithms?fund=SPY%26ratio%3D0.5") == (307, "/algorithms/pe_ratio")
    assert go(client, "/algorithms?fund=x%23y") == (307, "/algorithms/pe_ratio")
    assert go(client, "/algorithms/fibonacci?fund=BRK.B&ratio=0.6181") == (303, "/algorithms/fibonacci?stock=BRK.B")
    assert go(client, "/algorithms/fibonacci?fund=ZZZ&ratio=9") == (303, "/algorithms/fibonacci?fund=ZZZ")
    assert go(client, "/algorithms/fibonacci?fund=a%20b&ratio=9") == (303, "/algorithms/fibonacci")
    # One stock: canonical ticker, and each kind under its own name.
    assert go(client, "/algorithms/fibonacci?stock=aapl") == (301, "/algorithms/fibonacci?stock=AAPL")
    assert go(client, "/algorithms/fibonacci?stock=SPY") == (301, "/algorithms/fibonacci?fund=SPY")
    assert go(client, "/algorithms/fibonacci?fund=AAPL") == (301, "/algorithms/fibonacci?stock=AAPL")
    assert go(client, "/algorithms/fibonacci?stock=AAPL&ratio=0.5&x=1") == (301, "/algorithms/fibonacci?stock=AAPL&ratio=0.5")
    assert go(client, "/algorithms/fibonacci?stock=aapl&ratio=7") == (303, "/algorithms/fibonacci?stock=AAPL")
    assert go(client, "/algorithms/fibonacci?stock=zzz&ratio=7") == (303, "/algorithms/fibonacci?stock=ZZZ")
    assert go(client, "/algorithms/trend_template?fund=DIA&ratio=0.5") == (301, "/algorithms/trend_template?fund=DIA")
    assert go(client, "/algorithms/fibonacci?fund=dia") == (301, "/algorithms/fibonacci?fund=DIA")
    assert go(client, "/algorithms/fibonacci?fund=DIA&ratio=0.618") == (301, "/algorithms/fibonacci?fund=DIA")
    assert go(client, "/algorithms/fibonacci?fund=DIA&ratio=0.50") == (301, "/algorithms/fibonacci?fund=DIA&ratio=0.5")
    assert go(client, "/algorithms/fibonacci?fund=DIA&ratio=7") == (303, "/algorithms/fibonacci?fund=DIA")
    assert go(client, "/algorithms/fibonacci?ratio=abc") == (303, "/algorithms/fibonacci")
    # The run-on search: any fund or stock, by ticker or by name.
    assert go(client, "/algorithms/fibonacci/search?q=dia") == (303, "/algorithms/fibonacci?fund=DIA")
    assert go(client, "/algorithms/fibonacci/search?q=aapl") == (303, "/algorithms/fibonacci?stock=AAPL")
    assert go(client, "/algorithms/fibonacci/search?q=apple") == (303, "/algorithms/fibonacci?stock=AAPL")
    # No silent fallback to another fund:
    r = client.get("/algorithms/fibonacci?fund=ZZZ")
    assert r.status_code == 404 and "isn&#39;t a fund we recognize" in r.text and "data-algo-results" not in r.text
    r = client.get("/algorithms/fibonacci/search?q=zzzzqqqq")
    assert r.status_code == 404 and "No fund or stock matched" in r.text
    r = client.get("/algorithms/fibonacci?stock=ZZZ")
    assert r.status_code == 404 and "isn&#39;t a stock we recognize" in r.text and "data-algo-results" not in r.text
    r = client.get("/algorithms/fibonacci?fund=QQQ")                    # fund without holdings data
    assert r.status_code == 200 and "can't be run yet" in r.text and "data-algo-results" not in r.text


def test_chip_links_are_already_canonical(client):
    page = client.get("/algorithms/fibonacci?fund=DIA").text
    for href in re.findall(r'class="algos__chip" href="([^"]+)"', page):
        assert client.get(href.replace("&amp;", "&"), follow_redirects=False).status_code == 200, href


def test_pages_link_to_each_other(client):
    nav = '<a class="nav__link" href="/funds"'
    for url in ["/stock/AAPL", "/funds", "/funds/XLF", "/algorithms/fibonacci"]:
        page = client.get(url).text
        assert nav in page and 'href="/algorithms"' in page, url        # top-bar sections
    assert 'aria-current="page">Funds' in client.get("/funds").text
    spy = client.get("/stock/SPY").text
    assert 'href="/funds?fund=SPY"' in spy and 'href="/algorithms/pe_ratio?fund=SPY"' in spy
    assert 'href="/funds' not in client.get("/stock/AAPL").text.split("<main>")[1]    # not a fund
    assert 'href="/algorithms/pe_ratio?stock=AAPL"' in client.get("/stock/AAPL").text           # one stock
    fund = client.get("/funds/XLF").text
    assert 'href="/algorithms/pe_ratio?fund=XLF"' in fund and 'href="/stock/XLF"' in fund
    toggle = client.get("/funds?fund=XLK").text                         # the toggle page links too
    assert 'data-fund-links="XLK">' in toggle and 'href="/algorithms/pe_ratio?fund=XLK"' in toggle
    dia = client.get("/algorithms/fibonacci?fund=DIA").text
    assert 'href="/funds?fund=DIA"' in dia and 'href="/stock/DIA"' in dia


def test_stock_chart_range_urls(client):
    assert go(client, "/stock/AAPL?range=1M") == (301, "/stock/AAPL?range=1m")
    assert go(client, "/stock/AAPL?range=5d") == (301, "/stock/AAPL")          # default left out
    assert go(client, "/stock/AAPL?range=10y") == (301, "/stock/AAPL")         # unknown dropped
    assert go(client, "/stock/aapl?range=ytd") == (301, "/stock/AAPL?range=ytd")
    page = client.get("/stock/AAPL?range=ytd").text
    assert 'data-range="ytd"' in page
    assert re.search(r'data-range="ytd"\s+aria-pressed="true"', page)


def test_every_link_on_the_site_works(client):
    """Crawl every page reachable from the home page (and a stock, a fund, and a one-stock run):
    every internal link answers 200, and only the stable entry URLs redirect (by design)."""
    entry = re.compile(r"^/algorithms(\?(fund|stock)=[A-Z.]+)?$|^/search\?q=")
    seen, queue, broken, stray = set(), ["/", "/stock/SPY", "/funds/XLF", "/algorithms/pe_ratio?stock=AAPL"], [], []
    while queue:
        url = queue.pop()
        if url in seen:
            continue
        seen.add(url)
        r = client.get(url, follow_redirects=False)
        if r.is_redirect:
            if not entry.match(url):
                stray.append(f"{url} -> {r.headers['location']}")
            queue.append(r.headers["location"])
        elif r.status_code != 200:
            broken.append(f"{url}: {r.status_code}")
        else:
            queue += [href.replace("&amp;", "&") for href in re.findall(r'href="(/[^"]*)"', r.text)
                      if not href.startswith(("/static/", "/api/docs"))]
    assert len(seen) > 50                                                 # really crawled the site
    assert not broken, broken
    assert not stray, f"links that aren't canonical: {stray}"
