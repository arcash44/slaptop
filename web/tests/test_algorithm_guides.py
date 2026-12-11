"""
Column guides: one info page per results column (config.COLUMN_GUIDES, routes in
algorithms/pages.py, templates in frontend/features/algorithms/templates/algorithms/guides/).
"""
from html import unescape
from pathlib import Path

import pytest

from backend.features.algorithms import config
from backend.features.algorithms.algorithms.fibonacci import (CONFLUENCE, CONFLUENCE_LABELS, EXCLUDED, RATINGS,
                                                               REASONS, STAGE_LABELS, STAGES)

GUIDES = Path(__file__).resolve().parents[1] / "frontend/features/algorithms/templates/algorithms/guides"
FIB = [column for column, _, _ in config.COLUMN_GUIDES["fibonacci"]]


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
    assert client.get("/algorithms/pe_ratio/info").status_code == 404          # no guides
    assert client.get("/algorithms/pe_ratio/info/rating").status_code == 404
    assert client.get("/algorithms/nope/info").status_code == 404
    assert client.get("/algorithms/fibonacci/info?ratio=0.1").status_code == 422      # not a choice


def test_results_headers_link_to_their_guides(client):
    html = page(client, "/algorithms/fibonacci?fund=DIA&ratio=0.5")
    for column in FIB:                                                   # the table's headers
        assert f'href="/algorithms/fibonacci/info/{column}?fund=DIA&ratio=0.5"' in html, column
    assert 'data-ratings-url="/algorithms/fibonacci/info/rating?fund=DIA&ratio=0.5"' in html   # each row's rating
    assert 'href="/algorithms/fibonacci/info?fund=DIA&ratio=0.5"' in html     # the "how it works" panel
    assert "<th scope=\"col\">Company</th>" in html                         # no guide: plain header


def test_headers_of_algorithms_without_guides_are_plain(client):
    html = page(client, "/algorithms/pe_ratio?fund=DIA")
    assert '<th scope="col" data-metric="pe" data-format="num">P/E</th>' in html
    assert "/pe_ratio/info" not in html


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


def test_stage_guide(client):
    html = page(client, "/algorithms/fibonacci/info/stage")
    for stage in STAGES:
        assert f'id="stage-{stage}"' in html and f"algo-stage--{stage}" in html and STAGE_LABELS[stage] in html
    assert html.count('class="sketch sketch--mini"') == len(STAGES)          # a sketch of each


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
