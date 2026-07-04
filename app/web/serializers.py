"""JSON helpers for API responses."""

from __future__ import annotations

from dataclasses import asdict, is_dataclass
from datetime import datetime
from enum import Enum
from typing import Any

from app.kalshi.models import ContractSide, MarketInfo, OpenPosition
from app.kalshi.score_extractor import LiveScoreDisplay
from app.soccer.live_score import LiveScoreState
from app.soccer.market_watch import MarketWatchDisplay
from app.soccer.team_mapping import MappingConfidence, MappingSource, TeamMappingState


def _serialize_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, ContractSide):
        return value.value
    if is_dataclass(value):
        return {k: _serialize_value(v) for k, v in asdict(value).items()}
    if isinstance(value, list):
        return [_serialize_value(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _serialize_value(v) for k, v in value.items()}
    return str(value)


def market_to_dict(market: MarketInfo | None) -> dict[str, Any] | None:
    if not market:
        return None
    return {
        "ticker": market.ticker,
        "title": market.title,
        "status": market.status,
        "yes_bid_dollars": market.yes_bid_dollars,
        "yes_ask_dollars": market.yes_ask_dollars,
        "no_bid_dollars": market.no_bid_dollars,
        "no_ask_dollars": market.no_ask_dollars,
        "volume_fp": market.volume_fp,
        "subtitle": market.subtitle,
        "yes_sub_title": market.yes_sub_title,
        "no_sub_title": market.no_sub_title,
        "event_ticker": market.event_ticker,
        "event_title": market.event_title,
        "display_market_label": market.display_market_label(),
        "display_event_title": market.display_event_title(),
    }


def market_from_dict(data: dict[str, Any]) -> MarketInfo:
    return MarketInfo(
        ticker=data.get("ticker", ""),
        title=data.get("title", ""),
        status=data.get("status", ""),
        yes_bid_dollars=data.get("yes_bid_dollars"),
        yes_ask_dollars=data.get("yes_ask_dollars"),
        no_bid_dollars=data.get("no_bid_dollars"),
        no_ask_dollars=data.get("no_ask_dollars"),
        volume_fp=data.get("volume_fp"),
        subtitle=data.get("subtitle"),
        yes_sub_title=data.get("yes_sub_title"),
        no_sub_title=data.get("no_sub_title"),
        event_ticker=data.get("event_ticker"),
        event_title=data.get("event_title"),
    )


def live_score_to_dict(display: LiveScoreDisplay) -> dict[str, Any]:
    return {
        "available": display.available,
        "home_team": display.home_team,
        "away_team": display.away_team,
        "home_score": display.home_score,
        "away_score": display.away_score,
        "total_goals": display.total_goals,
        "match_status": display.match_status,
        "clock_minute": display.clock_minute,
        "message": display.message,
    }


def team_mapping_to_dict(mapping: TeamMappingState | None) -> dict[str, Any] | None:
    if not mapping:
        return None
    return {
        "confidence": mapping.confidence.value,
        "source": mapping.source.value,
        "source_label": mapping.source.display_label(),
        "home_team": mapping.home_team,
        "away_team": mapping.away_team,
        "market_team": mapping.market_team,
        "market_team_side": mapping.market_team_side,
        "opponent_team": mapping.opponent_team,
        "opponent_side": mapping.opponent_side,
        "block_reason": mapping.block_reason,
        "display_block_reason": mapping.display_block_reason,
        "side_lock_text": mapping.side_lock_text,
        "is_locked": mapping.is_locked,
        "auto_buy_armed": mapping.auto_buy_armed,
        "allows_live_auto_buy": mapping.allows_live_auto_buy(),
        "allows_paper_auto_buy": mapping.allows_paper_auto_buy(),
        "needs_side_pick": mapping.is_locked and mapping.source is MappingSource.EVENT_TITLE,
    }


def live_score_state_to_dict(state: LiveScoreState | None) -> dict[str, Any] | None:
    if not state:
        return None
    return {
        "home_score": state.home_score,
        "away_score": state.away_score,
        "snapshot": state.snapshot,
    }


def watch_to_dict(watch: MarketWatchDisplay | None) -> dict[str, Any] | None:
    if not watch:
        return None
    return {
        "score": live_score_to_dict(watch.score),
        "market_label": watch.market_label,
        "condition_text": watch.condition_text,
        "safety_text": watch.safety_text,
        "yes_ask_cents": watch.yes_ask_cents,
        "available_contracts": watch.available_contracts,
        "auto_buy_enabled": watch.auto_buy_enabled,
        "safe_mode": watch.safe_mode,
        "auto_buy_armed": watch.auto_buy_armed,
        "mapping_block_reason": watch.mapping_block_reason,
        "team_mapping": team_mapping_to_dict(watch.team_mapping),
    }


def position_to_dict(pos: OpenPosition | None) -> dict[str, Any] | None:
    if not pos:
        return None
    return {
        "ticker": pos.ticker,
        "side": pos.side.value,
        "entry_price_cents": pos.entry_price_cents,
        "contract_count": pos.contract_count,
        "buy_order_id": pos.buy_order_id,
    }
