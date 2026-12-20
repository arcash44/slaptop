"""
Rules that keep the codebase organized. These fail if a change breaks the structure,
so they protect it as the app grows. No network needed.
"""
import ast
import re
from pathlib import Path
from typing import List, Set, Tuple

WEB = Path(__file__).resolve().parent.parent
BACKEND, FRONTEND = WEB / "backend", WEB / "frontend"
FEATURES = BACKEND / "features"


def imports(path: Path) -> List[Tuple[str, List[str]]]:
    """Every import in a backend file as (absolute module, names imported from it):
    `from ..funds import service` in features/algorithms/x.py -> ("backend.features.funds", ["service"])."""
    package = ["backend", *path.relative_to(BACKEND).parent.parts]
    found = []
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            found += [(a.name, []) for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = package[:len(package) - node.level + 1] if node.level else []
            found.append((".".join(base + ([node.module] if node.module else [])), [a.name for a in node.names]))
    return found


def modules(path: Path) -> Set[str]:
    """Every module a file may import: `from X import a` counts X and X.a (a may be a module)."""
    return {m for module, names in imports(path) for m in [module, *(f"{module}.{n}" for n in names)]}


def uses(path: Path, *banned: str) -> List[str]:
    """The banned modules (or their submodules) the file imports."""
    return sorted({b for m in modules(path) for b in banned if m == b or m.startswith(b + ".")})


def feature_files():
    return [p for p in FEATURES.rglob("*.py") if "__pycache__" not in p.parts]


def is_service_file(path: Path) -> bool:
    return path.name == "service.py" or path.name.endswith("_service.py")


def defines_a_service(path: Path) -> bool:
    """The file defines a <Name>Service class and its one shared instance (`funds = FundsService()`)."""
    tree = ast.parse(path.read_text())
    classes = {n.name for n in tree.body if isinstance(n, ast.ClassDef) and n.name.endswith("Service")}
    instances = {n.value.func.id for n in tree.body if isinstance(n, ast.Assign)
                 and isinstance(n.value, ast.Call) and isinstance(n.value.func, ast.Name)}
    return bool(classes & instances)


def test_every_backend_feature_has_a_frontend_half():
    for pkg in (BACKEND / "features").iterdir():
        if pkg.is_dir() and not pkg.name.startswith("_") and (pkg / "__init__.py").exists():
            assert (FRONTEND / "features" / pkg.name).is_dir(), f"missing frontend/features/{pkg.name}"


def test_no_html_css_js_in_backend():
    stray = [p for p in BACKEND.rglob("*") if p.suffix in {".html", ".css", ".js"}]
    assert not stray, f"frontend files inside backend/: {stray}"


def test_no_python_in_frontend():
    assert not list(FRONTEND.rglob("*.py")), "Python files inside frontend/"


IMPORT = r"^\s*(?:import|from)\s+"


def test_outside_data_lives_in_sources():
    """Every outside HTTP service has its client in backend/sources/; nothing else makes requests."""
    offenders = [p.relative_to(WEB) for p in BACKEND.rglob("*.py")
                 if re.search(IMPORT + r"(requests|httpx|urllib\.request)\b", p.read_text(), re.M)
                 and "sources" not in p.relative_to(BACKEND).parts]
    assert not offenders, f"HTTP clients outside backend/sources/: {offenders}"


def test_sources_stand_alone():
    """Sources know nothing of features (features pick a source by name in their config.py)."""
    offenders = [p.relative_to(WEB) for p in (BACKEND / "sources").glob("*.py")
                 if re.search(IMPORT + r"\S*features", p.read_text(), re.M)]
    assert not offenders, f"sources importing feature code: {offenders}"


def test_only_services_use_a_source():
    """Routes -> a service (service.py or <topic>_service.py) -> sources/: services are a
    feature's only door to outside data."""
    offenders = [p.relative_to(WEB) for p in feature_files()
                 if uses(p, "backend.sources") and not is_service_file(p)]
    assert not offenders, f"feature files using a source directly: {offenders}"


DATA_STREAM_DOORS = {"sources/market.py",       # market data for every feature
                     "core/search.py",          # the search bar (core can't import sources/)
                     "core/budget.py"}          # Alpaca's share of the call budgets


def test_data_stream_has_one_door():
    """Alpaca market data comes through sources/market.py. Only the shell's search bar and call
    budgets also use data_stream (core can't import sources/); features never do."""
    users = {str(p.relative_to(BACKEND)) for p in BACKEND.rglob("*.py") if uses(p, "data_stream")}
    assert users == DATA_STREAM_DOORS, f"data_stream imported outside its doors: {users - DATA_STREAM_DOORS}"


def test_features_use_each_other_through_service():
    """A feature uses another only through its service.py: `from ..<other>.service import ...`
    or `from ..<other> import service`."""
    offenders = []
    for p in feature_files():
        own = p.relative_to(FEATURES).parts[0]
        for module, names in imports(p):
            parts = module.split(".")
            if parts[:2] != ["backend", "features"] or len(parts) < 3 or parts[2] == own:
                continue
            door = f"backend.features.{parts[2]}.service"
            if not (module == door or (module == door.rsplit(".", 1)[0] and names == ["service"])):
                offenders.append(f"{p.relative_to(WEB)}: {module} {names}")
    assert not offenders, f"features reaching into another feature's internals: {offenders}"


def test_routes_stay_thin():
    """pages.py and api.py read the request, call a service and answer: no data access of their own."""
    banned = ("data_stream", "backend.sources", "sqlalchemy", "pandas", "numpy",
              "backend.core.db", "backend.core.storage", "backend.core.cache", "backend.core.jobs")
    offenders = [f"{p.relative_to(WEB)}: {uses(p, *banned)}" for p in feature_files()
                 if p.name in ("pages.py", "api.py") and uses(p, *banned)]
    assert not offenders, f"routes doing a service's work: {offenders}"


def test_service_files_define_a_service():
    """Each service.py / <topic>_service.py defines a <Name>Service class and its one shared instance."""
    offenders = [p.relative_to(WEB) for p in feature_files() if is_service_file(p) and not defines_a_service(p)]
    assert not offenders, f"service files without a Service class and its instance: {offenders}"


def feature_arguments(pkg: Path) -> Set[str]:
    """The keyword arguments a feature package's __init__.py passes to Feature(...)."""
    calls = [n for n in ast.walk(ast.parse((pkg / "__init__.py").read_text()))
             if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "Feature"]
    return {k.arg for call in calls for k in call.keywords}


def test_features_share_one_shape():
    """Every feature: config.py, something it shows (a page: pages.py as its page_router, or a
    popup over every page: overlay), a service.py if it has logic, and no ad-hoc data-access
    folders (outside clients go in backend/sources/)."""
    for pkg in (BACKEND / "features").iterdir():
        if not (pkg / "__init__.py").exists():
            continue
        arguments = feature_arguments(pkg)
        assert (pkg / "config.py").exists(), pkg.name
        assert arguments & {"page_router", "overlay"}, f"features/{pkg.name}: shows no page and no popup"
        assert ("page_router" in arguments) == (pkg / "pages.py").exists(), \
            f"features/{pkg.name}: pages.py and Feature(page_router=...) go together"
        stray = [d.name for d in pkg.iterdir() if d.name in {"providers", "services", "sources", "apis", "clients"}]
        assert not stray, f"features/{pkg.name}: move {stray} to backend/sources/ or service.py"
        if (pkg / "api.py").exists():
            assert (pkg / "service.py").exists(), f"features/{pkg.name}: api.py without a service.py"


def test_colors_only_in_theme_files():
    css = [p for p in FRONTEND.rglob("*.css") if "themes" not in p.parts and "vendor" not in p.parts]
    offenders = [p.relative_to(WEB) for p in css
                 if re.search(r"#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(", p.read_text())]
    assert not offenders, f"raw colors outside themes/: {offenders}"


def test_sizes_only_in_theme_files():
    """Sizes, spacing and timings are theme variables too (media-query breakpoints can't be)."""
    length = re.compile(r"(?<![\w-])\d*\.?\d+(px|rem|em|ch|ms|s)\b")
    allowed = {"width: 1px; height: 1px;"}                                 # .visually-hidden utility
    offenders = []
    for p in FRONTEND.rglob("*.css"):
        if "themes" in p.parts or "vendor" in p.parts:
            continue
        for n, line in enumerate(p.read_text().splitlines(), 1):
            if line.lstrip().startswith("@media") or any(a in line for a in allowed):
                continue
            if length.search(line):
                offenders.append(f"{p.relative_to(WEB)}:{n}: {line.strip()}")
    assert not offenders, "raw sizes outside themes/ (add a variable to the theme):\n" + "\n".join(offenders)


def test_theme_variables_only_defined_in_theme_files():
    css = [p for p in FRONTEND.rglob("*.css") if "themes" not in p.parts and "vendor" not in p.parts]
    offenders = [p.relative_to(WEB) for p in css if re.search(r"^\s*:root\b", p.read_text(), re.M)]
    assert not offenders, f":root overrides outside themes/: {offenders}"


def test_no_inline_styles_in_templates():
    """No style="" and no <style> anywhere: data-driven CSS variables go in data-* attributes
    (core js/css-vars.js), so the Content-Security-Policy can forbid inline styles."""
    offenders = [f"{p.relative_to(WEB)}: {m.group(0)}" for p in FRONTEND.rglob("*.html")
                 for m in re.finditer(r'\bstyle="[^"]*"|<style\b', p.read_text())]
    assert not offenders, f"inline styles (move to CSS): {offenders}"


def test_no_inline_scripts_in_templates():
    """Scripts are files (the Content-Security-Policy allows no inline script)."""
    offenders = [f"{p.relative_to(WEB)}: {m.group(0)}" for p in FRONTEND.rglob("*.html")
                 for m in re.finditer(r"<script(?![^>]*\bsrc=)[^>]*>", p.read_text())]
    assert not offenders, f"inline scripts (move to a .js file): {offenders}"


def test_dark_theme_blocks_match():
    """Each theme repeats its dark palette for the OS setting and for the toggle: keep them equal."""
    for p in (FRONTEND / "core" / "static" / "css" / "themes").glob("*.css"):
        text = p.read_text()
        os_block = re.search(r"prefers-color-scheme: dark\)\s*\{\s*:root[^{]*\{(.*?)\}", text, re.S)
        toggle_block = re.search(r':root\[data-theme="dark"\]\s*\{(.*?)\}', text, re.S)
        if not (os_block and toggle_block):
            continue

        def values(block):
            return dict(re.findall(r"(--?[\w-]+|color-scheme)\s*:\s*([^;]+);", block.group(1)))
        normalize = lambda d: {k: " ".join(v.split()) for k, v in d.items()}   # noqa: E731
        assert normalize(values(os_block)) == normalize(values(toggle_block)), f"{p.name}: dark blocks differ"


def test_routes_raise_service_errors_not_http_exceptions():
    """Feature routes raise core/errors.py errors (one JSON/HTML shape for every error)."""
    offenders = [p.relative_to(WEB) for p in (BACKEND / "features").glob("*/*.py")
                 if p.name in ("api.py", "pages.py") and "HTTPException" in p.read_text()]
    assert not offenders, f"HTTPException in routes (raise a core.errors error): {offenders}"


def test_scripts_set_only_css_variables():
    """JS may pass numbers to CSS (style.setProperty("--x", ...)) but never sets styles itself."""
    offenders = []
    for p in FRONTEND.rglob("*.js"):
        if "vendor" in p.parts:
            continue
        for m in re.finditer(r"\.style(\.(?!setProperty\(\s*\"--)\w+|\s*=|\[)", p.read_text()):
            offenders.append(f"{p.relative_to(WEB)}: {m.group(0)}")
    assert not offenders, f"styles set from JS (use a CSS class or variable): {offenders}"


def test_no_styling_in_python():
    banned = re.compile(r"#[0-9a-fA-F]{6}\b|\brgba?\(|style=")
    offenders = [p.relative_to(WEB) for p in BACKEND.rglob("*.py") if banned.search(p.read_text())]
    assert not offenders, f"colors or styles in Python: {offenders}"


def test_every_feature_keeps_its_settings_in_config_py():
    missing = [pkg.name for pkg in (BACKEND / "features").iterdir()
               if (pkg / "__init__.py").exists() and not pkg.name.startswith("_")
               and not (pkg / "config.py").exists()]
    assert not missing, f"features without config.py: {missing}"


def test_features_register_from_their_config():
    """A feature's title, panel text and accent are settings: Feature(...) reads them from config.py."""
    literal = re.compile(r'\b(title|description|accent)=(?!config\.)')
    offenders = [p.relative_to(WEB) for p in (BACKEND / "features").glob("*/__init__.py")
                 if literal.search(p.read_text().split("Feature(", 1)[-1])]
    assert not offenders, f"Feature(...) values not read from config.py: {offenders}"


def test_routes_leave_service_errors_to_the_app():
    """Routes don't map a service's errors to status codes by hand: they raise core/errors.py
    errors, and main.py's one handler answers (JSON for the API, a page for browsers)."""
    offenders = [p.relative_to(WEB) for p in (BACKEND / "features").glob("*/api.py")
                 if re.search(r"except\s+\S*(Unavailable|SourceError|KeyError)", p.read_text())]
    assert not offenders, f"routes catching service errors: {offenders}"


def test_feature_pages_render_through_page_renderer():
    """Feature pages use templating.page_renderer (one line of setup), not hand-rolled feature lookups."""
    offenders = [p.relative_to(WEB) for p in (BACKEND / "features").glob("*/pages.py")
                 if "page_renderer(" not in p.read_text() or "def _feature" in p.read_text()]
    assert not offenders, f"pages.py without page_renderer: {offenders}"


def test_algorithms_folder_is_pure_logic():
    """features/algorithms/algorithms/ holds only the math: no data fetching, no web code."""
    folder = BACKEND / "features" / "algorithms" / "algorithms"
    banned = re.compile(r"^\s*(import|from)\s+(data_stream|fastapi|starlette|requests|\.\.)", re.M)
    offenders = [p.relative_to(WEB) for p in folder.glob("*.py") if banned.search(p.read_text())]
    assert not offenders, f"algorithm files importing data/web code: {offenders}"


def test_cached_methods_read_their_settings_when_called():
    """A cached method's seconds= / wait= is a number or a function of the instance
    (lambda self: self.cfg.X), never a config value copied at import: a service built with
    other settings, or settings changed later, must be honored."""
    copied = re.compile(r"ttl_cache\([^)]*=\s*(cfg|config|self\.cfg)\.")
    offenders = [p.relative_to(WEB) for p in BACKEND.rglob("*.py") if copied.search(p.read_text())]
    assert not offenders, f"ttl_cache settings read at import: {offenders}"


def test_importing_a_feature_does_nothing():
    """A feature's __init__.py only imports and declares `feature = Feature(...)`: its checks and
    hooks run from Feature(startup=..., link_for=...) once the app is built, never at import."""
    offenders = []
    for init in FEATURES.glob("*/__init__.py"):
        for node in ast.parse(init.read_text()).body:
            declares = (isinstance(node, ast.Assign) and [getattr(t, "id", "") for t in node.targets] == ["feature"])
            docstring = isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
            if not (declares or docstring or isinstance(node, (ast.Import, ast.ImportFrom))):
                offenders.append(f"{init.relative_to(WEB)}:{node.lineno}")
    assert not offenders, f"feature packages doing work at import: {offenders}"


def test_feature_templates_live_in_their_own_folder():
    """Every feature's templates share one search path, so each keeps them under
    templates/<feature>/: one feature's file can never shadow another's."""
    offenders = []
    for templates in (FRONTEND / "features").glob("*/templates"):
        own = templates / templates.parent.name
        offenders += [str(p.relative_to(FRONTEND)) for p in templates.rglob("*")
                      if p.is_file() and own not in p.parents]
    assert not offenders, f"templates outside features/<name>/templates/<name>/: {offenders}"
