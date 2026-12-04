# Adapted from AIServices/backend/app/services/core_client.py (get_auth_state only; 2026-12-04); keep in sync manually.
"""
Internal client for CoreServices: the user's current auth state (exists, isActive, role, passwordChangedAt,
aiConsent) from GET {CORE_URL}/internal/users/:id/auth-state with X-Internal-Key. The key is never logged.
"""

import logging

import httpx

from app.config.settings import settings

logger = logging.getLogger(__name__)

AUTH_STATE_TIMEOUT_SECONDS = 2.0


class CoreUnavailable(Exception):
    """CoreServices could not be reached or returned an unexpected error."""


async def get_auth_state(user_id: str) -> dict:
    """{exists, isActive, role, passwordChangedAt, aiConsent} or {"exists": False}.
    Raises CoreUnavailable on network errors, timeouts or 5xx responses."""
    url = f"{settings.CORE_URL.rstrip('/')}/internal/users/{user_id}/auth-state"
    headers = {"X-Internal-Key": settings.INTERNAL_API_KEY}
    try:
        async with httpx.AsyncClient(timeout=AUTH_STATE_TIMEOUT_SECONDS) as client:
            response = await client.get(url, headers=headers)
    except httpx.HTTPError as exc:
        logger.warning("Auth-state lookup at CoreServices failed: %s", type(exc).__name__)
        raise CoreUnavailable(type(exc).__name__) from exc
    if response.status_code == 404:
        return {"exists": False}
    if response.status_code != 200:
        logger.warning("Auth-state lookup at CoreServices failed: HTTP %s", response.status_code)
        raise CoreUnavailable(f"HTTP {response.status_code}")
    return response.json()
