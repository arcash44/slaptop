"""
The core shell: app assembly, landing page, search, feature discovery, templating,
settings, navigation, market time, and the infrastructure seams (cache, storage, database).
"""
import logging
import re
import time
import types
from datetime import date

import pandas as pd
import pytest
from markupsafe import escape

from backend import settings as settings_mod
from backend import templating
from backend.core import cache, clock, db, features, navigation, search, storage
from backend.core import config as site
from backend.features.algorithms.config import DEFAULT_ALGORITHM
from fakes import data_texts, main_html


# ---------------------------------------------------------------- app + landing page
def test_features_discovered_by_key(client):
    keys = [f.key for f in client.app.state.features]
    assert keys == ["algorithms", "alpaca_setup", "credits", "funds", "stocks"]


def test_home_stacks_a_panel_per_home_panels_feature(client):
    """core/config.py HOME_PANELS, top to bottom (so every key is a real feature), each with its
    icon in its accent color, title and description, linking to its page; no other feature."""
    html = client.get("/").text
    assert f"<title>{site.APP_NAME}</title>" in html
    assert re.findall(r'<a class="panel" href="/(\w+)"', html) == site.HOME_PANELS
    for f in features.features_named(client.app.state.features, site.HOME_PANELS):
        shown = html.split(f'<a class="panel" href="{f.link}">')[1].split("</a>")[0]
        assert f'data-accent="{f.accent}"><svg' in shown, f.key
        assert f'<span class="panel__title">{f.title}</span>' in shown, f.key
        assert f'<span class="panel__description">{escape(f.description)}</span>' in shown, f.key


def test_home_greets_by_the_visitors_clock(client):
    """greeting.js's hours and words, and the date's format (core/config.py), under the banner."""
    html = client.get("/").text
    assert data_texts(html, "data-greetings") == site.GREETINGS
    assert data_texts(html, "data-date-format") == site.DATE_FORMAT
    assert f'<h1 class="hero__title" data-greeting>{site.GREETING_DEFAULT}</h1>' in html   # without JS
    assert '<p class="hero__date" data-date hidden></p>' in html            # shown once filled in
    assert "/static/js/greeting.js?v=" in html


def test_every_page_has_the_banner(client):
    """The app's name, core/config.py BANNER_FEATURES in order (so every key is a real
    feature), then the search bar (focused on the home page only) and the light/dark switch."""
    for url in ("/", "/funds", "/stock/AAPL", "/no-such-page"):
        banner = client.get(url).text.split('<header class="banner">')[1].split("</header>")[0]
        assert f'class="banner__name" href="/">{site.APP_NAME}</a>' in banner, url
        assert re.findall(r'class="nav__link" href="/(\w+)"', banner) == site.BANNER_FEATURES, url
        assert banner.index("nav__link") < banner.index('id="search-banner"') < banner.index("data-theme-toggle"), url
        assert ("autofocus" in banner) == (url == "/"), url


def test_banner_search_box_follows_config(client):
    """core/config.py: the longest search accepted, the box's words; the API refuses longer."""
    banner = client.get("/funds").text.split('<header class="banner">')[1].split("</header>")[0]
    assert f'maxlength="{site.MAX_QUERY_LENGTH}"' in banner
    assert f'placeholder="{site.SEARCH_PLACEHOLDER}"' in banner
    assert f'for="search-banner">{site.SEARCH_LABEL}</label>' in banner
    assert client.get("/api/v1/search", params={"q": "x" * (site.MAX_QUERY_LENGTH + 1)}).status_code == 422


def test_features_named_follows_the_list_and_leaves_out_turned_off_features():
    funds, algos = (features.Feature(key=key, title=key) for key in ("funds", "algorithms"))
    assert features.features_named([funds, algos], ["algorithms", "funds"]) == [algos, funds]
    assert features.features_named([funds], ["algorithms", "funds"]) == [funds]   # algorithms off


