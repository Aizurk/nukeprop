"""Auto-buy when a selected player goalscorer prop hits."""

from __future__ import annotations

import logging
from typing import Any

from app.autobuy.logger import AutoBuyLogger
from app.autobuy.score_trigger import AutoBuyTrigger
from app.kalshi.models import ContractSide, MarketInfo
from app.kalshi.score_extractor import LiveScoreDisplay
from app.soccer.execution import evaluate_yes_execution
from app.soccer.player_match import players_match
from app.soccer.player_prop_parser import PlayerGoalMarket
from app.soccer.significant_events import (
    count_player_goals,
    extract_significant_events,
    score_change_events,
)
from app.soccer.safety import validate_market_for_trade

logger = logging.getLogger(__name__)
_auto_buy_log = AutoBuyLogger()


def _log_player_decision(
    *,
    event: str,
    market: MarketInfo | None,
    player_prop: PlayerGoalMarket | None,
    reason: str,
    should_buy: bool = False,
    scorer: str | None = None,
    goal_count: int | None = None,
) -> None:
    payload: dict[str, Any] = {
        "should_buy": should_buy,
        "reason": reason,
        "market": market.display_market_label() if market else "",
        "ticker": market.ticker if market else "",
        "parsed_player": player_prop.player_name if player_prop else None,
        "parsed_line": player_prop.threshold if player_prop else None,
        "scorer": scorer,
        "goal_count": goal_count,
    }
    _auto_buy_log.log(event, **payload)
    logger.info("Player Auto Buy [%s]: %s", event, reason)


def player_prop_condition_text(
    player_prop: PlayerGoalMarket,
    *,
    goal_count: int,
    recent_scorer: str | None = None,
) -> str:
    line = player_prop.line_label
    if goal_count >= player_prop.threshold:
        name = recent_scorer or player_prop.player_name
        return f"{name} scored — {line} line met"
    return f"Waiting for {player_prop.player_name} to score ({line})"


def evaluate_player_prop_auto_buy_trigger(
    display: LiveScoreDisplay,
    *,
    market: MarketInfo | None,
    player_prop: PlayerGoalMarket,
    score_payloads: list[Any] | None,
    seen_event_fingerprints: set[str],
    player_events_baselined: bool,
    last_triggered_fingerprint: str | None,
    orderbook: dict[str, Any] | None = None,
    max_price_cents: int | None = None,
) -> tuple[AutoBuyTrigger, bool, set[str], bool]:
    """
    Return trigger, condition_met, updated seen fingerprints, baselined flag.

    Uses Kalshi significant_events (score_change + player name), not team score deltas.
    """
    events = extract_significant_events(score_payloads)
    goals = score_change_events(events)
    goal_count = count_player_goals(events, player_prop.player_name)
    condition_met = goal_count >= player_prop.threshold
    seen = set(seen_event_fingerprints)

    if not display.available:
        return (
            AutoBuyTrigger(False, None, display.message or "no live score"),
            condition_met,
            seen,
            player_events_baselined,
        )

    if not market:
        return (
            AutoBuyTrigger(False, None, "no market loaded"),
            condition_met,
            seen,
            player_events_baselined,
        )

    market_ok = validate_market_for_trade(market)
    if not market_ok.ok:
        _log_player_decision(
            event="skip",
            market=market,
            player_prop=player_prop,
            reason=market_ok.message,
            goal_count=goal_count,
        )
        return (
            AutoBuyTrigger(False, None, market_ok.message),
            condition_met,
            seen,
            player_events_baselined,
        )

    if not player_events_baselined:
        seen.update(event.fingerprint() for event in goals)
        _log_player_decision(
            event="baseline",
            market=market,
            player_prop=player_prop,
            reason="stored baseline scorer events — waiting for next goal",
            goal_count=goal_count,
        )
        return (
            AutoBuyTrigger(False, None, "baseline", score_state=None),
            condition_met,
            seen,
            True,
        )

    new_goals = [event for event in goals if event.fingerprint() not in seen]
    for event in new_goals:
        seen.add(event.fingerprint())
        if event.event_type != "score_change":
            continue
        if not players_match(player_prop.player_name, event.player):
            continue

        updated_count = count_player_goals(events, player_prop.player_name)
        prev_count = updated_count - 1
        if updated_count < player_prop.threshold or prev_count >= player_prop.threshold:
            _log_player_decision(
                event="skip",
                market=market,
                player_prop=player_prop,
                reason=(
                    f"{event.player} scored but line not crossed on this goal "
                    f"({prev_count} → {updated_count}, need {player_prop.line_label})"
                ),
                scorer=event.player,
                goal_count=updated_count,
            )
            continue

        if last_triggered_fingerprint == event.fingerprint():
            return (
                AutoBuyTrigger(
                    False,
                    event.fingerprint(),
                    "already bought for this goal",
                ),
                condition_met,
                seen,
                True,
            )

        exec_decision = evaluate_yes_execution(
            orderbook=orderbook,
            market=market,
            max_allowed_price_cents=max_price_cents,
        )
        if not exec_decision.should_execute:
            _log_player_decision(
                event="skip",
                market=market,
                player_prop=player_prop,
                reason=exec_decision.message,
                scorer=event.player,
                goal_count=updated_count,
            )
            return (
                AutoBuyTrigger(
                    False,
                    event.fingerprint(),
                    exec_decision.message,
                    yes_ask_cents=exec_decision.yes_ask_cents,
                ),
                condition_met,
                seen,
                True,
            )

        reason = f"{event.player} scored — {player_prop.line_label} line hit"
        _log_player_decision(
            event="buy",
            market=market,
            player_prop=player_prop,
            reason=reason,
            should_buy=True,
            scorer=event.player,
            goal_count=updated_count,
        )
        return (
            AutoBuyTrigger(
                True,
                event.fingerprint(),
                reason,
                winning_side=ContractSide.YES,
                yes_ask_cents=exec_decision.yes_ask_cents,
            ),
            True,
            seen,
            True,
        )

    if new_goals:
        _log_player_decision(
            event="skip",
            market=market,
            player_prop=player_prop,
            reason="goal event did not match selected player",
            goal_count=goal_count,
        )
    else:
        _log_player_decision(
            event="skip",
            market=market,
            player_prop=player_prop,
            reason="no new scorer events",
            goal_count=goal_count,
        )

    return (
        AutoBuyTrigger(False, last_triggered_fingerprint, "no matching scorer event"),
        condition_met,
        seen,
        True,
    )
