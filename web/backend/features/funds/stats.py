"""
The numbers behind a fund's summary: pure functions over holdings, no I/O.

    effective_holdings   how many equal-weight stocks the fund behaves like (inverse Herfindahl)
    sector_weights       each sector's share of the fund
    contributions        how much each holding moved the fund today, in percentage points
"""
from __future__ import annotations

from typing import Dict, List, Mapping, Optional, Sequence


def effective_holdings(weights: Sequence[float]) -> Optional[float]:
    """1 / the sum of squared weights, after rescaling them to add up to 1 (the inverse
    Herfindahl index, "the effective number of stocks"). None for no weight at all."""
    total = sum(weights)
    if total <= 0:
        return None
    return 1 / sum((w / total) ** 2 for w in weights)


def sector_weights(rows: Sequence[dict]) -> List[dict]:
    """[{"name", "weight", "count"}] over rows with "weight" and "sector", largest weight first
    (then by name)."""
    sectors: Dict[str, dict] = {}
    for row in rows:
        name = row["sector"]
        sector = sectors.setdefault(name, {"name": name, "weight": 0.0, "count": 0})
        sector["weight"] += row["weight"]
        sector["count"] += 1
    return sorted(({**s, "weight": round(s["weight"], 2)} for s in sectors.values()),
                  key=lambda s: (-s["weight"], s["name"]))


def contributions(weights: Mapping[str, float], changes: Mapping[str, Optional[float]]) -> List[dict]:
    """[{"symbol", "weight", "change_pct", "points"}] for every symbol with a weight and a known
    change: points = weight (%) x change (%) / 100, the move it gave the fund. Largest move
    (either way) first."""
    found = [{"symbol": s, "weight": w, "change_pct": changes[s], "points": w * changes[s] / 100}
             for s, w in weights.items() if changes.get(s) is not None]
    return sorted(found, key=lambda c: (-abs(c["points"]), c["symbol"]))