def test_check_named_stops_the_app_on_a_mistake_in_a_feature_list():
    """core/config.py's feature lists: a typo, a home section without a template or a ticker
    link without a link_for stops the app; a turned-off feature is fine."""
    funds = features.Feature(key="funds", title="Funds", home_section="funds/_indexes.html",
                             link_for=lambda request, symbol: None)
    algos = features.Feature(key="algorithms", title="Algorithms")

    def lists(**named):
        return types.SimpleNamespace(**{name: [] for name in features.NAMED_LISTS} | named)

    features.check_named([funds, algos], cfg=lists(BANNER_FEATURES=["funds", "algorithms"],
                                                   HOME_SECTIONS=["funds"], TICKER_LINKS=["funds"]))
    features.check_named([funds], disabled=("algorithms",), cfg=lists(HOME_PANELS=["algorithms"]))
    with pytest.raises(ValueError, match="HOME_PANELS: 'fund' isn't a feature"):
        features.check_named([funds, algos], cfg=lists(HOME_PANELS=["fund"]))
    with pytest.raises(ValueError, match="HOME_SECTIONS: feature 'algorithms' has no home_section"):
        features.check_named([funds, algos], cfg=lists(HOME_SECTIONS=["algorithms"]))
    with pytest.raises(ValueError, match="TICKER_LINKS: feature 'algorithms' has no link_for"):
        features.check_named([funds, algos], cfg=lists(TICKER_LINKS=["algorithms"]))


def test_create_app_checks_the_feature_lists(monkeypatch, app):
    from backend import main
    monkeypatch.setattr(main, "discover_features", lambda disabled: [])
    with pytest.raises(ValueError, match="BANNER_FEATURES: 'funds' isn't a feature"):
        main.create_app()


def test_footer_links_the_footer_features(client):
    """core/config.py FOOTER_FEATURES, each linked by its title, on every page."""
    from backend.features.credits import config as credits_config
    for url in ("/", "/no-such-page"):
        footer = client.get(url).text.split('<footer class="footer">')[1]
        assert re.findall(r'class="footer__link" href="/(\w+)"', footer) == site.FOOTER_FEATURES, url
        assert f'href="/credits">{escape(credits_config.PAGE_TITLE)}</a>' in footer, url


def test_feature_static_files_served(client):
    for f in client.app.state.features:
        for name in f.styles + f.scripts + (["icon.svg"] if f.key in site.HOME_PANELS else []):
            assert client.get(f"{f.static_mount}/{name}").status_code == 200, f"{f.key}/{name}"
    assert client.get("/static/css/base.css").status_code == 200


def test_every_page_hands_fetch_js_its_messages(client):
    """fetch.js's messages for a failed request (core config.py), on the home page and the error page."""
    for url in ("/", "/no-such-page"):
        assert data_texts(client.get(url).text, "data-request-messages") == site.REQUEST_MESSAGES, url


def test_unknown_page_is_friendly_404_and_api_404_is_json(client):
    r = client.get("/no-such-page")
    assert r.status_code == 404 and site.ERROR_TEXTS["not_found"] in r.text
    assert f'<a class="btn" href="/">{site.ERROR_TEXTS["home"]}</a>' in r.text
    r = client.get("/api/v1/no-such-thing")
    assert r.status_code == 404 and r.json() == {"detail": "Not Found"}


def test_startup_survives_symbol_preload_failure(monkeypatch, caplog):
    from fastapi.testclient import TestClient
    from backend.main import create_app

    def boom():
        raise RuntimeError("asset list down")

    monkeypatch.setattr(search, "warm_up", boom)
    with caplog.at_level(logging.ERROR), TestClient(create_app()) as c:
        assert c.get("/").status_code == 200
    assert "Could not preload symbols" in caplog.text


def test_startup_without_alpaca_keys_waits_for_them_quietly(monkeypatch, caplog):
    loaded = []
    monkeypatch.setattr(search.ds, "has_keys", lambda: False)
    monkeypatch.setattr(search.ds, "load_symbols", lambda: loaded.append(True))
    with caplog.at_level(logging.WARNING):
        search.warm_up()
    assert not loaded and "No Alpaca keys yet: open the site to set them up" in caplog.text
    monkeypatch.setattr(search.ds, "has_keys", lambda: True)
    search.warm_up()
    assert loaded == [True]


