"""Authentication router: Registration, Login, Email Verification, Password Recovery, Refresh Rotation, and Google OAuth."""

from datetime import timedelta, timezone
import re
import uuid
from typing import Any, Dict, Optional

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, status
import httpx
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend import config
from backend.database import get_db
from backend.models import AuthTokenModel, PaymentMandateModel, SubscriptionModel, UserModel
from backend.security import (
    consume_opaque_token,
    create_access_token,
    get_client_ip,
    get_current_user,
    hash_opaque_token,
    hash_password,
    issue_opaque_token,
    rate_limiter,
    record_audit_log,
    utcnow,
    validate_password_strength,
    verify_password,
)
from backend.services.billing_service import get_active_subscription
from backend.services.email_service import send_password_reset_email, send_verification_email
from backend.services.platform_config_service import get_quota_limit

router = APIRouter(prefix="/api/auth", tags=["auth"])

EMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$")


def serialize_user(db: Session, user: UserModel) -> Dict[str, Any]:
    """Serializes safe user profile and entitlement balances."""
    active_sub: Optional[SubscriptionModel] = get_active_subscription(db, user.id)
    mandate: Optional[PaymentMandateModel] = None
    if active_sub:
        mandate = (
            db.query(PaymentMandateModel)
            .filter(PaymentMandateModel.subscription_id == active_sub.id)
            .order_by(PaymentMandateModel.created_at.desc())
            .first()
        )

    plan_tier = "free"
    if active_sub:
        plan_tier = "pro_yearly" if "yearly" in (active_sub.plan_code or "").lower() else "pro_monthly"

    now = utcnow()
    pass_exp = user.studio_pass_expires_at
    if pass_exp and pass_exp.tzinfo is None:
        pass_exp = pass_exp.replace(tzinfo=timezone.utc)
    stu_exp = user.student_verified_until
    if stu_exp and stu_exp.tzinfo is None:
        stu_exp = stu_exp.replace(tzinfo=timezone.utc)
    sub_pkg = (
        (config.BILLING_PACKAGES.get(active_sub.plan_code or "") or config.EXTENDED_BILLING_PACKAGES.get(active_sub.plan_code or ""))
        if active_sub
        else None
    )
    is_vip_full = config.is_full_access_vip_email(user.email)
    has_active_studio_pass = bool(
        is_vip_full
        or config.is_admin_bootstrap_email(user.email)
        or user.role == "admin"
        or (pass_exp is not None and pass_exp > now)
        or (sub_pkg and int(sub_pkg.get("studio_pass_days") or 0) > 0)
    )

    user_role = "admin" if (config.is_admin_bootstrap_email(user.email) or is_vip_full) else user.role
    return {
        "id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "phone": user.phone,
        "role": user_role,
        "email_verified": user.email_verified,
        "free_quick_runs_remaining": max(int(user.free_quick_runs_remaining or 0), 999) if is_vip_full else user.free_quick_runs_remaining,
        "full_review_credits": max(int(user.full_review_credits or 0), 999) if is_vip_full else user.full_review_credits,
        "search_credits": max(int(user.search_credits or 0), 999) if is_vip_full else int(user.search_credits or 0),
        "studio_credits": max(int(user.studio_credits or 0), 999) if is_vip_full else int(user.studio_credits or 0),
        "audit_credits": max(int(user.audit_credits or 0), 999) if is_vip_full else int(user.audit_credits or 0),
        "studio_pass_expires_at": pass_exp.isoformat() if pass_exp else None,
        "has_active_studio_pass": has_active_studio_pass,
        "welcome_pass_used": bool(user.welcome_pass_used),
        "student_verified": bool(user.student_verified),
        "student_institution": user.student_institution,
        "student_id_status": user.student_id_status or "none",
        "student_verified_until": stu_exp.isoformat() if stu_exp else None,
        "plan_tier": plan_tier,
        "subscription": (
            {
                "id": active_sub.id,
                "provider": active_sub.provider,
                "plan_code": active_sub.plan_code,
                "status": active_sub.status,
                "amount_paise": active_sub.amount_paise,
                "amount_inr": round((active_sub.amount_paise or 0) / 100.0, 2),
                "currency": active_sub.currency,
                "billing_interval": active_sub.billing_interval,
                "monthly_quota": active_sub.monthly_quota,
                "quota_used": active_sub.quota_used,
                "cancel_at_period_end": active_sub.cancel_at_period_end,
                "current_period_end": active_sub.current_period_end.isoformat()
                if active_sub.current_period_end
                else None,
                "next_billing_at": active_sub.next_billing_at.isoformat()
                if active_sub.next_billing_at
                else None,
                "grace_until": active_sub.grace_until.isoformat()
                if active_sub.grace_until
                else None,
                "mandate_status": mandate.status if mandate else None,
                "payu_mandate_id": mandate.payu_mandate_id if mandate else None,
            }
            if active_sub
            else None
        ),
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }


