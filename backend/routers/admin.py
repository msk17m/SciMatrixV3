"""Owner Administrative Telemetry, Support Credit Grants, and Storage Retention Maintenance Router."""

import json
from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.models import (
    AIUsageLogModel,
    AuditLogModel,
    InvoiceModel,
    PaymentMandateModel,
    PaymentOrderModel,
    PaymentTransactionModel,
    SessionModel,
    SubscriptionModel,
    UserModel,
    WebhookEventModel,
)
from backend.security import get_client_ip, record_audit_log, require_admin
from backend.services.storage_service import purge_expired_session_pdfs
from backend.services.subscription_service import run_recurring_billing_cycle

router = APIRouter(prefix="/api/admin", tags=["admin"])


class AdminGrantCreditsRequest(BaseModel):
    full_credits_delta: int = Field(default=0, ge=-100, le=500)
    quick_runs_delta: int = Field(default=0, ge=-50, le=100)
    search_credits_delta: int = Field(default=0, ge=-500, le=5000)
    studio_credits_delta: int = Field(default=0, ge=-500, le=5000)
    audit_credits_delta: int = Field(default=0, ge=-100, le=1000)
    reason: str = Field(..., min_length=4, max_length=240)


@router.get("/overview")
def admin_overview(
    admin_user: UserModel = Depends(require_admin),  # noqa: ARG001
    db: Session = Depends(get_db),
):
    """Returns platform-wide SaaS health, revenue, AI cost, and user metrics."""
    total_users = db.query(func.count(UserModel.id)).scalar() or 0
    verified_users = db.query(func.count(UserModel.id)).filter(UserModel.email_verified.is_(True)).scalar() or 0
    active_subs = (
        db.query(func.count(SubscriptionModel.id))
        .filter(SubscriptionModel.status == "active")
        .scalar()
        or 0
    )

    paid_paise = (
        db.query(func.coalesce(func.sum(PaymentOrderModel.amount_paise), 0))
        .filter(PaymentOrderModel.status == "paid")
        .scalar()
        or 0
    )
    paid_orders_count = (
        db.query(func.count(PaymentOrderModel.id))
        .filter(PaymentOrderModel.status == "paid")
        .scalar()
        or 0
    )

    sub_invoice_paise = (
        db.query(func.coalesce(func.sum(InvoiceModel.total_paise), 0))
        .filter(InvoiceModel.status == "paid")
        .scalar()
        or 0
    )
    sub_invoices_count = (
        db.query(func.count(InvoiceModel.id))
        .filter(InvoiceModel.status == "paid")
        .scalar()
        or 0
    )

    past_due_subs = (
        db.query(func.count(SubscriptionModel.id))
        .filter(SubscriptionModel.status == "past_due")
        .scalar()
        or 0
    )
    active_mandates = (
        db.query(func.count(PaymentMandateModel.id))
        .filter(PaymentMandateModel.status == "active")
        .scalar()
        or 0
    )
    revoked_mandates = (
        db.query(func.count(PaymentMandateModel.id))
        .filter(PaymentMandateModel.status == "revoked")
        .scalar()
        or 0
    )
    pending_txns = (
        db.query(func.count(PaymentTransactionModel.id))
        .filter(PaymentTransactionModel.status == "pending")
        .scalar()
        or 0
    )
    failed_txns = (
        db.query(func.count(PaymentTransactionModel.id))
        .filter(PaymentTransactionModel.status == "failed")
        .scalar()
        or 0
    )
    rejected_webhooks = (
        db.query(func.count(WebhookEventModel.id))
        .filter(WebhookEventModel.signature_valid.is_(False))
        .scalar()
        or 0
    )
    total_paise = int(paid_paise) + int(sub_invoice_paise)

    session_counts_raw = (
        db.query(SessionModel.status, func.count(SessionModel.id))
        .group_by(SessionModel.status)
        .all()
    )
    sessions_by_status = {st: cnt for st, cnt in session_counts_raw}

    in_tokens, out_tokens, ai_cost_usd = (
        db.query(
            func.coalesce(func.sum(AIUsageLogModel.input_tokens), 0),
            func.coalesce(func.sum(AIUsageLogModel.output_tokens), 0),
            func.coalesce(func.sum(AIUsageLogModel.estimated_cost_usd), 0.0),
        ).first()
    )

    recent_users = db.query(UserModel).order_by(UserModel.created_at.desc()).limit(25).all()
    failed_sessions = (
        db.query(SessionModel)
        .filter(SessionModel.status == "error")
        .order_by(SessionModel.updated_at.desc())
        .limit(15)
        .all()
    )
    recent_audits = db.query(AuditLogModel).order_by(AuditLogModel.id.desc()).limit(25).all()

    verified_students = (
        db.query(func.count(UserModel.id)).filter(UserModel.student_verified.is_(True)).scalar() or 0
    )
    total_full_credits, total_search_credits, total_studio_credits, total_audit_credits = (
        db.query(
            func.coalesce(func.sum(UserModel.full_review_credits), 0),
            func.coalesce(func.sum(UserModel.search_credits), 0),
            func.coalesce(func.sum(UserModel.studio_credits), 0),
            func.coalesce(func.sum(UserModel.audit_credits), 0),
        ).first()
    )
    custom_queries_count = 0
    custom_col_rows = (
        db.query(SessionModel.custom_columns_json)
        .filter(SessionModel.custom_columns_json.isnot(None))
        .all()
    )
    for (raw_cc,) in custom_col_rows:
        try:
            parsed_cc = json.loads(raw_cc) if raw_cc else []
            if isinstance(parsed_cc, list):
                custom_queries_count += len(parsed_cc)
        except ValueError:
            continue

    return {
        "users": {
            "total": total_users,
            "verified": verified_users,
            "verified_students": verified_students,
            "active_pro_subscriptions": active_subs,
        },
        "revenue": {
            "paid_orders": paid_orders_count + sub_invoices_count,
            "subscription_invoices": sub_invoices_count,
            "total_inr": round(total_paise / 100, 2),
            "total_paise": total_paise,
        },
        "billing_operations": {
            "active_subscriptions": active_subs,
            "past_due_subscriptions": past_due_subs,
            "active_mandates": active_mandates,
            "revoked_mandates": revoked_mandates,
            "active_upi_mandates": active_mandates,
            "revoked_upi_mandates": revoked_mandates,
            "pending_transactions": pending_txns,
            "failed_transactions": failed_txns,
            "rejected_webhooks": rejected_webhooks,
        },
        "sessions_by_status": sessions_by_status,
        "custom_queries_count": custom_queries_count,
        "wallet_totals": {
            "full_review_credits": int(total_full_credits or 0),
            "search_credits": int(total_search_credits or 0),
            "studio_credits": int(total_studio_credits or 0),
            "audit_credits": int(total_audit_credits or 0),
        },
        "ai_telemetry": {
            "total_input_tokens": int(in_tokens or 0),
            "total_output_tokens": int(out_tokens or 0),
            "estimated_cost_usd": round(float(ai_cost_usd or 0.0), 4),
            "custom_queries_count": custom_queries_count,
        },
        "recent_users": [
            {
                "id": u.id,
                "email": u.email,
                "full_name": u.full_name,
                "role": u.role,
                "email_verified": u.email_verified,
                "full_review_credits": u.full_review_credits,
                "free_quick_runs_remaining": u.free_quick_runs_remaining,
                "search_credits": u.search_credits,
                "studio_credits": u.studio_credits,
                "audit_credits": u.audit_credits,
                "student_verified": bool(u.student_verified),
                "student_id_status": u.student_id_status,
                "created_at": u.created_at.isoformat() if u.created_at else None,
            }
            for u in recent_users
        ],
        "failed_sessions": [
            {
                "session_id": s.id,
                "user_id": s.user_id,
                "topic": s.topic,
                "mode": s.mode,
                "error_message": s.error_message,
                "updated_at": s.updated_at.isoformat() if s.updated_at else None,
            }
            for s in failed_sessions
        ],
        "recent_audits": [
            {
                "id": a.id,
                "user_id": a.user_id,
                "action": a.action,
                "target_type": a.target_type,
                "target_id": a.target_id,
                "ip_address": a.ip_address,
                "created_at": a.created_at.isoformat() if a.created_at else None,
            }
            for a in recent_audits
        ],
    }


