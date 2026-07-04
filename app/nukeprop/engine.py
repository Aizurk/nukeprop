"""Minimal standalone engine for NukeProp."""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from app.autobuy.player_goal_trigger import (
    evaluate_player_prop_auto_buy_trigger,
    player_prop_condition_text,
)
from app.config import ApiCredentials, get_credentials, mask_api_key
from app.kalshi.client import KalshiApiError, KalshiClient
from app.kalshi.link_resolver import KalshiLinkResolver
from app.kalshi.match_markets import extract_match_slug, load_match_prop_markets
from app.kalshi.models import (
    ContractSide,
    DisplayOrderStatus,
    MarketInfo,
    OrderRequest,
    map_create_response_status,
    order_fill_count,
)
from app.kalshi.score_extractor import (
    LiveScoreDisplay,
    extract_score_from_kalshi_response,
    fetch_live_stats_payloads,
    find_milestone_id,
    find_milestone_id_from_milestones,
)
from app.soccer.execution import evaluate_yes_execution
from app.soccer.player_prop_parser import PlayerGoalMarket, parse_player_goal_market
from app.soccer.safety import validate_auto_buy_order
from app.soccer.significant_events import count_player_goals, extract_significant_events
from app.web.serializers import live_score_to_dict, market_to_dict

logger = logging.getLogger(__name__)

TARGET_EVENT_URL = (
    "https://kalshi.com/markets/kxwcadvance/world-cup-advance/"
    "kxwcadvance-26jul03argcpv"
)
BUY_LIMIT_CENTS = 55
MESSI_BUY_LIMIT_CENTS = 70
MAX_SPEND_DOLLARS = 55.0
POLL_INTERVAL_SEC = 0.5
MESSI_NAME_TOKEN = "messi"


@dataclass
class WatchEntry:
    market: MarketInfo
    player_prop: PlayerGoalMarket
    status: str = "waiting"
    detail: str = ""
    goal_count: int = 0
    order_id: str | None = None
    last_yes_ask_cents: int | None = None
    seen_event_fingerprints: set[str] = field(default_factory=set)
    player_events_baselined: bool = False
    last_triggered_fingerprint: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ticker": self.market.ticker,
            "player_name": self.player_prop.player_name,
            "line_label": self.player_prop.line_label,
            "status": self.status,
            "detail": self.detail,
            "goal_count": self.goal_count,
            "order_id": self.order_id,
            "last_yes_ask_cents": self.last_yes_ask_cents,
            "market": market_to_dict(self.market),
        }


