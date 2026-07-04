"""Extract live score / game-state fields from Kalshi API payloads."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger(__name__)

SCORE_KEY_RE = re.compile(
    r"(score|period|quarter|half|inning|clock|game_clock|live_status|event_status|"
    r"home_team|away_team|team_name|team_score|game_score|milestone|competition|"
    r"settlement|metadata|subtitle|rules|points|goals)",
    re.IGNORECASE,
)

NUMERIC_SCORE_RE = re.compile(r"^\d+$")

LIVE_DATA_SCORE_KEYS = (
    ("home_points", "away_points"),
    ("home_score", "away_score"),
    ("home_goals", "away_goals"),
)


@dataclass
class ScoreFieldHit:
    path: str
    key: str
    value: Any


@dataclass
class LiveScoreDisplay:
    """Normalized score card for the UI."""

    available: bool
    home_team: str | None = None
    away_team: str | None = None
    home_score: str | None = None
    away_score: str | None = None
    total_goals: int | None = None
    match_status: str | None = None
    clock_minute: str | None = None
    source_timestamp: str | None = None
    last_update_received_at: datetime | None = None
    period: str | None = None
    game_clock: str | None = None
    updated_at: str | None = None
    message: str = ""
    debug_hits: list[ScoreFieldHit] = field(default_factory=list)


def _safe_log_value(value: Any) -> Any:
    if isinstance(value, (str, int, float, bool)) or value is None:
        text = str(value)
        if len(text) > 200:
            return text[:200] + "…"
        return value
    if isinstance(value, dict):
        return {str(k): _safe_log_value(v) for k, v in list(value.items())[:12]}
    if isinstance(value, list):
        return [_safe_log_value(v) for v in value[:8]]
    return type(value).__name__


def find_score_like_fields(obj: Any, *, path: str = "") -> list[ScoreFieldHit]:
    """Recursively collect keys that may relate to live score or game state."""
    hits: list[ScoreFieldHit] = []

    def walk(node: Any, current_path: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                key_str = str(key)
                next_path = f"{current_path}.{key_str}" if current_path else key_str
                if SCORE_KEY_RE.search(key_str):
                    hits.append(ScoreFieldHit(path=next_path, key=key_str, value=value))
                walk(value, next_path)
        elif isinstance(node, list):
            for index, item in enumerate(node):
                walk(item, f"{current_path}[{index}]")

    walk(obj, path)
    return hits


def _first_value(hits: list[ScoreFieldHit], *key_names: str) -> Any:
    targets = {name.lower() for name in key_names}
    for hit in hits:
        if hit.key.lower() in targets:
            return hit.value
    for hit in hits:
        for target in targets:
            if target in hit.key.lower():
                return hit.value
    return None


def _coerce_score(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return str(int(value))
    if isinstance(value, str) and NUMERIC_SCORE_RE.match(value.strip()):
        return value.strip()
    if isinstance(value, dict):
        for sub_key in ("score", "value", "total", "points", "goals"):
            if sub_key in value:
                return _coerce_score(value[sub_key])
    return None


def _coerce_text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str) and value.strip():
        return value.strip()
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, dict):
        for sub_key in ("name", "alias", "abbreviation", "short_name", "label"):
            text = _coerce_text(value.get(sub_key))
            if text:
                return text
    return None


def _hits_from_mapping(mapping: dict[str, Any], *, prefix: str) -> list[ScoreFieldHit]:
    return [
        ScoreFieldHit(path=f"{prefix}.{key}", key=key, value=value)
        for key, value in mapping.items()
        if value is not None
    ]


def parse_live_data_entry(live_data: dict[str, Any]) -> dict[str, Any]:
    """
    Parse Kalshi LiveData ({type, details, milestone_id}).

    Scores typically live in details.home_points / details.away_points.
    """
    if not isinstance(live_data, dict):
        return {}

    details = live_data.get("details")
    if not isinstance(details, dict):
        return {}

    out: dict[str, Any] = {"milestone_id": live_data.get("milestone_id"), "type": live_data.get("type")}

    for home_key, away_key in LIVE_DATA_SCORE_KEYS:
        if home_key in details or away_key in details:
            out["home_score"] = details.get(home_key)
            out["away_score"] = details.get(away_key)
            break

    out["home_team"] = (
        details.get("home_name")
        or details.get("home_short_name")
        or details.get("home_abbreviation")
    )
    out["away_team"] = (
        details.get("away_name")
        or details.get("away_short_name")
        or details.get("away_abbreviation")
    )

    from app.soccer.team_match import extract_teams_from_payloads, _is_invalid_team_label

    payload_home, payload_away = extract_teams_from_payloads([{"details": details}])
    if not _is_invalid_team_label(payload_home):
        out["home_team"] = out.get("home_team") or payload_home
    if not _is_invalid_team_label(payload_away):
        out["away_team"] = out.get("away_team") or payload_away

    status = details.get("status")
    if isinstance(status, str) and status.strip():
        status_norm = status.strip().lower()
        if status_norm in ("finished", "final", "complete", "completed"):
            out["match_status"] = "REG_TIME_FINAL"
        elif status_norm == "live":
            out["match_status"] = "LIVE"
        else:
            out["match_status"] = status.strip().upper()
    out["clock_minute"] = details.get("widgetLiveText") or details.get("tileLiveText")
    out["source_timestamp"] = live_data.get("updated_at") or details.get("updated_at")

    return out


def parse_live_data_response(payload: dict[str, Any]) -> dict[str, Any]:
    """Parse GET /live_data/milestone/{id} response."""
    if not isinstance(payload, dict):
        return {}

    if isinstance(payload.get("live_data"), dict):
        return parse_live_data_entry(payload["live_data"])

    if "details" in payload and "milestone_id" in payload:
        return parse_live_data_entry(payload)

    return {}


def find_milestone_id_from_milestones(milestones: list[Any]) -> str | None:
    """Pick the first milestone id from a /milestones list response."""
    for milestone in milestones:
        if not isinstance(milestone, dict):
            continue
        mid = milestone.get("id") or milestone.get("milestone_id")
        if mid:
            return str(mid)
    return None


def find_milestone_id(payloads: list[Any]) -> str | None:
    """Return a milestone id if Kalshi exposes one in nested payloads."""
    for payload in payloads:
        if not isinstance(payload, dict):
            continue

        if payload.get("milestone_id"):
            return str(payload["milestone_id"])

        live_data = payload.get("live_data")
        if isinstance(live_data, dict) and live_data.get("milestone_id"):
            return str(live_data["milestone_id"])

        live_datas = payload.get("live_datas")
        if isinstance(live_datas, list):
            for entry in live_datas:
                if isinstance(entry, dict) and entry.get("milestone_id"):
                    return str(entry["milestone_id"])

        milestones = payload.get("milestones")
        if isinstance(milestones, list):
            mid = find_milestone_id_from_milestones(milestones)
            if mid:
                return mid

        for hit in find_score_like_fields(payload):
            if hit.key.lower() == "milestone_id" and hit.value:
                return str(hit.value)
            if hit.key.lower() == "milestone" and isinstance(hit.value, dict):
                mid = hit.value.get("id") or hit.value.get("milestone_id")
                if mid:
                    return str(mid)
            if hit.key.lower() == "id" and "milestone" in hit.path.lower() and hit.value:
                return str(hit.value)

    return None


def _structured_hits_from_payloads(payloads: list[Any]) -> list[ScoreFieldHit]:
    """Parse Kalshi live_data payloads for score fields only."""
    hits: list[ScoreFieldHit] = []

    for payload in payloads:
        if not isinstance(payload, dict):
            continue

        live_parsed = parse_live_data_response(payload)
        if live_parsed:
            hits.extend(_hits_from_mapping(live_parsed, prefix="live_data"))

    return hits


def normalize_score_data(raw_fields: list[ScoreFieldHit], payloads: list[Any]) -> LiveScoreDisplay:
    """Build UI-ready score object from discovered fields (no price inference)."""
    structured_hits = _structured_hits_from_payloads(payloads)
    merged_hits = structured_hits + [
        hit for hit in raw_fields if hit.path not in {s.path for s in structured_hits}
    ]

    home_score = _coerce_score(_first_value(merged_hits, "home_score", "home_points", "team_home_score"))
    away_score = _coerce_score(_first_value(merged_hits, "away_score", "away_points", "team_away_score"))

    if home_score is None or away_score is None:
        for hit in merged_hits:
            key_lower = hit.key.lower()
            if "score" not in key_lower and "points" not in key_lower and "goals" not in key_lower:
                continue
            if "home" in key_lower and home_score is None:
                home_score = _coerce_score(hit.value)
            elif "away" in key_lower and away_score is None:
                away_score = _coerce_score(hit.value)

    home_team = _coerce_text(
        _first_value(
            merged_hits,
            "home_team",
            "team_home",
            "home_name",
            "home_short_name",
            "home_abbreviation",
        )
    )
    away_team = _coerce_text(
        _first_value(
            merged_hits,
            "away_team",
            "team_away",
            "away_name",
            "away_short_name",
            "away_abbreviation",
        )
    )

    from app.soccer.team_match import _is_invalid_team_label

    if _is_invalid_team_label(home_team):
        home_team = None
    if _is_invalid_team_label(away_team):
        away_team = None

    has_score = home_score is not None and away_score is not None
    if has_score:
        now = datetime.now(timezone.utc)
        try:
            total = int(home_score) + int(away_score)
        except ValueError:
            total = None
        match_status = _coerce_text(_first_value(merged_hits, "match_status", "status", "live_status"))
        clock = _coerce_text(_first_value(merged_hits, "clock_minute", "widgetlivetext"))
        source_ts = _coerce_text(_first_value(merged_hits, "source_timestamp", "updated_at"))
        return LiveScoreDisplay(
            available=True,
            home_team=home_team,
            away_team=away_team,
            home_score=home_score,
            away_score=away_score,
            total_goals=total,
            match_status=match_status,
            clock_minute=clock,
            source_timestamp=source_ts,
            last_update_received_at=now,
            updated_at=now.strftime("%H:%M:%S UTC"),
            debug_hits=merged_hits,
        )

    if merged_hits:
        return LiveScoreDisplay(
            available=False,
            message="Kalshi returned game metadata but no numeric live score fields.",
            debug_hits=merged_hits,
        )

    return LiveScoreDisplay(
        available=False,
        message="Live score is not exposed by Kalshi for this market.",
        debug_hits=merged_hits,
    )


def extract_score_from_kalshi_response(*responses: Any) -> LiveScoreDisplay:
    """
    Scan one or more Kalshi REST/WS payloads for score-like fields.

    Pass market dict, event dict, metadata dict, live_data dict, or WebSocket messages.
    """
    payloads = [r for r in responses if r is not None]
    hits: list[ScoreFieldHit] = []
    for payload in payloads:
        hits.extend(find_score_like_fields(payload))

    display = normalize_score_data(hits, payloads)

    if display.debug_hits:
        safe_hits = [
            {"path": hit.path, "key": hit.key, "value": _safe_log_value(hit.value)}
            for hit in display.debug_hits[:40]
        ]
        logger.debug("Kalshi score-like fields (%d): %s", len(display.debug_hits), safe_hits)
    else:
        logger.debug("Kalshi score scan: no score-like fields in %d payload(s)", len(payloads))

    return display


def extract_score_from_websocket_message(message: dict[str, Any]) -> LiveScoreDisplay:
    """Hook for future WebSocket integration — same rules as REST."""
    return extract_score_from_kalshi_response(message)


def fetch_live_score_payload(client: Any, milestone_id: str) -> dict[str, Any]:
    """Single GET /live_data/milestone/{id} for scores — no batch or game_stats."""
    live_data = client.get_live_data(milestone_id)
    if live_data:
        logger.debug("Kalshi live_data milestone=%s keys=%s", milestone_id, list(live_data.keys()))
    return live_data


def fetch_live_stats_payloads(client: Any, milestone_id: str) -> list[dict[str, Any]]:
    """Backward-compatible wrapper returning 0–1 live_data payload."""
    payload = fetch_live_score_payload(client, milestone_id)
    return [payload] if payload else []
