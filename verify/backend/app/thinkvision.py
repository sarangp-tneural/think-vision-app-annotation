"""Asking the ThinkVision API who a token belongs to (once, when a person first opens Verify)."""
import httpx
from fastapi import HTTPException

from .config import settings


def fetch_user(login_token: str) -> dict:
    """GET {thinkvision_api_url}/api/auth/me with the person's own login token. Returns ThinkVision's user dict."""
    try:
        r = httpx.get(f"{settings.thinkvision_api_url.rstrip('/')}/api/auth/me",
                      headers={"Authorization": f"Bearer {login_token}"}, timeout=5)
    except httpx.HTTPError:
        raise HTTPException(503, "Cannot reach ThinkVision to check your account. Try again in a moment.")
    if r.status_code in (401, 403):
        raise HTTPException(401, "Not authenticated")
    if r.status_code != 200:
        raise HTTPException(503, "ThinkVision could not check your account. Try again in a moment.")
    return r.json()
