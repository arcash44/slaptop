"""
What every RANKING algorithm shares: one number per company (P/E, ...), every company listed
in order, and the ones that can't be given a number listed separately with the reason.

A ranking module (pe_ratio.py, ...) writes:
    REASONS                    {reason_key: "why a company can't be ranked"}, in order
    TEXTS = {"reasons": REASONS}
    Settings, NEEDS            its knobs and extra inputs (see __init__.py)
    check_watchlist(...) -> List[RankResult]
    report = reporter(REASONS, ascending=True)

and imports LAYOUT, GROUPS, RATED and Report from here, which completes the algorithm contract
in __init__.py.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Mapping, Optional

LAYOUT = "ranking"
GROUPS = ("ranked", "unranked")
RATED = False                     # results have no 1-5 rating


@dataclass(frozen=True)
class Report:
    limit: Optional[int]          # ranked list: the first N companies (None = every one)


@dataclass
class RankResult:
    symbol: str
    value: Optional[float] = None     # the number companies are ranked by (None = can't be ranked)
    metrics: Dict[str, object] = field(default_factory=dict)   # numbers (and dates) to show, flat in the row
    reason: Optional[str] = None      # why it isn't ranked (a key in the module's REASONS)

    @property
    def ranked(self) -> bool:
        return self.value is not None


def reporter(reasons: Mapping[str, str], ascending: bool = True) -> Callable[[List[RankResult], Report], dict]:
    """The report() for a ranking with these REASONS: every ranked company in order
    (lowest first if ascending), then the unranked ones grouped by reason."""
    order = {key: i for i, key in enumerate(reasons)}

    def row(r: RankResult, rank: Optional[int] = None) -> dict:
        why = [r.reason] if r.reason else []
        return {"symbol": r.symbol, "rank": rank, "value": r.value, **r.metrics,
                "reasons": why, "reason_text": [reasons.get(k, k) for k in why]}

    def report(results: List[RankResult], options: Report) -> dict:
        ranked = sorted((r for r in results if r.ranked),
                        key=lambda r: ((r.value if ascending else -r.value), r.symbol))
        unranked = sorted((r for r in results if not r.ranked),
                          key=lambda r: (order.get(r.reason, len(order)), r.symbol))
        shown = ranked[:options.limit] if options.limit else ranked
        return {
            "counts": {
                "checked": len(results), "ranked": len(ranked), "unranked": len(unranked),
                "median": round(statistics.median(r.value for r in ranked), 2) if ranked else None,
                **{key: sum(r.reason == key for r in unranked) for key in reasons},
            },
            "ranked": [row(r, i) for i, r in enumerate(shown, start=1)],
            "unranked": [row(r) for r in unranked],
        }
    return report
