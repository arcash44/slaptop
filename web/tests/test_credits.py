"""Credits page: lists every dependency with its license, linked from every page's footer."""
import re
from pathlib import Path

from backend.features.algorithms import config as algo_config
from backend.features.credits import config

ROOT = Path(__file__).resolve().parents[2]
REQUIREMENT_FILES = ["web/requirements.txt", "server/requirements.txt", "cloud/requirements.txt"]


def _declared_packages():
    names = set()
    for rel in REQUIREMENT_FILES:
        for line in (ROOT / rel).read_text().splitlines():
            line = line.split("#")[0].strip()
            if line:
                names.add(re.split(r"[\[<>=~ ]", line)[0].lower())
    deps = re.search(r"dependencies = \[(.*?)\]", (ROOT / "alpaca/pyproject.toml").read_text()).group(1)
    names |= {re.split(r"[\[<>=~ ]", d)[0].lower() for d in re.findall(r'"([^"]+)"', deps)}
    return names


def test_every_dependency_is_credited():
    credited = {c.package.lower() for c in config.SERVER + config.CLOUD if c.package}
    missing = _declared_packages() - credited
    assert not missing, f"add these to features/credits/config.py: {sorted(missing)}"


def test_every_license_links_to_its_text():
    for c in config.BROWSER + config.SERVER + config.CLOUD:
        assert c.license in config.LICENSE_URLS, c.name


def test_credits_page_lists_everything(client):
    page = client.get("/credits")
    assert page.status_code == 200
    html = page.text
    for heading, credits in config.SECTIONS:
        assert f'<h2 class="credits__group-title">{heading}</h2>' in html
        for c in credits:
            assert c.name.replace("&", "&amp;") in html, c.name
    assert [credits for _, credits in config.SECTIONS] == [config.BROWSER, config.SERVER, config.CLOUD,
                                                           config.DATA]                    # nothing left out
    assert config.METHODS_NOTE in html and f'href="/algorithms">{config.METHODS_LINK}</a>' in html
    assert config.LICENSE_URLS["Apache-2.0"] in html
    assert "TradingView, Inc." in html                    # the chart library's attribution


def test_footer_links_to_credits_on_every_page(client):
    for url in ["/", "/funds", "/algorithms/fibonacci"]:
        assert 'href="/credits"' in client.get(url).text, url


def test_unlisted_license_shows_without_a_link(client, monkeypatch):
    monkeypatch.setattr(config, "SECTIONS", [("Odd", [config.Credit("Oddware", "Testing", "Odd-1.0")])])
    html = client.get("/credits").text
    assert '<span class="credits__license">Odd-1.0</span>' in html


def test_algorithm_pages_cite_their_method(client):
    for key, sources in algo_config.METHOD_SOURCES.items():
        html = client.get(f"/algorithms/{key}?fund=SPY").text
        text, url = sources[0]
        assert text.replace("&", "&amp;") in html, key
        if url:
            assert url in html, key


def test_algorithm_without_sources_shows_none(client, monkeypatch):
    monkeypatch.setattr(algo_config, "METHOD_SOURCES", {})
    assert "algos__sources" not in client.get("/algorithms/trend_template?fund=SPY").text
