"""Structured logging for score-triggered auto-buy decisions."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class AutoBuyLogger:
    def __init__(self) -> None:
        base = Path.home() / ".kalshi_trader"
        base.mkdir(parents=True, exist_ok=True)
        self.path = base / "auto_buy.log"

    def log(self, event: str, **fields: Any) -> None:
        row = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "event": event,
            **fields,
        }
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, default=str) + "\n")