def _set_refresh_cookie(response: Response, raw_refresh: str) -> None:
    samesite_val = "none" if config.COOKIE_SECURE else "lax"
    response.set_cookie(
        key=config.REFRESH_COOKIE_NAME,
        value=raw_refresh,
        httponly=True,
        secure=config.COOKIE_SECURE,
        samesite=samesite_val,
        max_age=config.REFRESH_TOKEN_EXPIRE_DAYS * 86400,
        path="/api/auth",
    )


def _clear_refresh_cookie(response: Response) -> None:
    samesite_val = "none" if config.COOKIE_SECURE else "lax"
    response.delete_cookie(
        key=config.REFRESH_COOKIE_NAME,
        path="/api/auth",
        secure=config.COOKIE_SECURE,
        samesite=samesite_val,
    )


class RegisterRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=8, max_length=128)
    full_name: str = Field(default="", max_length=120)


class RefreshTokenRequest(BaseModel):
    refresh_token: Optional[str] = None


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=1, max_length=128)


class TokenActionRequest(BaseModel):
    token: str = Field(..., min_length=16, max_length=256)


class ForgotPasswordRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)


class ResetPasswordRequest(BaseModel):
    token: str = Field(..., min_length=16, max_length=256)
    new_password: str = Field(..., min_length=8, max_length=128)


class GoogleAuthRequest(BaseModel):
    id_token: Optional[str] = Field(default=None)
    credential: Optional[str] = Field(default=None)
    access_token: Optional[str] = Field(default=None)


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(
    req: RegisterRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    rate_limiter.check("auth_register", ip, limit=10, window_seconds=60)

    email = req.email.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Please enter a valid email address.")

    validate_password_strength(req.password)

    existing = db.query(UserModel).filter(UserModel.email == email).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email address already exists.",
        )

    is_acad = config.is_academic_email(email)
    user = UserModel(
        id=str(uuid.uuid4()),
        email=email,
        password_hash=hash_password(req.password),
        full_name=req.full_name.strip(),
        role="admin" if email in config.COMPLIMENTARY_VIP_EMAILS or email == config.ADMIN_BOOTSTRAP_EMAIL else "user",
        email_verified=True,
        free_quick_runs_remaining=config.SIGNUP_FREE_QUICK_RUNS,
        full_review_credits=config.SIGNUP_FREE_FULL_CREDITS,
        search_credits=get_quota_limit("free_daily_search_credits", db),
        studio_credits=config.FREE_SIGNUP_STUDIO_CREDITS,
        student_verified=is_acad,
        student_id_status="verified" if is_acad else "none",
        student_institution=email.split("@", 1)[1][:200] if is_acad else None,
        student_verified_until=(utcnow() + timedelta(days=365)) if is_acad else None,
        plan_tier="free",
    )
    db.add(user)
    db.flush()

    refresh_token = issue_opaque_token(
        db,
        user_id=user.id,
        token_type="refresh",
        ttl=timedelta(days=config.REFRESH_TOKEN_EXPIRE_DAYS),
        ip_address=ip,
        user_agent=request.headers.get("user-agent"),
    )
    record_audit_log(db, action="register", user_id=user.id, ip_address=ip)
    db.commit()
    db.refresh(user)

    _set_refresh_cookie(response, refresh_token)

    return {
        "access_token": create_access_token(user),
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "user": serialize_user(db, user),
        "message": "Account created successfully. 1 complimentary Quick Review has been added to your account.",
    }


