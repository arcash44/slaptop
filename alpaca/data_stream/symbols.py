"""
Symbol search: turn whatever someone typed ("apple", "$aapl", "nvidea", "brk b")
into the right ticker.

    search_symbols("apple")   -> ranked list of matches (for autocomplete)
    resolve_symbol("apple")   -> "AAPL"  (best match, or None)
    get_company("AAPL")       -> {"symbol", "name", "display_name", "exchange", ...}

How matching works (each asset gets a score 0-100, highest wins):

    100  exact ticker              "aapl", "$AAPL", "brk-b" -> BRK.B
     99  alias                     "google" -> GOOGL  (edit symbol_aliases.json)
     95  exact company name        "apple" == "Apple Inc." (suffixes like Inc/Corp ignored)
     90  name starts with query    "berkshire" -> "Berkshire Hathaway ..."
     80  ticker starts with query  "goo" -> GOOG, GOOGL  (shorter tickers first)
     75  every word matches        "hathaway berk" -> Berkshire Hathaway
     65  query inside the name     "chase" -> "JPMorgan Chase & Co."
  <=60  fuzzy / typo match         "nvidea" -> NVDA, "microsft" -> MSFT

  Then: -15 for warrants, units, rights, preferred shares and notes (so "apple"
  never lands on a warrant), -10 for OTC listings. Ties go to major exchanges,
  then shorter names.

Restricted searches use the same algorithm on a subset:
    search_funds("vanguard")                     -> funds/ETFs only (is_fund)
    search_symbols("x", where=lambda a: ...)     -> any custom subset

The asset list (~13k symbols) comes from Alpaca once a day and is cached in
alpaca/.cache/assets.json, so searching costs no API calls. A long-running server refreshes it
in the background once it's a day old, and keeps the old list if that download fails.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from difflib import SequenceMatcher
from pathlib import Path
from typing import Callable, Dict, List, Optional

from .config import PACKAGE_DIR, trading_client

log = logging.getLogger(__name__)

# Override with DATA_STREAM_CACHE_DIR (e.g. /tmp/slaptop-cache in a container).
CACHE_DIR = Path(os.getenv("DATA_STREAM_CACHE_DIR", PACKAGE_DIR.parent / ".cache"))
CACHE_FILE = CACHE_DIR / "assets.json"
CACHE_MAX_AGE_SECONDS = 24 * 3600
RETRY_AFTER_FAILURE_SECONDS = 300   # a failed background refresh is tried again after this
ALIASES_FILE = PACKAGE_DIR / "symbol_aliases.json"

MIN_SCORE = 50  # resolve_symbol() returns None below this
MAJOR_EXCHANGES = {"NASDAQ", "NYSE", "ARCA", "AMEX", "BATS", "NYSEARCA"}

# Words dropped from company names before comparing ("Apple Inc. Common Stock" -> "apple").
_NAME_NOISE = {
    "inc", "incorporated", "corp", "corporation", "co", "company", "ltd", "limited", "plc",
    "llc", "lp", "sa", "nv", "ag", "se", "the", "common", "stock", "shares", "ordinary",
    "com", "class", "a", "b", "c", "american", "depositary", "depository", "ads", "adr",
}
_SECONDARY = re.compile(r"\b(warrants?|units?|rights?|preferred|pref|notes?|debentures?|due \d{4})\b|%", re.I)
# Suffixes removed for a clean display name ("Apple Inc. Common Stock" -> "Apple Inc.")
_DISPLAY_SUFFIX = re.compile(
    r"\s+(common stock|ordinary shares|common shares|american depositary shares?.*|"
    r"class [a-c] common stock|class [a-c] ordinary shares|shares of beneficial interest)"
    r"(\s*\([A-Z]{2}\))?\s*$", re.I)  # optional state suffix like "(DE)"


# Funds: anything that holds a basket of securities (ETFs, ETNs, index/mutual/closed-end
# funds, unit trusts). Alpaca's asset list doesn't label these, so we go by the name.
_FUND = re.compile(
    r"\b(ETFs?|ETNs?|ETPs?|Fund|Funds|Index|iShares|SPDR|ProShares|Direxion|Portfolio|"
    r"Unit Investment Trust|Exchange[- ]Traded)\b|QQQ Trust", re.I)
# Leveraged/inverse daily products: still funds, but ranked below plain ones.
_LEVERAGED = re.compile(r"\b(\d(\.\d)?x|ultra(pro)?|inverse|bear|bull|short|daily target)\b", re.I)


def is_fund(asset_or_name) -> bool:
    """True for ETFs, ETNs, index funds, closed-end funds, etc. Accepts an asset dict or a name."""
    if isinstance(asset_or_name, dict) and "_fund" in asset_or_name:
        return asset_or_name["_fund"]            # worked out once, when the list loaded
    name = asset_or_name.get("name", "") if isinstance(asset_or_name, dict) else (asset_or_name or "")
    return bool(_FUND.search(name))


def is_leveraged(asset_or_name) -> bool:
    if isinstance(asset_or_name, dict) and "_leveraged" in asset_or_name:
        return asset_or_name["_leveraged"]
    name = asset_or_name.get("name", "") if isinstance(asset_or_name, dict) else (asset_or_name or "")
    return bool(_LEVERAGED.search(name))


# ---------------------------------------------------------------- normalizing
def normalize_ticker(text: str) -> str:
    """'$brk-b' / 'brk b' / 'BRK/B' -> 'BRK.B' (Alpaca's format)."""
    t = text.strip().upper().lstrip("$")
    return re.sub(r"[\s\-/]+", ".", t)


def normalize_name(text: str) -> str:
    """'Apple Inc. Common Stock' -> 'apple'; 'Amazon.com, Inc.' -> 'amazon'."""
    words = re.sub(r"[^a-z0-9&]+", " ", text.lower()).split()
    kept = [w for w in words if w not in _NAME_NOISE]
    return " ".join(kept or words)


def display_name(name: str) -> str:
    """Company name without listing boilerplate: 'Apple Inc. Common Stock' -> 'Apple Inc.'"""
    return _DISPLAY_SUFFIX.sub("", name or "").strip() or name


# ---------------------------------------------------------------- asset list
_assets: Optional[List[dict]] = None
_by_symbol: Dict[str, dict] = {}
_aliases: Dict[str, str] = {}
_loaded_at = 0.0                     # when the list in memory was downloaded (unix time)
_refresh_thread: Optional[threading.Thread] = None
_lock = threading.Lock()


def _download() -> List[dict]:
    """The asset list from Alpaca (1 API call), also written to CACHE_FILE."""
    raw = trading_client().get("/assets", {"status": "active", "asset_class": "us_equity"})
    raw = [{k: a.get(k) for k in ("symbol", "name", "exchange", "tradable", "fractionable",
                                   "shortable", "marginable", "attributes")}
           for a in raw if a.get("tradable")]
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CACHE_FILE.with_name(CACHE_FILE.name + ".tmp")     # never leave a half-written file
    tmp.write_text(json.dumps(raw))
    tmp.replace(CACHE_FILE)
    return raw


def _install(raw: List[dict], loaded_at: float) -> None:
    """Make `raw` the list in use (call with _lock held). Search keys are worked out once here."""
    global _assets, _by_symbol, _aliases, _loaded_at
    for a in raw:
        name = a.get("name") or ""
        a["display_name"] = display_name(name or a["symbol"])
        a["_norm"] = normalize_name(name)
        a["_words"] = a["_norm"].split()
        a["_secondary"] = bool(_SECONDARY.search(name))
        a["_fund"] = bool(_FUND.search(name))
        a["_leveraged"] = bool(_LEVERAGED.search(name))
    _assets, _loaded_at = raw, loaded_at
    _by_symbol = {a["symbol"]: a for a in raw}
    _aliases = {normalize_name(k): v.upper() for k, v in json.loads(ALIASES_FILE.read_text()).items()} \
        if ALIASES_FILE.exists() else {}


def _refresh() -> None:
    try:
        raw = _download()
    except Exception as e:  # noqa: BLE001 - keep serving the old list
        global _loaded_at
        log.warning("Symbol list refresh failed (%s: %s); keeping the old list", type(e).__name__, e)
        with _lock:
            _loaded_at = time.time() - CACHE_MAX_AGE_SECONDS + RETRY_AFTER_FAILURE_SECONDS
        return
    with _lock:
        _install(raw, time.time())


def _refresh_in_background() -> None:
    """Start one background refresh unless one is running (call with _lock held)."""
    global _refresh_thread
    if _refresh_thread is not None and _refresh_thread.is_alive():
        return
    _refresh_thread = threading.Thread(target=_refresh, daemon=True, name="symbol-list-refresh")
    _refresh_thread.start()


def load_assets(refresh: bool = False) -> List[dict]:
    """
    All active, tradable US stocks/ETFs as dicts. Cached in memory and on disk
    (refreshed daily). Pass refresh=True to force a new download (1 API call).
    """
    with _lock:
        if _assets is not None and not refresh:
            if time.time() - _loaded_at > CACHE_MAX_AGE_SECONDS:
                _refresh_in_background()          # this call still answers from the old list
            return _assets
        raw, loaded_at = None, time.time()
        if not refresh and CACHE_FILE.exists() and time.time() - CACHE_FILE.stat().st_mtime < CACHE_MAX_AGE_SECONDS:
            raw, loaded_at = json.loads(CACHE_FILE.read_text()), CACHE_FILE.stat().st_mtime
        if raw is None:
            raw = _download()
        _install(raw, loaded_at)
        return _assets


def is_loaded() -> bool:
    """True once the list is in memory (no download triggered): for readiness checks."""
    return _assets is not None


def get_company(symbol: str) -> Optional[dict]:
    """Cached info for a ticker (no API call): symbol, name, display_name, exchange, ..."""
    load_assets()
    a = _by_symbol.get(normalize_ticker(symbol))
    return {k: v for k, v in a.items() if not k.startswith("_")} if a else None


def is_valid_symbol(symbol: str) -> bool:
    load_assets()
    return normalize_ticker(symbol) in _by_symbol


# ---------------------------------------------------------------- scoring
def _score(asset: dict, q_ticker: str, q_name: str, q_words: List[str], alias: Optional[str]) -> tuple:
    """Return (score, reason) for one asset. The ranking rules live here."""
    sym, norm = asset["symbol"], asset["_norm"]
    if sym == q_ticker:
        score, why = 100, "ticker"
    elif alias == sym:
        score, why = 99, "alias"
    elif q_name and norm == q_name:
        score, why = 95, "name"
    elif q_name and norm.startswith(q_name + " "):
        score, why = 90, "name starts with"
    elif q_ticker and sym.startswith(q_ticker):
        score, why = 80 - 2 * (len(sym) - len(q_ticker)), "ticker starts with"
    elif q_words and all(any(w.startswith(q) for w in asset["_words"]) for q in q_words):
        score, why = 75, "all words"
    elif len(q_name) >= 3 and q_name in norm:
        score, why = 65, "name contains"
    else:
        return 0, ""
    return score - _penalty(asset), why


def _fuzzy(asset: dict, q_ticker: str, q_name: str) -> tuple:
    """Typo tolerance. Only runs when the exact rules find too little."""
    best = 0.0
    for a, b in ((q_name, asset["_norm"]), (q_ticker, asset["symbol"])):
        if not a or not b:
            continue
        if len(b) > len(a) + 3 and " " in b:  # compare against the same number of leading words
            b = " ".join(b.split()[: max(1, len(a.split()))])
        m = SequenceMatcher(None, a, b)
        if m.real_quick_ratio() < 0.7 or m.quick_ratio() < 0.7:
            continue
        best = max(best, m.ratio())
    if best < 0.75:
        return 0, ""
    return int(best * 60) - _penalty(asset), "fuzzy"


def _penalty(asset: dict) -> int:
    p = 15 if asset["_secondary"] else 0
    if asset.get("exchange") == "OTC":
        p += 10
    return p


# ---------------------------------------------------------------- public API
def search_symbols(query: str, limit: int = 8, where: Optional[Callable[[dict], bool]] = None) -> List[dict]:
    """
    Ranked matches for a search box. Each: {symbol, name, display_name, exchange, score, match}.
        search_symbols("micro")                  -> MSFT, MU, MCHP, ...
        search_symbols("vanguard", where=is_fund) -> only funds, same scoring

    where: optional filter on the asset dict. The whole algorithm runs on just the
    assets that pass it, so restricted searches rank exactly like the main one.
    """
    query = (query or "").strip()
    if not query:
        return []
    assets = load_assets()
    if where is not None:
        assets = [a for a in assets if where(a)]
    q_ticker = normalize_ticker(query)
    if not re.fullmatch(r"[A-Z0-9.]{1,10}", q_ticker):
        q_ticker = ""  # has spaces/punctuation, so it can't be a ticker
    q_name = normalize_name(query)
    q_words = q_name.split()
    alias = _aliases.get(q_name)

    scored = []
    for a in assets:
        s, why = _score(a, q_ticker, q_name, q_words, alias)
        if s > 0:
            scored.append((s, why, a))
    if len([x for x in scored if x[0] >= 60]) < limit and len(q_name) >= 3:
        seen = {id(a) for _, _, a in scored}
        for a in assets:
            if id(a) not in seen:
                s, why = _fuzzy(a, q_ticker, q_name)
                if s > 0:
                    scored.append((s, why, a))

    scored.sort(key=lambda x: (-x[0], x[2].get("exchange") not in MAJOR_EXCHANGES,
                               len(x[2]["_norm"]), len(x[2]["symbol"])))
    return [{"symbol": a["symbol"], "name": a.get("name"), "display_name": a["display_name"],
             "exchange": a.get("exchange"), "score": s, "match": why}
            for s, why, a in scored[:limit]]


def search_funds(query: str, limit: int = 8) -> List[dict]:
    """search_symbols restricted to funds (ETFs etc.). Plain funds rank above leveraged/inverse ones."""
    results = search_symbols(query, limit=limit * 3, where=is_fund)
    results.sort(key=lambda m: (-m["score"], is_leveraged(m["name"] or "")))  # stable: keeps algorithm order
    return results[:limit]


def resolve_symbol(query: str) -> Optional[str]:
    """Best ticker for what was typed, or None if nothing matches well enough."""
    matches = search_symbols(query, limit=1)
    return matches[0]["symbol"] if matches and matches[0]["score"] >= MIN_SCORE else None
