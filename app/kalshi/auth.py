"""RSA-PSS request signing for the official Kalshi Trade API."""

from __future__ import annotations

import base64
from urllib.parse import urlparse

from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding


def load_private_key(pem_text: str):
    """Load an RSA private key from PEM text."""
    return serialization.load_pem_private_key(
        pem_text.encode("utf-8"),
        password=None,
        backend=default_backend(),
    )


def sign_request(private_key, timestamp_ms: str, method: str, url_path: str) -> str:
    """
    Create the KALSHI-ACCESS-SIGNATURE header value.

    The signed message is: timestamp + HTTP method + path (without query string).
    """
    path_without_query = url_path.split("?")[0]
    message = f"{timestamp_ms}{method.upper()}{path_without_query}".encode("utf-8")
    signature = private_key.sign(
        message,
        padding.PSS(
            mgf=padding.MGF1(hashes.SHA256()),
            salt_length=padding.PSS.DIGEST_LENGTH,
        ),
        hashes.SHA256(),
    )
    return base64.b64encode(signature).decode("utf-8")


def signing_path(base_url: str, relative_path: str) -> str:
    """Build the absolute URL path used for signing (e.g. /trade-api/v2/markets)."""
    return urlparse(base_url.rstrip("/") + relative_path).path