@router.post("/users/{target_user_id}/credits")
def admin_adjust_credits(
    target_user_id: str,
    req: AdminGrantCreditsRequest,
    request: Request,
    admin_user: UserModel = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Audited customer-support credit adjustment."""
    target = db.query(UserModel).filter(UserModel.id == target_user_id).first()
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target user not found.")

    target.full_review_credits = max(0, (target.full_review_credits or 0) + req.full_credits_delta)
    target.free_quick_runs_remaining = max(0, (target.free_quick_runs_remaining or 0) + req.quick_runs_delta)
    target.search_credits = max(0, (target.search_credits or 0) + req.search_credits_delta)
    target.studio_credits = max(0, (target.studio_credits or 0) + req.studio_credits_delta)
    target.audit_credits = max(0, (target.audit_credits or 0) + req.audit_credits_delta)

    record_audit_log(
        db,
        action="admin_credit_grant",
        user_id=admin_user.id,
        target_type="user",
        target_id=target.id,
        ip_address=get_client_ip(request),
        metadata={
            "full_credits_delta": req.full_credits_delta,
            "quick_runs_delta": req.quick_runs_delta,
            "search_credits_delta": req.search_credits_delta,
            "studio_credits_delta": req.studio_credits_delta,
            "audit_credits_delta": req.audit_credits_delta,
            "reason": req.reason,
        },
    )
    db.commit()
    db.refresh(target)

    return {
        "ok": True,
        "user_id": target.id,
        "full_review_credits": target.full_review_credits,
        "free_quick_runs_remaining": target.free_quick_runs_remaining,
        "search_credits": target.search_credits,
        "studio_credits": target.studio_credits,
        "audit_credits": target.audit_credits,
    }


@router.post("/maintenance/purge-expired-pdfs")
def admin_purge_expired_pdfs(
    request: Request,
    admin_user: UserModel = Depends(require_admin),
    db: Session = Depends(get_db),
):
    purged_count = purge_expired_session_pdfs(db)
    record_audit_log(
        db,
        action="admin_purge_expired_pdfs",
        user_id=admin_user.id,
        ip_address=get_client_ip(request),
        metadata={"purged_files": purged_count},
    )
    db.commit()
    return {"ok": True, "purged_files": purged_count}


@router.post("/billing/run-recurring-cycle")
async def admin_run_recurring_billing_cycle(
    request: Request,
    admin_user: UserModel = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Triggers an immediate, audited execution pass of the PayU UPI AutoPay recurring billing engine."""
    summary = await run_recurring_billing_cycle(db)
    record_audit_log(
        db,
        action="admin_run_recurring_billing_cycle",
        user_id=admin_user.id,
        ip_address=get_client_ip(request),
        metadata=summary,
    )
    db.commit()
    return {"ok": True, "summary": summary, **summary}


class AdminUpdateRoleRequest(BaseModel):
    role: str = Field(..., pattern="^(admin|user)$")


@router.get("/users")
def admin_list_all_users(
    q: Optional[str] = None,
    role: Optional[str] = None,
    limit: int = 100,
    offset: int = 0,
    admin_user: UserModel = Depends(require_admin),  # noqa: ARG001
    db: Session = Depends(get_db),
):
    """Returns paginated/searchable list of registered users with role and credit status."""
    query = db.query(UserModel)
    if q:
        search_filter = f"%{q.strip().lower()}%"
        query = query.filter(
            (func.lower(UserModel.email).ilike(search_filter))
            | (func.lower(UserModel.full_name).ilike(search_filter))
        )
    if role:
        query = query.filter(UserModel.role == role)

    total = query.count()
    users = query.order_by(UserModel.created_at.desc()).offset(offset).limit(limit).all()
    return {
        "total": total,
        "users": [
            {
                "id": u.id,
                "email": u.email,
                "full_name": u.full_name,
                "phone": u.phone,
                "role": u.role,
                "email_verified": u.email_verified,
                "full_review_credits": u.full_review_credits,
                "free_quick_runs_remaining": u.free_quick_runs_remaining,
                "search_credits": u.search_credits,
                "studio_credits": u.studio_credits,
                "audit_credits": u.audit_credits,
                "student_verified": bool(u.student_verified),
                "student_id_status": u.student_id_status,
                "plan_tier": u.plan_tier,
                "created_at": u.created_at.isoformat() if u.created_at else None,
            }
            for u in users
        ],
    }


@router.patch("/users/{target_user_id}/role")
def admin_update_user_role(
    target_user_id: str,
    req: AdminUpdateRoleRequest,
    request: Request,
    admin_user: UserModel = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Updates the administrative role for a user."""
    target = db.query(UserModel).filter(UserModel.id == target_user_id).first()
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target user not found.")

    old_role = target.role
    target.role = req.role
    record_audit_log(
        db,
        action="admin_change_role",
        user_id=admin_user.id,
        target_type="user",
        target_id=target.id,
        ip_address=get_client_ip(request),
        metadata={"old_role": old_role, "new_role": req.role},
    )
    db.commit()
    db.refresh(target)
    return {"ok": True, "user_id": target.id, "role": target.role}


class AdminTestEmailRequest(BaseModel):
    to_email: str = Field(..., min_length=5, max_length=120)


@router.post("/test-email")
def admin_test_email(
    req: AdminTestEmailRequest,
    admin_user: UserModel = Depends(require_admin),  # noqa: ARG001
):
    """Sends a diagnostic test email and returns detailed connection and error telemetry."""
    from backend.services.email_service import diagnose_email_delivery
    return diagnose_email_delivery(req.to_email.strip().lower())


class AdminResetUserPasswordRequest(BaseModel):
    new_password: Optional[str] = None


@router.post("/users/{target_user_id}/reset-password")
def admin_reset_user_password(
    target_user_id: str,
    req: AdminResetUserPasswordRequest,
    request: Request,
    admin_user: UserModel = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Admin-assisted password reset for users who forgot their credentials."""
    import uuid
    from backend.security import hash_password, validate_password_strength

    target = db.query(UserModel).filter(UserModel.id == target_user_id).first()
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target user not found.")

    new_pass = req.new_password.strip() if (req.new_password and req.new_password.strip()) else f"SciMatrix#{uuid.uuid4().hex[:6]}"
    validate_password_strength(new_pass)
    target.password_hash = hash_password(new_pass)
    record_audit_log(
        db,
        action="admin_reset_password",
        user_id=admin_user.id,
        target_type="user",
        target_id=target.id,
        ip_address=get_client_ip(request),
        metadata={"user_email": target.email},
    )
    db.commit()
    db.refresh(target)
    return {"ok": True, "user_id": target.id, "email": target.email, "temporary_password": new_pass}


class AdminUpdatePackageRequest(BaseModel):
    enabled: Optional[bool] = None
    name: Optional[str] = Field(default=None, min_length=2, max_length=140)
    badge: Optional[str] = Field(default=None, max_length=64)
    description: Optional[str] = Field(default=None, max_length=500)
    amount_inr: Optional[float] = Field(default=None, ge=0, le=500000)
    regular_inr: Optional[float] = Field(default=None, ge=0, le=500000)
    student_amount_inr: Optional[float] = Field(default=None, ge=0, le=500000)
    credits: Optional[int] = Field(default=None, ge=0, le=5000)
    monthly_quota: Optional[int] = Field(default=None, ge=0, le=5000)
    search_credits: Optional[int] = Field(default=None, ge=0, le=100000)
    studio_credits: Optional[int] = Field(default=None, ge=0, le=100000)
    audit_credits: Optional[int] = Field(default=None, ge=0, le=100000)
    studio_pass_days: Optional[int] = Field(default=None, ge=0, le=3650)
    custom_queries_per_session: Optional[int] = Field(default=None, ge=0, le=200)


class AdminUpdateFeaturesRequest(BaseModel):
    feature_flags: Optional[Dict[str, bool]] = None
    quota_limits: Optional[Dict[str, int]] = None
    student_discount_percent: Optional[int] = Field(default=None, ge=0, le=90)
    announcement_banner: Optional[str] = Field(default=None, max_length=500)


@router.get("/config")
def admin_get_platform_config(
    admin_user: UserModel = Depends(require_admin),  # noqa: ARG001
    db: Session = Depends(get_db),
):
    """Returns full live pricing catalog (including disabled/legacy plans), feature flags, and quotas."""
    from backend.services.platform_config_service import get_effective_catalog

    catalog = get_effective_catalog(db=db, include_disabled=True)
    catalog["unit_cost_benchmarks"] = {
        "cold_20p_section_inr": 5.45,
        "warm_40pct_20p_section_inr": 3.66,
        "payu_fee_pct": 2.3,
    }
    return catalog


@router.put("/config/packages/{package_code}")
def admin_update_package_config(
    package_code: str,
    req: AdminUpdatePackageRequest,
    request: Request,
    admin_user: UserModel = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Updates dynamic pricing, enabled toggle, badge, description, and entitlements for a billing package."""
    from backend.services.platform_config_service import update_package_override

    updates = req.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No package fields provided to update.")
    try:
        updated_pkg = update_package_override(
            db=db,
            package_code=package_code,
            updates=updates,
            admin_user_id=admin_user.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    record_audit_log(
        db,
        action="admin_update_package_config",
        user_id=admin_user.id,
        target_type="package",
        target_id=package_code,
        ip_address=get_client_ip(request),
        metadata=updates,
    )
    db.commit()
    return {"ok": True, "package": updated_pkg}


@router.put("/config/features")
def admin_update_features_and_limits(
    req: AdminUpdateFeaturesRequest,
    request: Request,
    admin_user: UserModel = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Updates live platform feature flags, numeric quota limits, student discount %, and announcement banner."""
    from backend.services.platform_config_service import update_platform_features_and_limits

    quotas = dict(req.quota_limits or {})
    if req.student_discount_percent is not None:
        quotas["student_discount_percent"] = req.student_discount_percent

    try:
        catalog = update_platform_features_and_limits(
            db=db,
            feature_flags=req.feature_flags,
            quota_limits=quotas if quotas else None,
            announcement_banner=req.announcement_banner,
            admin_user_id=admin_user.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    record_audit_log(
        db,
        action="admin_update_features_config",
        user_id=admin_user.id,
        target_type="platform_config",
        target_id="features_and_quotas",
        ip_address=get_client_ip(request),
        metadata=req.model_dump(exclude_unset=True),
    )
    db.commit()
    return {"ok": True, **catalog}


@router.post("/config/reset")
def admin_reset_platform_config(
    request: Request,
    admin_user: UserModel = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Resets all Admin pricing, feature flag, and quota overrides back to factory defaults."""
    from backend.services.platform_config_service import reset_platform_config

    catalog = reset_platform_config(db=db, admin_user_id=admin_user.id)
    record_audit_log(
        db,
        action="admin_reset_platform_config",
        user_id=admin_user.id,
        target_type="platform_config",
        target_id="all",
        ip_address=get_client_ip(request),
    )
    db.commit()
    return {"ok": True, **catalog}


