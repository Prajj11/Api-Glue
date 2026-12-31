"""Webhook signature verification helpers."""

from __future__ import annotations

import hashlib
import hmac


def sign_github_payload(payload: bytes, secret: str) -> str:
    """Compute X-Hub-Signature-256 header value for a payload."""
    digest = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def verify_github_signature(payload: bytes, signature_header: str | None, secret: str) -> bool:
    """Constant-time verification of GitHub X-Hub-Signature-256."""
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = sign_github_payload(payload, secret)
    return hmac.compare_digest(expected, signature_header)
