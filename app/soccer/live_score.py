"""Tracked live score state for soccer auto-buy."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal

from app.kalshi.score_extractor import LiveScoreDisplay
from app.soccer.team_mapping import (
    TeamMappingState,
    _is_invalid_team_label,
    market_team_goals,
    teams_match_strict,
)

STALE_SCORE_SECONDS = 3.0
TeamSide = Literal["home", "away"]


@dataclass(frozen=True)
class LiveScoreState:
    home_score: int
    away_score: int
    total_goals: int
    match_status: str
    clock_minute: str | None
    home_team: str | None
    away_team: str | None
    source_timestamp: str | None
    last_update_received_at: datetime

    @property
    def snapshot(self) -> str:
        return f"{self.home_score}-{self.away_score}"

    def age_seconds(self, *, now: datetime | None = None) -> float:
        now = now or datetime.now(timezone.utc)
        received = self.last_update_received_at
        if received.tzinfo is None:
            received = received.replace(tzinfo=timezone.utc)
        return max(0.0, (now - received).total_seconds())

    def is_stale(self, *, max_age_seconds: float = STALE_SCORE_SECONDS) -> bool:
        return self.age_seconds() > max_age_seconds

    def side_goals(self, side: TeamSide) -> int:
        if side == "home":
            return self.home_score
        return self.away_score

    def team_goals(
        self,
        team_name: str | None,
        *,
        mapping: TeamMappingState | None = None,
    ) -> int | None:
        if mapping and mapping.is_locked and mapping.market_team_side:
            goals, error = market_team_goals(self, mapping)
            if error:
                return None
            if team_name and mapping.market_team and teams_match_strict(team_name, mapping.market_team):
                return goals
            if team_name and mapping.opponent_team and teams_match_strict(team_name, mapping.opponent_team):
                if mapping.opponent_side:
                    return self.side_goals(mapping.opponent_side)
            return goals

        if not team_name:
            return None
        home_match = teams_match_strict(team_name, self.home_team)
        away_match = teams_match_strict(team_name, self.away_team)
        if home_match and away_match:
            return None
        if home_match:
            return self.home_score
        if away_match:
            return self.away_score
        return None


def live_score_state_from_display(display: LiveScoreDisplay) -> LiveScoreState | None:
    if not display.available or display.home_score is None or display.away_score is None:
        return None
    try:
        home = int(display.home_score)
        away = int(display.away_score)
    except ValueError:
        return None

    received_at = display.last_update_received_at
    if isinstance(received_at, datetime):
        last_update = received_at
    else:
        last_update = datetime.now(timezone.utc)

    status = (display.match_status or "unknown").strip() or "unknown"
    home_team = None if _is_invalid_team_label(display.home_team) else display.home_team
    away_team = None if _is_invalid_team_label(display.away_team) else display.away_team
    if home_team and away_team and home_team.strip().lower() == away_team.strip().lower():
        away_team = None

    return LiveScoreState(
        home_score=home,
        away_score=away,
        total_goals=home + away,
        match_status=status,
        clock_minute=display.clock_minute,
        home_team=home_team,
        away_team=away_team,
        source_timestamp=display.source_timestamp,
        last_update_received_at=last_update,
    )
