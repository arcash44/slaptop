"""
Work too slow for one web request, run in the background. A cold scan of 1,500 companies can
take a minute, and AWS App Runner cuts a request off at 120s.

    job = jobs.submit("algorithms:pe_ratio:fund=SPY", lambda: run(...), wait=8)
    if job.done:
        return job.result()           # the value, or raises the work's own error
    # else: answer 202 and let the page ask again (job.elapsed: seconds so far)

One job per key at a time: a second visitor (or the same page polling) joins the running job
instead of starting another. The work keeps its own result (its @ttl_cache and storage), so a
poll that reaches another server copy finds it there.

Scheduled precomputing: a feature lists functions in Feature(jobs=[...]) and run_scheduled()
calls them all. `python -m server.warm` runs it (EventBridge-scheduled on AWS, see
cloud/README.md), so visitors usually find the big scans already done.
"""
from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor, wait as wait_for
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, Optional

log = logging.getLogger(__name__)

WORKERS = 2                     # background jobs at once per server process
KEEP_FINISHED_SECONDS = 120     # a finished job nobody asked about is forgotten after this


@dataclass
class Job:
    key: str
    future: Future
    started: float = field(default_factory=time.monotonic)
    finished: Optional[float] = None

    @property
    def done(self) -> bool:
        return self.future.done()

    @property
    def elapsed(self) -> float:
        return round(time.monotonic() - self.started, 1)

    def result(self) -> Any:
        return self.future.result()


_executor: Optional[ThreadPoolExecutor] = None
_jobs: Dict[str, Job] = {}
_lock = threading.Lock()


def _pool() -> ThreadPoolExecutor:
    global _executor
    if _executor is None:
        _executor = ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="job")
    return _executor


def _forget_old(now: float) -> None:
    for key, job in list(_jobs.items()):
        if job.done:
            job.finished = job.finished or now
            if now - job.finished > KEEP_FINISHED_SECONDS:
                del _jobs[key]


def submit(key: str, work: Callable[[], Any], wait: float = 0.0,
           before_start: Optional[Callable[[], None]] = None) -> Job:
    """
    The job for `key`: the running one, or `work` started now. Waits up to `wait` seconds for it
    to finish, so quick work is answered at once. A finished job is handed over once and then
    forgotten (its result lives in the work's cache). before_start() runs only when a new job is
    about to start, e.g. a per-visitor limit; whatever it raises stops the start.
    """
    with _lock:
        _forget_old(time.monotonic())
        job = _jobs.get(key)
        if job is None:
            if before_start is not None:
                before_start()
            job = _jobs[key] = Job(key, _pool().submit(work))
    if wait > 0:
        wait_for([job.future], timeout=wait)
    if job.done:
        with _lock:
            if _jobs.get(key) is job:
                del _jobs[key]
    return job


def running() -> Dict[str, float]:
    """Jobs still running in this process: key -> seconds so far (for logs and /readyz)."""
    with _lock:
        return {k: j.elapsed for k, j in _jobs.items() if not j.done}


# ---------------------------------------------------------------- scheduled precomputing
def run_scheduled(features: Iterable) -> int:
    """Run every feature's scheduled jobs (Feature.jobs), one after another. Returns how many failed."""
    failures = 0
    for f in features:
        for job in getattr(f, "jobs", []):
            name = f"{f.key}.{getattr(job, '__name__', 'job')}"
            started = time.monotonic()
            try:
                job()
                log.info("Scheduled job %s finished in %.1fs", name, time.monotonic() - started)
            except Exception:
                failures += 1
                log.exception("Scheduled job %s failed", name)
    return failures
