"""Parse Kalshi API error payloads into user-facing messages."""

from __future__ import annotations

from typing import Any


def parse_kalshi_error_payload(payload: Any) -> tuple[str, str]:
    """Extract (message, details) from Kalshi JSON error bodies."""
    if not isinstance(payload, dict):
        return str(payload), ""

    if "error" in payload and isinstance(payload["error"], dict):
        err = payload["error"]
        message = str(err.get("message") or err.get("code") or "Unknown error")
        details = str(err.get("details") or "")
        return message, details

    message = str(payload.get("message") or payload.get("code") or "Unknown error")
    details = str(payload.get("details") or "")
    return message, details


def friendly_auth_error(message: str, details: str, *, paper_mode: bool = False) -> str:
    """Turn auth errors into actionable guidance."""
    combined = f"{message} {details}".lower()

    if "not_found" in combined or details.upper() == "NOT_FOUND":
        return (
            "API Key ID not found on the Kalshi production API.\n\n"
            "Create keys at kalshi.com → Account Settings → API Keys.\n"
            "Make sure the Key ID and private key file are from the same key pair."
        )

    if "signature" in combined or "unauthorized" in combined:
        return (
            "Authentication failed on the Kalshi production API.\n\n"
            "Check that your private key matches the API Key ID "
            "(re-download the key pair from kalshi.com if needed)."
        )

    if details:
        return f"{message}: {details}"
    return message
