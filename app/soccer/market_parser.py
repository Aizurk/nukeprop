"""Parse Kalshi soccer goal markets into typed decision inputs."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum

from app.kalshi.models import MarketInfo

TEAM_OVER_RE = re.compile(
    r"(?P<team>.+?)\s+over\s+(?P<line>\d+(?:\.\d+)?)\s+goals?",
    re.IGNORECASE,
)
MATCH_OVER_RE = re.compile(
    r"over\s+(?P<line>\d+(?:\.\d+)?)\s+goals?\s+scored",
    re.IGNORECASE,
)
UNDER_RE = re.compile(
    r"under\s+(?P<line>\d+(?:\.\d+)?)\s+goals?",
    re.IGNORECASE,
)
REG_TIME_RE = re.compile(r"reg(?:ulation)?\s*time", re.IGNORECASE)


class SoccerMarketType(str, Enum):
    OVER_GOALS = "OVER_GOALS"
    UNDER_GOALS = "UNDER_GOALS"
    TEAM_OVER_GOALS = "TEAM_OVER_GOALS"
    UNKNOWN = "UNKNOWN"


class SettlementPeriod(str, Enum):
    REG_TIME = "REG_TIME"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class SoccerGoalMarket:
    market_type: SoccerMarketType
    period: SettlementPeriod
    threshold: float
    team_name: str | None = None
    ticker: str = ""
    label: str = ""

    @property
    def is_reg_time(self) -> bool:
        return self.period == SettlementPeriod.REG_TIME


def _market_text(market: MarketInfo) -> str:
    return " ".join(
        filter(
            None,
            [
                market.ticker,
                market.title,
                market.subtitle,
                market.yes_sub_title,
                market.no_sub_title,
                market.event_title,
            ],
        )
    )


def _detect_period(text: str, ticker: str) -> SettlementPeriod:
    if REG_TIME_RE.search(text):
        return SettlementPeriod.REG_TIME
    if any(series in ticker.upper() for series in ("KXWCTEAMTOTAL", "KXWCTOTAL", "KXWCSPREAD")):
        return SettlementPeriod.REG_TIME
    return SettlementPeriod.UNKNOWN


def _clean_team_name(raw: str) -> str:
    team = raw.strip()
    team = re.sub(r"^reg(?:ulation)?\s*time:\s*", "", team, flags=re.IGNORECASE).strip()
    return team


def _parse_goal_text(text: str, *, ticker: str, label: str) -> SoccerGoalMarket | None:
    period = _detect_period(text, ticker)

    team_match = TEAM_OVER_RE.search(text)
    if team_match:
        try:
            line = float(team_match.group("line"))
        except ValueError:
            return None
        return SoccerGoalMarket(
            market_type=SoccerMarketType.TEAM_OVER_GOALS,
            period=period,
            threshold=line,
            team_name=_clean_team_name(team_match.group("team")),
            ticker=ticker,
            label=label,
        )

    if "KXWCTOTAL" in ticker.upper() or MATCH_OVER_RE.search(text):
        match = MATCH_OVER_RE.search(text) or re.search(
            r"over\s+(?P<line>\d+(?:\.\d+)?)\s+goals?", text, re.IGNORECASE
        )
        if match:
            try:
                line = float(match.group("line"))
            except ValueError:
                return None
            return SoccerGoalMarket(
                market_type=SoccerMarketType.OVER_GOALS,
                period=period,
                threshold=line,
                ticker=ticker,
                label=label,
            )

    under_match = UNDER_RE.search(text)
    if under_match:
        try:
            line = float(under_match.group("line"))
        except ValueError:
            return None
        return SoccerGoalMarket(
            market_type=SoccerMarketType.UNDER_GOALS,
            period=period,
            threshold=line,
            ticker=ticker,
            label=label,
        )

    return None


def parse_soccer_goal_market(market: MarketInfo) -> SoccerGoalMarket | None:
    label = market.display_market_label()

    for candidate in (
        label,
        market.yes_sub_title,
        market.subtitle,
        market.title,
    ):
        if not candidate:
            continue
        parsed = _parse_goal_text(candidate, ticker=market.ticker, label=label)
        if parsed:
            return parsed

    return _parse_goal_text(_market_text(market), ticker=market.ticker, label=label)
