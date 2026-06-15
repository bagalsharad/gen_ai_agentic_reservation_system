"""
JWT + API-key verification for FastAPI services.

Usage:
    from shared.security.auth import require_auth, optional_auth

    @app.post("/reservations")
    async def create(req: ..., _: str = Depends(require_auth)):
        ...
"""
import os
from typing import Optional

from fastapi import Depends, HTTPException, Security, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer, APIKeyHeader
from jose import JWTError, jwt

SECRET_KEY   = os.getenv("SECRET_KEY", "CHANGE_ME_IN_PRODUCTION_USE_AWS_SECRETS_MANAGER")
ALGORITHM    = "HS256"
SERVICE_API_KEY = os.getenv("SERVICE_API_KEY", "")  # for internal service-to-service calls

_bearer    = HTTPBearer(auto_error=False)
_api_key   = APIKeyHeader(name="X-API-Key", auto_error=False)

_CREDENTIALS_EXCEPTION = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Invalid or missing authentication credentials",
    headers={"WWW-Authenticate": "Bearer"},
)


def _decode_jwt(token: str) -> dict:
    try:
        return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except JWTError:
        raise _CREDENTIALS_EXCEPTION


async def require_auth(
    bearer: Optional[HTTPAuthorizationCredentials] = Security(_bearer),
    api_key: Optional[str]                         = Security(_api_key),
) -> dict:
    """Require either a valid JWT bearer token or a valid X-API-Key."""
    if api_key and SERVICE_API_KEY and api_key == SERVICE_API_KEY:
        return {"sub": "service", "type": "api_key"}
    if bearer:
        return _decode_jwt(bearer.credentials)
    raise _CREDENTIALS_EXCEPTION


async def optional_auth(
    bearer: Optional[HTTPAuthorizationCredentials] = Security(_bearer),
    api_key: Optional[str]                         = Security(_api_key),
) -> Optional[dict]:
    """Return token claims if present, None otherwise (for public endpoints)."""
    if api_key and SERVICE_API_KEY and api_key == SERVICE_API_KEY:
        return {"sub": "service", "type": "api_key"}
    if bearer:
        try:
            return _decode_jwt(bearer.credentials)
        except HTTPException:
            return None
    return None
