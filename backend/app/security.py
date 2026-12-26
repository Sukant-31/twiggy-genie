"""Password hashing (scrypt) and signed tokens. The same token works for the web API and for /mcp."""
import base64
import hashlib
import hmac
import os
import time
from collections import defaultdict, deque

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .config import settings
from .db import User, get_db

_SCRYPT = {"n": 2**14, "r": 8, "p": 1}
AUDIENCE = "twiggy"


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return f"{base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, stored: str) -> bool:
    salt, digest = (base64.b64decode(part) for part in stored.split("$"))
    return hmac.compare_digest(hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT), digest)


def create_token(user_id: str) -> str:
    issued = int(time.time())
    claims = {"sub": user_id, "aud": AUDIENCE, "iat": issued, "exp": issued + settings.token_days * 86400}
    return jwt.encode(claims, settings.jwt_secret, algorithm="HS256")


def read_token(token: str) -> dict | None:
    """The token's claims, or None if it is forged, expired or malformed."""
    try:
        return jwt.decode(token, settings.jwt_secret, algorithms=["HS256"], audience=AUDIENCE,
                          options={"require": ["sub", "exp"]})
    except jwt.PyJWTError:
        return None


_bearer = HTTPBearer(auto_error=False)
# scope="function" commits before the response is sent. With the default, a fast client could use a
# token or confirmation id before it was saved.
DbSession = Depends(get_db, scope="function")


def current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer), db: Session = DbSession
) -> User:
    claims = read_token(credentials.credentials) if credentials else None
    user = db.get(User, claims["sub"]) if claims else None
    if user is None:
        raise HTTPException(401, "Log in first", headers={"WWW-Authenticate": "Bearer"})
    return user


_hits: dict[str, deque[float]] = defaultdict(deque)


def rate_limit(name: str, per_minute: int):
    """Small in-memory limiter. Enough for one instance; use Redis if there are several."""

    def check(request: Request) -> None:
        hits = _hits[f"{name}:{request.client.host if request.client else ''}"]
        current = time.monotonic()
        while hits and current - hits[0] > 60:
            hits.popleft()
        if len(hits) >= per_minute:
            raise HTTPException(429, "Too many requests, try again in a minute")
        hits.append(current)

    return check
