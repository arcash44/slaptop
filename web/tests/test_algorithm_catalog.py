"""
Algorithms catalog (catalog_service.py): the registry, the contract every algorithm follows,
and the settings each one runs with (config.py).
"""
import json
from dataclasses import MISSING
from pathlib import Path

import pytest

from backend.core.errors import InvalidParam, NotFound
from backend.features.algorithms import config
from backend.features.algorithms.algorithms import ALGORITHMS, Param
from backend.features.algorithms.algorithms import fibonacci as fib
from backend.features.algorithms.algorithms import rated
from backend.features.algorithms.catalog_service import CatalogService, catalog
from fakes import copy_config

TEMPLATES = Path(__file__).resolve().parents[1] / "frontend/features/algorithms/templates/algorithms"


@pytest.mark.parametrize("key", list(ALGORITHMS))
def test_every_algorithm_follows_the_contract(key):
    """Each registered algorithm has everything the run service, the API and the page rely on."""
    algo = catalog.get(key)
    m = algo.module
    for name in ("NEEDS", "TEXTS", "Settings", "check_watchlist", "report"):
        assert hasattr(m, name), (key, name)
    assert m.Report is rated.Report                                          # one results list for all
    assert {"reasons", "excluded", "ratings"} <= set(m.TEXTS)
    assert json.loads(json.dumps(m.TEXTS)) == m.TEXTS                        # JSON-ready as is
    assert (TEMPLATES / "methods" / f"{key}.html").exists()                  # its explanation
    assert catalog.setting(algo, "LOOKBACK_DAYS") > 0 and catalog.setting(algo, "CHART_RANGE")
    assert key in config.METHOD_SOURCES
    for cls in (m.Settings, m.Report):                                       # every knob is in config.py
        built = catalog.settings(algo, cls)
        for name in cls.__dataclass_fields__:
            attr = next(a for a in (f"{algo.prefix}_{name.upper()}", name.upper()) if hasattr(config, a))
            assert getattr(built, name) == getattr(config, attr), (key, name)
    for p in algo.params:                                                    # page-adjustable settings
        assert p.name in m.Settings.__dataclass_fields__
        assert catalog.param_default(algo, p) in catalog.param_choices(algo)[p.name]


def test_registry_and_api_list(client):
    assert [a.key for a in catalog.all()] == list(ALGORITHMS)
    data = client.get("/api/v1/algorithms").json()
    assert data["default"] == config.DEFAULT_ALGORITHM in ALGORITHMS
    assert [a["key"] for a in data["algorithms"]] == list(ALGORITHMS)
    assert list(ALGORITHMS)[0] == config.DEFAULT_ALGORITHM                      # the default is the first choice
    listed = {a["key"]: a for a in data["algorithms"]}
    assert listed["fibonacci"]["params"] == ["ratio"]
    assert {key: a["needs"] for key, a in listed.items()} == {
        "fibonacci": [], "pe_ratio": ["earnings", "weekly_prices"], "trend_template": ["rs_reference"],
        "rsi2_pullback": []}


def test_get_raises_for_an_unknown_algorithm():
    assert catalog.get("fibonacci").key == "fibonacci"
    with pytest.raises(NotFound, match="No such algorithm"):
        catalog.get("nope")


def test_param_parsing():
    """Only the configured choices are accepted: any other number would be a whole new scan."""
    p = Param("ratio", "Ratio")
    choices = [0.382, 0.5, 0.618]
    assert p.parse("0.5", choices) == 0.5 and p.parse("0.50", choices) == 0.5 and p.parse(".618", choices) == 0.618
    for bad in ("abc", "2", "0.6181", "0.51", "nan", "inf", None):
        with pytest.raises(ValueError, match="one of 0.382, 0.5, 0.618"):
            p.parse(bad, choices)
    algo = catalog.get("fibonacci")
    assert catalog.read_params(algo, {}) == {"ratio": config.FIB_RATIO}
    assert catalog.read_params(algo, {"ratio": "0.5", "other": "x"}) == {"ratio": 0.5}
    with pytest.raises(InvalidParam) as e:
        catalog.read_params(algo, {"ratio": "0.6181"})
    assert e.value.status_code == 422
    assert catalog.read_params(catalog.get("trend_template"), {"ratio": "9"}) == {}   # not its param


def test_param_sets_are_every_combination_of_buttons():
    assert catalog.param_sets(catalog.get("fibonacci")) == [{"ratio": r} for r in config.FIB_RATIO_CHOICES]
    assert catalog.param_sets(catalog.get("pe_ratio")) == [{}]


def test_check_catches_config_mistakes():
    catalog.check()                                                          # the shipped config is fine
    for changes, error in [
        ({"FIB_TOLERENCE_PCT": 1.0}, "FIB_TOLERENCE_PCT isn't a setting of fibonacci"),   # a typo
        ({"FIB_RATIO": 0.7}, "FIB_RATIO must be one of FIB_RATIO_CHOICES"),               # default not a button
        ({"FIB_TOUCH_DAYS": 0}, "touch_days"),                                           # its Settings refuse it
        ({"DEFAULT_ALGORITHM": "nope"}, "DEFAULT_ALGORITHM"),
        ({"COLUMN_GUIDES": {**config.COLUMN_GUIDES, "trend_template": []}},
         "COLUMN_GUIDES for trend_template needs rating and signal"),
        ({"COLUMN_GUIDES": {**config.COLUMN_GUIDES, "pe_ratio": config.COLUMN_GUIDES["pe_ratio"][1:]}},
         "COLUMN_GUIDES for pe_ratio needs rating and signal"),                     # no rating guide
    ]:
        with pytest.raises(ValueError, match=error):
            CatalogService(cfg=copy_config(config, **changes)).check()
    cfg = copy_config(config)
    del cfg.TT_CHART_RANGE
    with pytest.raises(ValueError, match="TT_CHART_RANGE is missing"):
        CatalogService(cfg=cfg).check()


def test_every_setting_has_one_home_in_config():
    """Settings and Reports have no defaults of their own: a field missing from config.py (and
    with no shared value) stops the app at startup instead of quietly using another number."""
    cfg = copy_config(config)
    del cfg.FIB_MIN_GAIN_PCT
    with pytest.raises(ValueError, match="FIB_MIN_GAIN_PCT is missing .a setting of fibonacci"):
        CatalogService(cfg=cfg).check()
    for algo in ALGORITHMS.values():
        for cls in (algo.module.Settings, algo.module.Report):
            fields = cls.__dataclass_fields__.values()
            assert all(f.default is MISSING and f.default_factory is MISSING for f in fields), cls


def test_settings_come_from_config_with_shared_fallback():
    """Field <name> is read from <PREFIX>_<NAME>, else the shared <NAME>, so new knobs flow through."""
    cfg = copy_config(config, FIB_MIN_GAIN_PCT=40.0, FIB_MAX_RALLY_DIP=None, MAX_SHOWN=4)
    tuned = CatalogService(cfg=cfg)
    s = tuned.settings(tuned.get("fibonacci"), fib.Settings, ratio=0.5)
    assert (s.min_gain_pct, s.max_rally_dip, s.ratio) == (40.0, None, 0.5)
    tt = tuned.get("trend_template")
    assert tuned.settings(tt, rated.Report).max_shown == 4                        # shared default
    cfg.TT_MAX_SHOWN = 2                                                          # per-algorithm override
    assert tuned.settings(tt, rated.Report).max_shown == 2
