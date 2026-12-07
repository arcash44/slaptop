"""
The core shell: app assembly, landing page, search, feature discovery, templating,
settings, and the infrastructure seams (cache, storage, database).
"""
import logging
import time
import types

import pytest

from backend import settings as settings_mod
from backend import templating
from backend.core import cache, db, features, search, storage


# ---------------------------------------------------------------- app + landing page
def test_features_discovered_in_order(client):
    keys = [f.key for f in client.app.state.features]
    assert keys == ["funds", "algorithms", "stocks", "credits"]


def test_home_shows_a_bubble_per_tile_feature(client):
    html = client.get("/").text
    assert "<title>slaptop</title>" in html
    for f in client.app.state.features:
        assert (f'<a class="tile" href="{f.link}"' in html) == f.show_tile, f.key


def test_feature_static_files_served(client):
    for f in client.app.state.features:
        for name in f.styles + f.scripts + (["icon.svg"] if f.show_tile else []):
            assert client.get(f"{f.static_mount}/{name}").status_code == 200, f"{f.key}/{name}"
    assert client.get("/static/css/base.css").status_code == 200


def test_unknown_page_is_friendly_404_and_api_404_is_json(client):
    r = client.get("/no-such-page")
    assert r.status_code == 404 and "Back to search" in r.text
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


# ---------------------------------------------------------------- search
def test_search_api_and_page(client):
    assert client.get("/api/v1/search?q=apple").json()["results"][0]["symbol"] == "AAPL"
    assert client.get("/api/v1/search?q=").json()["results"] == []
    r = client.get("/search?q=tesla", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/stock/TSLA"


def test_search_with_no_match_shows_suggestions(client):
    page = client.get("/search?q=qqqqzzzzxxxx")
    assert page.status_code == 200 and "No stock matched" in page.text
    assert "Type a ticker" in client.get("/search?q=").text


def test_search_helpers():
    assert search.clean_query("  aapl  ") == "aapl"
    assert search.clean_query(None) == ""
    assert len(search.clean_query("x" * 500)) == search.MAX_QUERY_LENGTH
    assert search.suggest("") == []
    assert [s["symbol"] for s in search.suggest("goo", limit=2)] == ["GOOG", "GOOGL"]
    assert search.resolve("google").symbol == "GOOGL"
    miss = search.resolve("qqqqzzzzxxxx")
    assert not miss.found and miss.message


# ---------------------------------------------------------------- feature discovery
def test_feature_paths_and_links():
    f = features.Feature(key="demo", title="Demo")
    assert f.link == "/demo" and features.Feature(key="x", title="X", url="/y").link == "/y"
    assert f.static_mount == "/static/features/demo"
    assert f.asset("demo.js").startswith("/static/features/demo/demo.js?v=")
    assert f.icon_svg == ""                                   # no frontend folder: no icon


def test_discover_skips_disabled_and_bad_packages(monkeypatch, tmp_path, caplog):
    assert [f.key for f in features.discover_features(disabled=("funds",))] == ["algorithms", "stocks", "credits"]

    import backend.features as pkg

    def make(folder, packages):
        root = tmp_path / folder
        for name, body in packages.items():
            (root / name).mkdir(parents=True)
            (root / name / "__init__.py").write_text(body)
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


def test_has_feature_follows_the_registry(client):
    assert templating.has_feature("funds") and not templating.has_feature("nope")


def test_add_template_dir_ignores_missing_and_duplicates(tmp_path):
    before = list(templating.templates.env.loader.searchpath)
    templating.add_template_dir(tmp_path / "missing")
    templating.add_template_dir(templating.get_settings().core_templates_dir)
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


def test_db_sessions_commit_and_roll_back(monkeypatch, tmp_path):
    from sqlalchemy import text
    monkeypatch.setattr(db, "get_settings", lambda: types.SimpleNamespace(database_url=f"sqlite:///{tmp_path}/x/t.db"))
    monkeypatch.setattr(db, "_engine", None)
    gen = db.get_session()
    session = next(gen)
    session.execute(text("create table t (v int)"))
    session.execute(text("insert into t values (1)"))
    with pytest.raises(StopIteration):
        next(gen)                                                  # commits and closes
    gen = db.get_session()
    session = next(gen)
    session.execute(text("insert into t values (2)"))
    with pytest.raises(RuntimeError):
        gen.throw(RuntimeError("request failed"))                  # rolls back
    with db.engine().connect() as conn:
        assert conn.execute(text("select count(*) from t")).scalar() == 1


def test_init_db_creates_tables_for_features_with_models(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "get_settings", lambda: types.SimpleNamespace(database_url=f"sqlite:///{tmp_path}/m.db"))
    monkeypatch.setattr(db, "_engine", None)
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