# ---------------------------------------------------------------- search
def test_search_api_and_page(client):
    assert client.get("/api/v1/search?q=apple").json()["results"][0]["symbol"] == "AAPL"
    assert client.get("/api/v1/search?q=").json()["results"] == []
    r = client.get("/search?q=tesla", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/stock/TSLA"


def test_search_with_no_match_shows_suggestions(client):
    page = client.get("/search?q=qqqqzzzzxxxx")
    none = site.NO_MATCH_TEXTS["none"].format(query="qqqqzzzzxxxx")
    assert page.status_code == 404 and str(escape(none)) in page.text       # typed, nothing found
    assert 'value="qqqqzzzzxxxx"' in page.text                              # still in the banner
    assert site.NO_MATCH_TEXTS["suggestions"] not in page.text               # nothing close either
    close = client.get("/search?q=appel").text                              # a typo: close matches
    notice = close.split('<div class="notice" role="status">')[1].split("</div>")[0]
    assert site.NO_MATCH_TEXTS["suggestions"] in notice and 'href="/stock/AAPL"' in notice
    assert notice.count("<li>") <= site.NO_MATCH_SUGGESTIONS
    empty = client.get("/search?q=")
    assert empty.status_code == 200 and site.NO_MATCH_TEXTS["empty"] in empty.text


def test_search_helpers():
    assert search.clean_query("  aapl  ") == "aapl"
    assert search.clean_query(None) == ""
    assert len(search.clean_query("x" * 500)) == site.MAX_QUERY_LENGTH
    assert search.suggest("") == []
    assert [s["symbol"] for s in search.suggest("goo", limit=2)] == ["GOOG", "GOOGL"]
    assert search.resolve("google").symbol == "GOOGL"
    miss = search.resolve("qqqqzzzzxxxx")
    assert not miss.found and miss.message


class SymbolListDown:
    """data_stream whose symbol list can't be loaded (startup's warm-up failed too)."""
    def search_symbols(self, q, limit):
        raise ConnectionError("asset list down")

    def resolve_symbol(self, q):
        raise ConnectionError("asset list down")


def test_a_failed_symbol_list_load_is_a_market_error_on_search(client, monkeypatch):
    """The first search loads the list if startup couldn't: a failure answers like any failed
    Alpaca call (502 with the market words), never a 500."""
    monkeypatch.setattr(search, "ds", SymbolListDown())
    api = client.get("/api/v1/search?q=zzzfail")
    assert api.status_code == 502 and api.json()["detail"] == site.MARKET_TEXTS["failed"]
    assert "retry-after" not in api.headers                     # only "too many" and "busy" say when
    page = client.get("/search?q=zzzfail")
    assert page.status_code == 502 and str(escape(site.MARKET_TEXTS["failed"])) in page.text


# ---------------------------------------------------------------- feature discovery
def test_feature_paths_and_links():
    f = features.Feature(key="demo", title="Demo")
    assert f.link == "/demo" and features.Feature(key="x", title="X", url="/y").link == "/y"
    assert f.static_mount == "/static/features/demo"
    assert f.asset("demo.js").startswith("/static/features/demo/demo.js?v=")
    assert f.icon_svg == ""                                   # no frontend folder: no icon


def test_feature_startup_runs_once_the_app_is_built(monkeypatch, app):
    """Importing a feature does nothing; create_app runs its startup(), so a bad setting stops
    the app there."""
    from backend import main
    ran = []
    ok = features.Feature(key="ok", title="OK", startup=lambda: ran.append("ok"))
    real = app.state.features                                 # the feature lists name them
    monkeypatch.setattr(main, "discover_features", lambda disabled: [*real, ok])
    main.create_app()
    templating.configure(app.state.features)                  # the real site's features again
    assert ran == ["ok"]

    def typo():
        raise ValueError("algorithms config: FIB_TOLERENCE_PCT isn't a setting")
    bad = features.Feature(key="bad", title="B", startup=typo)
    monkeypatch.setattr(main, "discover_features", lambda disabled: [*real, bad])
    with pytest.raises(ValueError, match="FIB_TOLERENCE_PCT"):
        main.create_app()


def test_links_for_lists_every_other_features_page_for_a_ticker(client):
    """Templates call links_for(symbol): each core/config.py TICKER_LINKS feature offers its page
    in that order, a page never links to its own feature, and a feature with nothing for the
    ticker is left out."""
    stock = client.get("/stock/SPY").text                     # a fund: holdings, then algorithms
    holdings, algos = 'href="/funds?fund=SPY"', f'href="/algorithms/{DEFAULT_ALGORITHM}?fund=SPY"'
    assert holdings in stock and algos in stock and stock.index(holdings) < stock.index(algos)
    assert 'href="/stock/SPY"' not in main_html(stock)   # not its own page
    fund = client.get("/funds/XLF").text
    assert 'href="/stock/XLF"' in fund and 'href="/funds/XLF"' not in main_html(fund)
    assert 'href="/funds/AAPL"' not in client.get("/stock/AAPL").text   # not a fund: no holdings link


def test_discover_skips_disabled_and_bad_packages(monkeypatch, tmp_path, caplog):
    found = features.discover_features(disabled=("funds",))
    assert [f.key for f in found] == ["algorithms", "alpaca_setup", "credits", "stocks"]
    from backend.features.credits import config as credits_config
    assert found[2].config is credits_config                  # its config.py, for templates' cfg

    import backend.features as pkg

    def make(folder, packages):
        root = tmp_path / folder
        for name, body in packages.items():
            (root / name).mkdir(parents=True)
            (root / name / "__init__.py").write_text(body)
            (root / name / "config.py").write_text("")
        (root / "loose_module.py").write_text("")                   # not a package: ignored
        monkeypatch.setattr(pkg, "__path__", [str(root)])

    feature_src = "from backend.core.features import Feature\nfeature = Feature(key={!r}, title='X')\n"
    make("bad", {"wrongkey": feature_src.format("other")})
    with pytest.raises(ValueError, match="must match its folder name"):
        features.discover_features()

    make("good", {"nofeature": "", "_private": "", "goodkey": feature_src.format("goodkey")})
    with caplog.at_level(logging.WARNING):
        found = features.discover_features()
    assert [f.key for f in found] == ["goodkey"]
    assert "has no `feature = Feature(...)`" in caplog.text and "has no frontend folder" in caplog.text


# ---------------------------------------------------------------- templating
def test_formatting_filters():
    assert templating.money(None) == "—" and templating.money(1234.5) == "$1,234.50"
    assert templating.signed(None) == "—" and templating.signed(-1.5, "%") == "-1.50%"
    assert templating.compact(None) == "—"
    assert [templating.compact(x) for x in (2.5e12, 3e9, 4.2e6, 1500, 12)] == ["2.50T", "3.00B", "4.20M", "1.50K", "12"]
    assert templating.percent(None) == "—" and templating.percent(12.345, 1) == "12.3%"


def test_fill_escapes_the_text_and_plain_values_but_keeps_built_markup():
    filled = templating.fill("<b>{a}</b> & {b}", a="<i>", b=templating.Markup("<em>x</em>"))
    assert filled == "&lt;b&gt;&lt;i&gt;&lt;/b&gt; &amp; <em>x</em>"


def test_asset_features_lists_the_page_then_each_popup_once():
    page, popup = features.Feature(key="page", title="Page"), features.Feature(key="popup", title="Popup")
    assert templating.asset_features(None, [popup]) == [popup]
    assert templating.asset_features(page, []) == [page]
    assert templating.asset_features(popup, [page, popup]) == [popup, page]    # its page and popup: once, first


def test_feature_named_follows_the_registry(client):
    assert templating.feature_named("funds").key == "funds"
    assert templating.feature_named("nope") is None


def test_add_template_dir_ignores_missing_and_duplicates(tmp_path):
    before = list(templating.templates.env.loader.searchpath)
    templating.add_template_dir(tmp_path / "missing")
    templating.add_template_dir(templating.FRONTEND_DIR / "core" / "templates")
    assert templating.templates.env.loader.searchpath == before


# ---------------------------------------------------------------- settings
def test_settings_read_the_environment_when_created(monkeypatch):
    monkeypatch.setenv("STATIC_URL", "https://cdn.example/static/")
    monkeypatch.setenv("DISABLED_FEATURES", "funds, algorithms ,")
    monkeypatch.setenv("SEARCH_SUGGESTION_LIMIT", "5")
    s = settings_mod.Settings()
    assert s.static_url == "https://cdn.example/static"
    assert s.disabled_features == ("funds", "algorithms")
    assert s.search_suggestion_limit == 5
    assert settings_mod.get_settings() is settings_mod.get_settings()


# ---------------------------------------------------------------- navigation
def test_paths_come_from_route_names_with_parameters_encoded(app):
    request = types.SimpleNamespace(app=app)
    assert navigation.path(request, "stock_page", symbol="BRK.B") == "/stock/BRK.B"
    assert navigation.path(request, "stock_page", symbol="A B?#/") == "/stock/A%20B%3F%23%2F"
    assert navigation.path(request, "funds_page", query={"fund": "DIA"}) == "/funds?fund=DIA"
    assert navigation.path(request, "algorithm_page", query=[("fund", ""), ("ratio", "0.5"), ("x", None)],
                           algo_key="fibonacci") == "/algorithms/fibonacci?ratio=0.5"   # empty values left out


def test_redirects_and_the_canonical_check():
    assert [navigation.to_canonical("/a").status_code, navigation.to_result("/a").status_code,
            navigation.to_default("/a").status_code] == [301, 303, 307]
    asked = types.SimpleNamespace(url=types.SimpleNamespace(path="/stock/AAPL", query="range=1m"))
    assert navigation.current(asked) == "/stock/AAPL?range=1m"
    assert navigation.canonical_redirect(asked, "/stock/AAPL?range=1m") is None
    redirect = navigation.canonical_redirect(asked, "/stock/AAPL")
    assert redirect.status_code == 301 and redirect.headers["location"] == "/stock/AAPL"
    bare = types.SimpleNamespace(url=types.SimpleNamespace(path="/funds", query=""))
    assert navigation.current(bare) == "/funds"


# ---------------------------------------------------------------- market time
def test_market_time_is_new_york_time():
    now = clock.market_now()
    assert str(now.tz) == clock.MARKET_TZ == "America/New_York"
    assert clock.market_wall_clock().tz is None
    assert abs(clock.market_wall_clock() - now.tz_localize(None)) < pd.Timedelta(seconds=5)
    assert isinstance(clock.market_today(), date) and clock.market_today() == clock.market_now().date()
    assert clock.utc_now().tzinfo is None


# ---------------------------------------------------------------- cache
def test_ttl_cache_hits_expires_and_clears(monkeypatch):
    calls = []

    @cache.ttl_cache(seconds=lambda: 60)
    def double(x):
        calls.append(x)
        return x * 2

    assert double(2) == 4 and double(2) == 4 and calls == [2]
    double.cache_clear()
    assert double(2) == 4 and calls == [2, 2]

    now = time.time()
    monkeypatch.setattr(cache.time, "time", lambda: now + 61)       # past the TTL
    assert double(2) == 4 and calls == [2, 2, 2]


def test_memory_backend_evicts_when_full():
    b = cache.MemoryBackend(max_items=8)
    for i in range(9):
        b.set(f"k{i}", i, ttl=100 + i)
    assert b.get("k0") == (False, None) and b.get("k8") == (True, 8)
    b.clear("k")
    assert b.get("k8") == (False, None)


def test_cache_backends_come_from_the_url_scheme(monkeypatch):
    made = []
    cache.register_backend("fake", lambda url: made.append(url) or cache.MemoryBackend())
    monkeypatch.setattr(cache, "get_settings", lambda: types.SimpleNamespace(cache_url="fake://host/0"))
    cache.reset_backend()
    assert isinstance(cache.get_backend(), cache.MemoryBackend) and made == ["fake://host/0"]

    monkeypatch.setattr(cache, "get_settings", lambda: types.SimpleNamespace(cache_url="nope://x"))
    cache.reset_backend()
    with pytest.raises(RuntimeError, match="No cache backend for nope://"):
        cache.get_backend()


# ---------------------------------------------------------------- storage
def test_local_storage_round_trip_age_and_safety(tmp_path, monkeypatch):
    s = storage.LocalStorage.from_url(f"file://{tmp_path}")
    assert s.read_text("a/b.json") is None
    s.write_text("a/b.json", "hi")
    assert s.read_text("a/b.json") == "hi" and s.read_text("a/b.json", max_age=60) == "hi"
    now = time.time()
    monkeypatch.setattr(storage.time, "time", lambda: now + 3600)
    assert s.read_text("a/b.json", max_age=60) is None
    with pytest.raises(ValueError, match="escapes"):
        s.read_text("../outside.txt")


def test_storage_backends_come_from_the_url_scheme(monkeypatch, tmp_path):
    storage.register_backend("mem", lambda url: storage.LocalStorage(tmp_path))
    monkeypatch.setattr(storage, "get_settings", lambda: types.SimpleNamespace(storage_url="mem://bucket"))
    storage.reset_storage()
    try:
        assert storage.storage().root == tmp_path
        monkeypatch.setattr(storage, "get_settings", lambda: types.SimpleNamespace(storage_url="nope://x"))
        storage.reset_storage()
        with pytest.raises(RuntimeError, match="No storage backend for nope://"):
            storage.storage()
    finally:
        storage.reset_storage()


# ---------------------------------------------------------------- database
def test_database_urls_from_aws_are_normalized():
    """RDS / Secrets Manager hand out postgres://...; the app's driver is psycopg."""
    assert db.normalize_url("postgres://u:p@host/db") == "postgresql+psycopg://u:p@host/db"
    assert db.normalize_url("postgresql://u:p@host/db") == "postgresql+psycopg://u:p@host/db"
    for url in ("postgresql+psycopg://u:p@host/db", "sqlite:///x.db"):
        assert db.normalize_url(url) == url


def test_db_sessions_commit_and_roll_back(temp_db):
    from sqlalchemy import text
    with db.session() as s:                                        # commits at the end
        s.execute(text("create table t (v int)"))
        s.execute(text("insert into t values (1)"))
    with pytest.raises(RuntimeError):
        with db.session() as s:                                    # rolls back on an error
            s.execute(text("insert into t values (2)"))
            raise RuntimeError("the work failed")
    with db.session() as s:
        assert s.execute(text("select count(*) from t")).scalar() == 1


def test_reset_forgets_the_engine(temp_db):
    first = db.engine()
    db.reset()
    db.reset()                                                     # nothing to dispose: fine
    assert db.engine() is not first


def _prices_table():
    from sqlalchemy import Column, Integer, MetaData, String, Table
    return Table("prices", MetaData(), Column("id", Integer, primary_key=True),
                 Column("symbol", String, unique=True), Column("price", Integer))


def test_upsert_inserts_then_replaces_matching_rows(temp_db):
    from sqlalchemy import select
    table = _prices_table()
    table.metadata.create_all(db.engine())
    with db.session() as s:
        db.upsert(s, table, [{"symbol": "A", "price": 1}, {"symbol": "B", "price": 2}], key=["symbol"])
        db.upsert(s, table, [], key=["symbol"])                    # nothing to write
    with db.session() as s:
        db.upsert(s, table, [{"symbol": "A", "price": 5}], key=["symbol"])
    with db.session() as s:
        assert s.execute(select(table.c.symbol, table.c.price).order_by(table.c.symbol)).all() == [("A", 5), ("B", 2)]


def test_upsert_speaks_postgres_too():
    """On RDS the same call builds Postgres's INSERT ... ON CONFLICT ... DO UPDATE."""
    from sqlalchemy.dialects import postgresql
    sent = []
    on_rds = types.SimpleNamespace(get_bind=lambda: types.SimpleNamespace(dialect=postgresql.dialect()),
                                   execute=lambda stmt: sent.append(str(stmt.compile(dialect=postgresql.dialect()))))
    db.upsert(on_rds, _prices_table(), [{"symbol": "A", "price": 1}], key=["symbol"])
    assert "ON CONFLICT (symbol) DO UPDATE SET price = excluded.price" in sent[0]


def test_upsert_writes_big_batches_in_chunks(temp_db, monkeypatch):
    """A statement's parameters are capped (SQLite 32,766): rows go UPSERT_ROWS at a time."""
    from sqlalchemy import func, select
    monkeypatch.setattr(db, "UPSERT_ROWS", 2)
    table = _prices_table()
    table.metadata.create_all(db.engine())
    statements = []
    with db.session() as s:
        execute = s.execute
        monkeypatch.setattr(s, "execute", lambda stmt: statements.append(stmt) or execute(stmt))
        db.upsert(s, table, [{"symbol": f"S{i}", "price": i} for i in range(5)], key=["symbol"])
    with db.session() as s:
        assert s.scalar(select(func.count()).select_from(table)) == 5 and len(statements) == 3


def test_init_db_creates_tables_for_features_with_models(temp_db, monkeypatch, tmp_path):
    pkg = tmp_path / "demo_feature"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    (pkg / "models.py").write_text(
        "from sqlalchemy.orm import Mapped, mapped_column\nfrom backend.core.db import Base\n"
        "class Item(Base):\n    __tablename__ = 'demo_items'\n    id: Mapped[int] = mapped_column(primary_key=True)\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    without = types.SimpleNamespace(package_dir=tmp_path / "missing", module="nothing")
    db.init_db([without])                                          # no models: nothing to do
    db.init_db([types.SimpleNamespace(package_dir=pkg, module="demo_feature"), without])
    from sqlalchemy import inspect
    assert "demo_items" in inspect(db.engine()).get_table_names()
    db.Base.metadata.remove(db.Base.metadata.tables["demo_items"])
