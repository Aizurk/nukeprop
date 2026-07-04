"""Orderbook-based execution helpers for score-triggered YES buys."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from app.kalshi.models import MarketInfo

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class YesLiquidity:
    yes_ask_cents: int | None
    available_contracts: float
    source: str = "orderbook"


@dataclass(frozen=True)
class ExecutionDecision:
    should_execute: bool
    yes_ask_cents: int | None = None
    available_contracts: float = 0.0
    message: str = ""


def _dollars_to_cents(value: str | None) -> int | None:
    if not value:
        return None
    try:
        return max(1, min(99, int(round(float(value) * 100))))
    except (TypeError, ValueError):
        return None


def yes_liquidity_from_market(market: MarketInfo) -> YesLiquidity:
    ask_cents = _dollars_to_cents(market.yes_ask_dollars)
    return YesLiquidity(
        yes_ask_cents=ask_cents,
        available_contracts=0.0,
        source="market",
    )


def yes_liquidity_from_orderbook(orderbook: dict[str, Any]) -> YesLiquidity:
    book = orderbook.get("orderbook_fp") or orderbook.get("orderbook") or {}
    no_bids = book.get("no_dollars") or book.get("no") or []
    if not no_bids:
        return YesLiquidity(None, 0.0, source="orderbook")

    best_no = no_bids[-1]
    if not isinstance(best_no, (list, tuple)) or len(best_no) < 2:
        return YesLiquidity(None, 0.0, source="orderbook")

    try:
        no_bid_dollars = float(best_no[0])
        qty = float(best_no[1])
    except (TypeError, ValueError):
        return YesLiquidity(None, 0.0, source="orderbook")

    yes_ask_cents = max(1, min(99, int(round((1.0 - no_bid_dollars) * 100))))
    return YesLiquidity(yes_ask_cents=yes_ask_cents, available_contracts=qty, source="orderbook")


def evaluate_yes_execution(
    *,
    orderbook: dict[str, Any] | None,
    market: MarketInfo,
    max_allowed_price_cents: int | None,
) -> ExecutionDecision:
    liquidity = (
        yes_liquidity_from_orderbook(orderbook)
        if orderbook
        else yes_liquidity_from_market(market)
    )

    if liquidity.yes_ask_cents is None:
        return ExecutionDecision(False, message="No YES ask available")

    if (
        max_allowed_price_cents is not None
        and liquidity.yes_ask_cents > max_allowed_price_cents
    ):
        return ExecutionDecision(
            False,
            yes_ask_cents=liquidity.yes_ask_cents,
            available_contracts=liquidity.available_contracts,
            message=(
                f"Condition hit but price too high "
                f"({liquidity.yes_ask_cents}¢ > max {max_allowed_price_cents}¢)"
            ),
        )

    return ExecutionDecision(
        True,
        yes_ask_cents=liquidity.yes_ask_cents,
        available_contracts=liquidity.available_contracts,
        message=f"YES ask {liquidity.yes_ask_cents}¢ · {liquidity.available_contracts:.0f} avail",
    )
