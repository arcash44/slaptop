# Production image for slaptop: runs locally (docker compose) and on AWS (App Runner, ECS).
# Build from the project root:   docker build -f cloud/docker/Dockerfile -t slaptop .
# All configuration comes from environment variables at runtime (see .env.example);
# secrets are never baked into the image.
FROM python:3.15-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/srv/web:/srv \
    ENVIRONMENT=production \
    LOG_FORMAT=json \
    HOST=0.0.0.0 \
    PORT=8000 \
    WEB_WORKERS=1 \
    ALPACA_RATE_BUDGET=190 \
    DATA_STREAM_CACHE_DIR=/tmp/slaptop-cache \
    STORAGE_URL=file:///tmp/slaptop-cache/web \
    DATABASE_URL=sqlite:////tmp/slaptop-data/slaptop.db

WORKDIR /srv

# Dependencies first (cached layer), then code.
COPY alpaca/pyproject.toml alpaca/pyproject.toml
COPY alpaca/data_stream alpaca/data_stream
COPY web/requirements.txt web/requirements.txt
COPY server/requirements.txt server/requirements.txt
COPY cloud/requirements.txt cloud/requirements.txt
COPY cloud/requirements.lock cloud/requirements.lock
# Exact versions from the lock file (reproducible builds), then the data layer itself.
RUN pip install --no-cache-dir -r cloud/requirements.lock \
 && pip install --no-cache-dir --no-deps ./alpaca

COPY web/backend web/backend
COPY web/frontend web/frontend
COPY server server
COPY cloud cloud

RUN useradd --create-home appuser
USER appuser

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request,os; urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/healthz')"
# One worker per container: scale by running more containers (App Runner / ECS do this), so
# each process has one memory cache and one symbol list. ALPACA_RATE_BUDGET is the whole
# account's budget once CACHE_URL=redis:// (every container shares it, counted in Redis); without
# Redis it's per process, so lower it to 200 / (WEB_WORKERS x containers) on the free plan.
# --forwarded-allow-ips='*' trusts X-Forwarded-For from anyone who can reach the container: fine
# behind App Runner / an ALB, where only the load balancer can. Narrow it if the port is public.
# `exec` makes uvicorn PID 1, so it gets SIGTERM on deploys and shuts down gracefully.
CMD ["sh", "-c", "exec uvicorn server.app:app --host $HOST --port $PORT --workers $WEB_WORKERS --proxy-headers --forwarded-allow-ips='*'"]
