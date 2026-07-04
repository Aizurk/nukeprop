"""Match Kalshi market team names to live score home/away labels."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Any

from app.kalshi.score_extractor import LiveScoreDisplay
from app.soccer.market_parser import TEAM_OVER_RE, _clean_team_name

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

# FIFA / common Kalshi abbreviations -> canonical token for matching.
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
}


@dataclass(frozen=True)
class ParsedMatchup:
    home_team: str | None = None
    away_team: str | None = None
    team_a: str | None = None
    team_b: str | None = None


def normalize_team_token(name: str) -> str:
    text = name.strip().lower()
    text = re.sub(r"[^\w\s]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    for suffix in (" national team", " fc", " sc"):
        if text.endswith(suffix):
            text = text[: -len(suffix)].strip()
    if text in TEAM_ALIASES:
        text = TEAM_ALIASES[text]
    words = text.split()
    if len(words) == 1 and words[0] in TEAM_ALIASES:
        text = TEAM_ALIASES[words[0]]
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


def _is_placeholder(name: str | None) -> bool:
    return _is_invalid_team_label(name)


def teams_same(team_a: str | None, team_b: str | None) -> bool:
    if not team_a or not team_b:
        return False
    return normalize_team_token(team_a) == normalize_team_token(team_b)


def _teams_are_distinct(home: str | None, away: str | None) -> bool:
    if not home or not away:
        return False
    if _is_invalid_team_label(home) or _is_invalid_team_label(away):
        return False
    return not teams_same(home, away)


def _sanitize_side_pair(
    home: str | None,
    away: str | None,
) -> tuple[str | None, str | None]:
    if _is_invalid_team_label(home):
        home = None
    if _is_invalid_team_label(away):
        away = None
    if home and away and not _teams_are_distinct(home, away):
        return home, None
    return home, away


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


def teams_match(market_team: str | None, candidate: str | None) -> bool:
    if not market_team or not candidate:
        return False
    if _is_invalid_team_label(candidate):
        return False
    needle = normalize_team_token(market_team)
    hay = normalize_team_token(candidate)
    if not needle or not hay:
        return False
    if needle == hay or needle in hay or hay in needle:
        return True
    needle_words = needle.split()
    hay_words = hay.split()
    if needle_words and hay_words and needle_words[0] == hay_words[0] and len(needle_words[0]) >= 4:
        return True
    return False


def _clean_parsed_team(raw: str) -> str | None:
    text = raw.strip()
    text = re.sub(r"\([^)]*\)", "", text).strip()
    text = re.sub(r"\s+", " ", text)
    if _is_invalid_team_label(text):
        return None
    return text if text else None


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


def parse_event_matchup(event_title: str | None) -> ParsedMatchup | None:
    if not event_title or not event_title.strip():
        return None

    for title in _event_title_candidates(event_title):
        if re.search(r"\bover\s+\d", title, re.IGNORECASE):
            continue

        at_parts = re.split(r"\s+@\s+|\s+at\s+", title, maxsplit=1, flags=re.IGNORECASE)
        if len(at_parts) == 2:
            away = _clean_parsed_team(at_parts[0])
            home = _clean_parsed_team(at_parts[1])
            if away and home:
                return ParsedMatchup(home_team=home, away_team=away, team_a=away, team_b=home)

        for sep in (r"\s+vs\.?\s+", r"\s+v\.?\s+", r"\s+-\s+", r"\s+–\s+"):
            parts = re.split(sep, title, maxsplit=1, flags=re.IGNORECASE)
            if len(parts) == 2:
                team_a = _clean_parsed_team(parts[0])
                team_b = _clean_parsed_team(parts[1])
                if team_a and team_b:
                    team_b = _clean_parsed_team(re.split(r"\s+-\s+", team_b, maxsplit=1)[0])
                if team_a and team_b:
                    return ParsedMatchup(team_a=team_a, team_b=team_b)

    return None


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


def _team_from_object(value: Any) -> str | None:
    return _coerce_team(value)


def _teams_from_dict(node: dict[str, Any]) -> tuple[str | None, str | None]:
    home = _coerce_team(
        node.get("home_name")
        or node.get("home_short_name")
        or node.get("home_abbreviation")
        or node.get("home_team")
        or _team_from_object(node.get("home"))
        or _team_from_object(node.get("home_competitor"))
    )
    away = _coerce_team(
        node.get("away_name")
        or node.get("away_short_name")
        or node.get("away_abbreviation")
        or node.get("away_team")
        or _team_from_object(node.get("away"))
        or _team_from_object(node.get("away_competitor"))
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


def _team_name_from_details_key(key: str) -> str | None:
    key_lower = key.lower()
    if SCORE_KEY_FRAGMENT_RE.search(key_lower):
        return None
    if TEAM_NAME_KEY_RE.match(key_lower):
        return key_lower.split("_", 1)[0]
    return None


def _teams_from_details(details: dict[str, Any]) -> tuple[str | None, str | None]:
    home, away = _teams_from_dict(details)
    if home and away:
        return home, away

    for key, value in details.items():
        side = _team_name_from_details_key(str(key))
        if side == "home" and not home:
            home = _coerce_team(value) or _team_from_object(value)
        elif side == "away" and not away:
            away = _coerce_team(value) or _team_from_object(value)

    return home, away


def _merge_team_label(current: str | None, candidate: str | None) -> str | None:
    if _is_invalid_team_label(candidate):
        return current
    if _is_invalid_team_label(current):
        return candidate
    return current or candidate


def extract_teams_from_payloads(payloads: list[Any] | None) -> tuple[str | None, str | None]:
    home: str | None = None
    away: str | None = None
    if not payloads:
        return home, away

    for payload in payloads:
        if not isinstance(payload, dict):
            continue

        payload_home, payload_away = _teams_from_dict(payload)
        home = _merge_team_label(home, payload_home)
        away = _merge_team_label(away, payload_away)

        details = payload.get("details")
        if isinstance(details, dict):
            detail_home, detail_away = _teams_from_details(details)
            home = _merge_team_label(home, detail_home)
            away = _merge_team_label(away, detail_away)

        live_data = payload.get("live_data")
        if isinstance(live_data, dict):
            nested = live_data.get("details")
            if isinstance(nested, dict):
                nested_home, nested_away = _teams_from_details(nested)
                home = _merge_team_label(home, nested_home)
                away = _merge_team_label(away, nested_away)

        event = payload.get("event")
        if isinstance(event, dict):
            event_home, event_away = _teams_from_dict(event)
            home = _merge_team_label(home, event_home)
            away = _merge_team_label(away, event_away)

        milestones = payload.get("milestones")
        if isinstance(milestones, list):
            for milestone in milestones:
                if isinstance(milestone, dict):
                    milestone_home, milestone_away = _teams_from_dict(milestone)
                    home = _merge_team_label(home, milestone_home)
                    away = _merge_team_label(away, milestone_away)

    return home, away


def event_title_from_payloads(payloads: list[Any] | None) -> str | None:
    if not payloads:
        return None
    for payload in payloads:
        if not isinstance(payload, dict):
            continue
        event = payload.get("event")
        if isinstance(event, dict):
            title = event.get("title")
            if isinstance(title, str) and title.strip():
                return title.strip()
        if payload.get("event_ticker") and isinstance(payload.get("title"), str):
            title = payload["title"].strip()
            if title and not re.search(r"\bover\s+\d", title, re.IGNORECASE):
                return title
        if isinstance(payload.get("market"), dict):
            market = payload["market"]
            for key in ("event_title",):
                value = market.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()
        milestones = payload.get("milestones")
        if isinstance(milestones, list):
            for milestone in milestones:
                if not isinstance(milestone, dict):
                    continue
                for key in ("title", "name", "primary_event_title", "event_title"):
                    value = milestone.get(key)
                    if isinstance(value, str) and value.strip():
                        return value.strip()
    return None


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
            add(payload.get("title"))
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
                add(market.get("subtitle"))
            for milestone in payload.get("milestones") or []:
                if isinstance(milestone, dict):
                    for key in ("title", "name", "primary_event_title", "event_title"):
                        add(milestone.get(key) if isinstance(milestone.get(key), str) else None)

    return titles


def _teams_from_market_texts(texts: list[str]) -> set[str]:
    teams: set[str] = set()
    for text in texts:
        if not text or re.search(r"\bover\s+\d", text, re.IGNORECASE) is None:
            continue
        for match in TEAM_OVER_RE.finditer(text):
            team = _clean_team_name(match.group("team"))
            if team and not _is_invalid_team_label(team):
                teams.add(team)
    return teams


def discover_matchup(
    *,
    event_title: str | None,
    market_team: str | None,
    payloads: list[Any] | None,
) -> ParsedMatchup | None:
    candidates = []
    if event_title:
        candidates.append(event_title)
    payload_title = event_title_from_payloads(payloads)
    if payload_title:
        candidates.append(payload_title)
    candidates.extend(_text_candidates_from_payloads(payloads))

    for candidate in candidates:
        parsed = parse_event_matchup(candidate)
        if parsed:
            return parsed

    market_teams = _teams_from_market_texts(candidates)
    if market_team:
        market_teams.add(market_team)
    unique = _unique_team_names(market_teams)
    if len(unique) >= 2:
        if market_team:
            opponent = next((team for team in unique if not teams_same(team, market_team)), None)
            market_label = next(
                (team for team in unique if teams_same(team, market_team)),
                market_team,
            )
            if opponent:
                return ParsedMatchup(team_a=opponent, team_b=market_label)
            return None
        return ParsedMatchup(team_a=unique[0], team_b=unique[1])

    return None


def _pick_side_assignment(
    parsed: ParsedMatchup,
    *,
    market_team: str | None,
    kalshi_home: str | None,
    kalshi_away: str | None,
) -> tuple[str | None, str | None]:
    if parsed.home_team and parsed.away_team:
        return parsed.home_team, parsed.away_team

    if not parsed.team_a or not parsed.team_b:
        return None, None

    if teams_same(parsed.team_a, parsed.team_b):
        return None, None

    options = [
        pair
        for pair in (
            (parsed.team_a, parsed.team_b),
            (parsed.team_b, parsed.team_a),
        )
        if _teams_are_distinct(pair[0], pair[1])
    ]
    if not options:
        return None, None

    if kalshi_home or kalshi_away:
        for home, away in options:
            home_ok = not kalshi_home or teams_match(home, kalshi_home)
            away_ok = not kalshi_away or teams_match(away, kalshi_away)
            if home_ok and away_ok:
                return home, away

    if market_team:
        for home, away in options:
            if teams_match(market_team, home) or teams_match(market_team, away):
                return home, away

    # Fixture titles usually list the home side first ("Switzerland vs Portugal").
    return options[0]


def resolve_team_labels(
    *,
    home_team: str | None,
    away_team: str | None,
    event_title: str | None,
    market_team: str | None = None,
    payloads: list[Any] | None = None,
) -> tuple[str | None, str | None]:
    kalshi_home = None if _is_invalid_team_label(home_team) else home_team
    kalshi_away = None if _is_invalid_team_label(away_team) else away_team

    parsed = discover_matchup(
        event_title=event_title,
        market_team=market_team,
        payloads=payloads,
    )
    if parsed:
        home, away = _pick_side_assignment(
            parsed,
            market_team=market_team,
            kalshi_home=kalshi_home,
            kalshi_away=kalshi_away,
        )
        home, away = _sanitize_side_pair(home, away)
        if home and away and (
            not market_team or teams_match(market_team, home) or teams_match(market_team, away)
        ):
            return home, away

    payload_home, payload_away = extract_teams_from_payloads(payloads)
    home = _merge_team_label(kalshi_home, payload_home)
    away = _merge_team_label(kalshi_away, payload_away)
    home, away = _sanitize_side_pair(home, away)

    if market_team and home and away:
        if teams_match(market_team, home) or teams_match(market_team, away):
            return home, away

    return home, away


def enrich_live_score_display(
    display: LiveScoreDisplay,
    *,
    event_title: str | None = None,
    market_team: str | None = None,
    payloads: list[Any] | None = None,
    locked_home_team: str | None = None,
    locked_away_team: str | None = None,
) -> LiveScoreDisplay:
    if not display.available:
        return display

    if (
        locked_home_team
        and locked_away_team
        and _teams_are_distinct(locked_home_team, locked_away_team)
    ):
        return replace(display, home_team=locked_home_team, away_team=locked_away_team)

    home, away = resolve_team_labels(
        home_team=display.home_team,
        away_team=display.away_team,
        event_title=event_title,
        market_team=market_team,
        payloads=payloads,
    )

    home, away = _sanitize_side_pair(home, away)

    if home == display.home_team and away == display.away_team:
        return display

    return replace(display, home_team=home, away_team=away)


def market_team_resolves(
    market_team: str | None,
    *,
    home_team: str | None,
    away_team: str | None,
) -> bool:
    if not market_team:
        return False
    if not _teams_are_distinct(home_team, away_team):
        return False
    return teams_match(market_team, home_team) or teams_match(market_team, away_team)


def format_score_teams(
    *,
    home_team: str | None,
    away_team: str | None,
    home_score: int | str | None,
    away_score: int | str | None,
) -> str:
    home_label = home_team if not _is_invalid_team_label(home_team) else "Home"
    away_label = away_team if not _is_invalid_team_label(away_team) else "Away"
    return f"{away_label} {away_score or 0} – {home_label} {home_score or 0}"
