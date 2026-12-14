"""
Column guides: one info page per results column (config.COLUMN_GUIDES, routes in
algorithms/pages.py, templates in frontend/features/algorithms/templates/algorithms/guides/).
"""
from html import unescape
from pathlib import Path

import pytest

from backend.features.algorithms import config
from backend.features.algorithms.algorithms import ALGORITHMS
from backend.features.algorithms.algorithms import fibonacci as fib
from backend.features.algorithms.algorithms import pe_ratio as pe
from backend.features.algorithms.algorithms import rsi2_pullback as rsi2
from backend.features.algorithms.algorithms import trend_template as tt

GUIDES = Path(__file__).resolve().parents[1] / "frontend/features/algorithms/templates/algorithms/guides"
ALL_GUIDES = [(algo, column) for algo, guides in config.COLUMN_GUIDES.items() for column, _, _ in guides]


def columns(algo):
    """The algorithm's guides, in tab order."""
    return [column for column, _, _ in config.COLUMN_GUIDES[algo]]


def page(client, url):
    """The page's HTML, entities decoded and runs of whitespace collapsed (as a browser shows it)."""
    r = client.get(url)
    assert r.status_code == 200, (url, r.status_code)
    return " ".join(unescape(r.text).split())


# ---------------------------------------------------------------- every algorithm's guides
def test_every_listed_guide_has_a_page():
    for algo, column in ALL_GUIDES:
        assert (GUIDES / algo / f"{column}.html").exists(), (algo, column)
    assert all(title and summary for guides in config.COLUMN_GUIDES.values() for _, title, summary in guides)


def test_index_lists_every_column(client):
    html = page(client, "/algorithms/fibonacci/info")
    for column, title, summary in config.COLUMN_GUIDES["fibonacci"]:
        assert f'href="/algorithms/fibonacci/info/{column}"' in html and title in html and summary in html


@pytest.mark.parametrize("algo,column", ALL_GUIDES)
def test_every_guide_has_the_shared_frame(client, algo, column):
    """Breadcrumb, the tab bar, this tab lit, and previous / next; all keeping ?fund=DIA."""
    html = page(client, f"/algorithms/{algo}/info/{column}?fund=DIA")
    url = f"/algorithms/{algo}/info"
    assert f'href="/algorithms/{algo}?fund=DIA"' in html and f'href="{url}?fund=DIA"' in html   # breadcrumb
    tabs = columns(algo)
    assert all(f'href="{url}/{other}?fund=DIA"' in html for other in tabs)                     # the tab bar
    guide = html[html.index('<article class="guide">'):html.index("</article>")]
    assert guide.count('aria-current="page"') == 2                      # this tab + the breadcrumb
    at = tabs.index(column)                                              # previous / next
    if at > 0:
        assert f'href="{url}/{tabs[at - 1]}?fund=DIA">← ' in html
    if at + 1 < len(tabs):
        assert f'href="{url}/{tabs[at + 1]}?fund=DIA">' in html
    else:
        assert "Back to the results" in html


@pytest.mark.parametrize("algo", list(config.COLUMN_GUIDES))
def test_results_headers_link_to_their_guides(client, algo):
    html = page(client, f"/algorithms/{algo}?fund=DIA")
    for column in columns(algo):                                         # the table's headers
        assert f'href="/algorithms/{algo}/info/{column}?fund=DIA"' in html, column
    assert f'data-ratings-url="/algorithms/{algo}/info/rating?fund=DIA"' in html   # each row's rating
    assert f'href="/algorithms/{algo}/info?fund=DIA"' in html            # the "how it works" panel
    assert "<th scope=\"col\">Company</th>" in html                       # no guide: plain header


@pytest.mark.parametrize("algo", list(ALGORITHMS))
def test_rating_guide_lists_every_rating(client, algo):
    """One card per rating (its anchor, "n · name", what it means, its stars), how the list is
    chosen, and the change badge in the results' own words."""
    html = page(client, f"/algorithms/{algo}/info/rating")
    for n, rating in ALGORITHMS[algo].module.TEXTS["ratings"].items():
        assert f'id="rating-{n}"' in html and f"{n} · {rating['label']}" in html and rating["text"] in html
        assert "★" * int(n) + "☆" * (5 - int(n)) in html
    assert 'id="ranking"' in html and f"{config.ALWAYS_SHOW_RATING} stars and up" in html
    assert f"until the list has {config.MAX_SHOWN} stocks" in html
    change = config.RESULTS_TEXTS["change"]
    assert change["up"].format(n=3) in html and change["down"].format(n=4) in html and change["new"] in html
    assert "algo-rating__change--up" in html


