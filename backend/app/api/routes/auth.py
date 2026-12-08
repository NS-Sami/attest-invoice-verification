from __future__ import annotations

from fastapi import APIRouter, status
from sqlalchemy import func, select

from app.config import settings
from app.core.errors import AuthError, ConflictError, ValidationError
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    needs_rehash,
    verify_password,
)
from app.db.models import Action, Organization, Role, User
from app.deps import CurrentScope, DbSession
from app.schemas.auth import (
    AccessToken,
    LoginRequest,
    MeOut,
    OrganizationOut,
    RefreshRequest,
    RegisterRequest,
    TokenPair,
    UserOut,
)
from app.services import audit

router = APIRouter(prefix="/auth", tags=["auth"])


def _token_pair(user: User) -> TokenPair:
    return TokenPair(
        user=UserOut.model_validate(user),
        access_token=create_access_token(user.id, user.org_id, user.role.value),
        refresh_token=create_refresh_token(user.id, user.org_id, user.role.value),
        expires_in=settings.ACCESS_TOKEN_MINUTES * 60,
    )


@router.post("/register", response_model=TokenPair, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: DbSession) -> TokenPair:
    """Creates an organisation and its first user, who is necessarily an admin."""
    email = payload.email.lower().strip()

    existing = db.execute(select(User).where(func.lower(User.email) == email)).scalar_one_or_none()
    if existing is not None:
        raise ConflictError(
            "An account with that email already exists.", errors={"email": ["Already registered."]}
        )

    org = Organization(name=payload.org_name.strip())
    db.add(org)
    db.flush()

    user = User(
        org_id=org.id,
        email=email,
        password_hash=hash_password(payload.password),
        role=Role.admin,
        is_active=True,
    )
    db.add(user)
    db.flush()

    audit.record(
        db,
        org_id=org.id,
        actor=user,
        action=Action.USER_REGISTERED,
        target=f"user:{user.id}",
        after={"email": user.email, "role": user.role.value, "org_name": org.name},
    )
    db.commit()
    return _token_pair(user)


@router.post("/login", response_model=TokenPair)
def login(payload: LoginRequest, db: DbSession) -> TokenPair:
    email = payload.email.lower().strip()
    user = db.execute(select(User).where(func.lower(User.email) == email)).scalar_one_or_none()

    # Same message and same code path whether the email is unknown or the
    # password is wrong — anything else is an account-enumeration oracle.
    if user is None or not verify_password(payload.password, user.password_hash):
        raise AuthError("That email and password do not match.")
    if not user.is_active:
        raise AuthError("That account has been deactivated.")

    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(payload.password)
        db.commit()

    return _token_pair(user)


@router.post("/refresh", response_model=AccessToken)
def refresh(payload: RefreshRequest, db: DbSession) -> AccessToken:
    claims = decode_token(payload.refresh_token, expected_type="refresh")
    user = db.get(User, claims["sub"])
    if user is None or not user.is_active:
        raise AuthError("That account is no longer active.")
    if str(user.org_id) != str(claims.get("org")):
        raise AuthError("Sign in again to continue.")

    return AccessToken(
        access_token=create_access_token(user.id, user.org_id, user.role.value),
        expires_in=settings.ACCESS_TOKEN_MINUTES * 60,
    )


@router.get("/me", response_model=MeOut)
def me(scope: CurrentScope) -> MeOut:
    return MeOut(
        user=UserOut.model_validate(scope.user),
        organization=OrganizationOut.model_validate(scope.organization()),
    )


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(payload: RegisterRequest, scope: CurrentScope, db: DbSession) -> UserOut:
    """Admins add teammates to their own organisation. ``org_name`` on the
    payload is ignored here — the new user joins the caller's org, and allowing
    otherwise would be a cross-org write."""
    scope.require_admin()
    email = payload.email.lower().strip()

    if db.execute(select(User).where(func.lower(User.email) == email)).scalar_one_or_none():
        raise ConflictError(
            "An account with that email already exists.", errors={"email": ["Already registered."]}
        )

    role_raw = (payload.org_name or "reviewer").strip().lower()
    try:
        role = Role(role_raw)
    except ValueError as exc:
        raise ValidationError(
            "Set org_name to the role for the new user: admin, reviewer or viewer.",
            errors={"org_name": ["Must be one of: admin, reviewer, viewer."]},
        ) from exc

    user = User(
        org_id=scope.org_id,
        email=email,
        password_hash=hash_password(payload.password),
        role=role,
        is_active=True,
    )
    db.add(user)
    db.flush()
    audit.record(
        db,
        org_id=scope.org_id,
        actor=scope.user,
        action=Action.USER_REGISTERED,
        target=f"user:{user.id}",
        after={"email": user.email, "role": role.value},
    )
    db.commit()
    return UserOut.model_validate(user)
