"""
Work too slow for one web request, run in the background. A cold scan of 1,500 companies can
take a minute, and AWS App Runner cuts a request off at 120s.

    job = jobs.submit("algorithms:pe_ratio/fund-SPY", lambda: run(...), wait=2, timeout=300)
    return replies.job(job)           # its result (or the work's own error), else 202 "running"

One job per key at a time, across every server copy: a second visitor (or the same page
polling, wherever the load balancer sends it) joins the running job instead of starting another.
A copy that starts a job leaves a marker in the cache (CACHE_URL, shared on AWS) until it
finishes; other copies see it and answer "running" without starting anything. The work keeps
its own result (its @ttl_cache and storage), so the poll after it finishes finds it on any copy.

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

from . import cache

log = logging.getLogger(__name__)

WORKERS = 2                     # background jobs at once per server process
KEEP_FINISHED_SECONDS = 120     # a finished job nobody asked about is forgotten after this
MARKER = "slaptop:job:"         # cache key prefix of a running job (value: when it started)


@dataclass
class Job:
    key: str
    future: Optional[Future] = None     # None: running on another server copy
    started: float = field(default_factory=time.time)
    finished: Optional[float] = None

    @property
    def done(self) -> bool:
        return self.future is not None and self.future.done()

    @property
    def elapsed(self) -> float:
        return round(time.time() - self.started, 1)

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


def finished(key: str, value: Any) -> Job:
    """A job that's already done: work whose result was kept, answered like any other job."""
    future: Future = Future()
    future.set_result(value)
    return Job(key, future)


def submit(key: str, work: Callable[[], Any], wait: float = 0.0, timeout: float = 300.0,
           before_start: Optional[Callable[[], None]] = None) -> Job:
    """
    The job for `key`: the one running here or on another copy, or `work` started now. Waits up
    to `wait` seconds for it to finish, so quick work is answered at once. `timeout`: the
    longest the work can take (another copy's marker counts for this long, in case that copy
    died). A finished job is handed over once and then forgotten (its result lives in the work's
    cache). before_start() runs only when new work is about to start, e.g. a per-visitor limit;
    whatever it raises stops the start.
    """
    with _lock:
        now = time.time()
        _forget_old(now)
        job = _jobs.get(key)
        if job is None:
            if not cache.claim(MARKER + key, timeout, value=now):
                found, started = cache.get(MARKER + key)
                return Job(key, started=started if found else now)
            try:
                if before_start is not None:
                    before_start()
            except BaseException:
                cache.release(MARKER + key)
                raise
            job = _jobs[key] = Job(key, _pool().submit(_run, key, work), started=now)
    if wait > 0:
        wait_for([job.future], timeout=wait)
    if job.done:
        with _lock:
            if _jobs.get(key) is job:
                del _jobs[key]
    return job


def _run(key: str, work: Callable[[], Any]) -> Any:
    try:
        return work()
    finally:
        cache.release(MARKER + key)


def running() -> Dict[str, float]:
    """Jobs still running in this process: key -> seconds so far (for logs and /readyz)."""
    with _lock:
        return {k: j.elapsed for k, j in _jobs.items() if not j.done}


# ---------------------------------------------------------------- scheduled precomputing
def run_scheduled(features: Iterable) -> int:
    """Run every feature's scheduled jobs (Feature.jobs), one after another. Returns how many
    failed."""
    failures = 0
    for f in features:
        for job in f.jobs:
            name = f"{f.key}.{getattr(job, '__name__', 'job')}"
            started = time.monotonic()
            try:
                job()
                log.info("Scheduled job %s finished in %.1fs", name, time.monotonic() - started)
            except Exception:
                failures += 1
                log.exception("Scheduled job %s failed", name)
    return failures
