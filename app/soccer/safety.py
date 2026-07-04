"""Safety gates before score-triggered auto-buy."""

from __future__ import annotations

from dataclasses import dataclass

from app.constants import MAX_TRADE_DOLLARS
from app.kalshi.models import MarketInfo, OrderRequest
from app.safety.validator import ValidationResult, validate_order
from app.soccer.live_score import LiveScoreState, STALE_SCORE_SECONDS

SCORE_AUTO_BUY_MAX_DOLLARS = 100.0

TRADEABLE_MARKET_STATUSES = frozenset({"open", "active"})


@dataclass(frozen=True)
class ScoreSafetyResult:
    ok: bool
    message: str = ""


def validate_score_for_trade(
    score: LiveScoreState,
    *,
    max_age_seconds: float = STALE_SCORE_SECONDS,
) -> ScoreSafetyResult:
    if score.match_status.lower() in ("", "unknown", "none"):
        return ScoreSafetyResult(False, "Match status unknown — will not trade")

    if score.is_stale(max_age_seconds=max_age_seconds):
        age = score.age_seconds()
        return ScoreSafetyResult(
            False,
            f"Stale score ({age:.1f}s old) — will not trade",
        )

    return ScoreSafetyResult(True, "Score is fresh")


def validate_market_for_trade(market: MarketInfo) -> ScoreSafetyResult:
    status = (market.status or "").lower()
    if status and status not in TRADEABLE_MARKET_STATUSES:
        return ScoreSafetyResult(False, f"Market is {market.status} — will not trade")
    return ScoreSafetyResult(True)


def validate_auto_buy_order(
    order: OrderRequest,
    *,
    emergency_stop: bool,
    max_price_cents_limit: int | None,
) -> ValidationResult:
    result = validate_order(
        order,
        emergency_stop=emergency_stop,
        max_price_cents_limit=max_price_cents_limit,
    )
    if not result.ok:
        return result

    if result.estimated_cost > SCORE_AUTO_BUY_MAX_DOLLARS:
        return ValidationResult(
            False,
            f"Auto Buy capped at ${SCORE_AUTO_BUY_MAX_DOLLARS:.0f} "
            f"(order ${result.estimated_cost:.2f}, app max ${MAX_TRADE_DOLLARS:.0f})",
            estimated_cost=result.estimated_cost,
        )

    return result
