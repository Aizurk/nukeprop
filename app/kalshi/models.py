"""Data models for markets, orders, and trade history."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class ContractSide(str, Enum):
    YES = "yes"
    NO = "no"


class TakeProfitSellType(str, Enum):
    IMMEDIATE_OR_CANCEL = "immediate_or_cancel"
    GOOD_TILL_CANCELED = "good_till_canceled"


class DisplayOrderStatus(str, Enum):
    PENDING = "Pending"
    FILLED = "Filled"
    PARTIALLY_FILLED = "Partially Filled"
    CANCELLED = "Cancelled"
    FAILED = "Failed"


@dataclass
class MarketInfo:
    ticker: str
    title: str
    status: str
    yes_bid_dollars: str | None
    yes_ask_dollars: str | None
    no_bid_dollars: str | None
    no_ask_dollars: str | None
    volume_fp: str | None = None
    subtitle: str | None = None
    yes_sub_title: str | None = None
    no_sub_title: str | None = None
    event_ticker: str | None = None
    event_title: str | None = None

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> "MarketInfo":
        return cls(
            ticker=data.get("ticker", ""),
            title=data.get("title", ""),
            subtitle=data.get("subtitle"),
            yes_sub_title=data.get("yes_sub_title"),
            no_sub_title=data.get("no_sub_title"),
            event_ticker=data.get("event_ticker"),
            event_title=data.get("event_title"),
            status=data.get("status", ""),
            yes_bid_dollars=data.get("yes_bid_dollars"),
            yes_ask_dollars=data.get("yes_ask_dollars"),
            no_bid_dollars=data.get("no_bid_dollars"),
            no_ask_dollars=data.get("no_ask_dollars"),
            volume_fp=data.get("volume_fp"),
        )

    def display_event_title(self) -> str:
        """Best label for the parent event (from GET /events, not deprecated market.title)."""
        return self.event_title or self.title

    def display_market_label(self) -> str:
        """Short label for this specific contract within the event."""
        return self.yes_sub_title or self.subtitle or self.ticker

    def with_event(self, *, event_ticker: str | None = None, event_title: str | None = None) -> "MarketInfo":
        """Return a copy with event fields filled in (API markets often omit event_title)."""
        return MarketInfo(
            ticker=self.ticker,
            title=self.title,
            status=self.status,
            yes_bid_dollars=self.yes_bid_dollars,
            yes_ask_dollars=self.yes_ask_dollars,
            no_bid_dollars=self.no_bid_dollars,
            no_ask_dollars=self.no_ask_dollars,
            volume_fp=self.volume_fp,
            subtitle=self.subtitle,
            yes_sub_title=self.yes_sub_title,
            no_sub_title=self.no_sub_title,
            event_ticker=event_ticker or self.event_ticker,
            event_title=event_title or self.event_title,
        )

    def apply_price_update(self, fresh: "MarketInfo") -> "MarketInfo":
        """Merge live prices/volume/status from API; keep cached titles and labels."""
        return MarketInfo(
            ticker=self.ticker,
            title=self.title,
            subtitle=self.subtitle,
            yes_sub_title=self.yes_sub_title,
            no_sub_title=self.no_sub_title,
            event_ticker=self.event_ticker,
            event_title=self.event_title,
            status=fresh.status,
            yes_bid_dollars=fresh.yes_bid_dollars,
            yes_ask_dollars=fresh.yes_ask_dollars,
            no_bid_dollars=fresh.no_bid_dollars,
            no_ask_dollars=fresh.no_ask_dollars,
            volume_fp=fresh.volume_fp,
        )


@dataclass
class OrderRequest:
    """User-facing order intent before API translation."""

    ticker: str
    side: ContractSide
    quantity: float
    max_price_cents: int


@dataclass
class OpenPosition:
    """Locally tracked position after a buy fill."""

    ticker: str
    side: ContractSide
    entry_price_cents: int
    contract_count: float
    buy_order_id: str | None = None


@dataclass
class TradeRecord:
    """Local trade history entry."""

    id: str
    timestamp: str
    mode: str
    ticker: str
    market_title: str
    side: str
    quantity: float
    max_price_cents: int
    estimated_cost: float
    status: str
    order_id: str | None = None
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "timestamp": self.timestamp,
            "mode": self.mode,
            "ticker": self.ticker,
            "market_title": self.market_title,
            "side": self.side,
            "quantity": self.quantity,
            "max_price_cents": self.max_price_cents,
            "estimated_cost": self.estimated_cost,
            "status": self.status,
            "order_id": self.order_id,
            "message": self.message,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TradeRecord":
        return cls(**data)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def order_fill_count(order: dict[str, Any]) -> float:
    """Read filled contract count from V1 or V2 order payloads."""
    raw = order.get("fill_count_fp", order.get("fill_count", "0"))
    try:
        return float(raw or 0)
    except (TypeError, ValueError):
        return 0.0


def order_remaining_count(order: dict[str, Any]) -> float:
    """Read remaining contract count from V1 or V2 order payloads."""
    raw = order.get("remaining_count_fp", order.get("remaining_count", "0"))
    try:
        return float(raw or 0)
    except (TypeError, ValueError):
        return 0.0


def map_api_order_status(order: dict[str, Any]) -> DisplayOrderStatus:
    """Map Kalshi API order status to user-facing labels."""
    status = order.get("status", "")
    fill_count = order_fill_count(order)
    remaining = order_remaining_count(order)

    if status == "canceled":
        return DisplayOrderStatus.CANCELLED
    if status == "executed":
        if fill_count > 0 and remaining > 0:
            return DisplayOrderStatus.PARTIALLY_FILLED
        if fill_count > 0:
            return DisplayOrderStatus.FILLED
        return DisplayOrderStatus.CANCELLED
    if status == "resting":
        if fill_count > 0 and remaining > 0:
            return DisplayOrderStatus.PARTIALLY_FILLED
        return DisplayOrderStatus.PENDING
    return DisplayOrderStatus.PENDING


def map_create_response_status(fill_count: str, remaining_count: str) -> DisplayOrderStatus:
    """Derive initial status from Create Order V2 response."""
    filled = float(fill_count or 0)
    remaining = float(remaining_count or 0)
    if filled <= 0 and remaining > 0:
        return DisplayOrderStatus.PENDING
    if filled > 0 and remaining > 0:
        return DisplayOrderStatus.PARTIALLY_FILLED
    if filled > 0 and remaining <= 0:
        return DisplayOrderStatus.FILLED
    return DisplayOrderStatus.PENDING
