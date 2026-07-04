"""UI model for watched soccer goal markets."""

from __future__ import annotations

from dataclasses import dataclass

from app.kalshi.score_extractor import LiveScoreDisplay
from app.soccer.market_parser import SoccerGoalMarket
from app.soccer.score_decision import MarketScoreDecision
from app.soccer.team_mapping import TeamMappingState


@dataclass
class MarketWatchDisplay:
    score: LiveScoreDisplay
    market_label: str = ""
    soccer_market: SoccerGoalMarket | None = None
    decision: MarketScoreDecision | None = None
    yes_ask_cents: int | None = None
    available_contracts: float = 0.0
    condition_text: str = "Load a market"
    safety_text: str = ""
    auto_buy_enabled: bool = False
    safe_mode: bool = False
    team_mapping: TeamMappingState | None = None
    auto_buy_armed: bool = False
    mapping_block_reason: str = ""
