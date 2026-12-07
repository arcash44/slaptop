"""
Security headers on every response (added by main.py).

    Content-Security-Policy     only this site's own scripts and styles run (plus the static
                                host when STATIC_URL is a CDN, and image hosts features declare
                                in Feature(img_sources=[...]), e.g. company logos)
    X-Content-Type-Options      nosniff
    Referrer-Policy             strict-origin-when-cross-origin
    X-Frame-Options             DENY (frame-ancestors 'none' in the CSP, for older browsers)
    Permissions-Policy          no camera, microphone, location, ...
    Strict-Transport-Security   only when ENVIRONMENT=production (HTTPS is guaranteed there)

The page has no inline scripts or style attributes. The only inline <style> blocks are the
ones vendored libraries add themselves (the chart library's required attribution logo); they're
found in the vendored files at startup and allowed by their exact hash (inline_style_hashes()).
"""
from __future__ import annotations

import base64
import hashlib
import re
from pathlib import Path
from typing import Iterable, List
from urllib.parse import urlparse

# A vendored script creating a <style> element and filling it: document.createElement("style"),
# x.innerText="..." (how Lightweight Charts styles its attribution logo).
_INLINE_STYLE = re.compile(r'createElement\("style"\),\s*[\w.$]+\.(?:innerText|textContent)="([^"]*)"')
HSTS = "max-age=63072000; includeSubDomains"
UNGUARDED_PATHS = ("/api/docs",)           # Swagger UI loads its own scripts from a CDN


def origin(url: str) -> str:
    """https://cdn.example/static -> https://cdn.example ("" for a relative URL)."""
    u = urlparse(url)
    return f"{u.scheme}://{u.netloc}" if u.scheme and u.netloc else ""


def _hash(text: str) -> str:
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode()).digest()).decode() + "'"


def inline_style_hashes(vendor_dir: Path) -> List[str]:
    """CSP hashes for the <style> blocks the vendored scripts in vendor_dir create."""
    found = {m.group(1) for p in sorted(vendor_dir.glob("*.js")) for m in _INLINE_STYLE.finditer(p.read_text())}
    return [_hash(text) for text in sorted(found)]


def content_security_policy(static_url: str, img_sources: Iterable[str] = (),
                            style_hashes: Iterable[str] = ()) -> str:
    static = origin(static_url)
    extra = [static] if static else []
    images: List[str] = ["'self'", "data:"] + sorted({o for o in map(origin, img_sources) if o}) + extra
    directives = {
        "default-src": ["'self'"],
        "script-src": ["'self'"] + extra,
        "style-src": ["'self'"] + list(style_hashes) + extra,
        "img-src": images,
        "font-src": ["'self'"] + extra,
        "connect-src": ["'self'"],
        "object-src": ["'none'"],
        "base-uri": ["'self'"],
        "form-action": ["'self'"],
        "frame-ancestors": ["'none'"],
    }
    return "; ".join(f"{name} {' '.join(values)}" for name, values in directives.items())


class SecurityHeaders:
    """Pure ASGI middleware: adds the headers above to every HTTP response."""

    def __init__(self, app, csp: str, hsts: bool = False):
        self.app = app
        common = [(b"x-content-type-options", b"nosniff"),
                  (b"referrer-policy", b"strict-origin-when-cross-origin"),
                  (b"x-frame-options", b"DENY"),
                  (b"permissions-policy", b"camera=(), microphone=(), geolocation=(), payment=()")]
        if hsts:
            common.append((b"strict-transport-security", HSTS.encode()))
        self.headers = common
        self.csp = (b"content-security-policy", csp.encode())

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        guarded = not scope["path"].startswith(UNGUARDED_PATHS)

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                names = {k.lower() for k, _ in message.get("headers", [])}
                extra = [h for h in self.headers if h[0] not in names]
                if guarded and self.csp[0] not in names:
                    extra.append(self.csp)
                message = {**message, "headers": list(message.get("headers", [])) + extra}
            await send(message)

        await self.app(scope, receive, send_with_headers)
