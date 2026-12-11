"""
Column guides: one info page per results column (config.COLUMN_GUIDES, routes in
algorithms/pages.py, templates in frontend/features/algorithms/templates/algorithms/guides/).
"""
from html import unescape
from pathlib import Path

import pytest

from backend.features.algorithms import config
from backend.features.algorithms.algorithms import fibonacci as fib
from backend.features.algorithms.algorithms import pe_ratio as pe
from backend.features.algorithms.algorithms import rsi2_pullback as rsi2
from backend.features.algorithms.algorithms import trend_template as tt
from backend.features.algorithms.algorithms.fibonacci import (CONFLUENCE, CONFLUENCE_LABELS, EXCLUDED, RATINGS,
                                                               REASONS, STAGE_LABELS, STAGES)

GUIDES = Path(__file__).resolve().parents[1] / "frontend/features/algorithms/templates/algorithms/guides"
FIB = [column for column, _, _ in config.COLUMN_GUIDES["fibonacci"]]
PE = [column for column, _, _ in config.COLUMN_GUIDES["pe_ratio"]]
RSI2 = [column for column, _, _ in config.COLUMN_GUIDES["rsi2_pullback"]]
TT = [column for column, _, _ in config.COLUMN_GUIDES["trend_template"]]


def page(client, url):
    """The page's HTML, entities decoded and runs of whitespace collapsed (as a browser shows it)."""
    r = client.get(url)
    assert r.status_code == 200, (url, r.status_code)
    return " ".join(unescape(r.text).split())


def test_every_listed_guide_has_a_page():
    for algo, guides in config.COLUMN_GUIDES.items():
        for column, title, summary in guides:
            assert (GUIDES / algo / f"{column}.html").exists(), (algo, column)
            assert title and summary


def test_index_lists_every_column(client):
    html = page(client, "/algorithms/fibonacci/info")
    for column, title, summary in config.COLUMN_GUIDES["fibonacci"]:
        assert f'href="/algorithms/fibonacci/info/{column}"' in html and title in html and summary in html


@pytest.mark.parametrize("column", FIB)
def test_each_guide_page_has_the_shared_navigation(client, column):
    html = page(client, f"/algorithms/fibonacci/info/{column}")
    assert 'href="/algorithms/fibonacci"' in html and 'href="/algorithms/fibonacci/info"' in html   # breadcrumb
    for other in FIB:                                                                      # the tab bar
        assert f'href="/algorithms/fibonacci/info/{other}"' in html
    guide = html[html.index('<article class="guide">'):html.index("</article>")]
    assert guide.count('aria-current="page"') == 2                      # this tab + the breadcrumb
    at = FIB.index(column)                                               # previous / next
    if at > 0:
        assert f'href="/algorithms/fibonacci/info/{FIB[at - 1]}">← ' in html
    if at + 1 < len(FIB):
        assert f'href="/algorithms/fibonacci/info/{FIB[at + 1]}">' in html
    else:
        assert "Back to the results" in html


def test_guides_keep_the_fund_and_settings_of_the_results(client):
    html = page(client, "/algorithms/fibonacci/info/level?fund=DIA&ratio=0.5")
    assert 'href="/algorithms/fibonacci?fund=DIA&ratio=0.5"' in html                     # back to the results
    assert 'href="/algorithms/fibonacci/info?fund=DIA&ratio=0.5"' in html                # the guide list
    assert 'href="/algorithms/fibonacci/info/rally?fund=DIA&ratio=0.5"' in html          # the next guide
    assert "50.0%" in html                                                              # the level it ran at
    listing = page(client, "/algorithms/fibonacci/info?stock=AAPL")
    assert 'href="/algorithms/fibonacci/info/rating?stock=AAPL"' in listing
    assert 'href="/algorithms/fibonacci?stock=AAPL"' in listing


def test_unknown_guides_are_404(client):
    assert client.get("/algorithms/fibonacci/info/nope").status_code == 404
    assert client.get("/algorithms/pe_ratio/info/nope").status_code == 404
    assert client.get("/algorithms/nope/info").status_code == 404
    assert client.get("/algorithms/fibonacci/info?ratio=0.1").status_code == 422      # not a choice


def test_results_headers_link_to_their_guides(client):
    html = page(client, "/algorithms/fibonacci?fund=DIA&ratio=0.5")
    for column in FIB:                                                   # the table's headers
        assert f'href="/algorithms/fibonacci/info/{column}?fund=DIA&ratio=0.5"' in html, column
    assert 'data-ratings-url="/algorithms/fibonacci/info/rating?fund=DIA&ratio=0.5"' in html   # each row's rating
    assert 'href="/algorithms/fibonacci/info?fund=DIA&ratio=0.5"' in html     # the "how it works" panel
    assert "<th scope=\"col\">Company</th>" in html                         # no guide: plain header


# ---------------------------------------------------------------- each page explains every signal
def test_rating_guide(client):
    html = page(client, "/algorithms/fibonacci/info/rating")
    for n, (name, meaning) in RATINGS.items():
        assert f'id="rating-{n}"' in html and f"{n} · {name}" in html and meaning in html
        assert "★" * n + "☆" * (5 - n) in html
    assert 'id="rating-none"' not in html and "searched for" not in html       # a stock is rated like any other
    assert f"At least {config.FIB_RATING_MIN_SUPPORT} other kinds of support" in html     # live settings
    assert 'id="ranking"' in html and f"{config.ALWAYS_SHOW_RATING} stars and up" in html  # how the list
    assert f"until the list has {config.MAX_SHOWN} stocks" in html                         # is chosen
    assert "for the same rating, the stock closest to its level first" in html
    assert f"at most {config.FIB_QUIET_PULLBACK_RATIO * 100:.0f}% of the rally's" in html               # the 5's
    assert f"higher than {config.FIB_RATING_TREND_DAYS} trading days ago" in html                      # confirmations
    assert "↑ from 3" in html and "↓ from 4" in html and "algo-rating__change--up" in html   # the change badge


