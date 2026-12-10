"""
Scheduled precompute: run every feature's scheduled jobs (Feature(jobs=[...]), e.g. the
algorithms on every fund button) so visitors find the big scans already done.

    python -m server.warm          (with web/ and the project root on PYTHONPATH)

Locally: run it by hand whenever you like. On AWS: an EventBridge schedule runs it as a
one-off task with the same image and settings as the web service (cloud/README.md). Results
land in the shared storage (STORAGE_URL, S3), where every server copy finds them.
Creates the database tables first, as app startup does (the jobs save ratings). Exits 1 if any
job failed (the logs say which).
"""
from __future__ import annotations

import logging
import sys

from backend.core import jobs
from backend.core.db import init_db

from .app import app

log = logging.getLogger("slaptop.warm")


def main() -> int:
    init_db(app.state.features)
    failures = jobs.run_scheduled(app.state.features)
    log.info("Precompute finished: %s", "all jobs succeeded" if not failures else f"{failures} job(s) failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
