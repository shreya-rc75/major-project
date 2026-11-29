"""Authentication: login, TOTP 2FA, refresh-token rotation, logout, password reset."""

import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.core import security
from app.core.config import settings
from app.core.errors import APIError
from app.core.ratelimit import limiter
from app.database import get_db
from app.deps import audit, get_current_user
from app.models import RefreshSession, User
from app.schemas import (
    LoginRequest,
    Message,
    PasswordChange,
    PasswordResetConfirm,
    PasswordResetRequest,
    TokenResponse,
    TwoFactorChallenge,
    TwoFactorCode,
    TwoFactorSetupOut,
    TwoFactorVerify,
    UserOut,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])

REFRESH_COOKIE = "refresh_token"
REFRESH_COOKIE_PATH = "/api/auth"


def _as_aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _set_refresh_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        REFRESH_COOKIE,
        token,
        max_age=settings.REFRESH_TOKEN_DAYS * 86400,
        httponly=True,
        secure=settings.is_production,
        samesite="strict",
        path=REFRESH_COOKIE_PATH,
    )


def _issue_tokens(db: Session, user: User, request: Request, response: Response) -> TokenResponse:
    """Create an access token + a new refresh session; set the refresh cookie."""
    refresh = security.new_refresh_token()
    db.add(
        RefreshSession(
            user_id=user.id,
            token_hash=security.hash_token(refresh),
            expires_at=datetime.now(timezone.utc) + timedelta(days=settings.REFRESH_TOKEN_DAYS),
            user_agent=(request.headers.get("user-agent") or "")[:256],
        )
    )
    user.last_login_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(user)
    _set_refresh_cookie(response, refresh)
    return TokenResponse(
        access_token=security.create_access_token(user.id, user.role.value),
        expires_in=settings.ACCESS_TOKEN_MINUTES * 60,
        user=UserOut.model_validate(user),
    )


@router.post("/login", response_model=TokenResponse | TwoFactorChallenge)
@limiter.limit(settings.LOGIN_RATE_LIMIT)
def login(payload: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == payload.email.lower()).first()
    if not user or not security.verify_password(payload.password, user.hashed_password):
        audit(db, "login_failed", request=request, details={"email": payload.email.lower()},
              user_id=user.id if user else None)
        db.commit()
        raise APIError(401, "Invalid email or password")
    if not user.is_active:
        raise APIError(403, "Account is disabled. Contact an administrator.")

    if user.totp_enabled:
        temp = security.create_token(user.id, security.TWO_FACTOR, settings.TWO_FACTOR_TOKEN_MINUTES)
        audit(db, "login_password_ok_2fa_pending", user=user, request=request)
        db.commit()
        return TwoFactorChallenge(temp_token=temp)

    audit(db, "login_success", user=user, request=request)
    return _issue_tokens(db, user, request, response)


@router.post("/2fa/verify", response_model=TokenResponse)
@limiter.limit(settings.LOGIN_RATE_LIMIT)
def verify_2fa(payload: TwoFactorVerify, request: Request, response: Response, db: Session = Depends(get_db)):
    claims = security.decode_token(payload.temp_token, security.TWO_FACTOR)
    if not claims:
        raise APIError(401, "Two-factor session expired. Please log in again.")
    user = db.get(User, int(claims["sub"]))
    if not user or not user.is_active or not user.totp_enabled or not user.totp_secret:
        raise APIError(401, "Two-factor authentication is not available for this account")
    if not security.verify_totp(user.totp_secret, payload.code):
        audit(db, "2fa_failed", user=user, request=request)
        db.commit()
        raise APIError(401, "Invalid authentication code")
    audit(db, "login_success", user=user, request=request, details={"2fa": True})
    return _issue_tokens(db, user, request, response)


@router.post("/refresh", response_model=TokenResponse)
def refresh(request: Request, response: Response, db: Session = Depends(get_db)):
    token = request.cookies.get(REFRESH_COOKIE)
    if not token:
        raise APIError(401, "No refresh session")
    session = db.query(RefreshSession).filter(RefreshSession.token_hash == security.hash_token(token)).first()
    if not session:
        raise APIError(401, "Invalid refresh session")
    if session.revoked:
        # A revoked token being reused suggests theft: revoke every session for this user.
        db.query(RefreshSession).filter(RefreshSession.user_id == session.user_id).update({"revoked": True})
        audit(db, "refresh_token_reuse_detected", user_id=session.user_id, request=request)
        db.commit()
        raise APIError(401, "Refresh session revoked. Please log in again.")
    if _as_aware(session.expires_at) < datetime.now(timezone.utc):
        raise APIError(401, "Refresh session expired. Please log in again.")
    user = session.user
    if not user.is_active:
        raise APIError(401, "Account disabled")
    session.revoked = True  # rotation: each refresh token is single-use
    return _issue_tokens(db, user, request, response)


