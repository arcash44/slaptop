"""web/scripts/new_feature.py: creates both halves of a feature and its tests, and the result
actually runs (its tests pass)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import new_feature  # noqa: E402
from test_architecture import defines_a_service  # noqa: E402


def test_creates_matching_backend_and_frontend_halves(tmp_path, capsys):
    written = new_feature.main(["watch_list", "--description", "Stocks you follow"], web=tmp_path)
    rel = sorted(str(p.relative_to(tmp_path)) for p in written)
    assert "backend/features/watch_list/config.py" in rel
    assert "frontend/features/watch_list/templates/watch_list/watch_list.html" in rel
    assert "tests/test_watch_list.py" in rel
    assert {"pages.py", "api.py", "service.py", "__init__.py"} <= {p.name for p in written}
    init = (tmp_path / "backend/features/watch_list/__init__.py").read_text()
    cfg = (tmp_path / "backend/features/watch_list/config.py").read_text()
    assert "title=config.TITLE" in init and "description=config.DESCRIPTION" in init   # settings in config.py
    assert 'TITLE = "Watch List"' in cfg and 'DESCRIPTION = "Stocks you follow"' in cfg
    service = tmp_path / "backend/features/watch_list/service.py"
    assert defines_a_service(service) and "class WatchListService" in service.read_text()
    for route in ("pages.py", "api.py"):                                         # routes call the service
        assert "from .service import watch_list" in (tmp_path / "backend/features/watch_list" / route).read_text()
    pages = (tmp_path / "backend/features/watch_list/pages.py").read_text()
    assert "render_page(request, watch_list.page())" in pages
    assert "cfg=" not in pages                          # page_renderer hands templates its config.py
    assert "to BANNER_FEATURES and HOME_PANELS" in capsys.readouterr().out


def test_generated_code_compiles(tmp_path):
    for p in new_feature.main(["demo"], web=tmp_path):
        if p.suffix == ".py":
            compile(p.read_text(), str(p), "exec")


def test_generated_feature_runs_in_the_app(tmp_path, monkeypatch, fake_market):
    """A freshly generated feature is discovered, its page and API work, its banner tab and home
    panel appear once core/config.py lists it, and the tests generated with it pass."""
    import importlib.util

    from fastapi.testclient import TestClient
    import backend.features as pkg
    from backend.core import config as site
    from backend.core import features as registry
    from backend.main import create_app

    new_feature.main(["demo_gen", "--title", "Demo", "--description", "Try me"], web=tmp_path)
    monkeypatch.setattr(pkg, "__path__", list(pkg.__path__) + [str(tmp_path / "backend/features")])
    real = registry.Feature.frontend_dir
    monkeypatch.setattr(registry.Feature, "frontend_dir", property(
        lambda f: tmp_path / "frontend/features" / f.key if f.key == "demo_gen" else real.fget(f)))
    monkeypatch.setattr(site, "BANNER_FEATURES", [*site.BANNER_FEATURES, "demo_gen"])
    monkeypatch.setattr(site, "HOME_PANELS", [*site.HOME_PANELS, "demo_gen"])
    with TestClient(create_app()) as c:
        assert "Demo is ready to build." in c.get("/demo_gen").text
        assert c.get("/api/v1/demo_gen").json() == {"message": "Demo is ready to build."}
        assert c.get("/static/features/demo_gen/demo_gen.css").status_code == 200
        home = c.get("/").text
        assert '<a class="nav__link" href="/demo_gen"' in home                   # banner tab
        assert '<a class="panel" href="/demo_gen">' in home and "Try me" in home  # home panel
        spec = importlib.util.spec_from_file_location("test_demo_gen", tmp_path / "tests/test_demo_gen.py")
        generated = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(generated)
        generated.test_page_and_api(c)
        generated.test_overview_follows_config()
    for name in [m for m in sys.modules if m.startswith("backend.features.demo_gen")]:
        del sys.modules[name]


def test_rejects_bad_names_and_existing_features(tmp_path):
    with pytest.raises(SystemExit, match="lowercase"):
        new_feature.main(["Bad-Name"], web=tmp_path)
    new_feature.main(["twice"], web=tmp_path)
    with pytest.raises(SystemExit, match="already exists"):
        new_feature.main(["twice"], web=tmp_path)
    (tmp_path / "tests/test_tested.py").write_text("")                         # its test file is taken
    with pytest.raises(SystemExit, match="already exists"):
        new_feature.main(["tested"], web=tmp_path)
