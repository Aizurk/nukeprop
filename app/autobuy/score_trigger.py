"""Decide when live score updates should trigger an auto-buy."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from app.autobuy.logger import AutoBuyLogger
from app.kalshi.models import ContractSide, MarketInfo
from app.kalshi.score_extractor import LiveScoreDisplay
from app.soccer.execution import evaluate_yes_execution, yes_liquidity_from_market
from app.soccer.goal_change import detect_score_change, evaluate_goal_trigger
from app.soccer.live_score import LiveScoreState, live_score_state_from_display
from app.soccer.market_parser import SoccerMarketType, parse_soccer_goal_market
from app.soccer.market_watch import MarketWatchDisplay
from app.soccer.player_prop_parser import PlayerGoalMarket, parse_player_goal_market
from app.soccer.significant_events import count_player_goals, extract_significant_events
from app.soccer.safety import validate_market_for_trade, validate_score_for_trade
from app.soccer.score_decision import MarketScoreDecision, market_resolved_by_score
from app.soccer.team_mapping import MappingConfidence, MappingSource, TeamMappingState

logger = logging.getLogger(__name__)
_auto_buy_log = AutoBuyLogger()


@dataclass(frozen=True)
class AutoBuyTrigger:
    should_buy: bool
    snapshot: str | None
    reason: str = ""
    winning_side: ContractSide | None = None
    yes_ask_cents: int | None = None
    score_state: LiveScoreState | None = None


def score_snapshot(display: LiveScoreDisplay) -> str | None:
    if not display.available or display.home_score is None or display.away_score is None:
        return None
    return f"{display.home_score}-{display.away_score}"


def _log_decision(
    *,
    event: str,
    market: MarketInfo | None,
    soccer,
    previous: LiveScoreState | None,
    current: LiveScoreState | None,
    reason: str,
    should_buy: bool = False,
    scoring_team: str | None = None,
) -> None:
    payload: dict[str, Any] = {
        "should_buy": should_buy,
        "reason": reason,
        "market": market.display_market_label() if market else "",
        "ticker": market.ticker if market else "",
        "parsed_team": soccer.team_name if soccer else None,
        "parsed_line": soccer.threshold if soccer else None,
        "parsed_period": soccer.period.value if soccer else None,
        "previous_score": previous.snapshot if previous else None,
        "previous_home": previous.home_score if previous else None,
        "previous_away": previous.away_score if previous else None,
        "new_score": current.snapshot if current else None,
        "new_home": current.home_score if current else None,
        "new_away": current.away_score if current else None,
        "home_team": current.home_team if current else None,
        "away_team": current.away_team if current else None,
        "scoring_team": scoring_team,
    }
    _auto_buy_log.log(event, **payload)
    logger.info("Auto Buy [%s]: %s", event, reason)


def _auto_buy_armed(
    *,
    auto_buy_enabled: bool,
    mapping: TeamMappingState | None,
    paper_trading: bool,
    player_prop: PlayerGoalMarket | None = None,
) -> bool:
    if not auto_buy_enabled:
        return False
    if player_prop:
        return True
    if not mapping or not mapping.is_locked:
        return False
    if paper_trading:
        return mapping.allows_paper_auto_buy()
    return mapping.allows_live_auto_buy()


def _mapping_block_reason(
    mapping: TeamMappingState | None,
    *,
    paper_trading: bool,
    auto_buy_enabled: bool,
) -> str:
    if not mapping:
        return ""
    if not auto_buy_enabled:
        return ""
    if mapping.confidence is MappingConfidence.UNSAFE:
        return mapping.block_reason or "Team mapping unsafe"
    if not paper_trading and not mapping.allows_live_auto_buy():
        return mapping.display_block_reason or "Team mapping unsafe"
    return ""


def build_market_watch_display(
    display: LiveScoreDisplay,
    market: MarketInfo | None,
    *,
    orderbook: dict[str, Any] | None = None,
    preserve_liquidity: MarketWatchDisplay | None = None,
    max_price_cents: int | None = None,
    auto_buy_enabled: bool = False,
    safe_mode: bool = False,
    last_condition_met: bool = False,
    team_mapping: TeamMappingState | None = None,
    paper_trading: bool = False,
    score_payloads: list[Any] | None = None,
) -> MarketWatchDisplay:
    from app.autobuy.player_goal_trigger import player_prop_condition_text

    label = market.display_market_label() if market else ""
    soccer = parse_soccer_goal_market(market) if market else None
    player_prop = parse_player_goal_market(market) if market else None
    player_events = extract_significant_events(score_payloads) if player_prop else []
    player_goal_count = (
        count_player_goals(player_events, player_prop.player_name) if player_prop else 0
    )
    score_state = live_score_state_from_display(display)
    decision: MarketScoreDecision | None = None
    yes_ask: int | None = None
    available = 0.0
    condition_text = display.message or "No live score"
    safety_text = ""

    if not display.available:
        mapping_block = _mapping_block_reason(
            team_mapping,
            paper_trading=paper_trading,
            auto_buy_enabled=auto_buy_enabled,
        )
        armed = _auto_buy_armed(
            auto_buy_enabled=auto_buy_enabled,
            mapping=team_mapping,
            paper_trading=paper_trading,
            player_prop=player_prop,
        )
        if player_prop:
            condition_text = player_prop_condition_text(
                player_prop,
                goal_count=player_goal_count,
            )
        elif (
            soccer
            and soccer.market_type == SoccerMarketType.TEAM_OVER_GOALS
            and team_mapping
            and team_mapping.is_locked
            and team_mapping.source is MappingSource.EVENT_TITLE
        ):
            condition_text = (
                f"Confirm home/away for {team_mapping.market_team} — live score pending"
            )
        elif mapping_block and soccer and soccer.market_type == SoccerMarketType.TEAM_OVER_GOALS:
            condition_text = mapping_block
        return MarketWatchDisplay(
            score=display,
            market_label=label,
            condition_text=condition_text,
            auto_buy_enabled=auto_buy_enabled,
            safe_mode=safe_mode,
            team_mapping=team_mapping,
            auto_buy_armed=armed,
            mapping_block_reason=mapping_block,
        )

    if score_state:
        stale = validate_score_for_trade(score_state)
        if not stale.ok:
            safety_text = stale.message

    if market and score_state and soccer:
        decision = market_resolved_by_score(soccer, score_state, mapping=team_mapping)
        condition_text = decision.reason or (
            "Condition met — ready to buy YES" if decision.condition_met else "Waiting for condition"
        )
        if decision.condition_met and last_condition_met:
            condition_text = f"Condition met ({score_state.snapshot})"

        mapping_block = _mapping_block_reason(
            team_mapping,
            paper_trading=paper_trading,
            auto_buy_enabled=auto_buy_enabled,
        )
        if mapping_block and soccer.market_type == SoccerMarketType.TEAM_OVER_GOALS:
            if not safety_text:
                safety_text = mapping_block
            condition_text = mapping_block if team_mapping and not team_mapping.is_locked else condition_text

        exec_view = evaluate_yes_execution(
            orderbook=orderbook,
            market=market,
            max_allowed_price_cents=max_price_cents,
        )
        yes_ask = exec_view.yes_ask_cents
        available = exec_view.available_contracts
        if decision.condition_met and not exec_view.should_execute and exec_view.message:
            safety_text = exec_view.message
    elif market and player_prop and display.available:
        condition_text = player_prop_condition_text(
            player_prop,
            goal_count=player_goal_count,
        )
        if last_condition_met and player_goal_count >= player_prop.threshold:
            condition_text = f"Line met — {player_prop.line_label} ({player_prop.player_name})"
        exec_view = evaluate_yes_execution(
            orderbook=orderbook,
            market=market,
            max_allowed_price_cents=max_price_cents,
        )
        yes_ask = exec_view.yes_ask_cents
        available = exec_view.available_contracts
        if player_goal_count >= player_prop.threshold and not exec_view.should_execute and exec_view.message:
            safety_text = exec_view.message
    elif market and display.available:
        liq = yes_liquidity_from_market(market)
        yes_ask = liq.yes_ask_cents
        condition_text = "Not a recognized regulation-time goal market"
    elif display.available:
        condition_text = f"Live {display.home_score}-{display.away_score}"

    if market:
        market_ok = validate_market_for_trade(market)
        if not market_ok.ok:
            safety_text = market_ok.message

    if orderbook is None and preserve_liquidity is not None:
        if yes_ask is None:
            yes_ask = preserve_liquidity.yes_ask_cents
        if available <= 0:
            available = preserve_liquidity.available_contracts

    armed = _auto_buy_armed(
        auto_buy_enabled=auto_buy_enabled,
        mapping=team_mapping,
        paper_trading=paper_trading,
        player_prop=player_prop,
    )
    mapping_block = _mapping_block_reason(
        team_mapping,
        paper_trading=paper_trading,
        auto_buy_enabled=auto_buy_enabled,
    )

    return MarketWatchDisplay(
        score=display,
        market_label=label,
        soccer_market=soccer,
        decision=decision,
        yes_ask_cents=yes_ask,
        available_contracts=available,
        condition_text=condition_text,
        safety_text=safety_text,
        auto_buy_enabled=auto_buy_enabled,
        safe_mode=safe_mode,
        team_mapping=team_mapping,
        auto_buy_armed=armed,
        mapping_block_reason=mapping_block,
    )


def evaluate_auto_buy_trigger(
    display: LiveScoreDisplay,
    *,
    last_score_state: LiveScoreState | None,
    last_triggered_snapshot: str | None,
    last_condition_met: bool,
    market: MarketInfo | None,
    orderbook: dict[str, Any] | None = None,
    max_price_cents: int | None = None,
    team_mapping: TeamMappingState | None = None,
    paper_trading: bool = False,
) -> tuple[AutoBuyTrigger, bool]:
    """
    Return auto-buy trigger and updated last_condition_met flag.

    Requires a score *change* where the scoring team crosses the market line.
    """
    snapshot = score_snapshot(display)
    score_state = live_score_state_from_display(display)

    if not snapshot or not score_state:
        return AutoBuyTrigger(False, last_score_state.snapshot if last_score_state else None, "no live score"), last_condition_met

    if not market:
        _log_decision(
            event="skip",
            market=None,
            soccer=None,
            previous=last_score_state,
            current=score_state,
            reason="no market loaded",
        )
        return AutoBuyTrigger(False, snapshot, "no market loaded", score_state=score_state), last_condition_met

    soccer = parse_soccer_goal_market(market)
    if not soccer:
        _log_decision(
            event="skip",
            market=market,
            soccer=None,
            previous=last_score_state,
            current=score_state,
            reason="not a recognized regulation-time goal market",
        )
        return (
            AutoBuyTrigger(False, snapshot, "not a soccer goal market", score_state=score_state),
            last_condition_met,
        )

    if not soccer.is_reg_time:
        _log_decision(
            event="skip",
            market=market,
            soccer=soccer,
            previous=last_score_state,
            current=score_state,
            reason="market is not regulation-time scoped",
        )
        return (
            AutoBuyTrigger(False, snapshot, "not regulation-time market", score_state=score_state),
            last_condition_met,
        )

    score_ok = validate_score_for_trade(score_state)
    if not score_ok.ok:
        _log_decision(
            event="skip",
            market=market,
            soccer=soccer,
            previous=last_score_state,
            current=score_state,
            reason=score_ok.message,
        )
        return AutoBuyTrigger(False, snapshot, score_ok.message, score_state=score_state), last_condition_met

    market_ok = validate_market_for_trade(market)
    if not market_ok.ok:
        _log_decision(
            event="skip",
            market=market,
            soccer=soccer,
            previous=last_score_state,
            current=score_state,
            reason=market_ok.message,
        )
        return AutoBuyTrigger(False, snapshot, market_ok.message, score_state=score_state), last_condition_met

    if soccer.market_type == SoccerMarketType.TEAM_OVER_GOALS:
        if not team_mapping or not team_mapping.is_locked:
            reason = (
                team_mapping.block_reason if team_mapping else "Team mapping unsafe"
            ) or "Team mapping unsafe"
            _log_decision(
                event="skip",
                market=market,
                soccer=soccer,
                previous=last_score_state,
                current=score_state,
                reason=reason,
            )
            return AutoBuyTrigger(False, snapshot, reason, score_state=score_state), last_condition_met

        if not paper_trading and not team_mapping.allows_live_auto_buy():
            reason = team_mapping.display_block_reason or "Team mapping unsafe"
            _log_decision(
                event="skip",
                market=market,
                soccer=soccer,
                previous=last_score_state,
                current=score_state,
                reason=reason,
            )
            return AutoBuyTrigger(False, snapshot, reason, score_state=score_state), last_condition_met

    if last_score_state is None:
        _log_decision(
            event="baseline",
            market=market,
            soccer=soccer,
            previous=None,
            current=score_state,
            reason="stored baseline score — waiting for next update",
        )
        return AutoBuyTrigger(False, snapshot, "baseline", score_state=score_state), last_condition_met

    if snapshot == last_triggered_snapshot:
        decision = market_resolved_by_score(soccer, score_state, mapping=team_mapping)
        return (
            AutoBuyTrigger(
                False,
                snapshot,
                "already bought for this score",
                score_state=score_state,
            ),
            decision.condition_met,
        )

    mapping = team_mapping or TeamMappingState(
        confidence=MappingConfidence.UNSAFE,
        source=MappingSource.NONE,
    )

    side_change, decision = evaluate_goal_trigger(
        soccer,
        last_score_state,
        score_state,
        mapping=mapping,
        paper_trading=paper_trading,
    )
    score_change = detect_score_change(last_score_state, score_state)
    condition_met = decision.condition_met

    if not decision.condition_met:
        _log_decision(
            event="skip",
            market=market,
            soccer=soccer,
            previous=last_score_state,
            current=score_state,
            reason=decision.reason or side_change.reason or "condition not met",
            scoring_team=score_change.scoring_team,
        )
        return (
            AutoBuyTrigger(
                False,
                snapshot,
                decision.reason or side_change.reason or "condition not met",
                score_state=score_state,
            ),
            condition_met,
        )

    exec_decision = evaluate_yes_execution(
        orderbook=orderbook,
        market=market,
        max_allowed_price_cents=max_price_cents,
    )
    if not exec_decision.should_execute:
        _log_decision(
            event="skip",
            market=market,
            soccer=soccer,
            previous=last_score_state,
            current=score_state,
            reason=exec_decision.message,
            scoring_team=score_change.scoring_team,
        )
        return (
            AutoBuyTrigger(
                False,
                snapshot,
                exec_decision.message,
                yes_ask_cents=exec_decision.yes_ask_cents,
                score_state=score_state,
            ),
            condition_met,
        )

    side = decision.winning_side or ContractSide.YES
    _log_decision(
        event="buy",
        market=market,
        soccer=soccer,
        previous=last_score_state,
        current=score_state,
        reason=decision.reason or "score condition met",
        should_buy=True,
        scoring_team=score_change.scoring_team,
    )
    return (
        AutoBuyTrigger(
            True,
            snapshot,
            decision.reason or "score condition met",
            winning_side=side,
            yes_ask_cents=exec_decision.yes_ask_cents,
            score_state=score_state,
        ),
        condition_met,
    )
