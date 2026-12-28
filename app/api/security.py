import hmac

from fastapi import Depends, Header, HTTPException, status

from app.core.config import settings


def get_api_key() -> str | None:
    return settings.api_key


def secrets_match(provided: str | None, expected: str) -> bool:
    if provided is None:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


def require_api_key(
    authorization: str | None = Header(default=None),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    expected_key: str | None = Depends(get_api_key),
) -> None:
    """Require the configured API key as a bearer token or X-API-Key header.

    When no key is configured (local development only; production refuses to
    start without one) requests are allowed through.
    """
    if not expected_key:
        return

    provided = x_api_key
    if authorization is not None:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() == "bearer" and token.strip():
            provided = token.strip()

    if not secrets_match(provided, expected_key):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API key",
            headers={"WWW-Authenticate": "Bearer"},
        )
