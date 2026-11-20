from __future__ import annotations

import hashlib
import hmac
import secrets
import time
import uuid
from fastapi import HTTPException, Request, Security
from fastapi.security import APIKeyHeader

lender_key_header = APIKeyHeader(name="X-Lender-Key", auto_error=False)


def new_id(prefix: str = "") -> str:
    uid = uuid.uuid4().hex[:12]
    return f"{prefix}_{uid}" if prefix else uid


def new_token() -> str:
    return secrets.token_urlsafe(24)


def new_challenge_code() -> str:
    """Returns a random 3 digit code, never starting with 0 (100-999)."""
    return str(secrets.randbelow(900) + 100)


def sign_url(path: str, secret: str, expires_in: int = 900) -> str:
    """Signs a path with an expiration timestamp using HMAC-SHA256."""
    exp = int(time.time()) + expires_in
    message = f"{path}:{exp}".encode("utf-8")
    sig = hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()
    return f"exp={exp}&sig={sig}"


def verify_signed_url(path: str, exp: int | str, sig: str, secret: str) -> bool:
    """Verifies HMAC-SHA256 signature and expiration."""
    try:
        exp_int = int(exp)
    except (ValueError, TypeError):
        return False

    if exp_int < int(time.time()):
        return False

    message = f"{path}:{exp_int}".encode("utf-8")
    expected_sig = hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected_sig, sig)


async def require_lender(
    request: Request,
    api_key: str | None = Security(lender_key_header),
) -> str:
    """Dependency that extracts and validates the X-Lender-Key header.
    Returns the lender_id mapped to this key.
    """
    if not api_key:
        raise HTTPException(
            status_code=401,
            detail="Missing X-Lender-Key header",
        )

    settings = getattr(request.app.state, "settings", None)
    if settings is None:
        from app.config import get_settings

        settings = get_settings()

    lender_keys: dict[str, str] = getattr(settings, "lender_keys", {})
    # Keys copied out of a PDF can carry typographic dashes or spaces. Treat them as the plain key.
    api_key = api_key.strip().translate({c: "-" for c in (0x2010, 0x2011, 0x2012, 0x2013, 0x2014, 0x2212)})
    lender_id = lender_keys.get(api_key)
    if not lender_id:
        raise HTTPException(
            status_code=401,
            detail="Invalid X-Lender-Key",
        )

    return lender_id

