"""Immediate sell-after-auto-buy helpers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.kalshi.models import ContractSide, MarketInfo
from app.trading.take_profit import best_bid_cents


@dataclass(frozen=True)
class AutoSellDecision:
    should_sell: bool
    bid_cents: int | None = None
    message: str = ""


def _dollars_to_cents(value: str | float | None) -> int | None:
    if value is None:
        return None
    try:
        return max(1, min(99, int(round(float(value) * 100))))
    except (TypeError, ValueError):
        return None


def _best_book_bid_cents(levels: list) -> int | None:
    if not levels:
        return None
    best = levels[-1]
    if not isinstance(best, (list, tuple)) or len(best) < 1:
        return None
    return _dollars_to_cents(best[0])


def bid_from_orderbook(orderbook: dict[str, Any], side: ContractSide) -> int | None:
    book = orderbook.get("orderbook_fp") or orderbook.get("orderbook") or {}
    if side == ContractSide.YES:
        levels = book.get("yes_dollars") or book.get("yes") or []
    else:
        levels = book.get("no_dollars") or book.get("no") or []
    return _best_book_bid_cents(levels)


def evaluate_auto_sell(
    *,
    side: ContractSide,
    market: MarketInfo | None,
    orderbook: dict[str, Any] | None,
    quantity: float,
) -> AutoSellDecision:
    if quantity <= 0:
        return AutoSellDecision(False, message="nothing to sell")

    bid: int | None = None
    if orderbook:
        bid = bid_from_orderbook(orderbook, side)
    if bid is None and market:
        bid = best_bid_cents(market, side)
    if bid is None:
        return AutoSellDecision(False, message="no bid available for auto-sell")

    return AutoSellDecision(
        True,
        bid_cents=bid,
        message=f"auto-sell {quantity:.0f} @ {bid}¢ (IOC)",
    )
