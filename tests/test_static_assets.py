"""
The backend and the CloudFront upload script must agree on static file URLs: the version in
every page's asset links (backend/core/assets.py) is the folder collect_static.py uploads,
and the bundled core.css is the same text. They're separate on purpose (cloud/ never imports
the backend), so this checks them against each other.
"""
from backend.core import assets
from cloud.scripts import collect_static


def test_backend_and_upload_script_agree():
    assets.version.cache_clear()
    assert assets.version() == collect_static.version()
    assert [u for u, _ in assets.static_files()] == [u for u, _ in collect_static.static_files()]
    entry = collect_static.FRONTEND / "core" / "static" / collect_static.CORE_CSS
    assert assets.core_css() == collect_static.bundle_css(entry)
    assert (assets.VERSION_LENGTH, assets.CORE_CSS) == (collect_static.VERSION_LENGTH, collect_static.CORE_CSS)