def test_guides_keep_the_fund_and_settings_of_the_results(client):
    html = page(client, "/algorithms/fibonacci/info/level?fund=DIA&ratio=0.5")
    assert 'href="/algorithms/fibonacci?fund=DIA&ratio=0.5"' in html                     # back to the results
    assert 'href="/algorithms/fibonacci/info?fund=DIA&ratio=0.5"' in html                # the guide list
    assert 'href="/algorithms/fibonacci/info/rally?fund=DIA&ratio=0.5"' in html          # the next guide
    assert "50.0%" in html                                                              # the level it ran at
    results = page(client, "/algorithms/fibonacci?fund=DIA&ratio=0.5")                  # and the results'
    assert 'href="/algorithms/fibonacci/info/level?fund=DIA&ratio=0.5"' in results       # headers keep them
    listing = page(client, "/algorithms/fibonacci/info?stock=AAPL")
    assert 'href="/algorithms/fibonacci/info/rating?stock=AAPL"' in listing
    assert 'href="/algorithms/fibonacci?stock=AAPL"' in listing


def test_unknown_guides_are_404(client):
    assert client.get("/algorithms/fibonacci/info/nope").status_code == 404
    assert client.get("/algorithms/pe_ratio/info/nope").status_code == 404
    assert client.get("/algorithms/nope/info").status_code == 404


@pytest.mark.parametrize("url,status,expected", [
    ("/algorithms/fibonacci/info?ratio=0.1", 303, "/algorithms/fibonacci/info"),          # not a choice
    ("/algorithms/fibonacci/info?fund=dia", 301, "/algorithms/fibonacci/info?fund=DIA"),
    ("/algorithms/fibonacci/info?fund=ZZZ", 301, "/algorithms/fibonacci/info"),           # needs no target
    ("/algorithms/fibonacci/info/level?fund=ZZZ&ratio=0.5", 301, "/algorithms/fibonacci/info/level?ratio=0.5"),
    ("/algorithms/fibonacci/info/level?fund=DIA&ratio=0.618", 301, "/algorithms/fibonacci/info/level?fund=DIA"),
])
def test_guide_urls_are_canonical(client, url, status, expected):
    r = client.get(url, follow_redirects=False)
    assert (r.status_code, r.headers["location"]) == (status, expected)


# ---------------------------------------------------------------- Fibonacci's guides
def test_fibonacci_rating_guide(client):
    html = page(client, "/algorithms/fibonacci/info/rating")
    assert f"At least {config.FIB_RATING_MIN_SUPPORT} other kinds of support" in html     # live settings
    assert "for the same rating, the stock closest to its level first" in html
    assert f"at most {config.FIB_QUIET_PULLBACK_RATIO * 100:.0f}% of the rally's" in html               # the 5's
    assert f"higher than {config.FIB_RATING_TREND_DAYS} trading days ago" in html                      # confirmations


def test_stage_guide(client):
    html = page(client, "/algorithms/fibonacci/info/stage")
    for stage in fib.STAGES:
        assert f'id="stage-{stage}"' in html and f"algo-stage--{stage}" in html and fib.STAGE_LABELS[stage] in html
    assert html.count('class="sketch sketch--mini"') == len(fib.STAGES)      # a sketch of each
    assert 'id="trigger"' in html and "close above the touch day's high" in html   # the bounce trigger
    assert all(f"“{word}" in html for word in fib.CONFIRMATIONS.values())
    assert f"at most {config.FIB_QUIET_PULLBACK_RATIO * 100:g}% of" in html


def test_support_guide(client):
    html = page(client, "/algorithms/fibonacci/info/support")
    for key, text in fib.CONFLUENCE.items():
        assert f'id="support-{key}"' in html and text in html and fib.CONFLUENCE_LABELS[key] in html
    assert f"{config.FIB_SMA_DAYS}-day moving average" in html


