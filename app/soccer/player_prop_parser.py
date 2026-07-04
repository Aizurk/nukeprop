"""Parse Kalshi player goalscorer (KXWCGOAL) markets."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.kalshi.models import MarketInfo

PLAYER_GOAL_LINE_RE = re.compile(
    r"^(?P<player>.+?):\s*(?P<line>\d+)\+$",
    re.IGNORECASE,
)
PLAYER_GOAL_TITLE_RE = re.compile(
    r"^(?P<player>.+?):\s*(?P<line>\d+)\+\s*goals?\??$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class PlayerGoalMarket:
    player_name: str
    threshold: float
    ticker: str = ""
    label: str = ""

    @property
    def line_label(self) -> str:
        threshold = int(self.threshold) if self.threshold == int(self.threshold) else self.threshold
        return f"{threshold}+"


def _parse_player_line(text: str) -> tuple[str, float] | None:
    raw = (text or "").strip()
    if not raw:
        return None
    for pattern in (PLAYER_GOAL_LINE_RE, PLAYER_GOAL_TITLE_RE):
        match = pattern.match(raw)
        if not match:
            continue
        try:
            line = float(match.group("line"))
        except ValueError:
            return None
        player = match.group("player").strip()
        if player:
            return player, line
    return None


def parse_player_goal_market(market: MarketInfo | None) -> PlayerGoalMarket | None:
    if not market or "KXWCGOAL" not in market.ticker.upper():
        return None

    label = market.display_market_label()
    for candidate in (label, market.yes_sub_title, market.title, market.subtitle):
        if not candidate:
            continue
        parsed = _parse_player_line(candidate)
        if parsed:
            player, line = parsed
            return PlayerGoalMarket(
                player_name=player,
                threshold=line,
                ticker=market.ticker,
                label=label,
            )
    return None
