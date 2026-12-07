"""
Gather every static file (core + all features) into one folder for S3 + CloudFront, under the
current version, laid out exactly as the page URLs expect:

    build/static/<version>/css/core.css                  (the core stylesheets, bundled)
    build/static/<version>/js/search.js, ...
    build/static/<version>/features/<name>/<file>

    python cloud/scripts/collect_static.py                # -> build/static
    aws s3 sync build/static s3://<bucket>/static \
        --cache-control "public, max-age=31536000, immutable"
    # then set STATIC_URL=https://<cloudfront-domain>/static on the server

A new version gets a new folder, so pages still open on the old version keep working while
a deploy rolls out (sync without --delete; clear old versions now and then).

The version and the CSS bundling are worked out exactly as web/backend/core/assets.py does
(a test checks they agree), without importing the backend.
"""
from __future__ import annotations

import hashlib
import re
import shutil
import sys
from pathlib import Path
from typing import Iterator, Tuple

PROJECT = Path(__file__).resolve().parents[2]
FRONTEND = PROJECT / "web" / "frontend"
DEFAULT_OUT = PROJECT / "build" / "static"
VERSION_LENGTH = 12                       # same as backend/core/assets.py
CORE_CSS = "css/core.css"
_IMPORT = re.compile(r'^@import url\("([^"]+)"\);[ \t]*$', re.M)


def static_files(frontend: Path = FRONTEND) -> Iterator[Tuple[str, Path]]:
    """(URL path under /static, file) for every static file, in a stable order."""
    roots = [("", frontend / "core" / "static")] + [
        (f"features/{d.name}/", d / "static") for d in sorted((frontend / "features").iterdir())
        if (d / "static").is_dir()]
    for prefix, root in roots:
        for path in sorted(p for p in root.rglob("*") if p.is_file()):
            yield prefix + path.relative_to(root).as_posix(), path


def version(frontend: Path = FRONTEND) -> str:
    h = hashlib.sha256()
    for url_path, path in static_files(frontend):
        h.update(url_path.encode() + b"\0" + path.read_bytes() + b"\0")
    return h.hexdigest()[:VERSION_LENGTH]


def bundle_css(path: Path) -> str:
    return _IMPORT.sub(lambda m: bundle_css(path.parent / m.group(1)).rstrip("\n"), path.read_text())


def collect(out: Path = DEFAULT_OUT, frontend: Path = FRONTEND) -> Tuple[str, int]:
    """Write every static file to out/<version>/...; returns (version, file count)."""
    ver = version(frontend)
    target = out / ver
    if target.exists():
        shutil.rmtree(target)
    count = 0
    for url_path, path in static_files(frontend):
        dest = target / url_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)
        count += 1
    entry = frontend / "core" / "static" / CORE_CSS
    if entry.is_file():                                  # the core stylesheets, in one file
        (target / CORE_CSS).write_text(bundle_css(entry))
    return ver, count


def main(argv=None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    out = Path(argv[0]) if argv else DEFAULT_OUT
    ver, count = collect(out)
    print(f"Collected {count} files into {out / ver} (STATIC_URL serves them as <STATIC_URL>/{ver}/...)")


if __name__ == "__main__":  # pragma: no cover
    main()
