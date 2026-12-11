"""
What every SCREEN algorithm shares: a list of named rules, each passed or failed.

A screen module (trend_template.py, rsi2_pullback.py, ...) writes:
    RULES                      {rule_key: "text shown to people"}, in order
    TEXTS = texts(RULES)       the rules and the reason a stock can't be judged
    Settings                   a dataclass of its knobs (values come from ../config.py)
    check_watchlist(bars_by_symbol, settings) -> List[ScreenResult]   (use judge() and rank())
    report = reporter(RULES)

and imports LAYOUT, GROUPS, RATED and Report from here, which completes the algorithm
contract in __init__.py. Results are shown as two lists: every stock that passes all
rules, then the ones closest to passing.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Dict, List, Mapping, Optional

NOT_ENOUGH_DATA = "not_enough_data"
NOT_ENOUGH_DATA_TEXT = "Not enough price history"

LAYOUT = "screen"
GROUPS = ("passed", "closest")
RATED = False                     # results have no 1-5 rating


def texts(rules: Mapping[str, str]) -> dict:
    """A screen's TEXTS: its rules, and the one reason a stock is left out (too little history)."""
    return {"rules": dict(rules), "reasons": {NOT_ENOUGH_DATA: NOT_ENOUGH_DATA_TEXT}}


@dataclass(frozen=True)
class Report:
    closest_count: int            # below the passing stocks: the N closest to passing


@dataclass
class ScreenResult:
    symbol: str
    passed: List[str] = field(default_factory=list)     # rule keys that passed
    failed: List[str] = field(default_factory=list)     # rule keys that failed, in RULES order
    metrics: Dict[str, Optional[float]] = field(default_factory=dict)   # numbers to show, flat in the row
    score: float = 0.0                # ranks stocks: higher = stronger setup
    eligible: bool = True             # False = not enough data to judge

    @property
    def signal(self) -> str:
        return "YES" if self.eligible and not self.failed else "NO"

    def to_dict(self, rules: Mapping[str, str]) -> dict:
        reasons = self.failed if self.eligible else [NOT_ENOUGH_DATA]
        text = {**{k: f"Fails: {v}" for k, v in rules.items()}, NOT_ENOUGH_DATA: NOT_ENOUGH_DATA_TEXT}
        return {"symbol": self.symbol, "signal": self.signal, "eligible": self.eligible,
                "passed": self.passed, "failed": self.failed, "rules_passed": len(self.passed),
                "rules_total": len(rules), **self.metrics, "score": round(self.score, 4),
                "reasons": reasons, "reason_text": [text[r] for r in reasons]}


def judge(result: ScreenResult, rules: Mapping[str, str], checks: Mapping[str, bool]) -> ScreenResult:
    """Fill passed/failed from {rule_key: bool}, in RULES order."""
    for key in rules:
        (result.passed if checks[key] else result.failed).append(key)
    return result


def rank(results: List[ScreenResult]) -> List[ScreenResult]:
    """Passing first, then fewest failed rules; ties by score (strongest first); no-data last."""
    return sorted(results, key=lambda r: (not r.eligible, len(r.failed), -r.score, r.symbol))


def reporter(rules: Mapping[str, str]) -> Callable[[List[ScreenResult], Report], dict]:
    """The report() for a screen with these RULES: passing stocks, then the closest to passing."""
    def report(results: List[ScreenResult], options: Report) -> dict:
        judged = [r for r in results if r.eligible]
        passed = [r for r in judged if not r.failed]
        closest = [r for r in judged if r.failed][:options.closest_count]
        return {
            "counts": {"checked": len(results), "judged": len(judged), "passed": len(passed),
                       "not_enough_data": len(results) - len(judged)},
            "passed": [r.to_dict(rules) for r in passed],
            "closest": [r.to_dict(rules) for r in closest],
        }
    return report