def test_fibonacci_signal_guide(client):
    html = page(client, "/algorithms/fibonacci/info/signal")
    assert "algo-badge--yes" in html and 'id="left-out"' in html
    assert all(text in html for text in fib.REASONS.values())   # every NO reason, and every reason for being left out


@pytest.mark.parametrize("column,expected", [
    ("distance", ["+0.2 ATR", "Distance only breaks ties"]),            # samples, in the cells' own words
    ("level", ["zone $117.07–$139.17", "the level ± "]),
    ("rally", ["▲ +182%", "retracement 60%", "over 1.4 years", f"at least {round(config.FIB_SWING_FALL_PCT)}%"]),
])
def test_column_guides_show_a_sample_cell_and_its_settings(client, column, expected):
    html = page(client, f"/algorithms/fibonacci/info/{column}")
    assert 'class="sketch"' in html                                        # a picture
    for text in expected:
        assert text in html, text


# ---------------------------------------------------------------- P/E's guides
def test_pe_rating_guide(client):
    html = page(client, "/algorithms/pe_ratio/info/rating")
    assert 'id="young"' in html and f"never above {config.PE_YOUNG_MAX_RATING} stars" in html
    assert f"fewer than {config.PE_MIN_HISTORY_WEEKS} weeks" in html
    assert f"cheapest {config.PE_CHEAP_PCT:g}% of its own last {config.HISTORY_YEARS} years" in html
    assert "the stock cheapest against its own history (young companies after the rest) first" in html


def test_pe_signal_guide_lists_every_reason(client):
    html = page(client, "/algorithms/pe_ratio/info/signal")
    assert all(text in html for text in pe.REASONS.values())
    assert 'id="left-out"' in html and f"under {config.PE_MIN_PLAUSIBLE:g}" in html


@pytest.mark.parametrize("column,expected", [
    ("pe", ["18.4", f"over {config.PE_MAX_MEANINGFUL:g} is rated 1"]),
    ("pe_range", ["18th percentile", "median 24.1", pe.TEXTS["pe_range"]["young"],
                  f"{config.PE_QUARTER_REPORT_LAG_DAYS} days after it ends"]),
    ("growth", ["PEG", f"Down more than {-config.PE_TRAP_DECLINE_PCT:g}%"]),
])
def test_pe_column_guides_show_a_sample_and_their_settings(client, column, expected):
    html = page(client, f"/algorithms/pe_ratio/info/{column}")
    for text in expected:
        assert text in html, text


# ---------------------------------------------------------------- RSI(2)'s guides
def test_rsi2_rating_and_signal_guides(client):
    html = page(client, "/algorithms/rsi2_pullback/info/rating")
    assert f"add up to at most {config.RSI2_DEEP_CUM_RSI:g}" in html and rsi2.TEXTS["intraday"] in html
    assert "the most oversold stock (lowest RSI) first" in html
    signal = page(client, "/algorithms/rsi2_pullback/info/signal")
    assert all(text in signal for text in rsi2.REASONS.values())
    assert f"under ${config.RSI2_MIN_PRICE:g}" in signal
    assert f"Under ${config.RSI2_MIN_DOLLAR_VOLUME / 1e6:.0f}M" in signal


# ---------------------------------------------------------------- Trend Template's guides
def test_trend_template_rating_guide(client):
    html = page(client, "/algorithms/trend_template/info/rating")
    assert "; ".join(tt.RULES[k] for k in config.TT_NEAR_MISS_RULES) in html          # the near misses
    assert f"an RS rating of {config.TT_LEADER_RS} or more" in html


def test_trend_template_rs_rules_base_and_signal_guides(client):
    rs = page(client, "/algorithms/trend_template/info/rs")
    assert config.RS_REFERENCE_FUND in rs and str(config.TT_MIN_RS) in rs
    rules = page(client, "/algorithms/trend_template/info/rules")
    assert all(text in rules for text in tt.RULES.values())
    base = page(client, "/algorithms/trend_template/info/base")
    assert f"{config.TT_TIGHT_ATR_RATIO:g}" in base and f"{config.TT_DRY_VOLUME_RATIO:g}" in base
    assert all(word in base for word in tt.TEXTS["base"].values())
    signal = page(client, "/algorithms/trend_template/info/signal")
    assert all(text in signal for text in tt.REASONS.values())
