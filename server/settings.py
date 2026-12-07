"""
Process settings for the server, from environment variables.

HOST, PORT and WEB_WORKERS are read by the uvicorn command itself (server/run.sh,
cloud/docker/Dockerfile). App settings (theme, features, infrastructure URLs) live
in web/backend/settings.py; each feature's own settings in its config.py.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class ServerSettings:
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "info"))
    log_format: str = field(default_factory=lambda: os.getenv("LOG_FORMAT", "text"))   # text | json
