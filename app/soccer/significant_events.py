"""Parse soccer goal/card events from Kalshi live_data payloads."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from app.soccer.player_match import normalize_player_token, players_match

TeamSide = Literal["home", "away"]


@dataclass(frozen=True)
class SignificantEvent:
    event_type: str
    player: str
    time: str
    side: TeamSide

    def fingerprint(self) -> str:
        player = normalize_player_token(self.player)
        time = (self.time or "").strip()
        return f"{self.side}|{self.event_type}|{player}|{time}"


def _events_from_side(raw: Any, *, side: TeamSide) -> list[SignificantEvent]:
    if not isinstance(raw, list):
        return []
    events: list[SignificantEvent] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        player = str(item.get("player") or "").strip()
        event_type = str(item.get("event_type") or "").strip().lower()
        time = str(item.get("time") or "").strip()
        if not player or not event_type:
            continue
        events.append(
            SignificantEvent(
                event_type=event_type,
                player=player,
                time=time,
                side=side,
            )
        )
    return events


def _details_from_payload(payload: Any) -> dict[str, Any] | None:
    if not isinstance(payload, dict):
        return None
    if isinstance(payload.get("details"), dict):
        return payload["details"]
    live_data = payload.get("live_data")
    if isinstance(live_data, dict) and isinstance(live_data.get("details"), dict):
        return live_data["details"]
    return None


def extract_significant_events(payloads: list[Any] | None) -> list[SignificantEvent]:
    """Collect home/away significant events from stored score payloads."""
    if not payloads:
        return []

    events: list[SignificantEvent] = []
    seen: set[str] = set()
    for payload in payloads:
        details = _details_from_payload(payload)
        if not details:
            continue
        for side, key in (("home", "home_significant_events"), ("away", "away_significant_events")):
            for event in _events_from_side(details.get(key), side=side):
                fp = event.fingerprint()
                if fp in seen:
                    continue
                seen.add(fp)
                events.append(event)
    return events


def score_change_events(events: list[SignificantEvent]) -> list[SignificantEvent]:
    return [event for event in events if event.event_type == "score_change"]


def count_player_goals(events: list[SignificantEvent], player_name: str) -> int:
    return sum(
        1
        for event in score_change_events(events)
        if players_match(player_name, event.player)
    )
