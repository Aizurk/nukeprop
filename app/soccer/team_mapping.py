"""Strict home/away team mapping for regulation-time team Over auto-buy."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from enum import Enum
from typing import Any, Literal

from app.soccer.market_parser import TEAM_OVER_RE, _clean_team_name

TeamSide = Literal["home", "away"]

PLACEHOLDER_TEAMS = frozenset({"home", "away", "—", "-", ""})
NUMERIC_LABEL_RE = re.compile(r"^\d+$")
UUID_LABEL_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    re.IGNORECASE,
)
PROP_TEAM_LABEL_RE = re.compile(r"^will\s+.+\s+score\??$", re.IGNORECASE)
TEAM_NAME_KEY_RE = re.compile(
    r"^(home|away)_(name|team|short_name|abbreviation|competitor|alias|display_name)$",
    re.IGNORECASE,
)
SCORE_KEY_FRAGMENT_RE = re.compile(
    r"(points|score|goals|total|value|count|delta)",
    re.IGNORECASE,
)

TEAM_ALIASES: dict[str, str] = {
    "sui": "switzerland",
    "por": "portugal",
    "ger": "germany",
    "fra": "france",
    "eng": "england",
    "usa": "united states",
    "mex": "mexico",
    "arg": "argentina",
    "bra": "brazil",
    "esp": "spain",
    "ita": "italy",
    "ned": "netherlands",
    "nld": "netherlands",
    "bel": "belgium",
    "cro": "croatia",
    "jpn": "japan",
    "kor": "south korea",
    "ksa": "saudi arabia",
    "alg": "algeria",
    "mar": "morocco",
}


class MappingSource(str, Enum):
    KALSHI_METADATA = "kalshi_metadata"
    EVENT_TITLE = "event_title"
    MANUAL = "manual"
    NONE = "none"

    def display_label(self) -> str:
        if self is MappingSource.KALSHI_METADATA:
            return "Kalshi metadata"
        if self is MappingSource.EVENT_TITLE:
            return "Event title fallback"
        if self is MappingSource.MANUAL:
            return "Manual"
        return "None"


class MappingConfidence(str, Enum):
    LOCKED = "locked"
    UNSAFE = "unsafe"
    PENDING = "pending"


@dataclass(frozen=True)
class TeamMappingState:
    confidence: MappingConfidence
    source: MappingSource
    home_team: str | None = None
    away_team: str | None = None
    market_team: str | None = None
    market_team_side: TeamSide | None = None
    opponent_team: str | None = None
    opponent_side: TeamSide | None = None
    block_reason: str = ""

    @property
    def is_locked(self) -> bool:
        return self.confidence is MappingConfidence.LOCKED

    @property
    def side_lock_text(self) -> str:
        if not self.is_locked or not self.market_team or not self.market_team_side:
            return "—"
        side_label = "Home" if self.market_team_side == "home" else "Away"
        return f"{self.market_team} = {side_label}"

    @property
    def auto_buy_armed(self) -> bool:
        return self.is_locked and self.market_team_side in ("home", "away")

    @property
    def display_block_reason(self) -> str:
        if self.confidence is MappingConfidence.UNSAFE:
            return self.block_reason or "Team mapping unsafe"
        if self.source is MappingSource.EVENT_TITLE:
            return (
                "Event title fallback — live auto-buy blocked until Kalshi metadata confirms side"
            )
        return ""

    def allows_live_auto_buy(self) -> bool:
        if not self.is_locked:
            return False
        if self.block_reason:
            return False
        if self.source is not MappingSource.KALSHI_METADATA and self.source is not MappingSource.MANUAL:
            return False
        return (
            self.market_team_side in ("home", "away")
            and self.opponent_side in ("home", "away")
            and _teams_are_distinct(self.home_team, self.away_team)
        )

    def allows_paper_auto_buy(self) -> bool:
        return self.is_locked and self.market_team_side in ("home", "away")


def normalize_team_token(name: str) -> str:
    text = name.strip().lower()
    text = re.sub(r"[^\w\s]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    for suffix in (" national team", " fc", " sc"):
        if text.endswith(suffix):
            text = text[: -len(suffix)].strip()
    if text in TEAM_ALIASES:
        return TEAM_ALIASES[text]
    words = text.split()
    if len(words) == 1 and words[0] in TEAM_ALIASES:
        return TEAM_ALIASES[words[0]]
    return text


def _is_invalid_team_label(name: str | None) -> bool:
    if not name:
        return True
    text = name.strip()
    if text.lower() in PLACEHOLDER_TEAMS:
        return True
    if NUMERIC_LABEL_RE.match(text):
        return True
    if UUID_LABEL_RE.match(text):
        return True
    if PROP_TEAM_LABEL_RE.match(text):
        return True
    return False


def teams_same(team_a: str | None, team_b: str | None) -> bool:
    if not team_a or not team_b:
        return False
    return normalize_team_token(team_a) == normalize_team_token(team_b)


def teams_match_strict(market_team: str | None, candidate: str | None) -> bool:
    """Safer team match: exact/alias only — no loose substring matching."""
    if not market_team or not candidate:
        return False
    if _is_invalid_team_label(candidate):
        return False
    needle = normalize_team_token(market_team)
    hay = normalize_team_token(candidate)
    if not needle or not hay:
        return False
    if needle == hay:
        return True
    if needle in TEAM_ALIASES.values() and hay in TEAM_ALIASES.values():
        return needle == hay
    needle_alias = TEAM_ALIASES.get(needle, needle)
    hay_alias = TEAM_ALIASES.get(hay, hay)
    if needle_alias == hay_alias:
        return True
    needle_tokens = set(needle.split())
    hay_tokens = set(hay.split())
    if needle_tokens and needle_tokens == hay_tokens:
        return True
    if needle in hay or hay in needle:
        return False
    if len(needle_tokens) == 1 and len(hay_tokens) == 1:
        token = next(iter(needle_tokens))
        if len(token) >= 4 and token in hay_tokens:
            return True
    return False


def _teams_are_distinct(home: str | None, away: str | None) -> bool:
    if not home or not away:
        return False
    if _is_invalid_team_label(home) or _is_invalid_team_label(away):
        return False
    return not teams_same(home, away)


def _coerce_team(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str) and value.strip():
        text = value.strip()
        if _is_invalid_team_label(text):
            return None
        return text
    if isinstance(value, (int, float)):
        return None
    if isinstance(value, dict):
        for key in ("name", "alias", "abbreviation", "short_name", "label", "display_name"):
            text = _coerce_team(value.get(key))
            if text:
                return text
    return None


def _teams_from_dict(node: dict[str, Any]) -> tuple[str | None, str | None]:
    home = _coerce_team(
        node.get("home_name")
        or node.get("home_short_name")
        or node.get("home_abbreviation")
        or node.get("home_team")
        or _coerce_team(node.get("home"))
        or _coerce_team(node.get("home_competitor"))
    )
    away = _coerce_team(
        node.get("away_name")
        or node.get("away_short_name")
        or node.get("away_abbreviation")
        or node.get("away_team")
        or _coerce_team(node.get("away"))
        or _coerce_team(node.get("away_competitor"))
    )

    competitors = node.get("competitors") or node.get("participants") or node.get("teams")
    if isinstance(competitors, list):
        for entry in competitors:
            if not isinstance(entry, dict):
                continue
            side = str(entry.get("side") or entry.get("qualifier") or entry.get("home_away") or "").lower()
            name = _coerce_team(entry)
            if not name:
                continue
            if side in {"home", "h"}:
                home = home or name
            elif side in {"away", "a"}:
                away = away or name

    return home, away


def _teams_from_details(details: dict[str, Any]) -> tuple[str | None, str | None]:
    home, away = _teams_from_dict(details)
    if home and away:
        return home, away
    for key, value in details.items():
        key_lower = str(key).lower()
        if SCORE_KEY_FRAGMENT_RE.search(key_lower):
            continue
        if not TEAM_NAME_KEY_RE.match(key_lower):
            continue
        side = key_lower.split("_", 1)[0]
        if side == "home" and not home:
            home = _coerce_team(value) or _coerce_team(value if isinstance(value, dict) else None)
        elif side == "away" and not away:
            away = _coerce_team(value) or _coerce_team(value if isinstance(value, dict) else None)
    return home, away


def extract_kalshi_metadata_teams(payloads: list[Any] | None) -> tuple[str | None, str | None]:
    home: str | None = None
    away: str | None = None
    if not payloads:
        return home, away

    for payload in payloads:
        if not isinstance(payload, dict):
            continue
        for node in (
            payload,
            payload.get("event") if isinstance(payload.get("event"), dict) else None,
            payload.get("live_data") if isinstance(payload.get("live_data"), dict) else None,
        ):
            if not isinstance(node, dict):
                continue
            node_home, node_away = _teams_from_dict(node)
            home = home or node_home
            away = away or node_away
            details = node.get("details")
            if isinstance(details, dict):
                detail_home, detail_away = _teams_from_details(details)
                home = home or detail_home
                away = away or detail_away

        milestones = payload.get("milestones")
        if isinstance(milestones, list):
            for milestone in milestones:
                if isinstance(milestone, dict):
                    mh, ma = _teams_from_dict(milestone)
                    home = home or mh
                    away = away or ma

    if _teams_are_distinct(home, away):
        return home, away
    return None, None


def _strip_event_prefix(title: str) -> str:
    if ":" in title:
        prefix, _, rest = title.partition(":")
        if len(prefix) <= 40 and rest.strip():
            return rest.strip()
    return title.strip()


def _event_title_candidates(event_title: str | None) -> list[str]:
    if not event_title or not event_title.strip():
        return []
    full = event_title.strip()
    candidates = [full]
    if ":" in full:
        prefix, _, rest = full.partition(":")
        prefix = prefix.strip()
        rest = rest.strip()
        if prefix and rest and len(prefix) <= 60:
            candidates.insert(0, prefix)
    return candidates


def _parse_matchup_from_title(title: str) -> tuple[str | None, str | None]:
    if re.search(r"\bover\s+\d", title, re.IGNORECASE):
        return None, None

    at_parts = re.split(r"\s+@\s+|\s+at\s+", title, maxsplit=1, flags=re.IGNORECASE)
    if len(at_parts) == 2:
        away = _clean_team_name(at_parts[0].strip())
        home = _clean_team_name(at_parts[1].strip())
        if _teams_are_distinct(home, away):
            return home, away

    for sep in (r"\s+vs\.?\s+", r"\s+v\.?\s+", r"\s+-\s+", r"\s+–\s+"):
        parts = re.split(sep, title, maxsplit=1, flags=re.IGNORECASE)
        if len(parts) != 2:
            continue
        team_a = _clean_team_name(parts[0].strip())
        team_b = _clean_team_name(re.split(r"\s+-\s+", parts[1].strip(), maxsplit=1)[0])
        if _teams_are_distinct(team_a, team_b):
            return team_a, team_b
    return None, None


def parse_event_matchup_teams(event_title: str | None) -> tuple[str | None, str | None]:
    for title in _event_title_candidates(event_title):
        home, away = _parse_matchup_from_title(title)
        if home and away:
            return home, away
    return None, None


def _teams_from_market_texts(texts: list[str]) -> set[str]:
    teams: set[str] = set()
    for text in texts:
        if not text or not re.search(r"\bover\s+\d", text, re.IGNORECASE):
            continue
        for match in TEAM_OVER_RE.finditer(text):
            team = _clean_team_name(match.group("team"))
            if team and not _is_invalid_team_label(team):
                teams.add(team)
    return teams


def _unique_team_names(teams: set[str]) -> list[str]:
    by_norm: dict[str, str] = {}
    for team in teams:
        if _is_invalid_team_label(team):
            continue
        norm = normalize_team_token(team)
        if not norm:
            continue
        existing = by_norm.get(norm)
        if existing is None or len(team) > len(existing):
            by_norm[norm] = team
    return list(by_norm.values())


def _text_candidates_from_payloads(payloads: list[Any] | None) -> list[str]:
    titles: list[str] = []
    seen: set[str] = set()

    def add(text: str | None) -> None:
        if not text:
            return
        cleaned = text.strip()
        if not cleaned or cleaned in seen:
            return
        seen.add(cleaned)
        titles.append(cleaned)

    if payloads:
        for payload in payloads:
            if not isinstance(payload, dict):
                continue
            event = payload.get("event")
            if isinstance(event, dict):
                add(event.get("title"))
                for market in event.get("markets") or []:
                    if isinstance(market, dict):
                        add(market.get("title"))
                        add(market.get("yes_sub_title"))
            market = payload.get("market")
            if isinstance(market, dict):
                add(market.get("event_title"))
                add(market.get("title"))
                add(market.get("yes_sub_title"))

    return titles


def _resolve_sides_for_teams(
    *,
    home_team: str,
    away_team: str,
    market_team: str,
) -> tuple[TeamSide | None, TeamSide | None, str | None, str | None]:
    home_matches = teams_match_strict(market_team, home_team)
    away_matches = teams_match_strict(market_team, away_team)
    if home_matches and away_matches:
        return None, None, None, None
    if home_matches:
        return "home", "away", market_team, away_team
    if away_matches:
        return "away", "home", market_team, home_team
    return None, None, None, None


def _build_locked_state(
    *,
    source: MappingSource,
    home_team: str,
    away_team: str,
    market_team: str,
    market_team_side: TeamSide,
    opponent_team: str,
    opponent_side: TeamSide,
    block_reason: str = "",
) -> TeamMappingState:
    confidence = MappingConfidence.LOCKED if not block_reason else MappingConfidence.UNSAFE
    if block_reason:
        confidence = MappingConfidence.UNSAFE
    return TeamMappingState(
        confidence=confidence,
        source=source,
        home_team=home_team,
        away_team=away_team,
        market_team=market_team,
        market_team_side=market_team_side,
        opponent_team=opponent_team,
        opponent_side=opponent_side,
        block_reason=block_reason,
    )


def resolve_team_mapping(
    *,
    market_team: str | None,
    event_title: str | None,
    payloads: list[Any] | None,
    locked: TeamMappingState | None = None,
) -> TeamMappingState:
    if not market_team:
        return TeamMappingState(
            confidence=MappingConfidence.UNSAFE,
            source=MappingSource.NONE,
            block_reason="No market team parsed",
        )

    meta_home, meta_away = extract_kalshi_metadata_teams(payloads)
    if meta_home and meta_away:
        market_side, opponent_side, mt, opp = _resolve_sides_for_teams(
            home_team=meta_home,
            away_team=meta_away,
            market_team=market_team,
        )
        if market_side and opponent_side and mt and opp:
            return _build_locked_state(
                source=MappingSource.KALSHI_METADATA,
                home_team=meta_home,
                away_team=meta_away,
                market_team=mt,
                market_team_side=market_side,
                opponent_team=opp,
                opponent_side=opponent_side,
            )
        return TeamMappingState(
            confidence=MappingConfidence.UNSAFE,
            source=MappingSource.KALSHI_METADATA,
            home_team=meta_home,
            away_team=meta_away,
            market_team=market_team,
            block_reason="Team mapping unsafe",
        )

    if (
        locked
        and locked.is_locked
        and locked.market_team
        and teams_match_strict(market_team, locked.market_team)
        and locked.market_team_side
        and _teams_are_distinct(locked.home_team, locked.away_team)
    ):
        return locked

    title_home, title_away = parse_event_matchup_teams(event_title)
    if not title_home or not title_away:
        candidates = _text_candidates_from_payloads(payloads)
        teams = _unique_team_names(_teams_from_market_texts(candidates))
        if market_team:
            teams = _unique_team_names(set(teams) | {market_team})
        if len(teams) >= 2:
            opponent = next((team for team in teams if not teams_match_strict(team, market_team)), None)
            market_label = next(
                (team for team in teams if teams_match_strict(team, market_team)),
                market_team,
            )
            if opponent and market_label:
                title_home, title_away = market_label, opponent

    if title_home and title_away and _teams_are_distinct(title_home, title_away):
        market_side, opponent_side, mt, opp = _resolve_sides_for_teams(
            home_team=title_home,
            away_team=title_away,
            market_team=market_team,
        )
        if market_side and opponent_side and mt and opp:
            return _build_locked_state(
                source=MappingSource.EVENT_TITLE,
                home_team=title_home,
                away_team=title_away,
                market_team=mt,
                market_team_side=market_side,
                opponent_team=opp,
                opponent_side=opponent_side,
            )

    return TeamMappingState(
        confidence=MappingConfidence.UNSAFE,
        source=MappingSource.NONE,
        market_team=market_team,
        block_reason="Team mapping unsafe",
    )


def apply_mapping_to_display_teams(
    mapping: TeamMappingState,
    *,
    raw_home: str | None,
    raw_away: str | None,
) -> tuple[str | None, str | None]:
    if mapping.is_locked:
        if (
            mapping.market_team
            and mapping.opponent_team
            and _teams_are_distinct(mapping.market_team, mapping.opponent_team)
            and mapping.market_team_side in ("home", "away")
        ):
            if mapping.market_team_side == "home":
                return mapping.market_team, mapping.opponent_team
            return mapping.opponent_team, mapping.market_team
        if (
            mapping.home_team
            and mapping.away_team
            and _teams_are_distinct(mapping.home_team, mapping.away_team)
            and not _is_invalid_team_label(mapping.home_team)
            and not _is_invalid_team_label(mapping.away_team)
        ):
            return mapping.home_team, mapping.away_team
    home = None if _is_invalid_team_label(raw_home) else raw_home
    away = None if _is_invalid_team_label(raw_away) else raw_away
    if home and away and teams_same(home, away):
        return home, None
    return home, away


def side_goal_count(state: Any, side: TeamSide) -> int:
    if side == "home":
        return state.home_score
    return state.away_score


def market_team_goals(state: Any, mapping: TeamMappingState) -> tuple[int | None, str | None]:
    if not mapping.market_team_side:
        return None, "ambiguous_team_mapping"
    if mapping.home_team and mapping.away_team and teams_match_strict(mapping.market_team, mapping.home_team):
        if teams_match_strict(mapping.market_team, mapping.away_team):
            return None, "ambiguous_team_mapping"
    side = mapping.market_team_side
    return side_goal_count(state, side), None


def assign_mapping_side_manually(
    mapping: TeamMappingState,
    *,
    market_team_side: TeamSide,
) -> TeamMappingState:
    """User picked which live score row (home/away) is the market team."""
    if not mapping.market_team or not mapping.home_team or not mapping.away_team:
        return mapping
    if not _teams_are_distinct(mapping.home_team, mapping.away_team):
        return mapping

    opponent_side: TeamSide = "away" if market_team_side == "home" else "home"
    if teams_match_strict(mapping.market_team, mapping.home_team):
        opponent_team = mapping.away_team
    elif teams_match_strict(mapping.market_team, mapping.away_team):
        opponent_team = mapping.home_team
    else:
        opponent_team = mapping.away_team if opponent_side == "away" else mapping.home_team

    return replace(
        mapping,
        confidence=MappingConfidence.LOCKED,
        source=MappingSource.MANUAL,
        market_team=mapping.market_team,
        market_team_side=market_team_side,
        opponent_team=opponent_team,
        opponent_side=opponent_side,
        block_reason="",
    )


def confirm_mapping_side_manually(mapping: TeamMappingState) -> TeamMappingState:
    """Legacy confirm — keeps the currently guessed side."""
    if not mapping.market_team_side:
        return mapping
    return assign_mapping_side_manually(mapping, market_team_side=mapping.market_team_side)
