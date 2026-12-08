"""Password hashing and JWT issue/verify.

Argon2id for passwords (memory-hard; bcrypt's 72-byte truncation is a footgun we
do not need). HS256 for tokens because there is one issuer and one audience.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.config import settings
from app.core.errors import AuthError, ValidationError

_hasher = PasswordHasher()

MIN_PASSWORD_LENGTH = 10
TokenType = Literal["access", "refresh"]


def hash_password(password: str) -> str:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValidationError(
            f"Passwords need at least {MIN_PASSWORD_LENGTH} characters.",
            errors={"password": [f"Use at least {MIN_PASSWORD_LENGTH} characters."]},
        )
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        _hasher.verify(password_hash, password)
        return True
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    try:
        return _hasher.check_needs_rehash(password_hash)
    except InvalidHashError:
        return True


def _create_token(
    subject: str, org_id: str, role: str, token_type: TokenType, lifetime: timedelta
) -> str:
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": subject,
        "org": org_id,
        "role": role,
        "type": token_type,
        "iat": int(now.timestamp()),
        "exp": int((now + lifetime).timestamp()),
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def create_access_token(user_id: uuid.UUID | str, org_id: uuid.UUID | str, role: str) -> str:
    return _create_token(
        str(user_id),
        str(org_id),
        role,
        "access",
        timedelta(minutes=settings.ACCESS_TOKEN_MINUTES),
    )


def create_refresh_token(user_id: uuid.UUID | str, org_id: uuid.UUID | str, role: str) -> str:
    return _create_token(
        str(user_id), str(org_id), role, "refresh", timedelta(days=settings.REFRESH_TOKEN_DAYS)
    )


def decode_token(token: str, *, expected_type: TokenType) -> dict[str, Any]:
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
    except jwt.ExpiredSignatureError as exc:
        raise AuthError("Your session has expired. Sign in again.") from exc
    except jwt.InvalidTokenError as exc:
        raise AuthError("That sign-in token is not valid.") from exc

    if payload.get("type") != expected_type:
        raise AuthError("That sign-in token is not valid for this request.")
    if not payload.get("sub") or not payload.get("org"):
        raise AuthError("That sign-in token is not valid.")
    return payload
