"""
Which algorithms exist (algorithms/ALGORITHMS), and what each one runs with (config.py).

A setting <NAME> of an algorithm lives in config.py as <PREFIX>_<NAME> (FIB_RATIO), or as the
shared <NAME> when every algorithm uses it. Page-adjustable settings (Param) are buttons:
<PREFIX>_<NAME>_CHOICES lists them, and only those values are accepted.
"""
from __future__ import annotations

import itertools
from typing import Dict, List, Mapping

from ...core.errors import InvalidParam, NotFound
from . import config
from .algorithms import ALGORITHMS, Algorithm, Param

SHARED_GUIDES = ("rating", "signal")      # every results table has these columns (page.html), so
                                          # every algorithm needs their guides


class CatalogService:
    """The algorithms and their settings."""

    def __init__(self, algorithms: Mapping[str, Algorithm] = ALGORITHMS, cfg=config):
        self.algorithms, self.cfg = algorithms, cfg

    def all(self) -> List[Algorithm]:
        return list(self.algorithms.values())

    def get(self, key: str) -> Algorithm:
        """The algorithm with this key. Raises NotFound."""
        algo = self.algorithms.get(key)
        if algo is None:
            raise NotFound("No such algorithm.")
        return algo

    # ---------------------------------------------------------------- settings
    def setting(self, algo: Algorithm, name: str):
        """A per-algorithm config value, e.g. setting(algo, "LOOKBACK_DAYS") -> config.RSI2_LOOKBACK_DAYS.
        Raises ValueError if config doesn't have it (check() asks for every one at startup)."""
        attr = f"{algo.prefix}_{name}"
        if not hasattr(self.cfg, attr):
            raise ValueError(f"algorithms config: {attr} is missing")
        return getattr(self.cfg, attr)

    def settings(self, algo: Algorithm, cls, **overrides):
        """A Settings or Report dataclass from config: field <name> comes from <PREFIX>_<NAME>,
        else the shared <NAME>. Raises ValueError if config has neither (check() runs this at
        startup)."""
        return cls(**{**{name: self._field(algo, name) for name in cls.__dataclass_fields__}, **overrides})

    def _field(self, algo: Algorithm, name: str):
        for attr in (f"{algo.prefix}_{name.upper()}", name.upper()):
            if hasattr(self.cfg, attr):
                return getattr(self.cfg, attr)
        raise ValueError(f"algorithms config: {algo.prefix}_{name.upper()} is missing "
                         f"(a setting of {algo.key}; or a shared {name.upper()})")

    # ---------------------------------------------------------------- page-adjustable settings
    def param_default(self, algo: Algorithm, param: Param):
        return self.setting(algo, param.name.upper())

    def param_choices(self, algo: Algorithm) -> Dict[str, list]:
        """Each page-adjustable setting's buttons: {name: config <PREFIX>_<NAME>_CHOICES}."""
        return {p.name: list(self.setting(algo, f"{p.name.upper()}_CHOICES")) for p in algo.params}

    def read_params(self, algo: Algorithm, query: Mapping[str, str]) -> Dict[str, float]:
        """The algorithm's page-adjustable settings from a query string, defaults filled in.
        Raises InvalidParam (HTTP 422) for a value that isn't one of its choices."""
        choices = self.param_choices(algo)
        try:
            return {p.name: p.parse(query[p.name], choices[p.name]) if query.get(p.name)
                    else self.param_default(algo, p) for p in algo.params}
        except ValueError as e:
            raise InvalidParam(str(e)) from None

    def param_sets(self, algo: Algorithm) -> List[Dict[str, float]]:
        """Every combination of the algorithm's page buttons (one run each)."""
        choices = self.param_choices(algo)
        names = [p.name for p in algo.params]
        return [dict(zip(names, combo)) for combo in itertools.product(*(choices[n] for n in names))]

    # ---------------------------------------------------------------- startup check
    def config_names(self, algo: Algorithm) -> List[str]:
        """Every <PREFIX>_ name config may hold for this algorithm."""
        fields = list(algo.module.Settings.__dataclass_fields__) + list(algo.module.Report.__dataclass_fields__)
        names = [f.upper() for f in fields] + ["LOOKBACK_DAYS", "CHART_RANGE"]
        names += [n for p in algo.params for n in (p.name.upper(), f"{p.name.upper()}_CHOICES")]
        return [f"{algo.prefix}_{n}" for n in names]

    def check(self) -> None:
        """Fail loudly at startup on a settings mistake: a misspelled <PREFIX>_ name, a missing
        one, a default that isn't a choice, a value its Settings rejects, or an algorithm
        without the SHARED_GUIDES."""
        if self.cfg.DEFAULT_ALGORITHM not in self.algorithms:
            raise ValueError(f"algorithms config: DEFAULT_ALGORITHM {self.cfg.DEFAULT_ALGORITHM!r} "
                             f"isn't one of {', '.join(self.algorithms)}")
        known = {a.prefix: (a, self.config_names(a)) for a in self.all()}
        for name in dir(self.cfg):
            algo, names = known.get(name.split("_", 1)[0], (None, []))
            if algo and name.isupper() and name not in names:
                raise ValueError(f"algorithms config: {name} isn't a setting of {algo.key} "
                                 f"(known: {', '.join(names)})")
        for algo in self.all():
            guides = {column for column, _, _ in self.cfg.COLUMN_GUIDES.get(algo.key, ())}
            if not set(SHARED_GUIDES) <= guides:
                raise ValueError(f"algorithms config: COLUMN_GUIDES for {algo.key} needs "
                                 f"{' and '.join(SHARED_GUIDES)} (every results table has them)")
            self.setting(algo, "LOOKBACK_DAYS")
            self.setting(algo, "CHART_RANGE")
            for p in algo.params:
                if self.param_default(algo, p) not in self.param_choices(algo)[p.name]:
                    raise ValueError(f"algorithms config: {algo.prefix}_{p.name.upper()} must be one of "
                                     f"{algo.prefix}_{p.name.upper()}_CHOICES")
            self.settings(algo, algo.module.Settings)       # every field set; its own checks
            self.settings(algo, algo.module.Report)         # (__post_init__) run too


catalog = CatalogService()