@router.post("/logout", response_model=Message)
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    token = request.cookies.get(REFRESH_COOKIE)
    if token:
        session = db.query(RefreshSession).filter(RefreshSession.token_hash == security.hash_token(token)).first()
        if session and not session.revoked:
            session.revoked = True
            audit(db, "logout", user_id=session.user_id, request=request)
            db.commit()
    response.delete_cookie(REFRESH_COOKIE, path=REFRESH_COOKIE_PATH)
    return Message(message="Logged out")


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user


@router.post("/change-password", response_model=Message)
def change_password(payload: PasswordChange, request: Request, user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    if not security.verify_password(payload.current_password, user.hashed_password):
        raise APIError(400, "Current password is incorrect")
    user.hashed_password = security.hash_password(payload.new_password)
    db.query(RefreshSession).filter(RefreshSession.user_id == user.id).update({"revoked": True})
    audit(db, "password_changed", user=user, request=request)
    db.commit()
    return Message(message="Password changed. Please log in again on other devices.")


# ---------------- 2FA management ----------------
@router.post("/2fa/setup", response_model=TwoFactorSetupOut)
def setup_2fa(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if user.totp_enabled:
        raise APIError(409, "Two-factor authentication is already enabled")
    user.totp_secret = security.new_totp_secret()
    audit(db, "2fa_setup_started", user=user, request=request)
    db.commit()
    uri = security.totp_uri(user.totp_secret, user.email)
    return TwoFactorSetupOut(otpauth_uri=uri, qr_png_base64=security.qr_png_base64(uri))


@router.post("/2fa/enable", response_model=Message)
def enable_2fa(payload: TwoFactorCode, request: Request, user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    if not user.totp_secret:
        raise APIError(400, "Start setup first (POST /auth/2fa/setup)")
    if not security.verify_totp(user.totp_secret, payload.code):
        raise APIError(400, "Invalid authentication code")
    user.totp_enabled = True
    audit(db, "2fa_enabled", user=user, request=request)
    db.commit()
    return Message(message="Two-factor authentication enabled")


@router.post("/2fa/disable", response_model=Message)
def disable_2fa(payload: TwoFactorCode, request: Request, user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    if not user.totp_enabled or not user.totp_secret:
        raise APIError(400, "Two-factor authentication is not enabled")
    if not security.verify_totp(user.totp_secret, payload.code):
        raise APIError(400, "Invalid authentication code")
    user.totp_enabled = False
    user.totp_secret = None
    audit(db, "2fa_disabled", user=user, request=request)
    db.commit()
    return Message(message="Two-factor authentication disabled")


# ---------------- Password reset ----------------
@router.post("/password-reset/request", response_model=Message)
@limiter.limit(settings.LOGIN_RATE_LIMIT)
def request_password_reset(payload: PasswordResetRequest, request: Request, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == payload.email.lower()).first()
    if user and user.is_active:
        token = security.create_token(
            user.id, security.PASSWORD_RESET, settings.PASSWORD_RESET_MINUTES,
            {"pwf": security.password_fingerprint(user.hashed_password)},
        )
        # No email service in this project: the link is written to the server log.
        logger.warning("PASSWORD RESET LINK for %s: %s/reset-password?token=%s",
                       user.email, settings.FRONTEND_URL, token)
        audit(db, "password_reset_requested", user=user, request=request)
        db.commit()
    # Same response either way so attackers can't discover which emails exist.
    return Message(message="If that account exists, a reset link has been sent.")


@router.post("/password-reset/confirm", response_model=Message)
def confirm_password_reset(payload: PasswordResetConfirm, request: Request, db: Session = Depends(get_db)):
    claims = security.decode_token(payload.token, security.PASSWORD_RESET)
    user = db.get(User, int(claims["sub"])) if claims else None
    if not user or claims.get("pwf") != security.password_fingerprint(user.hashed_password):
        raise APIError(400, "Reset link is invalid or has expired")
    user.hashed_password = security.hash_password(payload.new_password)
    db.query(RefreshSession).filter(RefreshSession.user_id == user.id).update({"revoked": True})
    audit(db, "password_reset_completed", user=user, request=request)
    db.commit()
    return Message(message="Password updated. You can now log in.")
