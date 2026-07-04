"""Hard-coded safety limits that cannot be overridden at runtime."""

# Maximum total order value in USD — enforced in UI and again before API submission.
MAX_TRADE_DOLLARS: float = 700.0

# Default configurable limits (Settings can lower these, never raise above these caps).
# No default max buy cap — user enables an optional cap in Settings.
# No default fixed order limit — user chooses Live ask or sets Fixed manually.

# Kalshi contract price bounds (1–99 cents).
MIN_PRICE_CENTS: int = 1
MAX_PRICE_CENTS: int = 99

# Official Kalshi Trade API v2 — production (real Kalshi markets & account).
KALSHI_API_BASE_URL = "https://external-api.kalshi.com/trade-api/v2"
LIVE_BASE_URL = KALSHI_API_BASE_URL

# Demo environment (optional; not used by default — production keys do not work here).
DEMO_BASE_URL = "https://external-api.demo.kalshi.co/trade-api/v2"
PAPER_BASE_URL = DEMO_BASE_URL  # legacy alias

# Feature toggles — flip to True to re-enable live score / auto-buy flows.
ENABLE_LIVE_SCORE = True
ENABLE_AUTO_BUY = True
# Sell filled auto-buy positions immediately at the best bid (IOC limit).
ENABLE_AUTO_SELL = True
# How often to retry auto-sell while a position remains open (milliseconds).
AUTO_SELL_RETRY_MS = 1000
# Live score poll on the active tab (milliseconds).
# Fast poll only while Auto Buy is ON (also fetches orderbook each tick).
# 200ms ≈ 5 reads/sec with auto-buy — safe on Kalshi Basic tier (~20 reads/sec sustained).
SCORE_POLL_MS = 200
# Slower score refresh when Auto Buy is OFF (display only).
SCORE_POLL_IDLE_MS = 3000
