"""Load related markets for the same fixture (e.g. team totals, moneyline)."""

from __future__ import annotations

import re

from app.kalshi.client import KalshiApiError, KalshiClient
from app.kalshi.models import MarketInfo

# Sibling event series that share a match slug like 26JUN30FRASWE.
MATCH_EVENT_SERIES = (
    "KXWCTEAMTOTAL",
    "KXWCTOTAL",
    "KXWCSPREAD",
    "KXWCGAME",
    "KXWCADVANCE",
    "KXWCGOAL",
    "KXWCBTTS",
)

# Loaded automatically when you paste any World Cup match link.
DEFAULT_RELATED_MATCH_SERIES = (
    "KXWCTEAMTOTAL",  # Reg Time: France/Sweden over X goals
    "KXWCTOTAL",      # Reg Time: Over X goals scored
    "KXWCSPREAD",     # Goal Diff Reg Time: Team wins by more than X goals
)

# Fetched on demand when the user opens the Props category (web UI).
LAZY_MATCH_PROP_SERIES = (
    "KXWCGOAL",   # Player goalscorer (1+, 2+, etc.)
    "KXWCBTTS",   # Both teams to score
)

_MATCH_SLUG_RE = re.compile(r"^\d{2}[A-Z]{3}\d{2}[A-Z0-9]+$", re.IGNORECASE)


def extract_match_slug(event_ticker: str | None) -> str | None:
    """
    Extract the shared match slug from an event ticker.

    KXWCADVANCE-26JUN30FRASWE -> 26JUN30FRASWE
    """
    if not event_ticker:
        return None
    _, _, slug = event_ticker.upper().partition("-")
    if slug and _MATCH_SLUG_RE.match(slug):
        return slug
    return None


def related_event_tickers(match_slug: str, *, primary_event_ticker: str | None = None) -> list[str]:
    """Build sibling event tickers for the same match."""
    primary = (primary_event_ticker or "").upper()
    tickers: list[str] = []
    for series in MATCH_EVENT_SERIES:
        candidate = f"{series}-{match_slug.upper()}"
        if candidate != primary:
            tickers.append(candidate)
    return tickers


def load_related_match_markets(
    client: KalshiClient,
    *,
    match_slug: str,
    primary_event_ticker: str | None,
    primary_markets: list[MarketInfo],
    series: tuple[str, ...] = DEFAULT_RELATED_MATCH_SERIES,
) -> list[MarketInfo]:
    """
    Fetch markets from sibling events and merge with the primary event list.

    Includes team totals, match totals, and goal-difference spreads by default.
    """
    by_ticker = {m.ticker.upper(): m for m in primary_markets}
    primary = (primary_event_ticker or "").upper()

    for series_name in series:
        event_ticker = f"{series_name}-{match_slug.upper()}"
        if event_ticker == primary:
            continue
        try:
            event, markets = client.get_event_with_markets(event_ticker)
        except KalshiApiError as exc:
            if exc.status_code == 404:
                continue
            raise

        event_title = event.get("title")
        for market in markets:
            enriched = market.with_event(event_ticker=event_ticker, event_title=event_title)
            by_ticker.setdefault(enriched.ticker.upper(), enriched)

    return _sort_match_markets(list(by_ticker.values()))


def load_match_prop_markets(
    client: KalshiClient,
    *,
    match_slug: str,
) -> list[MarketInfo]:
    """Fetch player/team prop markets for a fixture (goalscorer, BTTS, etc.)."""
    slug = match_slug.upper()
    markets: list[MarketInfo] = []

    for series_name in LAZY_MATCH_PROP_SERIES:
        event_ticker = f"{series_name}-{slug}"
        try:
            event, event_markets = client.get_event_with_markets(event_ticker)
        except KalshiApiError as exc:
            if exc.status_code == 404:
                continue
            raise

        event_title = event.get("title")
        for market in event_markets:
            markets.append(
                market.with_event(event_ticker=event_ticker, event_title=event_title)
            )

    return _sort_prop_markets(markets)


def _sort_prop_markets(markets: list[MarketInfo]) -> list[MarketInfo]:
    """BTTS first, then player goalscorer lines alphabetically."""

    def sort_key(market: MarketInfo) -> tuple[int, str]:
        ticker = market.ticker.upper()
        label = market.display_market_label().lower()
        if "KXWCBTTS" in ticker:
            return (0, label)
        if "KXWCGOAL" in ticker:
            return (1, label)
        return (2, label)

    return sorted(markets, key=sort_key)


def _sort_match_markets(markets: list[MarketInfo]) -> list[MarketInfo]:
    """Group related markets in a sensible pick order."""

    def sort_key(market: MarketInfo) -> tuple[int, str]:
        ticker = market.ticker.upper()
        label = market.display_market_label().lower()
        if "KXWCTEAMTOTAL" in ticker:
            return (0, label)
        if "KXWCTOTAL" in ticker:
            return (1, label)
        if "KXWCSPREAD" in ticker:
            return (2, label)
        if "KXWCGAME" in ticker:
            return (3, label)
        if "KXWCADVANCE" in ticker:
            return (4, label)
        return (5, label)

    return sorted(markets, key=sort_key)