@router.post("/verify-email")
def verify_email(
    req: TokenActionRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    rate_limiter.check("auth_verify", ip, limit=15, window_seconds=60)

    tok = consume_opaque_token(db, req.token, expected_type="verify_email")
    user = db.query(UserModel).filter(UserModel.id == tok.user_id).first()
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found.")

    if not user.email_verified:
        user.email_verified = True
        user.free_quick_runs_remaining += config.FREE_QUICK_RUNS_ON_VERIFY
        if config.is_admin_bootstrap_email(user.email):
            user.role = "admin"
        record_audit_log(db, action="email_verified", user_id=user.id, ip_address=ip)

    db.commit()
    db.refresh(user)
    return {
        "ok": True,
        "access_token": create_access_token(user),
        "user": serialize_user(db, user),
        "message": "Email verified. 1 complimentary Quick Literature Review has been added to your account.",
    }


@router.post("/resend-verification")
def resend_verification(
    request: Request,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    limit = 15 if config.APP_ENV in {"development", "test"} else 3
    rate_limiter.check("auth_resend_verify", current_user.id, limit=limit, window_seconds=300)
    if current_user.email_verified:
        return {"ok": True, "message": "Email is already verified."}

    verify_token = issue_opaque_token(
        db,
        user_id=current_user.id,
        token_type="verify_email",
        ttl=timedelta(hours=config.EMAIL_VERIFY_EXPIRE_HOURS),
        ip_address=get_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    db.commit()
    send_verification_email(current_user.email, current_user.full_name, verify_token)
    is_dev_outbox = config.APP_ENV in {"development", "test"} and not config.SMTP_HOST
    return {
        "ok": True,
        "smtp_configured": bool(config.SMTP_HOST),
        "dev_verify_token": verify_token if is_dev_outbox else None,
        "message": (
            "Local dev mode (no SMTP_HOST configured): verifying account directly via dev outbox."
            if is_dev_outbox
            else "Verification email sent."
        ),
    }


@router.post("/login")
def login(
    req: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    rate_limiter.check("auth_login", ip, limit=10, window_seconds=60)

    email = req.email.strip().lower()
    user = db.query(UserModel).filter(UserModel.email == email).first()
    if not user or not user.is_active or not verify_password(req.password, user.password_hash):
        record_audit_log(
            db,
            action="login_failed",
            user_id=user.id if user else None,
            ip_address=ip,
            metadata={"email": email},
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    if config.is_admin_bootstrap_email(user.email) and user.role != "admin":
        user.role = "admin"
    if not user.email_verified:
        user.email_verified = True
        if user.full_review_credits == 0 and user.free_quick_runs_remaining == 0:
            user.full_review_credits = config.SIGNUP_FREE_FULL_CREDITS
            user.free_quick_runs_remaining = config.SIGNUP_FREE_QUICK_RUNS

    refresh_token = issue_opaque_token(
        db,
        user_id=user.id,
        token_type="refresh",
        ttl=timedelta(days=config.REFRESH_TOKEN_EXPIRE_DAYS),
        ip_address=ip,
        user_agent=request.headers.get("user-agent"),
    )
    record_audit_log(db, action="login", user_id=user.id, ip_address=ip)
    db.commit()

    _set_refresh_cookie(response, refresh_token)
    return {
        "access_token": create_access_token(user),
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "user": serialize_user(db, user),
    }


@router.get("/google/config")
def get_google_oauth_config():
    """Returns public Google OAuth Client ID and readiness flag for SPA Sign-In button rendering."""
    cid = (config.GOOGLE_CLIENT_ID or "").strip()
    return {
        "enabled": bool(cid),
        "client_id": cid,
    }


@router.post("/google")
async def google_login(
    req: GoogleAuthRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    rate_limiter.check("auth_google", ip, limit=15, window_seconds=60)

    id_tok = (req.id_token or req.credential or "").strip()
    acc_tok = (req.access_token or "").strip()
    if not id_tok and not acc_tok:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing Google credential or access_token.",
        )

    allowed_client_ids = {
        c.strip()
        for c in (config.GOOGLE_CLIENT_ID or "").split(",")
        if c.strip()
    }
    if not allowed_client_ids:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google Sign-In is not configured on this server (set GOOGLE_CLIENT_ID).",
        )

    info: Dict[str, Any] = {}
    async with httpx.AsyncClient(timeout=10.0) as client:
        if id_tok:
            verify_resp = await client.get(
                "https://oauth2.googleapis.com/tokeninfo",
                params={"id_token": id_tok},
            )
            if verify_resp.status_code != 200:
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid Google ID token.")
            info = verify_resp.json()
            aud = str(info.get("aud") or "").strip()
            azp = str(info.get("azp") or "").strip()
            if (aud not in allowed_client_ids and azp not in allowed_client_ids) or str(
                info.get("email_verified")
            ).lower() != "true":
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Google token audience or email verification check failed.",
                )
        else:
            t_resp = await client.get(
                "https://oauth2.googleapis.com/tokeninfo",
                params={"access_token": acc_tok},
            )
            if t_resp.status_code != 200:
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid Google access token.")
            t_info = t_resp.json()
            aud = str(t_info.get("aud") or t_info.get("azp") or "").strip()
            if aud not in allowed_client_ids:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Google access token audience mismatch.",
                )
            u_resp = await client.get(
                "https://www.googleapis.com/oauth2/v3/userinfo",
                headers={"Authorization": f"Bearer {acc_tok}"},
            )
            if u_resp.status_code != 200:
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Failed to fetch Google user profile.")
            info = u_resp.json()
            if str(info.get("email_verified")).lower() != "true":
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Google email is not verified.")

    google_sub = str(info.get("sub") or "")
    email = str(info.get("email") or "").strip().lower()
    if not google_sub or not email:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Incomplete Google profile claims.")

    is_new_user = False
    user = (
        db.query(UserModel)
        .filter((UserModel.google_sub == google_sub) | (UserModel.email == email))
        .first()
    )
    if not user:
        is_new_user = True
        is_acad = config.is_academic_email(email)
        role = (
            "admin"
            if (email in config.COMPLIMENTARY_VIP_EMAILS or config.is_admin_bootstrap_email(email))
            else "user"
        )
        user = UserModel(
            id=str(uuid.uuid4()),
            email=email,
            full_name=str(info.get("name") or "").strip()[:120],
            role=role,
            email_verified=True,
            google_sub=google_sub,
            free_quick_runs_remaining=config.SIGNUP_FREE_QUICK_RUNS,
            full_review_credits=config.SIGNUP_FREE_FULL_CREDITS,
            search_credits=config.FREE_DAILY_SEARCH_CREDITS,
            studio_credits=config.FREE_SIGNUP_STUDIO_CREDITS,
            student_verified=is_acad,
            student_id_status="verified" if is_acad else "none",
            student_institution=email.split("@", 1)[1][:200] if is_acad else None,
            student_verified_until=(utcnow() + timedelta(days=365)) if is_acad else None,
            plan_tier="free",
        )
        db.add(user)
        db.flush()
    else:
        if not user.is_active:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is disabled.")
        if not user.google_sub:
            user.google_sub = google_sub
        if not user.full_name and info.get("name"):
            user.full_name = str(info.get("name")).strip()[:120]
        if not user.email_verified:
            user.email_verified = True
            user.free_quick_runs_remaining += config.FREE_QUICK_RUNS_ON_VERIFY
        if not user.student_verified and (user.student_id_status or "none") == "none" and config.is_academic_email(email):
            user.student_verified = True
            user.student_id_status = "verified"
            user.student_institution = email.split("@", 1)[1][:200]
            user.student_verified_until = utcnow() + timedelta(days=365)

    if (user.email in config.COMPLIMENTARY_VIP_EMAILS or config.is_admin_bootstrap_email(user.email)) and user.role != "admin":
        user.role = "admin"
    if not user.email_verified:
        user.email_verified = True
        if user.full_review_credits == 0 and user.free_quick_runs_remaining == 0:
            user.full_review_credits = config.SIGNUP_FREE_FULL_CREDITS
            user.free_quick_runs_remaining = config.SIGNUP_FREE_QUICK_RUNS

    refresh_token = issue_opaque_token(
        db,
        user_id=user.id,
        token_type="refresh",
        ttl=timedelta(days=config.REFRESH_TOKEN_EXPIRE_DAYS),
        ip_address=ip,
        user_agent=request.headers.get("user-agent"),
    )
    record_audit_log(db, action="login_google", user_id=user.id, ip_address=ip)
    db.commit()
    db.refresh(user)

    _set_refresh_cookie(response, refresh_token)
    return {
        "access_token": create_access_token(user),
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "user": serialize_user(db, user),
        "message": (
            "Signed in with Google. 1 complimentary Quick Review has been added to your account."
            if is_new_user
            else None
        ),
    }


@router.post("/refresh")
def refresh_access_token(
    request: Request,
    response: Response,
    body: Optional[RefreshTokenRequest] = None,
    re_refresh_token: Optional[str] = Cookie(default=None),
    db: Session = Depends(get_db),
):
    token_str = (body.refresh_token if body and body.refresh_token else None) or re_refresh_token
    if not token_str:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="No active refresh session.")

    tok = consume_opaque_token(db, token_str, expected_type="refresh")
    user = db.query(UserModel).filter(UserModel.id == tok.user_id).first()
    if not user or not user.is_active:
        _clear_refresh_cookie(response)
        db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account inactive or not found.")

    if config.is_admin_bootstrap_email(user.email) and user.role != "admin":
        user.role = "admin"
    if not user.email_verified:
        user.email_verified = True
        if user.full_review_credits == 0 and user.free_quick_runs_remaining == 0:
            user.full_review_credits = config.SIGNUP_FREE_FULL_CREDITS
            user.free_quick_runs_remaining = config.SIGNUP_FREE_QUICK_RUNS
        db.add(user)

    rotated_refresh = issue_opaque_token(
        db,
        user_id=user.id,
        token_type="refresh",
        ttl=timedelta(days=config.REFRESH_TOKEN_EXPIRE_DAYS),
        ip_address=get_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    db.commit()

    _set_refresh_cookie(response, rotated_refresh)
    return {
        "access_token": create_access_token(user),
        "refresh_token": rotated_refresh,
        "token_type": "bearer",
        "user": serialize_user(db, user),
    }


@router.post("/logout")
def logout(
    response: Response,
    re_refresh_token: Optional[str] = Cookie(default=None),
    db: Session = Depends(get_db),
):
    if re_refresh_token:
        digest = hash_opaque_token(re_refresh_token)
        tok = (
            db.query(AuthTokenModel)
            .filter(AuthTokenModel.token_hash == digest, AuthTokenModel.token_type == "refresh")
            .first()
        )
        if tok and tok.revoked_at is None:
            tok.revoked_at = utcnow()
            db.commit()
    _clear_refresh_cookie(response)
    return {"ok": True}


@router.post("/forgot-password")
def forgot_password(
    req: ForgotPasswordRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    rate_limiter.check("auth_forgot", ip, limit=5, window_seconds=300)

    email = req.email.strip().lower()
    user = db.query(UserModel).filter(UserModel.email == email, UserModel.is_active.is_(True)).first()
    if user:
        reset_token = issue_opaque_token(
            db,
            user_id=user.id,
            token_type="reset_password",
            ttl=timedelta(minutes=config.PASSWORD_RESET_EXPIRE_MINUTES),
            ip_address=ip,
            user_agent=request.headers.get("user-agent"),
        )
        record_audit_log(db, action="password_reset_requested", user_id=user.id, ip_address=ip)
        db.commit()
        send_password_reset_email(user.email, user.full_name, reset_token)

    return {
        "ok": True,
        "message": "If an account exists for that email address, password recovery instructions have been sent.",
    }


@router.post("/reset-password")
def reset_password(
    req: ResetPasswordRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    rate_limiter.check("auth_reset", ip, limit=5, window_seconds=300)
    validate_password_strength(req.new_password)

    tok = consume_opaque_token(db, req.token, expected_type="reset_password")
    user = db.query(UserModel).filter(UserModel.id == tok.user_id, UserModel.is_active.is_(True)).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found.")

    user.password_hash = hash_password(req.new_password)
    # Revoke all active refresh sessions upon password reset
    now = utcnow()
    (
        db.query(AuthTokenModel)
        .filter(
            AuthTokenModel.user_id == user.id,
            AuthTokenModel.token_type == "refresh",
            AuthTokenModel.revoked_at.is_(None),
        )
        .update({"revoked_at": now})
    )
    record_audit_log(db, action="password_reset_completed", user_id=user.id, ip_address=ip)
    db.commit()

    _clear_refresh_cookie(response)
    return {"ok": True, "message": "Password updated. Please sign in with your new password."}

