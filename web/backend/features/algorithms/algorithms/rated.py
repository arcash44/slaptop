"""
What every algorithm shares: each stock that fits the algorithm's pattern gets a 1-5
rating, decided by rules that look at that stock alone, never at the others in the scan. So a
4 means the same on every fund and every day, and saved ratings compare across scans.

A YES is a rating of YES_RATING (4) or more, on every algorithm: `signal` is worked out from the
rating, never set.

An algorithm module (fibonacci.py, ...) writes:
    REASONS, RATINGS           {key: text} for every NO and left-out reason; {stars: (label, meaning)}
    EXCLUDED                   the REASONS keys of stocks that don't fit the pattern (left out)
    <Name>Result(RatedResult)  its own flat fields, with REASONS and RATINGS as class attributes
    TEXTS = texts(REASONS, EXCLUDED, RATINGS, **its own)
    NEEDS, Settings            (see __init__.py)
    check_watchlist(...)       sets eligible, reasons and rating
    report = reporter(EXCLUDED, tiebreak=lambda r: ...)

and imports Report from here, which completes the algorithm contract in __init__.py. The page
shows one list, "top": every stock rated always_show_rating or more, however many, then the
next best until the list has max_shown rows.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Callable, ClassVar, Dict, List, Mapping, Optional, Sequence, Tuple

STARS = (5, 4, 3, 2, 1)           # every rating, best first
YES_RATING = 4                    # a YES is a 4 or a 5


@dataclass(frozen=True)
class Report:
    always_show_rating: int       # every stock rated this or more is shown, however many
    max_shown: int                # lower-rated stocks fill the list only up to this many


@dataclass
class RatedResult:
    """What every rated result has; each algorithm subclasses it with its own (flat) fields."""
    REASONS: ClassVar[Mapping[str, str]]                  # set by the subclass
    RATINGS: ClassVar[Mapping[int, Tuple[str, str]]]
    symbol: str
    reasons: List[str] = field(default_factory=list)      # REASONS keys, the main one first
    eligible: bool = False                                # fits the pattern (False = left out)
    price: Optional[float] = None                         # the close it was rated on
    price_date: Optional[str] = None
    rating: Optional[int] = None                          # 1-5 (None = left out)

    @property
    def signal(self) -> str:
        """"YES" for a rating of YES_RATING or more, else "NO" (left out included)."""
        return "YES" if (self.rating or 0) >= YES_RATING else "NO"

    @property
    def is_yes(self) -> bool:
        return self.signal == "YES"

    @property
    def rating_label(self) -> Optional[str]:
        """The rating's name: "Strong", "Good", ... (RATINGS)."""
        return self.RATINGS[self.rating][0] if self.rating else None

    def to_dict(self) -> dict:
        d = asdict(self)                                  # fields only: add the properties
        d["signal"] = self.signal
        d["rating_label"] = self.rating_label
        d["reason_text"] = [self.REASONS[r] for r in self.reasons]
        return d


def texts(reasons: Mapping[str, str], excluded: Sequence[str], ratings: Mapping[int, Tuple[str, str]],
          **own) -> dict:
    """An algorithm's TEXTS: the three every page needs (reasons, excluded, ratings), JSON-ready,
    then the algorithm's own."""
    return {"reasons": reasons, "excluded": list(excluded),
            "ratings": {str(n): {"label": label, "text": text} for n, (label, text) in ratings.items()},
            **own}


Tiebreak = Callable[[RatedResult], Any]


def rank(results: Sequence[RatedResult], tiebreak: Tiebreak) -> List[RatedResult]:
    """The stocks that fit the pattern, best first: highest rating, then the algorithm's own
    tiebreak (lowest first), then by symbol."""
    return sorted((r for r in results if r.eligible), key=lambda r: (-r.rating, tiebreak(r), r.symbol))


def shown(ranked: List[RatedResult], options: Report) -> List[RatedResult]:
    """Which of the ranked stocks the page shows: every one rated always_show_rating or more,
    however many; then the next best, only while the list is shorter than max_shown."""
    must = [r for r in ranked if r.rating >= options.always_show_rating]
    rest = [r for r in ranked if r.rating < options.always_show_rating]
    return must + rest[:max(options.max_shown - len(must), 0)]


def reporter(excluded: Sequence[str], tiebreak: Tiebreak,
             extra_counts: Optional[Callable[[List[RatedResult]], Dict[str, Any]]] = None
             ) -> Callable[[List[RatedResult], Report], dict]:
    """
    An algorithm's report(): the page's one list, "top" (shown(), best first), and
    counts. Stocks left out are only counted, by their EXCLUDED reason; those that fit, by
    rating. extra_counts(ranked) adds an algorithm's own numbers (Fibonacci's stages).
    """
    def report(results: List[RatedResult], options: Report) -> dict:
        ranked = rank(results, tiebreak)
        top = shown(ranked, options)
        return {
            "counts": {
                "checked": len(results),
                "measured": len(ranked),
                "shown": len(top),
                "yes": sum(r.is_yes for r in results),
                "left_out": len(results) - len(ranked),
                **{reason: sum(reason in r.reasons for r in results) for reason in excluded},
            },
            **(extra_counts(ranked) if extra_counts else {}),
            "ratings": {str(n): sum(r.rating == n for r in ranked) for n in STARS},
            "top": [r.to_dict() for r in top],
        }
    return report


__all__ = ["STARS", "YES_RATING", "Report", "RatedResult", "texts", "rank", "shown", "reporter"]