def test_stage_guide(client):
    html = page(client, "/algorithms/fibonacci/info/stage")
    for stage in STAGES:
        assert f'id="stage-{stage}"' in html and f"algo-stage--{stage}" in html and STAGE_LABELS[stage] in html
    assert html.count('class="sketch sketch--mini"') == len(STAGES)          # a sketch of each
    assert 'id="trigger"' in html and "close above the touch day's high" in html   # the bounce trigger
    assert all(f"“{word}" in html for word in fib.CONFIRMATIONS.values())
    assert f"at most {config.FIB_QUIET_PULLBACK_RATIO * 100:g}% of" in html


def test_support_guide(client):
    html = page(client, "/algorithms/fibonacci/info/support")
    for key, text in CONFLUENCE.items():
        assert f'id="support-{key}"' in html and text in html and CONFLUENCE_LABELS[key] in html
    assert f"{config.FIB_SMA_DAYS}-day moving average" in html


def test_signal_guide(client):
    html = page(client, "/algorithms/fibonacci/info/signal")
    assert "algo-badge--yes" in html and 'id="left-out"' in html
    for text in REASONS.values():                                          # every NO reason, and every
        assert text in html                                                # reason for being left out
    assert all(REASONS[code] in html for code in EXCLUDED)


@pytest.mark.parametrize("column,expected", [
    ("distance", ["+0.2 ATR", "Distance only breaks ties"]),
    ("level", ["zone $117.07–$139.17", "the level ± "]),
    ("rally", ["▲ +182%", "retracement 60%", "over 1.4 years", f"at least {round(config.FIB_SWING_FALL_PCT)}%"]),
])
def test_column_guides_show_a_sample_cell_and_its_settings(client, column, expected):
    html = page(client, f"/algorithms/fibonacci/info/{column}")
    assert 'class="sketch"' in html                                        # a picture
    for text in expected:
        assert text in html, text


# ---------------------------------------------------------------- P/E's guides
@pytest.mark.parametrize("column", PE)
def test_every_pe_guide_renders_with_the_shared_frame(client, column):
    html = page(client, f"/algorithms/pe_ratio/info/{column}?fund=DIA")
    assert 'href="/algorithms/pe_ratio?fund=DIA"' in html
    assert all(f'href="/algorithms/pe_ratio/info/{other}?fund=DIA"' in html for other in PE)


def test_pe_results_headers_link_to_their_guides(client):
    html = page(client, "/algorithms/pe_ratio?fund=DIA")
    for column in PE:
        if column != "rating" and column != "signal":
            assert f'href="/algorithms/pe_ratio/info/{column}?fund=DIA"' in html, column
    assert 'data-ratings-url="/algorithms/pe_ratio/info/rating?fund=DIA"' in html


def test_pe_rating_guide(client):
    html = page(client, "/algorithms/pe_ratio/info/rating")
    for n, (name, meaning) in pe.RATINGS.items():
        assert f'id="rating-{n}"' in html and f"{n} · {name}" in html and meaning in html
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
@pytest.mark.parametrize("column", RSI2)
def test_every_rsi2_guide_renders_and_links_from_the_results(client, column):
    html = page(client, f"/algorithms/rsi2_pullback/info/{column}?fund=DIA")
    assert all(f'href="/algorithms/rsi2_pullback/info/{other}?fund=DIA"' in html for other in RSI2)
    results = page(client, "/algorithms/rsi2_pullback?fund=DIA")
    assert column in ("rating", "signal") or f'href="/algorithms/rsi2_pullback/info/{column}?fund=DIA"' in results


def test_rsi2_rating_and_signal_guides(client):
    html = page(client, "/algorithms/rsi2_pullback/info/rating")
    for n, (name, meaning) in rsi2.RATINGS.items():
        assert f'id="rating-{n}"' in html and f"{n} · {name}" in html and meaning in html
    assert f"add up to at most {config.RSI2_DEEP_CUM_RSI:g}" in html and rsi2.TEXTS["intraday"] in html
    assert "the most oversold stock (lowest RSI) first" in html
    signal = page(client, "/algorithms/rsi2_pullback/info/signal")
    assert all(text in signal for text in rsi2.REASONS.values())
    assert f"under ${config.RSI2_MIN_PRICE:g}" in signal and f"Under ${config.RSI2_MIN_DOLLAR_VOLUME / 1e6:.0f}M" in signal


# ---------------------------------------------------------------- Trend Template's guides
@pytest.mark.parametrize("column", TT)
def test_every_trend_template_guide_renders_and_links_from_the_results(client, column):
    html = page(client, f"/algorithms/trend_template/info/{column}?fund=DIA")
    assert all(f'href="/algorithms/trend_template/info/{other}?fund=DIA"' in html for other in TT)
    results = page(client, "/algorithms/trend_template?fund=DIA")
    assert f'href="/algorithms/trend_template/info/{column}?fund=DIA"' in results or column == "rating"


def test_trend_template_rating_guide(client):
    html = page(client, "/algorithms/trend_template/info/rating")
    for n, (name, meaning) in tt.RATINGS.items():
        assert f'id="rating-{n}"' in html and f"{n} · {name}" in html and meaning in html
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
