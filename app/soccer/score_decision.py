"""Score-based market resolution for soccer goal props."""

from __future__ import annotations

from dataclasses import dataclass

from app.kalshi.models import ContractSide
from app.soccer.live_score import LiveScoreState
from app.soccer.market_parser import SoccerGoalMarket, SoccerMarketType, SettlementPeriod
from app.soccer.team_mapping import MappingConfidence, TeamMappingState, market_team_goals

FINAL_STATUSES = frozenset({"REG_TIME_FINAL", "FINISHED", "FINAL", "COMPLETE", "COMPLETED"})


@dataclass(frozen=True)
class MarketScoreDecision:
    decided: bool
    condition_met: bool = False
    winning_side: ContractSide | None = None
    reason: str = ""


def _goal_count_over_threshold(count: int, threshold: float) -> bool:
    """Over 0.5 -> need 1+ goals; over 1.5 -> need 2+ goals."""
    return float(count) > threshold


def market_resolved_by_score(
    market: SoccerGoalMarket,
    score: LiveScoreState,
    *,
    mapping: TeamMappingState | None = None,
) -> MarketScoreDecision:
    if market.period != SettlementPeriod.REG_TIME:
        return MarketScoreDecision(False, reason="Market is not regulation-time scoped")

    if market.market_type == SoccerMarketType.TEAM_OVER_GOALS:
        if mapping and mapping.confidence is MappingConfidence.UNSAFE:
            reason = mapping.block_reason or "Team mapping unsafe"
            return MarketScoreDecision(False, reason=reason)

        if mapping and mapping.is_locked:
            team_goals, error = market_team_goals(score, mapping)
            if error or team_goals is None:
                return MarketScoreDecision(False, reason="Team mapping unsafe")
        else:
            team_goals = score.team_goals(market.team_name, mapping=mapping)
            if team_goals is None:
                return MarketScoreDecision(False, reason="Team mapping unsafe")
        hit = _goal_count_over_threshold(team_goals, market.threshold)
        if not hit:
            return MarketScoreDecision(
                decided=False,
                condition_met=False,
                reason=f"Waiting — {market.team_name} needs > {market.threshold} goals",
            )
        return MarketScoreDecision(
            decided=True,
            condition_met=True,
            winning_side=ContractSide.YES,
            reason=f"{market.team_name} over {market.threshold} hit ({team_goals} goals)",
        )

    if market.market_type == SoccerMarketType.OVER_GOALS:
        total = score.total_goals
        if total == 0 and market.threshold <= 0.5:
            return MarketScoreDecision(
                decided=False,
                condition_met=False,
                reason="0-0 — over line not hit yet",
            )
        hit = _goal_count_over_threshold(total, market.threshold)
        if not hit:
            return MarketScoreDecision(
                decided=False,
                condition_met=False,
                reason=f"Waiting — total goals {total}, need > {market.threshold}",
            )
        return MarketScoreDecision(
            decided=True,
            condition_met=True,
            winning_side=ContractSide.YES,
            reason=f"Over {market.threshold} hit ({total} total goals)",
        )

    if market.market_type == SoccerMarketType.UNDER_GOALS:
        status_upper = score.match_status.upper()
        if status_upper not in FINAL_STATUSES:
            return MarketScoreDecision(
                decided=False,
                condition_met=False,
                reason="Under markets decide at regulation-time final only",
            )
        total = score.total_goals
        hit = total < market.threshold
        return MarketScoreDecision(
            decided=True,
            condition_met=hit,
            winning_side=ContractSide.YES if hit else ContractSide.NO,
            reason=f"Final {total} goals vs under {market.threshold}",
        )

    return MarketScoreDecision(False, reason="Unsupported market type")
