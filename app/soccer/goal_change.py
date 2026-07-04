"""Detect score changes and whether a goal triggers a team total market."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from app.kalshi.models import ContractSide
from app.soccer.live_score import LiveScoreState
from app.soccer.market_parser import SoccerGoalMarket, SoccerMarketType
from app.soccer.score_decision import MarketScoreDecision, _goal_count_over_threshold
from app.soccer.team_mapping import (
    MappingConfidence,
    TeamMappingState,
    market_team_goals,
)

TeamSide = Literal["home", "away"]


@dataclass(frozen=True)
class SideScoreChange:
    changed: bool
    scoring_side: TeamSide | None = None
    home_delta: int = 0
    away_delta: int = 0
    clean: bool = True
    reason: str = ""


@dataclass(frozen=True)
class ScoreChange:
    changed: bool
    scoring_side: TeamSide | None = None
    scoring_team: str | None = None
    home_delta: int = 0
    away_delta: int = 0
    reason: str = ""


def detect_side_score_change(previous: LiveScoreState, current: LiveScoreState) -> SideScoreChange:
    if previous.snapshot == current.snapshot:
        return SideScoreChange(False, reason="no score change")

    home_delta = current.home_score - previous.home_score
    away_delta = current.away_score - previous.away_score

    if home_delta < 0 or away_delta < 0:
        return SideScoreChange(False, reason="score decreased — ignoring", clean=False)

    if home_delta > 1 or away_delta > 1:
        return SideScoreChange(False, reason="multi-goal jump unsupported", clean=False)

    if home_delta > 0 and away_delta > 0:
        return SideScoreChange(
            False,
            home_delta=home_delta,
            away_delta=away_delta,
            reason="both teams scored on same update — skipping",
            clean=False,
        )

    if home_delta == 1:
        return SideScoreChange(True, scoring_side="home", home_delta=1, clean=True)

    if away_delta == 1:
        return SideScoreChange(True, scoring_side="away", away_delta=1, clean=True)

    return SideScoreChange(False, reason="no score change")


def detect_score_change(previous: LiveScoreState, current: LiveScoreState) -> ScoreChange:
    side_change = detect_side_score_change(previous, current)
    if not side_change.changed or not side_change.scoring_side:
        return ScoreChange(
            False,
            reason=side_change.reason or "no score change",
        )

    if side_change.scoring_side == "home":
        team = current.home_team or "Home"
    else:
        team = current.away_team or "Away"

    return ScoreChange(
        True,
        scoring_side=side_change.scoring_side,
        scoring_team=team,
        home_delta=side_change.home_delta,
        away_delta=side_change.away_delta,
        reason=f"{team} scored (+1)",
    )


def evaluate_goal_trigger(
    soccer: SoccerGoalMarket,
    previous: LiveScoreState,
    current: LiveScoreState,
    *,
    mapping: TeamMappingState,
    paper_trading: bool = False,
) -> tuple[SideScoreChange, MarketScoreDecision]:
    side_change = detect_side_score_change(previous, current)
    if not side_change.changed:
        return side_change, MarketScoreDecision(False, reason=side_change.reason or "no score change")

    if not side_change.clean:
        return side_change, MarketScoreDecision(False, reason=side_change.reason or "score change not clean")

    if soccer.market_type == SoccerMarketType.TEAM_OVER_GOALS:
        if not mapping.is_locked or not mapping.market_team_side:
            return side_change, MarketScoreDecision(False, reason="Team mapping unsafe")

        if mapping.confidence is MappingConfidence.UNSAFE:
            return side_change, MarketScoreDecision(
                False,
                reason=mapping.block_reason or "Team mapping unsafe",
            )

        if not paper_trading and not mapping.allows_live_auto_buy():
            reason = mapping.display_block_reason or "Team mapping unsafe"
            return side_change, MarketScoreDecision(False, reason=reason)

        if not mapping.allows_paper_auto_buy() and paper_trading:
            return side_change, MarketScoreDecision(False, reason="Team mapping unsafe")

        if side_change.scoring_side != mapping.market_team_side:
            opponent = mapping.opponent_team or "Opponent"
            return side_change, MarketScoreDecision(
                False,
                reason=f"{opponent} scored — not {mapping.market_team}",
            )

        prev_goals, prev_err = market_team_goals(previous, mapping)
        curr_goals, curr_err = market_team_goals(current, mapping)
        if prev_err or curr_err or prev_goals is None or curr_goals is None:
            return side_change, MarketScoreDecision(
                False,
                reason="ambiguous_team_mapping",
            )

        if not _goal_count_over_threshold(curr_goals, soccer.threshold):
            return side_change, MarketScoreDecision(
                False,
                reason=(
                    f"{mapping.market_team} at {curr_goals} goals — "
                    f"need > {soccer.threshold}"
                ),
            )

        if _goal_count_over_threshold(prev_goals, soccer.threshold):
            return side_change, MarketScoreDecision(
                False,
                reason=(
                    f"Line already exceeded before this goal "
                    f"({prev_goals} > {soccer.threshold})"
                ),
            )

        return side_change, MarketScoreDecision(
            decided=True,
            condition_met=True,
            winning_side=ContractSide.YES,
            reason=(
                f"{mapping.market_team} scored — over {soccer.threshold} hit "
                f"({prev_goals}→{curr_goals} goals)"
            ),
        )

    if soccer.market_type == SoccerMarketType.OVER_GOALS:
        prev_total = previous.total_goals
        curr_total = current.total_goals
        if curr_total <= prev_total:
            return side_change, MarketScoreDecision(False, reason="total goals did not increase")

        if not _goal_count_over_threshold(curr_total, soccer.threshold):
            return side_change, MarketScoreDecision(
                False,
                reason=f"Total {curr_total} — need > {soccer.threshold}",
            )

        if _goal_count_over_threshold(prev_total, soccer.threshold):
            return side_change, MarketScoreDecision(
                False,
                reason=f"Total line already hit before this update ({prev_total})",
            )

        return side_change, MarketScoreDecision(
            decided=True,
            condition_met=True,
            winning_side=ContractSide.YES,
            reason=f"Total over {soccer.threshold} hit ({prev_total}→{curr_total} goals)",
        )

    return side_change, MarketScoreDecision(False, reason="Unsupported market type for auto-buy")
