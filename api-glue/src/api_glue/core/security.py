"""GitHub webhook signature verification and synthetic signing helpers."""

from __future__ import annotations

import hashlib
import hmac


def sign_github_body(body: bytes, secret: str) -> str:
    """Return the GitHub-compatible X-Hub-Signature-256 header value."""
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def verify_github_signature(body: bytes, signature_header: str | None, secret: str) -> bool:
    """Validate X-Hub-Signature-256 against raw bytes with constant-time comparison."""
    if not signature_header or not secret:
        return False
    expected = sign_github_body(body, secret)
    provided = signature_header.strip()
    return hmac.compare_digest(expected, provided)


def body_digest(body: bytes) -> str:
    """Return a stable digest for storing webhook payload evidence."""
    return hashlib.sha256(body).hexdigest()
