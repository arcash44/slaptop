"""
App settings, read from environment variables (with local defaults).

Locally the defaults just work (and an optional slaptop/.env file is read). On AWS
you set the same names as environment variables on App Runner / ECS, with secrets
from Secrets Manager. Process settings (host, port, logging) are in server/settings.py.

    Setting            Local default                  On AWS (example)
    -----------------  -----------------------------  -----------------------------------------
    DATABASE_URL       sqlite file in web/.data/      postgresql+psycopg://user:pw@<rds-host>/slaptop
    CACHE_URL          memory://                      redis://<elasticache-host>:6379/0
    STORAGE_URL        file://web/.cache              s3://<bucket>/cache
    STATIC_URL         /static                        https://<cloudfront-domain>/static
    THEME              default                        default
    TRUSTED_PROXIES    0                              1 (App Runner, or an ALB)

The infrastructure URLs are generic; the AWS adapters for them live in cloud/.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

WEB_DIR = Path(__file__).resolve().parent.parent          # slaptop/web
PROJECT_DIR = WEB_DIR.parent                               # slaptop
FRONTEND_DIR = WEB_DIR / "frontend"

# Optional local .env (never present on AWS, where real environment variables are set).
load_dotenv(PROJECT_DIR / ".env")


def _env(name: str, default: str):
    return field(default_factory=lambda: os.getenv(name, default))


def _int(name: str, default: int):
    return field(default_factory=lambda: int(os.getenv(name, default)))


def _list(name: str):
    return field(default_factory=lambda: tuple(x.strip() for x in os.getenv(name, "").split(",") if x.strip()))


@dataclass(frozen=True)
class Settings:
    """Read from the environment when created (get_settings() creates it once)."""
    # ---- app (its name is core/config.py APP_NAME)
    environment: str = _env("ENVIRONMENT", "local")            # local | staging | production

    # ---- infrastructure (generic URLs; swap for AWS services, no code changes)
    database_url: str = _env("DATABASE_URL", f"sqlite:///{WEB_DIR / '.data' / 'slaptop.db'}")
    cache_url: str = _env("CACHE_URL", "memory://")
    storage_url: str = _env("STORAGE_URL", f"file://{WEB_DIR / '.cache'}")

    # ---- frontend
    theme: str = _env("THEME", "default")                      # file in frontend/core/static/css/themes/
    static_url: str = field(default_factory=lambda: os.getenv("STATIC_URL", "/static").rstrip("/"))
    core_static_dir: Path = FRONTEND_DIR / "core" / "static"
    features_frontend_dir: Path = FRONTEND_DIR / "features"

    # ---- features
    disabled_features: tuple = _list("DISABLED_FEATURES")      # e.g. DISABLED_FEATURES=funds

    # ---- requests
    # Proxies in front of the app that append to X-Forwarded-For (core/throttle.client_ip):
    # 0 locally, 1 behind App Runner or an ALB, 2 with CloudFront in front of those.
    trusted_proxies: int = _int("TRUSTED_PROXIES", 0)

    # ---- search (each feature's own settings are in features/<name>/config.py)
    search_suggestion_limit: int = _int("SEARCH_SUGGESTION_LIMIT", 8)

    # ---- outside data sources
    # Who we are, for every outside service that should know: "<app name> <contact email>", e.g.
    # CONTACT_USER_AGENT="slaptop you@example.com". The SEC requires it of every automated client
    # (https://www.sec.gov/os/accessing-edgar-data): earnings data (algorithms: P/E) is refused
    # with a hint while it's empty. State Street gets it as a courtesy (holdings work without it).
    contact_user_agent: str = _env("CONTACT_USER_AGENT", "")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