class NukePropEngine:
    """Watch player props and buy YES once."""

    def __init__(self) -> None:
        self.credentials: ApiCredentials | None = get_credentials()
        self._client: KalshiClient | None = None
        self._poll_task: asyncio.Task | None = None
        self.logs: deque[dict[str, str]] = deque(maxlen=200)
        self.armed = False
        self.safe_mode = False
        self.status_message = "Ready to activate."
        self.event_url = TARGET_EVENT_URL
        self.event_title = ""
        self.match_slug: str | None = None
        self.score_milestone_id: str | None = None
        self.score_context_payloads: list[Any] = []
        self.last_live_score_display = LiveScoreDisplay(
            available=False,
            message="Activate NukeProp to start watching.",
        )
        self.watch_entries: list[WatchEntry] = []
        self.bought_market_tickers: set[str] = set()

    def _get_client(self) -> KalshiClient:
        if self._client is None:
            from app.config import kalshi_api_base_url

            if not self.credentials:
                raise KalshiApiError(401, "Load live Kalshi credentials in .env first.")
            self._client = KalshiClient(kalshi_api_base_url(), self.credentials)
        return self._client

    async def run_sync(self, fn: Any, *args: Any, **kwargs: Any) -> Any:
        return await asyncio.to_thread(fn, *args, **kwargs)

    async def start(self) -> None:
        if self._poll_task is None or self._poll_task.done():
            self._poll_task = asyncio.create_task(self._poll_loop())

    async def stop(self) -> None:
        if self._poll_task:
            self._poll_task.cancel()
            try:
                await self._poll_task
            except asyncio.CancelledError:
                pass
            self._poll_task = None
        if self._client:
            await asyncio.to_thread(self._client.close)
            self._client = None

    def credentials_public(self) -> dict[str, Any]:
        creds = self.credentials or get_credentials()
        if not creds:
            return {"loaded": False, "mask": None}
        return {
            "loaded": True,
            "mask": mask_api_key(creds.api_key_id),
            "api_key_id": creds.api_key_id,
        }

    def state_payload(self) -> dict[str, Any]:
        return {
            "credentials": self.credentials_public(),
            "event_url": self.event_url,
            "event_title": self.event_title,
            "match_slug": self.match_slug,
            "armed": self.armed,
            "safe_mode": self.safe_mode,
            "status_message": self.status_message,
            "buy_limit_cents": BUY_LIMIT_CENTS,
            "messi_buy_limit_cents": MESSI_BUY_LIMIT_CENTS,
            "max_spend_dollars": MAX_SPEND_DOLLARS,
            "score": live_score_to_dict(self.last_live_score_display),
            "watch_entries": [entry.to_dict() for entry in self.watch_entries],
            "logs": list(self.logs),
        }

    def _log(self, message: str) -> None:
        stamp = datetime.now(timezone.utc).strftime("%H:%M:%S UTC")
        self.logs.append({"timestamp": stamp, "message": message})
        logger.info("NukeProp: %s", message)

    def _reset_runtime(self) -> None:
        self.armed = False
        self.safe_mode = False
        self.status_message = "Loading markets..."
        self.match_slug = None
        self.score_milestone_id = None
        self.score_context_payloads = []
        self.last_live_score_display = LiveScoreDisplay(
            available=False,
            message="Loading live score context...",
        )
        self.watch_entries = []
        self.bought_market_tickers = set()

    def _should_watch_player_prop(self, player_prop: PlayerGoalMarket) -> bool:
        name = player_prop.player_name.strip().lower()
        if MESSI_NAME_TOKEN in name:
            return player_prop.threshold == 2
        return player_prop.threshold == 1

    def _max_price_cents_for_prop(self, player_prop: PlayerGoalMarket) -> int:
        name = player_prop.player_name.strip().lower()
        if MESSI_NAME_TOKEN in name:
            return MESSI_BUY_LIMIT_CENTS
        return BUY_LIMIT_CENTS

    def deactivate(self) -> dict[str, Any]:
        self.armed = False
        if self.safe_mode:
            self.status_message = "Deactivated. Safe mode is still ON."
        else:
            self.status_message = "Deactivated. Click Activate to watch again."
        self._log("Deactivated NukeProp watcher.")
        return self.state_payload()

    def turn_off_safe_mode(self) -> dict[str, Any]:
        self.safe_mode = False
        self.armed = False
        self.status_message = "Safe mode OFF. Click Activate to re-arm."
        self._log("Turned safe mode OFF.")
        return self.state_payload()

    async def activate(self) -> dict[str, Any]:
        self.credentials = get_credentials()
        if not self.credentials:
            raise ValueError("Load live Kalshi credentials in .env before activating NukeProp.")

        self._reset_runtime()
        client = self._get_client()
        resolver = KalshiLinkResolver(client)
        result = await self.run_sync(resolver.resolve, TARGET_EVENT_URL)
        match_slug = extract_match_slug(result.event_ticker)
        if not match_slug:
            for market in result.markets:
                match_slug = extract_match_slug(market.event_ticker)
                if match_slug:
                    break
        if not match_slug:
            raise ValueError("Could not determine the match slug from the configured Kalshi URL.")

        markets = await self.run_sync(load_match_prop_markets, client, match_slug=match_slug)
        filtered: list[WatchEntry] = []
        for market in markets:
            player_prop = parse_player_goal_market(market)
            if not player_prop or not self._should_watch_player_prop(player_prop):
                continue
            filtered.append(WatchEntry(market=market, player_prop=player_prop))

        if not filtered:
            raise ValueError(
                "No qualifying player props were found for the configured match "
                "(Messi 2+, everyone else 1+)."
            )

        filtered.sort(key=lambda entry: entry.player_prop.player_name.lower())
        self.watch_entries = filtered
        self.match_slug = match_slug
        self.event_title = (
            filtered[0].market.display_event_title()
            or result.event_title
            or result.raw_url
        )

        await self._load_score_context(filtered[0].market)
        await self._baseline_entries()
        self.armed = True
        self.status_message = (
            f"Watching {len(filtered)} player props "
            f"(Messi 2+ @ {MESSI_BUY_LIMIT_CENTS}¢, everyone else 1+ @ {BUY_LIMIT_CENTS}¢)."
        )
        self._log(
            f"Activated NukeProp for {self.event_title} with {len(filtered)} player props "
            f"(Messi 2+ @ {MESSI_BUY_LIMIT_CENTS}¢, everyone else 1+ @ {BUY_LIMIT_CENTS}¢)."
        )
        return self.state_payload()

    async def _load_score_context(self, seed_market: MarketInfo) -> None:
        def fetch() -> dict[str, Any]:
            client = self._get_client()
            market_raw = client.get_market_response(seed_market.ticker)
            event_raw = metadata_raw = milestones_raw = None
            event_ticker = seed_market.event_ticker
            if event_ticker:
                try:
                    event_raw = client.get_event(event_ticker, with_nested_markets=True)
                except KalshiApiError:
                    event_raw = None
                metadata_raw = client.get_event_metadata(event_ticker)
                milestones = client.get_milestones(related_event_ticker=event_ticker)
                if milestones:
                    milestones_raw = {"milestones": milestones}
            payloads = [p for p in (market_raw, event_raw, metadata_raw, milestones_raw) if p]
            milestone_id = find_milestone_id(payloads)
            if not milestone_id and milestones_raw:
                milestone_id = find_milestone_id_from_milestones(milestones_raw["milestones"])
            if milestone_id:
                payloads.extend(fetch_live_stats_payloads(client, milestone_id))
            display = extract_score_from_kalshi_response(*payloads)
            return {
                "payloads": payloads,
                "milestone_id": milestone_id,
                "display": display,
            }

        result = await self.run_sync(fetch)
        self.score_context_payloads = list(result.get("payloads") or [])
        self.score_milestone_id = result.get("milestone_id")
        display = result.get("display")
        if isinstance(display, LiveScoreDisplay):
            self.last_live_score_display = display

    async def _baseline_entries(self) -> None:
        events = extract_significant_events(self.score_context_payloads)
        for entry in self.watch_entries:
            trigger, _condition_met, seen, baselined = evaluate_player_prop_auto_buy_trigger(
                self.last_live_score_display,
                market=entry.market,
                player_prop=entry.player_prop,
                score_payloads=self.score_context_payloads,
                seen_event_fingerprints=entry.seen_event_fingerprints,
                player_events_baselined=entry.player_events_baselined,
                last_triggered_fingerprint=entry.last_triggered_fingerprint,
                orderbook=None,
                max_price_cents=None,
            )
            entry.seen_event_fingerprints = seen
            entry.player_events_baselined = baselined
            entry.goal_count = count_player_goals(events, entry.player_prop.player_name)
            entry.detail = player_prop_condition_text(
                entry.player_prop,
                goal_count=entry.goal_count,
            )
            if trigger.reason == "baseline":
                entry.status = "waiting"

    async def _poll_loop(self) -> None:
        while True:
            try:
                if self.armed and not self.safe_mode and self.score_milestone_id:
                    await self._poll_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.exception("NukeProp poll error: %s", exc)
                self.status_message = f"Poll error: {exc}"
                self._log(f"Poll error: {exc}")
            await asyncio.sleep(POLL_INTERVAL_SEC)

    async def _poll_once(self) -> None:
        if not self.score_milestone_id:
            return

        def fetch_live() -> list[dict[str, Any]]:
            client = self._get_client()
            return fetch_live_stats_payloads(client, self.score_milestone_id or "")

        live_payloads = await self.run_sync(fetch_live)
        if not live_payloads:
            return

        keys = {"live_data", "details", "milestone_id", "type"}
        self.score_context_payloads = [
            p
            for p in self.score_context_payloads
            if not (isinstance(p, dict) and keys & set(p.keys()))
        ]
        self.score_context_payloads.extend(live_payloads)
        self.last_live_score_display = extract_score_from_kalshi_response(*self.score_context_payloads)

        events = extract_significant_events(self.score_context_payloads)
        for entry in self.watch_entries:
            if self.safe_mode or not self.armed:
                break
            if entry.market.ticker in self.bought_market_tickers:
                continue

            trigger, _condition_met, seen, baselined = evaluate_player_prop_auto_buy_trigger(
                self.last_live_score_display,
                market=entry.market,
                player_prop=entry.player_prop,
                score_payloads=self.score_context_payloads,
                seen_event_fingerprints=entry.seen_event_fingerprints,
                player_events_baselined=entry.player_events_baselined,
                last_triggered_fingerprint=entry.last_triggered_fingerprint,
                orderbook=None,
                max_price_cents=None,
            )
            entry.seen_event_fingerprints = seen
            entry.player_events_baselined = baselined
            entry.goal_count = count_player_goals(events, entry.player_prop.player_name)

            if entry.status == "waiting":
                entry.detail = player_prop_condition_text(
                    entry.player_prop,
                    goal_count=entry.goal_count,
                )

            if trigger.should_buy:
                await self._attempt_buy(entry, trigger.snapshot, trigger.reason)

    async def _attempt_buy(
        self,
        entry: WatchEntry,
        trigger_snapshot: str | None,
        trigger_reason: str,
    ) -> None:
        max_price_cents = self._max_price_cents_for_prop(entry.player_prop)

        def fetch_market() -> tuple[MarketInfo, dict[str, Any]]:
            client = self._get_client()
            fresh_market, _raw = client.refresh_market_prices(entry.market.ticker)
            orderbook = client.get_orderbook(entry.market.ticker)
            return fresh_market, orderbook

        fresh_market, orderbook = await self.run_sync(fetch_market)
        entry.market = entry.market.apply_price_update(fresh_market)

        decision = evaluate_yes_execution(
            orderbook=orderbook,
            market=entry.market,
            max_allowed_price_cents=max_price_cents,
        )
        entry.last_yes_ask_cents = decision.yes_ask_cents
        entry.last_triggered_fingerprint = trigger_snapshot

        if not decision.should_execute:
            entry.status = "blocked"
            entry.detail = decision.message
            self.status_message = decision.message
            self._log(
                f"Blocked {entry.player_prop.player_name} at {decision.yes_ask_cents or '?'}¢: "
                f"{decision.message}"
            )
            return

        quantity = max(1, int(MAX_SPEND_DOLLARS / (max_price_cents / 100.0)))
        order = OrderRequest(
            ticker=entry.market.ticker,
            side=ContractSide.YES,
            quantity=float(quantity),
            max_price_cents=max_price_cents,
        )
        validation = validate_auto_buy_order(
            order,
            emergency_stop=False,
            max_price_cents_limit=max_price_cents,
        )
        if not validation.ok:
            entry.status = "blocked"
            entry.detail = validation.message
            self.status_message = validation.message
            self._log(f"Blocked {entry.player_prop.player_name}: {validation.message}")
            return

        try:
            client = self._get_client()
            response = await self.run_sync(
                client.create_order,
                order.ticker,
                order.side,
                order.quantity,
                order.max_price_cents,
            )
        except Exception as exc:
            entry.status = "error"
            entry.detail = str(exc)
            self.status_message = str(exc)
            self._log(f"Order failed for {entry.player_prop.player_name}: {exc}")
            return

        fill = order_fill_count(response.get("order", response))
        status = map_create_response_status(
            str(response.get("order", {}).get("fill_count_fp", fill)),
            str(response.get("order", {}).get("remaining_count_fp", "0")),
        )
        entry.order_id = str(response.get("order", {}).get("order_id", ""))
        entry.status = "submitted" if status is DisplayOrderStatus.PENDING else "bought"
        entry.detail = f"{trigger_reason} | Order {status.value} @ {max_price_cents}¢"
        self.bought_market_tickers.add(entry.market.ticker)
        self.safe_mode = True
        self.armed = False
        self.status_message = (
            "Safe mode ON after successful NukeProp buy. "
            "Turn Safe Mode Off, then click Activate to re-arm."
        )
        self._log(
            f"Submitted {entry.player_prop.player_name} YES order @ {max_price_cents}¢ "
            f"for up to ${MAX_SPEND_DOLLARS:.0f}. Safe mode ON."
        )
