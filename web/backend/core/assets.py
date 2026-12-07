"""
Static file URLs that change whenever the files do, so browsers and CloudFront can keep them
for a year without ever serving old JS against new HTML.

    asset("css/base.css")
        locally (STATIC_URL=/static)       -> /static/css/base.css?v=3f9a1c0b2d4e
        CloudFront (STATIC_URL=https://...) -> https://<cdn>/static/3f9a1c0b2d4e/css/base.css

The version is a hash of every static file (core + all features), so any edit gives every URL
a new one. Locally main.py serves /static/... and marks requests carrying the current ?v= as
immutable. For CloudFront, cloud/scripts/collect_static.py computes the same version (a test
checks they agree) and writes the files under it.

css/core.css lists the core stylesheets with @import, in order. bundle_css() inlines them, so
a page loads one core stylesheet (main.py serves the bundle; collect_static.py writes it).
"""
from __future__ import annotations

import hashlib
import re
from functools import lru_cache
from pathlib import Path
from typing import Iterator, Tuple

from ..settings import get_settings

VERSION_LENGTH = 12
CORE_CSS = "css/core.css"                  # the bundle entry file (under core/static)
IMMUTABLE = "public, max-age=31536000, immutable"
REVALIDATE = "no-cache"                    # anything without the current version: check each time
_IMPORT = re.compile(r'^@import url\("([^"]+)"\);[ \t]*$', re.M)


def static_files() -> Iterator[Tuple[str, Path]]:
    """(URL path under /static, file) for every static file, in a stable order."""
    s = get_settings()
    roots = [("", s.core_static_dir)] + [
        (f"features/{d.name}/", d / "static") for d in sorted(s.features_frontend_dir.iterdir())
        if (d / "static").is_dir()]
    for prefix, root in roots:
        for path in sorted(p for p in root.rglob("*") if p.is_file()):
            yield prefix + path.relative_to(root).as_posix(), path


@lru_cache(maxsize=1)
def version() -> str:
    """Hash of every static file's path and bytes (computed once per process)."""
    h = hashlib.sha256()
    for url_path, path in static_files():
        h.update(url_path.encode() + b"\0" + path.read_bytes() + b"\0")
    return h.hexdigest()[:VERSION_LENGTH]


def asset(path: str) -> str:
    """The public, versioned URL for a static file, e.g. asset("js/search.js")."""
    base = get_settings().static_url
    if base.startswith(("http://", "https://")):
        return f"{base}/{version()}/{path}"
    return f"{base}/{path}?v={version()}"


def bundle_css(path: Path) -> str:
    """The stylesheet with each `@import url("x.css");` line replaced by that file, recursively."""
    return _IMPORT.sub(lambda m: bundle_css(path.parent / m.group(1)).rstrip("\n"), path.read_text())


@lru_cache(maxsize=1)
def core_css() -> str:
    return bundle_css(get_settings().core_static_dir / CORE_CSS)


def cache_control(query_string: bytes) -> str:
    """Cache-Control for a static file request: a year if it names the current version."""
    return IMMUTABLE if f"v={version()}".encode() in query_string.split(b"&") else REVALIDATE
