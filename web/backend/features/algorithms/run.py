"""
Run: one scan, as plain values. The feature's services pass it around (service.py runs it,
rating_service.py saves its ratings, view_service.py links to it) without importing each other.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Mapping, Tuple

from .algorithms import ALGORITHMS, Algorithm
from .target_service import Target


@dataclass(frozen=True)
class Run:
    """One scan: an algorithm, what it checks, and its page settings. Plain values only, so its
    repr (the ttl_cache key) is the same in every server copy."""
    algo_key: str
    target: Target
    params: Tuple[Tuple[str, float], ...] = ()          # sorted by name

    @classmethod
    def of(cls, algo: Algorithm, target: Target, params: Mapping[str, float]) -> "Run":
        return cls(algo.key, target, tuple(sorted(params.items())))

    @property
    def algo(self) -> Algorithm:
        return ALGORITHMS[self.algo_key]

    @property
    def param_values(self) -> Dict[str, float]:
        return dict(self.params)

    @property
    def params_text(self) -> str:
        """The page settings as text: "ratio=0.618" ("" = none)."""
        return ",".join(f"{k}={v:g}" for k, v in self.params)

    @property
    def key(self) -> str:
        """Its name in job and storage keys: "fibonacci/fund-SPY/ratio=0.618"."""
        return "/".join(p for p in (self.algo_key, self.target.key, self.params_text) if p)
