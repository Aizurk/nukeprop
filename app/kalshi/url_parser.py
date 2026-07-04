"""Parse Kalshi website URLs into API lookup identifiers."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlparse


@dataclass
class ParsedKalshiLink:
    """Identifiers extracted from a Kalshi market or event URL."""

    raw_url: str
    path_segments: list[str] = field(default_factory=list)
    series_ticker: str | None = None
    event_ticker: str | None = None
    market_ticker: str | None = None
    market_slug: str | None = None
    event_slug: str | None = None
    ticker_candidates: list[str] = field(default_factory=list)


# Kalshi event/market tickers e.g. KXWCADVANCE-26JUN30FRASWE or ...-SWE
_KALSHI_TICKER_RE = re.compile(
    r"^[A-Z0-9]+-\d{2}[A-Z]{3}\d{2}[A-Z0-9-]*$",
    re.IGNORECASE,
)

# Find a ticker anywhere in pasted text (handles partial/broken URLs).
_TICKER_SCAN_RE = re.compile(
    r"(kx[a-z0-9]+-\d{2}[a-z]{3}\d{2}[a-z0-9-]*)",
    re.IGNORECASE,
)


def _looks_like_kalshi_ticker(value: str) -> bool:
    return bool(_KALSHI_TICKER_RE.match(value.strip()))


def _split_event_and_market_ticker(ticker: str) -> tuple[str, str | None]:
    """
    Split a URL segment into event vs market ticker.

    KXWCADVANCE-26JUN30FRASWE-SWE -> (KXWCADVANCE-26JUN30FRASWE, full market ticker)
    KXWCADVANCE-26JUN30FRASWE       -> (same, None)
    """
    upper = ticker.upper()
    parts = upper.rsplit("-", 1)
    if len(parts) == 2 and 2 <= len(parts[1]) <= 5 and parts[1].isalpha():
        return parts[0], upper
    return upper, None


def _scan_ticker_in_text(text: str) -> tuple[str | None, str | None]:
    """Extract the best event/market ticker from free-form pasted text."""
    matches = _TICKER_SCAN_RE.findall(text)
    if not matches:
        return None, None
    # Prefer the longest / most specific (market-level) ticker in the paste.
    best = max(matches, key=len).upper()
    return _split_event_and_market_ticker(best)


def _rightmost_ticker_segment(segments: list[str]) -> tuple[str | None, str | None]:
    """Find the rightmost path segment that is a Kalshi event or market ticker."""
    for seg in reversed(segments):
        if seg.lower() in ("markets", "events", "market"):
            continue
        if _looks_like_kalshi_ticker(seg):
            return _split_event_and_market_ticker(seg.upper())
    return None, None


def parse_kalshi_url(url: str) -> ParsedKalshiLink:
    """
    Extract series, event, and market identifiers from Kalshi URLs.

    Kalshi web URLs often include category slugs that are NOT API tickers, e.g.:
      /markets/kxwcadvance/world-cup-advance/kxwcadvance-26jun30fraswe
    The event ticker is the rightmost ticker-like segment (FRASWE = France/Sweden),
    not the middle category slug.
    """
    url = url.strip()
    if not url:
        raise ValueError("Paste a Kalshi market or event URL.")

    raw_input = url
    if not url.startswith(("http://", "https://")):
        if "kalshi.com" in url.lower():
            url = "https://" + url.lstrip("/")
        else:
            # Partial paste like "world-cup-advance/kxwcadvance-26jun30fraswe"
            url = "https://kalshi.com/" + url.lstrip("/")

    parsed = urlparse(url)
    host = (parsed.netloc or "").lower()
    if host and "kalshi.com" not in host and "kalshi.co" not in host:
        # Still try ticker scan for broken host paste
        event_t, market_t = _scan_ticker_in_text(raw_input)
        if event_t:
            result = ParsedKalshiLink(raw_url=raw_input, event_ticker=event_t, market_ticker=market_t)
            result.ticker_candidates.append(market_t or event_t)
            return result
        raise ValueError("URL must be from kalshi.com.")

    segments = [s for s in parsed.path.strip("/").split("/") if s]
    result = ParsedKalshiLink(raw_url=raw_input, path_segments=segments)

    if not segments:
        event_t, market_t = _scan_ticker_in_text(raw_input)
        if event_t:
            result.event_ticker = event_t
            result.market_ticker = market_t
            result.ticker_candidates.append(market_t or event_t)
            return result
        raise ValueError("Could not parse any path segments from the URL.")

    root = segments[0].lower()

    if root == "events" and len(segments) >= 2:
        event_seg = segments[1]
        if _looks_like_kalshi_ticker(event_seg):
            result.event_ticker, result.market_ticker = _split_event_and_market_ticker(event_seg.upper())
        else:
            result.event_ticker = event_seg.upper()
        result.ticker_candidates.append(result.market_ticker or result.event_ticker or event_seg.upper())
        if len(segments) >= 4 and segments[2].lower() == "markets":
            result.market_slug = segments[3].lower()
        return result

    if root == "markets":
        if len(segments) >= 2:
            result.series_ticker = segments[1].upper()

        event_t, market_t = _rightmost_ticker_segment(segments)
        if event_t:
            result.event_ticker = event_t
            result.market_ticker = market_t
            result.ticker_candidates.append(market_t or event_t)
            return result

        # No ticker segment — series browse URL only.
        if len(segments) == 2:
            result.series_ticker = segments[1].upper()
            result.ticker_candidates.append(result.series_ticker)
            return result

    # Fallback: scan entire input for embedded tickers.
    event_t, market_t = _scan_ticker_in_text(raw_input)
    if event_t:
        result.event_ticker = event_t
        result.market_ticker = market_t
        result.ticker_candidates.append(market_t or event_t)
        return result

    raise ValueError("Could not find a Kalshi event or market ticker in that link.")
