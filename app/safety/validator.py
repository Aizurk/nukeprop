"""Pre-submission safety validation — enforced before every order."""

from __future__ import annotations

from dataclasses import dataclass

from app.constants import MAX_PRICE_CENTS, MAX_TRADE_DOLLARS, MIN_PRICE_CENTS
from app.kalshi.models import ContractSide, OrderRequest


@dataclass
class ValidationResult:
    ok: bool
    message: str = ""
    estimated_cost: float = 0.0


def estimate_order_cost(quantity: float, max_price_cents: int) -> float:
    """Estimated max cost in USD (quantity × limit price per contract)."""
    return round(quantity * (max_price_cents / 100.0), 2)


def validate_order(
    order: OrderRequest,
    *,
    emergency_stop: bool,
    max_price_cents_limit: int | None,
) -> ValidationResult:
    """
    Validate an order against all safety rules.

    MAX_TRADE_DOLLARS is hard-coded and cannot be bypassed.
    Only the amount you pay is capped — contract count and potential win are not.
    """
    if emergency_stop:
        return ValidationResult(False, "Emergency Stop is active. New orders are blocked.")

    if not order.ticker.strip():
        return ValidationResult(False, "Select a market before placing an order.")

    if order.quantity <= 0:
        return ValidationResult(False, "Quantity must be greater than zero.")

    if order.max_price_cents < MIN_PRICE_CENTS or order.max_price_cents > MAX_PRICE_CENTS:
        return ValidationResult(
            False,
            f"Price must be between {MIN_PRICE_CENTS}¢ and {MAX_PRICE_CENTS}¢.",
        )

    if max_price_cents_limit is not None and order.max_price_cents > max_price_cents_limit:
        return ValidationResult(
            False,
            f"Price exceeds your maximum acceptable price of {max_price_cents_limit}¢.",
        )

    estimated = estimate_order_cost(order.quantity, order.max_price_cents)

    # Hard cap — enforced regardless of settings.
    if estimated > MAX_TRADE_DOLLARS:
        return ValidationResult(
            False,
            f"Order total ${estimated:.2f} exceeds the hard limit of ${MAX_TRADE_DOLLARS:.2f}.",
            estimated_cost=estimated,
        )

    return ValidationResult(True, estimated_cost=estimated)


def validate_side(side: str) -> ContractSide:
    normalized = side.lower()
    if normalized not in ("yes", "no"):
        raise ValueError(f"Invalid contract side: {side}")
    return ContractSide(normalized)
