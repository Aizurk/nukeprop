"""Official Kalshi Trade API v2 HTTP client."""

from __future__ import annotations

import time
import uuid
from typing import Any

import httpx

from app.config import ApiCredentials, CREDENTIALS_REQUIRED_MESSAGE, require_credentials, sanitize_error_message
from app.constants import MAX_TRADE_DOLLARS
from app.kalshi.auth import load_private_key, sign_request, signing_path
from app.kalshi.errors import friendly_auth_error, parse_kalshi_error_payload
from app.kalshi.models import ContractSide, MarketInfo, TakeProfitSellType
from app.safety.validator import estimate_order_cost


class KalshiApiError(Exception):
    """Raised when the Kalshi API returns an error response."""

    def __init__(self, status_code: int, message: str, details: str = ""):
        self.status_code = status_code
        self.message = message
        self.details = details
        super().__init__(f"Kalshi API {status_code}: {message}" + (f" ({details})" if details else ""))


class KalshiClient:
    """Authenticated client for the official Kalshi Trade API."""

    def __init__(self, base_url: str, credentials: ApiCredentials | None = None):
        self.base_url = base_url.rstrip("/")
        self.credentials = credentials
        self._private_key = None
        if credentials:
            self._private_key = load_private_key(credentials.private_key_pem)
        self._http = httpx.Client(base_url=self.base_url, timeout=30.0)

    def close(self) -> None:
        self._http.close()

    def _ensure_credentials(self) -> ApiCredentials:
        return require_credentials(self.credentials)

    def _auth_headers(self, method: str, path: str) -> dict[str, str]:
        creds = self._ensure_credentials()
        if not self._private_key:
            raise KalshiApiError(401, CREDENTIALS_REQUIRED_MESSAGE)

        timestamp = str(int(time.time() * 1000))
        sign_path = signing_path(self.base_url, path)
        signature = sign_request(self._private_key, timestamp, method, sign_path)
        return {
            "KALSHI-ACCESS-KEY": creds.api_key_id,
            "KALSHI-ACCESS-TIMESTAMP": timestamp,
            "KALSHI-ACCESS-SIGNATURE": signature,
        }

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """All Kalshi requests require authenticated credentials."""
        self._ensure_credentials()
        headers = self._auth_headers(method, path)
        if json_body is not None:
            headers["Content-Type"] = "application/json"

        response = self._http.request(method, path, params=params, json=json_body, headers=headers)

        if response.status_code >= 400:
            try:
                payload = response.json()
                message, details = parse_kalshi_error_payload(payload)
                if message == "Unknown error" and response.text:
                    message = response.text
            except Exception:
                message = response.text or "Unknown error"
                details = ""
            safe_message = sanitize_error_message(message, self.credentials)
            safe_details = sanitize_error_message(details, self.credentials)
            raise KalshiApiError(response.status_code, safe_message, safe_details)

        if response.status_code == 204 or not response.content:
            return {}
        return response.json()

    def _with_event_title(self, market: MarketInfo, event_title: str | None) -> MarketInfo:
        if not event_title or market.event_title:
            return market
        return market.with_event(event_title=event_title)

    def get_market(self, ticker: str) -> MarketInfo:
        data = self._request("GET", f"/markets/{ticker.upper()}")
        market = MarketInfo.from_api(data["market"])
        if market.event_ticker:
            try:
                event = self.get_event(market.event_ticker, with_nested_markets=False)
                market = self._with_event_title(market, event.get("title"))
            except KalshiApiError:
                pass
        return market

    def refresh_market_prices(self, ticker: str) -> tuple[MarketInfo, dict[str, Any]]:
        """Fetch current prices/volume and return raw market JSON for score scans."""
        data = self._request("GET", f"/markets/{ticker.upper()}")
        return MarketInfo.from_api(data["market"]), data

    def get_market_response(self, ticker: str) -> dict[str, Any]:
        return self._request("GET", f"/markets/{ticker.upper()}")

    def get_event_metadata(self, event_ticker: str) -> dict[str, Any]:
        try:
            return self._request("GET", f"/events/{event_ticker.upper()}/metadata")
        except KalshiApiError:
            return {}

    def get_live_data(self, milestone_id: str) -> dict[str, Any]:
        """GET /live_data/milestone/{milestone_id} — score fields in details."""
        try:
            return self._request("GET", f"/live_data/milestone/{milestone_id}")
        except KalshiApiError:
            return {}

    def get_orderbook(self, ticker: str, *, depth: int = 5) -> dict[str, Any]:
        try:
            return self._request(
                "GET",
                f"/markets/{ticker.upper()}/orderbook",
                params={"depth": depth},
            )
        except KalshiApiError:
            return {}

    def get_milestones(
        self,
        *,
        related_event_ticker: str | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """Resolve milestone ids tied to an event ticker."""
        params: dict[str, Any] = {"limit": limit}
        if related_event_ticker:
            params["related_event_ticker"] = related_event_ticker.upper()
        try:
            data = self._request("GET", "/milestones", params=params)
        except KalshiApiError:
            return []
        return data.get("milestones") or []

    def get_event(self, event_ticker: str, *, with_nested_markets: bool = True) -> dict[str, Any]:
        params = {"with_nested_markets": "true" if with_nested_markets else "false"}
        data = self._request("GET", f"/events/{event_ticker.upper()}", params=params)
        return data.get("event", data)

    def get_event_with_markets(self, event_ticker: str) -> tuple[dict[str, Any], list[MarketInfo]]:
        data = self._request(
            "GET",
            f"/events/{event_ticker.upper()}",
            params={"with_nested_markets": "true"},
        )
        event = data.get("event", {})
        event_title = event.get("title")
        event_ticker_val = event.get("event_ticker") or event_ticker.upper()
        raw_markets = event.get("markets") or data.get("markets") or []
        if not raw_markets:
            listed, _ = self.list_markets(event_ticker=event_ticker.upper(), status="", limit=1000)
            return event, [
                m.with_event(event_ticker=event_ticker_val, event_title=event_title) for m in listed
            ]
        markets = []
        for raw in raw_markets:
            m = MarketInfo.from_api(raw)
            markets.append(
                m.with_event(event_ticker=m.event_ticker or event_ticker_val, event_title=event_title)
            )
        return event, markets

    def list_markets(
        self,
        *,
        status: str = "open",
        limit: int = 100,
        cursor: str | None = None,
        tickers: str | None = None,
        event_ticker: str | None = None,
        series_ticker: str | None = None,
    ) -> tuple[list[MarketInfo], str | None]:
        params: dict[str, Any] = {"limit": limit}
        if status:
            params["status"] = status
        if cursor:
            params["cursor"] = cursor
        if tickers:
            params["tickers"] = tickers
        if event_ticker:
            params["event_ticker"] = event_ticker
        if series_ticker:
            params["series_ticker"] = series_ticker

        data = self._request("GET", "/markets", params=params)
        markets = [MarketInfo.from_api(m) for m in data.get("markets", [])]
        return markets, data.get("cursor") or None

    def list_markets_for_series(self, series_ticker: str, *, status: str = "open") -> list[MarketInfo]:
        all_markets: list[MarketInfo] = []
        cursor: str | None = None
        pages = 0
        while pages < 10:
            params: dict[str, Any] = {"limit": 200, "series_ticker": series_ticker.upper()}
            if status:
                params["status"] = status
            if cursor:
                params["cursor"] = cursor
            data = self._request("GET", "/markets", params=params)
            all_markets.extend(MarketInfo.from_api(m) for m in data.get("markets", []))
            cursor = data.get("cursor") or None
            if not cursor:
                break
            pages += 1
        return all_markets

    def search_markets(self, query: str, max_results: int = 50) -> list[MarketInfo]:
        query = query.strip()
        if not query:
            return []

        if query.upper() == query and ("-" in query or len(query) >= 4):
            try:
                return [self.get_market(query.upper())]
            except KalshiApiError as exc:
                if exc.status_code != 404:
                    raise

        needle = query.lower()
        results: list[MarketInfo] = []
        cursor: str | None = None
        pages = 0

        while len(results) < max_results and pages < 5:
            markets, cursor = self.list_markets(status="open", limit=100, cursor=cursor)
            for market in markets:
                haystack = " ".join(
                    filter(None, [market.ticker, market.title, market.subtitle])
                ).lower()
                if needle in haystack:
                    results.append(market)
                    if len(results) >= max_results:
                        break
            if not cursor:
                break
            pages += 1

        return results

    def get_balance(self) -> dict[str, Any]:
        return self._request("GET", "/portfolio/balance")

    def get_orders(self, *, limit: int = 50, ticker: str | None = None) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"limit": limit}
        if ticker:
            params["ticker"] = ticker
        data = self._request("GET", "/portfolio/orders", params=params)
        return data.get("orders", [])

    def get_order(self, order_id: str) -> dict[str, Any]:
        data = self._request("GET", f"/portfolio/orders/{order_id}")
        return data.get("order", data)

    def get_positions(self, *, ticker: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"limit": limit}
        if ticker:
            params["ticker"] = ticker.upper()
        data = self._request("GET", "/portfolio/positions", params=params)
        return data.get("market_positions") or data.get("positions") or []

    def position_contract_count(self, ticker: str, side: ContractSide) -> float | None:
        """Return owned contracts for a ticker/side from Kalshi positions, if available."""
        try:
            positions = self.get_positions(ticker=ticker)
        except KalshiApiError:
            return None
        needle = ticker.upper()
        for row in positions:
            if str(row.get("ticker", "")).upper() != needle:
                continue
            raw = row.get("position_fp", row.get("position", row.get("count")))
            if raw is None:
                continue
            try:
                net = float(raw)
            except (TypeError, ValueError):
                continue
            if side == ContractSide.YES and net > 0:
                return net
            if side == ContractSide.NO and net < 0:
                return abs(net)
        return 0.0

    def validate_credentials(self) -> None:
        """Lightweight authenticated call to verify credentials."""
        self.get_balance()

    @staticmethod
    def build_order_payload(
        ticker: str,
        side: ContractSide,
        quantity: float,
        price_cents: int,
        *,
        client_order_id: str | None = None,
        is_sell: bool = False,
        reduce_only: bool = False,
        time_in_force: str = "good_till_canceled",
    ) -> dict[str, Any]:
        """
        Build a Create Order V2 payload for POST /portfolio/events/orders.

        Kalshi event markets quote from the YES leg only:
        - Buy YES  -> side \"bid\"  at yes price
        - Buy NO   -> side \"ask\"  at (1 - no price)
        - Sell YES -> side \"ask\"  at yes price, reduce_only
        - Sell NO  -> side \"bid\"  at (1 - no price), reduce_only
        """
        if is_sell:
            if side == ContractSide.YES:
                book_side = "ask"
                yes_price = price_cents / 100.0
            else:
                book_side = "bid"
                yes_price = 1.0 - (price_cents / 100.0)
        elif side == ContractSide.YES:
            book_side = "bid"
            yes_price = price_cents / 100.0
        else:
            book_side = "ask"
            yes_price = 1.0 - (price_cents / 100.0)

        return {
            "ticker": ticker.upper(),
            "client_order_id": client_order_id or str(uuid.uuid4()),
            "side": book_side,
            "count": f"{quantity:.2f}",
            "price": f"{yes_price:.4f}",
            "time_in_force": time_in_force,
            "self_trade_prevention_type": "taker_at_cross",
            "post_only": False,
            "cancel_order_on_pause": False,
            "reduce_only": reduce_only,
            "subaccount": 0,
            "exchange_index": 0,
        }

    def create_order(
        self,
        ticker: str,
        side: ContractSide,
        quantity: float,
        max_price_cents: int,
        *,
        client_order_id: str | None = None,
    ) -> dict[str, Any]:
        estimated = estimate_order_cost(quantity, max_price_cents)
        if estimated > MAX_TRADE_DOLLARS:
            raise KalshiApiError(
                400,
                f"Order total ${estimated:.2f} exceeds the hard limit of ${MAX_TRADE_DOLLARS:.2f}",
            )

        payload = self.build_order_payload(
            ticker,
            side,
            quantity,
            max_price_cents,
            client_order_id=client_order_id,
        )
        return self._request("POST", "/portfolio/events/orders", json_body=payload)

    def create_sell_order(
        self,
        ticker: str,
        side: ContractSide,
        quantity: float,
        price_cents: int,
        *,
        client_order_id: str | None = None,
        sell_type: TakeProfitSellType = TakeProfitSellType.IMMEDIATE_OR_CANCEL,
    ) -> dict[str, Any]:
        if quantity <= 0:
            raise KalshiApiError(400, "Sell quantity must be greater than zero.")
        if price_cents < 1 or price_cents > 99:
            raise KalshiApiError(400, "Sell price must be between 1¢ and 99¢.")

        payload = self.build_order_payload(
            ticker,
            side,
            quantity,
            price_cents,
            client_order_id=client_order_id,
            is_sell=True,
            reduce_only=True,
            time_in_force=sell_type.value,
        )
        return self._request("POST", "/portfolio/events/orders", json_body=payload)
