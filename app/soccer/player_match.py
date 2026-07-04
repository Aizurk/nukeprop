"""Match Kalshi player names from markets to live significant_events."""

from __future__ import annotations

import re
import unicodedata


def normalize_player_token(name: str) -> str:
    text = unicodedata.normalize("NFKD", name or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.strip().lower()
    text = re.sub(r"[^\w\s'-]", " ", text)
    text = text.replace("'", "")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _name_tokens(name: str) -> list[str]:
    norm = normalize_player_token(name)
    return [token for token in norm.split() if token]


def players_match(market_player: str, event_player: str) -> bool:
    """Best-effort match between prop label and live scorer name."""
    left = normalize_player_token(market_player)
    right = normalize_player_token(event_player)
    if not left or not right:
        return False
    if left == right:
        return True
    if left in right or right in left:
        return True

    left_tokens = _name_tokens(market_player)
    right_tokens = _name_tokens(event_player)
    if not left_tokens or not right_tokens:
        return False

    if left_tokens[-1] == right_tokens[-1]:
        return True

    if len(left_tokens) >= 2 and len(right_tokens) >= 2:
        if left_tokens[0] == right_tokens[0] and left_tokens[-1] == right_tokens[-1]:
            return True

    return False
