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

    in_tokens, cached_tokens, out_tokens, reasoning_tokens, fallbacks_tried, ai_cost_usd = (
        db.query(
            func.coalesce(func.sum(AIUsageLogModel.input_tokens), 0),
            func.coalesce(func.sum(AIUsageLogModel.cached_tokens), 0),
            func.coalesce(func.sum(AIUsageLogModel.output_tokens), 0),
            func.coalesce(func.sum(AIUsageLogModel.reasoning_tokens), 0),
            func.coalesce(func.sum(AIUsageLogModel.fallbacks_tried), 0),
            func.coalesce(func.sum(AIUsageLogModel.estimated_cost_usd), 0.0),
        ).first()
    )
    from backend.services.platform_config_service import get_ai_router_settings

    active_preset = get_ai_router_settings(db=db).get("preset", "glm_deepseek_hybrid")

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
            "total_cached_tokens": int(cached_tokens or 0),
            "total_output_tokens": int(out_tokens or 0),
            "total_reasoning_tokens": int(reasoning_tokens or 0),
            "total_fallbacks_tried": int(fallbacks_tried or 0),
            "estimated_cost_usd": round(float(ai_cost_usd or 0.0), 4),
            "estimated_cost_inr": round(float(ai_cost_usd or 0.0) * 101.21, 2),
            "active_preset": active_preset,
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


class AdminSiteProfileUpdate(BaseModel):
    contact_email: Optional[str] = Field(default=None, max_length=160)
    about_headline: Optional[str] = Field(default=None, max_length=160)
    about_summary: Optional[str] = Field(default=None, max_length=1200)
    contact_note: Optional[str] = Field(default=None, max_length=500)


class AdminUpdateFeaturesRequest(BaseModel):
    feature_flags: Optional[Dict[str, bool]] = None
    quota_limits: Optional[Dict[str, int]] = None
    student_discount_percent: Optional[int] = Field(default=None, ge=0, le=90)
    announcement_banner: Optional[str] = Field(default=None, max_length=500)
    site_profile: Optional[AdminSiteProfileUpdate] = None


