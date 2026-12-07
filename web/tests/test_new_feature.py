"""web/scripts/new_feature.py: creates both halves of a feature, and the result actually runs."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import new_feature  # noqa: E402


def test_creates_matching_backend_and_frontend_halves(tmp_path, capsys):
    written = new_feature.main(["watch_list", "--description", "Stocks you follow", "--order", "5"], web=tmp_path)
    rel = sorted(str(p.relative_to(tmp_path)) for p in written)
    assert "backend/features/watch_list/config.py" in rel
    assert "frontend/features/watch_list/templates/watch_list/watch_list.html" in rel
    assert {"pages.py", "api.py", "service.py", "__init__.py"} <= {p.name for p in written}
    init = (tmp_path / "backend/features/watch_list/__init__.py").read_text()
    cfg = (tmp_path / "backend/features/watch_list/config.py").read_text()
    assert "title=config.TILE_TITLE" in init and "order=config.TILE_ORDER" in init  # settings in config.py
    assert 'TILE_TITLE = "Watch List"' in cfg and "TILE_ORDER = 5" in cfg and "Stocks you follow" in cfg
    assert "Restart ./run.sh" in capsys.readouterr().out


def test_generated_code_compiles(tmp_path):
    for p in new_feature.main(["demo"], web=tmp_path):
        if p.suffix == ".py":
            compile(p.read_text(), str(p), "exec")


def test_generated_feature_runs_in_the_app(tmp_path, monkeypatch, fake_market):
    """A freshly generated feature is discovered, and its page, API and bubble all work."""
    from fastapi.testclient import TestClient
    import backend.features as pkg
    from backend.core import features as registry
    from backend.main import create_app

    new_feature.main(["demo_gen", "--title", "Demo", "--description", "Try me"], web=tmp_path)
    monkeypatch.setattr(pkg, "__path__", list(pkg.__path__) + [str(tmp_path / "backend/features")])
    real = registry.Feature.frontend_dir
    monkeypatch.setattr(registry.Feature, "frontend_dir", property(
        lambda f: tmp_path / "frontend/features" / f.key if f.key == "demo_gen" else real.fget(f)))
    with TestClient(create_app()) as c:
        assert "Demo is ready to build." in c.get("/demo_gen").text
        assert c.get("/api/v1/demo_gen").json() == {"message": "Demo is ready to build."}
        assert c.get("/static/features/demo_gen/demo_gen.css").status_code == 200
        assert 'href="/demo_gen"' in c.get("/").text and "Try me" in c.get("/").text
    for name in [m for m in sys.modules if m.startswith("backend.features.demo_gen")]:
        del sys.modules[name]


def test_rejects_bad_names_and_existing_features(tmp_path):
    with pytest.raises(SystemExit, match="lowercase"):
        new_feature.main(["Bad-Name"], web=tmp_path)
    new_feature.main(["twice"], web=tmp_path)
    with pytest.raises(SystemExit, match="already exists"):
        new_feature.main(["twice"], web=tmp_path)
