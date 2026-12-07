"""
Project-level rules from AGENTS.md: which top-level folder may import which.

    frontend <- backend -> data_stream          server -> backend, cloud

These read the source (no imports), so they're fast and catch a bad dependency the
moment it's written.
"""
import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "web" / "backend"
DATA = ROOT / "alpaca" / "data_stream"
SERVER, CLOUD = ROOT / "server", ROOT / "cloud"


def imports(folder: Path):
    """(file, top-level module) for every absolute import under folder, tests excluded."""
    for p in folder.rglob("*.py"):
        if "tests" in p.relative_to(folder).parts:
            continue
        for node in ast.walk(ast.parse(p.read_text())):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names = [node.module]
            else:
                continue
            for n in names:
                yield p.relative_to(ROOT), n.split(".")[0]


@pytest.mark.parametrize("folder,banned", [
    (BACKEND, {"server", "cloud", "boto3", "redis", "uvicorn"}),       # app code knows nothing of hosting
    (CLOUD, {"backend", "server", "data_stream", "fastapi"}),           # AWS adapters stand alone
    (DATA, {"backend", "server", "cloud", "fastapi", "jinja2"}),        # data layer has no web code
    (SERVER, {"data_stream"}),                                          # server runs the app, not the data
])
def test_import_directions(folder, banned):
    bad = [f"{f}: import {m}" for f, m in imports(folder) if m in banned]
    assert not bad, "\n".join(bad)


def test_only_server_app_joins_backend_and_cloud():
    joiners = {f for f, m in imports(SERVER) if m == "cloud"}
    assert joiners == {Path("server/app.py")}


def test_frontend_is_not_python_and_backend_is_not_frontend():
    assert not list((ROOT / "web" / "frontend").rglob("*.py"))
    assert not [p for p in BACKEND.rglob("*") if p.suffix in {".html", ".css", ".js"}]


def test_aws_only_files_live_in_cloud():
    """Docker and AWS files belong in cloud/, not scattered at the root or in web/."""
    stray = [p.relative_to(ROOT) for pattern in ("Dockerfile*", "docker-compose*.yml", ".dockerignore")
             for p in ROOT.rglob(pattern)
             if CLOUD not in p.parents and ".venv" not in p.parts]
    assert not stray, stray


def test_every_package_has_tests():
    """Each top-level code folder ships its own tests/ folder."""
    for folder in ("alpaca", "web", "server", "cloud"):
        assert any((ROOT / folder / "tests").glob("test_*.py")), f"{folder}/tests is empty"


SETTING_READ = r"""(?:_env|getenv|environ\.get|environ\[)\(?\s*["']([A-Z][A-Z0-9_]+)["']"""


def env_example_settings() -> set[str]:
    """Every NAME= in .env.example, commented-out or not."""
    import re
    return set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]+)=", (ROOT / ".env.example").read_text(), re.M))


def test_every_setting_the_code_reads_is_in_env_example():
    import re
    read = {name for folder in (BACKEND, DATA, SERVER, CLOUD) for p in folder.rglob("*.py")
            if "tests" not in p.relative_to(folder).parts
            for name in re.findall(SETTING_READ, p.read_text())}
    missing = read - env_example_settings()
    assert read and not missing, f"add to .env.example and AGENTS.md 'Moving to AWS': {sorted(missing)}"


def test_every_setting_is_on_the_aws_checklist():
    """AGENTS.md 'Moving to AWS' says what each setting becomes on AWS, so nothing gets lost."""
    text = (ROOT / "AGENTS.md").read_text()
    checklist = text.split("## Moving to AWS", 1)[1].split("\n## ", 1)[0]
    missing = {s for s in env_example_settings() if f"`{s}`" not in checklist}
    assert not missing, f"add to the 'Moving to AWS' checklist in AGENTS.md: {sorted(missing)}"