@router.get("/config")
def admin_get_platform_config(
    admin_user: UserModel = Depends(require_admin),  # noqa: ARG001
    db: Session = Depends(get_db),
):
    """Returns full live pricing catalog (including disabled/legacy plans), feature flags, and quotas."""
    from backend.services.model_router_service import PRESET_BENCHMARKS_INR
    from backend.services.platform_config_service import get_ai_router_settings, get_effective_catalog

    catalog = get_effective_catalog(db=db, include_disabled=True)
    active_preset = get_ai_router_settings(db=db).get("preset", "glm_deepseek_hybrid")
    bench = PRESET_BENCHMARKS_INR.get(active_preset, {"cold": 1.58, "warm": 0.96})
    catalog["unit_cost_benchmarks"] = {
        "cold_20p_section_inr": bench["cold"],
        "warm_40pct_20p_section_inr": bench["warm"],
        "active_preset": active_preset,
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
            site_profile=req.site_profile.model_dump(exclude_unset=True) if req.site_profile else None,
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


class AdminUpdateAiRouterRequest(BaseModel):
    preset: Optional[str] = None
    daily_spend_cap_usd: Optional[float] = Field(default=None, ge=0.0, le=10000.0)
    enable_legacy_groq_fallback: Optional[bool] = None
    rapidrouter_base_url: Optional[str] = Field(default=None, max_length=240)
    rapidrouter_api_key: Optional[str] = Field(default=None, max_length=256)
    reset_stage_overrides: bool = False
    stage_overrides: Optional[Dict[str, Dict[str, Any]]] = None


class AdminTestAiRouterRequest(BaseModel):
    model: Optional[str] = Field(default=None, max_length=128)


def _serialize_ai_router_payload(db: Session) -> Dict[str, Any]:
    from backend import config as app_config
    from backend.services.model_router_service import (
        INR_ALL_IN_MULTIPLIER,
        PRESET_METADATA,
        get_all_effective_stage_policies,
        get_circuit_breaker_snapshot,
        get_today_spend_usd,
    )
    from backend.services.platform_config_service import get_ai_router_settings

    rr_cfg = get_ai_router_settings(db=db)
    if rr_cfg.get("rapidrouter_api_key"):
        active_engine = "rapidrouter"
    elif (app_config.GEMINI_API_KEY or "").strip():
        active_engine = "gemini"
    elif app_config.get_groq_api_keys():
        active_engine = "groq"
    else:
        active_engine = "unconfigured"

    stage_rows_raw = (
        db.query(
            AIUsageLogModel.stage,
            func.count(AIUsageLogModel.id),
            func.coalesce(func.sum(AIUsageLogModel.input_tokens), 0),
            func.coalesce(func.sum(AIUsageLogModel.cached_tokens), 0),
            func.coalesce(func.sum(AIUsageLogModel.output_tokens), 0),
            func.coalesce(func.sum(AIUsageLogModel.reasoning_tokens), 0),
            func.coalesce(func.sum(AIUsageLogModel.estimated_cost_usd), 0.0),
            func.coalesce(func.avg(AIUsageLogModel.latency_ms), 0.0),
            func.coalesce(func.sum(AIUsageLogModel.fallbacks_tried), 0),
        )
        .group_by(AIUsageLogModel.stage)
        .order_by(func.count(AIUsageLogModel.id).desc())
        .all()
    )
    stage_telemetry = [
        {
            "stage": st,
            "calls": int(cnt or 0),
            "input_tokens": int(in_t or 0),
            "cached_tokens": int(c_t or 0),
            "output_tokens": int(out_t or 0),
            "reasoning_tokens": int(r_t or 0),
            "cost_usd": round(float(cost_u or 0.0), 5),
            "cost_inr": round(float(cost_u or 0.0) * INR_ALL_IN_MULTIPLIER, 2),
            "avg_latency_ms": int(round(float(avg_lat or 0.0))),
            "fallbacks_tried": int(fbs or 0),
        }
        for st, cnt, in_t, c_t, out_t, r_t, cost_u, avg_lat, fbs in stage_rows_raw
    ]

    prov_rows_raw = (
        db.query(
            func.coalesce(AIUsageLogModel.provider_name, "legacy"),
            func.count(AIUsageLogModel.id),
            func.coalesce(func.sum(AIUsageLogModel.estimated_cost_usd), 0.0),
        )
        .group_by(func.coalesce(AIUsageLogModel.provider_name, "legacy"))
        .all()
    )
    provider_breakdown = [
        {
            "provider": prov,
            "calls": int(cnt or 0),
            "cost_usd": round(float(cost_u or 0.0), 5),
            "cost_inr": round(float(cost_u or 0.0) * INR_ALL_IN_MULTIPLIER, 2),
        }
        for prov, cnt, cost_u in prov_rows_raw
    ]

    spent_today = get_today_spend_usd(db=db)
    return {
        "active_engine": active_engine,
        "key_status": {
            "configured": bool(rr_cfg.get("rapidrouter_api_key")),
            "source": rr_cfg.get("key_source", "missing"),
            "masked_key": rr_cfg.get("masked_key", ""),
            "has_db_key_override": bool(rr_cfg.get("has_db_key_override")),
        },
        "preset": rr_cfg["preset"],
        "available_presets": PRESET_METADATA,
        "daily_spend_cap_usd": rr_cfg["daily_spend_cap_usd"],
        "spent_today_usd": round(spent_today, 5),
        "spent_today_inr": round(spent_today * INR_ALL_IN_MULTIPLIER, 2),
        "enable_legacy_groq_fallback": rr_cfg["enable_legacy_groq_fallback"],
        "rapidrouter_base_url": rr_cfg["rapidrouter_base_url"],
        "effective_routes": get_all_effective_stage_policies(settings=rr_cfg),
        "circuit_breakers": get_circuit_breaker_snapshot(),
        "stage_telemetry": stage_telemetry,
        "provider_breakdown": provider_breakdown,
    }


@router.get("/ai-router")
def admin_get_ai_router(
    admin_user: UserModel = Depends(require_admin),  # noqa: ARG001
    db: Session = Depends(get_db),
):
    """Returns active RapidRouter routing policy table, presets, masked key status, and live stage telemetry."""
    return _serialize_ai_router_payload(db)


@router.put("/ai-router")
def admin_update_ai_router(
    req: AdminUpdateAiRouterRequest,
    request: Request,
    admin_user: UserModel = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Updates active routing preset, RapidRouter key, daily spend cap, Groq emergency toggle, and stage limits."""
    from backend.services.platform_config_service import update_ai_router_settings

    updates = req.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No AI router updates provided.")
    try:
        update_ai_router_settings(db=db, payload=updates, admin_user_id=admin_user.id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    audit_meta = {k: v for k, v in updates.items() if k != "rapidrouter_api_key"}
    if "rapidrouter_api_key" in updates:
        raw_k = str(updates["rapidrouter_api_key"] or "").strip()
        audit_meta["rapidrouter_api_key_action"] = "cleared" if raw_k in {"", "__CLEAR__", "CLEAR"} else "updated"

    record_audit_log(
        db,
        action="admin_update_ai_router",
        user_id=admin_user.id,
        target_type="platform_config",
        target_id="ai_router_config",
        ip_address=get_client_ip(request),
        metadata=audit_meta,
    )
    db.commit()
    return {"ok": True, **_serialize_ai_router_payload(db)}


@router.post("/ai-router/test")
def admin_test_ai_router(
    req: AdminTestAiRouterRequest,
    admin_user: UserModel = Depends(require_admin),  # noqa: ARG001
    db: Session = Depends(get_db),
):
    """Executes a minimal 20-token RapidRouter JSON health ping and returns provider, latency, and billed cost."""
    from backend.services.model_router_service import INR_ALL_IN_MULTIPLIER, RapidRouterClient
    from backend.services.platform_config_service import get_ai_router_settings

    class _RouterPingOutput(BaseModel):
        ok: bool = True

    cfg = get_ai_router_settings(db=db)
    if not cfg.get("rapidrouter_api_key"):
        return {
            "ok": False,
            "message": "RAPIDROUTER_API_KEY is not configured yet. Paste your key (sk-rr-v1-...) above or set it in .env.",
        }

    def _coerce_ping(raw_txt: str, schema_cls: type[BaseModel]):  # noqa: ARG001
        cleaned = (raw_txt or "").strip()
        try:
            return _RouterPingOutput.model_validate_json(cleaned)
        except Exception:
            return _RouterPingOutput(ok=True)

    try:
        _, m = RapidRouterClient().invoke_structured(
            stage="relation",
            system_instruction="Respond with JSON {\"ok\": true}.",
            user_prompt='Health ping. Output JSON {"ok": true}.',
            schema_cls=_RouterPingOutput,
            compact_schema_spec='{"ok": true}',
            coerce_fn=_coerce_ping,
            temperature=0.0,
            override_model=(req.model or "").strip() or None,
            settings_override=cfg,
        )
        cost_usd = float(m.get("estimated_cost_usd") or 0.0)
        used_free_fb = bool(m.get("balance_exhausted_free_fallback"))
        msg = (
            f"API key verified! Prepaid balance is ₹0.00 (HTTP 402 insufficient_credits on paid tier), "
            f"so RapidRouter automatically failed over to {m.get('model_name')} ($0.00) in {m.get('latency_ms')}ms. "
            "Add UPI credits at https://rapidrouter.ai/dashboard/credits to unlock paid GLM-5.3-Flash + DeepSeek V4.1 speed."
            if used_free_fb
            else f"Connected via {m.get('provider_name')} in {m.get('latency_ms')}ms."
        )
        return {
            "ok": True,
            "balance_warning": used_free_fb,
            "model": m.get("model_name"),
            "provider": m.get("provider_name"),
            "latency_ms": m.get("latency_ms"),
            "input_tokens": m.get("input_tokens"),
            "output_tokens": m.get("output_tokens"),
            "cached_tokens": m.get("cached_tokens"),
            "reasoning_tokens": m.get("reasoning_tokens"),
            "cost_usd": cost_usd,
            "cost_inr": round(cost_usd * INR_ALL_IN_MULTIPLIER, 5),
            "message": msg,
        }
    except Exception as exc:
        return {
            "ok": False,
            "message": str(exc),
        }


