"""Load and persist configuration from environment variables and local .env file."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from app.constants import KALSHI_API_BASE_URL, LIVE_BASE_URL

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = PROJECT_ROOT / ".env"

CREDENTIALS_REQUIRED_MESSAGE = "Enter your Kalshi API credentials before making requests."


@dataclass
class ApiCredentials:
    """Kalshi RSA API credentials."""

    api_key_id: str
    private_key_pem: str
    private_key_path: str | None = None


def load_env() -> None:
    """Load .env from project root if present."""
    load_dotenv(ENV_FILE)


def get_env_file_path() -> Path:
    return ENV_FILE


def get_credentials() -> ApiCredentials | None:
    """Return API credentials from environment variables, or None if incomplete."""
    load_env()
    api_key_id = os.getenv("KALSHI_API_KEY_ID", "").strip()
    if not api_key_id:
        return None

    key_path = os.getenv("KALSHI_PRIVATE_KEY_PATH", "").strip()
    key_inline = os.getenv("KALSHI_PRIVATE_KEY", "").strip()

    private_key_pem = ""
    resolved_path: str | None = None
    if key_inline:
        private_key_pem = key_inline.replace("\\n", "\n")
    elif key_path:
        path = Path(key_path).expanduser()
        if path.is_file():
            private_key_pem = path.read_text(encoding="utf-8")
            resolved_path = str(path)

    if not private_key_pem:
        return None

    return ApiCredentials(
        api_key_id=api_key_id,
        private_key_pem=private_key_pem,
        private_key_path=resolved_path,
    )


def save_credentials_to_env(
    api_key_id: str,
    *,
    private_key_path: str | None = None,
    private_key_pem: str | None = None,
) -> None:
    """
    Persist credentials to the local .env file (never committed to Git).

    Prefer storing a file path over inline PEM when possible.
    """
    api_key_id = api_key_id.strip()
    if not api_key_id:
        raise ValueError("API Key ID is required.")

    lines = [
        "# Kalshi API credentials — do not commit this file",
        f"KALSHI_API_KEY_ID={api_key_id}",
    ]

    if private_key_path:
        path = str(Path(private_key_path).expanduser())
        lines.append(f"KALSHI_PRIVATE_KEY_PATH={path}")
    elif private_key_pem:
        escaped = private_key_pem.replace("\n", "\\n")
        lines.append(f"KALSHI_PRIVATE_KEY={escaped}")
    else:
        raise ValueError("Private key file path or PEM content is required.")

    ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    load_env()


def require_credentials(credentials: ApiCredentials | None) -> ApiCredentials:
    """Raise ValueError if credentials are missing."""
    if credentials is None:
        raise ValueError(CREDENTIALS_REQUIRED_MESSAGE)
    return credentials


def kalshi_api_base_url() -> str:
    """Official production Kalshi Trade API — used for all market data and trading."""
    return KALSHI_API_BASE_URL


def base_url_for_mode(paper_trading: bool) -> str:
    """
    Always return the production Kalshi API.

    Paper vs Live mode only controls whether orders are submitted, not which API hosts data.
    """
    return kalshi_api_base_url()


def mask_api_key(api_key_id: str) -> str:
    """Return a safe display prefix — never log the full key."""
    if len(api_key_id) <= 4:
        return "****"
    return api_key_id[:4] + "…"


def sanitize_error_message(message: str, credentials: ApiCredentials | None = None) -> str:
    """Strip credential material from error strings before showing in the UI."""
    sanitized = message
    if credentials:
        sanitized = sanitized.replace(credentials.api_key_id, mask_api_key(credentials.api_key_id))
        if credentials.private_key_path:
            sanitized = sanitized.replace(credentials.private_key_path, "[private key path]")
        sanitized = sanitized.replace(credentials.private_key_pem, "[private key]")
    # Redact anything that looks like a PEM block.
    sanitized = re.sub(
        r"-----BEGIN [A-Z ]+-----[\s\S]*?-----END [A-Z ]+-----",
        "[private key]",
        sanitized,
    )
    return sanitized
