"""Resolve Kalshi website links to markets using the official Trade API."""

from __future__ import annotations

from dataclasses import dataclass

from app.kalshi.client import KalshiApiError, KalshiClient
from app.kalshi.match_markets import (
    DEFAULT_RELATED_MATCH_SERIES,
    extract_match_slug,
    load_related_match_markets,
)
from app.kalshi.models import MarketInfo
from app.kalshi.url_parser import ParsedKalshiLink, parse_kalshi_url


@dataclass
class LinkResolution:
    """Result of resolving a pasted Kalshi URL."""

    raw_url: str
    event_ticker: str | None
    event_title: str | None
    markets: list[MarketInfo]
    matched_market: MarketInfo | None = None
    filter_hint: str | None = None


def _market_haystack(market: MarketInfo) -> str:
    parts = [
        market.ticker,
        market.title,
        market.subtitle,
        market.yes_sub_title,
        market.no_sub_title,
        market.event_ticker,
    ]
    return " ".join(p for p in parts if p).lower()


def filter_markets(markets: list[MarketInfo], query: str) -> list[MarketInfo]:
    """Filter event markets by keyword (e.g. 'over 3.5', 'sweden', 'fra')."""
    needle = query.strip().lower()
    if not needle:
        return markets
    return [m for m in markets if needle in _market_haystack(m)]


def _pick_market_for_ticker(markets: list[MarketInfo], market_ticker: str | None) -> MarketInfo | None:
    """Select exact market by full ticker from API list."""
    if not market_ticker:
        return None
    target = market_ticker.upper()
    for market in markets:
        if market.ticker.upper() == target:
            return market
    return None


def _pick_by_slug(markets: list[MarketInfo], slug: str | None) -> MarketInfo | None:
    """Match a URL slug to a market (e.g. 'swe' -> ...-SWE ticker)."""
    if not slug or not markets:
        return None
    slug_norm = slug.lower().replace("-", " ")
    slug_compact = slug.lower().replace("-", "")

    # Exact ticker suffix match first (e.g. slug 'swe' -> ticker ending '-SWE').
    for market in markets:
        if market.ticker.lower().endswith(f"-{slug_compact}"):
            return market
        if market.ticker.lower().endswith(slug_compact):
            return market

    for market in markets:
        hay = _market_haystack(market).replace("-", " ")
        hay_compact = hay.replace("-", "").replace(" ", "")
        if slug_norm in hay or slug_compact in hay_compact:
            return market
    return None


class KalshiLinkResolver:
    """Resolve pasted Kalshi URLs via official API endpoints only."""

    def __init__(self, client: KalshiClient):
        self._client = client

    def resolve(self, url: str) -> LinkResolution:
        parsed = parse_kalshi_url(url)
        return self._resolve_parsed(parsed)

    def _resolve_parsed(self, parsed: ParsedKalshiLink) -> LinkResolution:
        # Direct market ticker — fetch exact market, then its parent event for context.
        if parsed.market_ticker:
            market = self._client.get_market(parsed.market_ticker)
            event_title = market.event_title
            markets = [market]
            if market.event_ticker:
                try:
                    event, event_markets = self._client.get_event_with_markets(market.event_ticker)
                    event_title = event.get("title") or event_title
                    if event_markets:
                        event_ticker_val = event.get("event_ticker") or market.event_ticker
                        markets = [
                            m.with_event(event_ticker=event_ticker_val, event_title=event_title)
                            for m in event_markets
                        ]
                        match_slug = extract_match_slug(event_ticker_val)
                        if match_slug:
                            markets = load_related_match_markets(
                                self._client,
                                match_slug=match_slug,
                                primary_event_ticker=event_ticker_val,
                                primary_markets=markets,
                                series=DEFAULT_RELATED_MATCH_SERIES,
                            )
                        matched = _pick_market_for_ticker(markets, parsed.market_ticker) or market
                    else:
                        matched = market
                except KalshiApiError:
                    matched = market
            else:
                matched = market
            return LinkResolution(
                raw_url=parsed.raw_url,
                event_ticker=market.event_ticker,
                event_title=event_title or market.display_event_title(),
                markets=markets,
                matched_market=matched,
            )

        # Event ticker from URL — authoritative source is GET /events/{ticker}.
        if parsed.event_ticker:
            return self._resolve_event(parsed)

        # Series-only browse (no event ticker found).
        if parsed.series_ticker:
            markets = self._client.list_markets_for_series(parsed.series_ticker)
            if not markets:
                raise KalshiApiError(404, f"No markets found for series {parsed.series_ticker}")
            return LinkResolution(
                raw_url=parsed.raw_url,
                event_ticker=markets[0].event_ticker,
                event_title=markets[0].display_event_title(),
                markets=markets,
            )

        # Fallback: try ticker candidates.
        for candidate in parsed.ticker_candidates:
            try:
                market = self._client.get_market(candidate)
                return self.resolve(market.ticker)
            except KalshiApiError as exc:
                if exc.status_code != 404:
                    raise
            try:
                return self._resolve_event(
                    ParsedKalshiLink(raw_url=parsed.raw_url, event_ticker=candidate)
                )
            except KalshiApiError as exc:
                if exc.status_code != 404:
                    raise

        raise KalshiApiError(404, "Could not resolve that Kalshi link to a market or event.")

    def _resolve_event(self, parsed: ParsedKalshiLink) -> LinkResolution:
        assert parsed.event_ticker
        event, markets = self._client.get_event_with_markets(parsed.event_ticker)
        event_title = event.get("title")
        event_ticker = event.get("event_ticker") or parsed.event_ticker

        if not markets:
            raise KalshiApiError(404, f"No markets found for event {parsed.event_ticker}")

        # Attach authoritative event title to each market for display.
        markets = [
            m.with_event(event_ticker=event_ticker, event_title=event_title) for m in markets
        ]

        match_slug = extract_match_slug(event_ticker)
        if match_slug:
            markets = load_related_match_markets(
                self._client,
                match_slug=match_slug,
                primary_event_ticker=event_ticker,
                primary_markets=markets,
                series=DEFAULT_RELATED_MATCH_SERIES,
            )

        matched = _pick_by_slug(markets, parsed.market_slug)
        if not matched and parsed.market_ticker:
            matched = _pick_market_for_ticker(markets, parsed.market_ticker)

        return LinkResolution(
            raw_url=parsed.raw_url,
            event_ticker=event_ticker,
            event_title=event_title,
            markets=markets,
            matched_market=matched,
            filter_hint=parsed.market_slug,
        )
