"""Server-authoritative Razorpay Billing, HMAC Webhook Verification, and Atomic Credit/Quota Entitlements."""

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import logging
import secrets
import uuid
from typing import Any, Dict, Optional

from fastapi import HTTPException, status
import httpx
from sqlalchemy.orm import Session

from backend import config
from backend.models import (
    PaymentOrderModel,
    SessionModel,
    SubscriptionModel,
    UserModel,
    WebhookEventModel,
    utcnow,
)
from backend.security import record_audit_log

logger = logging.getLogger("scimatrix.billing")
RAZORPAY_API_BASE = "https://api.razorpay.com/v1"


class BillingNotConfiguredError(RuntimeError):
    """Raised when payment gateway credentials are not configured."""


def is_razorpay_configured() -> bool:
    return bool(config.RAZORPAY_KEY_ID and config.RAZORPAY_KEY_SECRET)


def is_billing_configured() -> bool:
    return bool(
        (config.PAYU_MERCHANT_KEY and config.PAYU_MERCHANT_SALT)
        or (config.RAZORPAY_KEY_ID and config.RAZORPAY_KEY_SECRET)
    )


def _generate_invoice_number() -> str:
    date_part = datetime.now(timezone.utc).strftime("%Y%m%d")
    rand_part = secrets.token_hex(3).upper()
    return f"INV-{date_part}-{rand_part}"


def verify_razorpay_payment_signature(order_id: str, payment_id: str, signature: str, secret: str) -> bool:
    """Verifies Razorpay checkout HMAC-SHA256 signature in constant time."""
    if not (order_id and payment_id and signature and secret):
        return False
    message = f"{order_id}|{payment_id}".encode("utf-8")
    expected = hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.strip())


def verify_razorpay_webhook_signature(raw_body: bytes, signature: str, webhook_secret: str) -> bool:
    """Verifies Razorpay X-Razorpay-Signature header over raw request bytes."""
    if not (raw_body and signature and webhook_secret):
        return False
    expected = hmac.new(webhook_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.strip())


def get_billing_package(package_code: str, db: Optional[Session] = None) -> Optional[Dict[str, Any]]:
    """Looks up a billing package across v1 and v3 extended catalogs merged with live Admin overrides."""
    from backend.services.platform_config_service import get_effective_package

    return get_effective_package(package_code, db=db)


def validate_package_eligibility(user: UserModel, pkg: Dict[str, Any]) -> None:
    """Enforces package availability, one-time welcome pass, and verified student discount eligibility."""
    if pkg.get("admin_disabled"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"The '{pkg.get('name', pkg.get('code'))}' package is currently disabled by administrator.",
        )
    if pkg.get("one_time_per_user") and bool(user.welcome_pass_used):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="First-Time Welcome Pass can only be claimed once per account.",
        )
    if pkg.get("requires_student_verified"):
        if not bool(user.student_verified):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Student ID or academic email verification is required for the 30% Student Discount.",
            )
        ver_until = user.student_verified_until
        if ver_until is not None:
            if ver_until.tzinfo is None:
                ver_until = ver_until.replace(tzinfo=timezone.utc)
            if ver_until <= utcnow():
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Your student verification has expired. Please re-verify your academic status.",
                )


def grant_package_wallet_entitlements(
    user: UserModel,
    pkg: Dict[str, Any],
    now: Optional[datetime] = None,
) -> None:
    """Atomically adds v1/v3 package wallet credits, extends Studio pass expiry, and marks one-time pass."""
    cur_now = now or utcnow()
    if cur_now.tzinfo is None:
        cur_now = cur_now.replace(tzinfo=timezone.utc)

    credits = int(pkg.get("credits") or 0)
    if credits > 0:
        user.full_review_credits = (user.full_review_credits or 0) + credits

    search_c = int(pkg.get("search_credits") or 0)
    if search_c > 0:
        user.search_credits = (user.search_credits or 0) + search_c

    studio_c = int(pkg.get("studio_credits") or 0)
    if studio_c > 0:
        user.studio_credits = (user.studio_credits or 0) + studio_c

    audit_c = int(pkg.get("audit_credits") or 0)
    if audit_c > 0:
        user.audit_credits = (user.audit_credits or 0) + audit_c

    pass_days = int(pkg.get("studio_pass_days") or 0)
    if pass_days > 0:
        existing = user.studio_pass_expires_at
        if existing and existing.tzinfo is None:
            existing = existing.replace(tzinfo=timezone.utc)
        base_dt = existing if (existing is not None and existing > cur_now) else cur_now
        user.studio_pass_expires_at = base_dt + timedelta(days=pass_days)

    if pkg.get("one_time_per_user"):
        user.welcome_pass_used = True


async def create_razorpay_order(
    db: Session,
    user: UserModel,
    package_code: str,
    ip_address: Optional[str] = None,
) -> Dict[str, Any]:
    """Creates a server-priced Razorpay Order for a credit pack."""
    pkg = get_billing_package(package_code, db=db)
    if not pkg or pkg["kind"] != "credit_pack":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported credit package.")
    validate_package_eligibility(user, pkg)

    if not is_billing_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Payment gateway is not configured on this server.",
        )

    receipt_id = f"rcpt_{uuid.uuid4().hex[:18]}"
    payload = {
        "amount": pkg["amount_paise"],
        "currency": pkg["currency"],
        "receipt": receipt_id,
        "notes": {
            "user_id": user.id,
            "package_code": package_code,
        },
    }

    async with httpx.AsyncClient(timeout=20.0, auth=(config.RAZORPAY_KEY_ID, config.RAZORPAY_KEY_SECRET)) as client:
        resp = await client.post(f"{RAZORPAY_API_BASE}/orders", json=payload)
        if resp.status_code >= 400:
            logger.error("Razorpay order creation failed (%s): %s", resp.status_code, resp.text[:300])
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Unable to initialize payment order with payment gateway.",
            )
        rzp_order = resp.json()

    order_row = PaymentOrderModel(
        id=str(uuid.uuid4()),
        user_id=user.id,
        package_code=package_code,
        amount_paise=pkg["amount_paise"],
        currency=pkg["currency"],
        credits_granted=int(pkg.get("credits") or 0),
        provider="razorpay",
        provider_order_id=rzp_order["id"],
        status="created",
        entitlement_applied=False,
    )
    db.add(order_row)
    record_audit_log(
        db,
        action="order_created",
        user_id=user.id,
        target_type="payment_order",
        target_id=order_row.id,
        ip_address=ip_address,
        metadata={"package_code": package_code, "amount_paise": pkg["amount_paise"]},
    )
    db.commit()

    return {
        "order_id": order_row.id,
        "razorpay_key_id": config.RAZORPAY_KEY_ID,
        "razorpay_order_id": order_row.provider_order_id,
        "amount_paise": order_row.amount_paise,
        "currency": order_row.currency,
        "package_name": pkg["name"],
    }


def apply_verified_order_entitlement(
    db: Session,
    order: PaymentOrderModel,
    payment_id: str,
    signature: Optional[str] = None,
    ip_address: Optional[str] = None,
) -> bool:
    """Idempotently applies credits and v3 wallet entitlements for a verified order. Returns True if newly applied."""
    if order.entitlement_applied and order.status == "paid":
        return False

    user = db.query(UserModel).filter(UserModel.id == order.user_id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order owner not found.")

    now = utcnow()
    order.provider_payment_id = payment_id
    if signature:
        order.provider_signature = signature
    order.status = "paid"
    order.entitlement_applied = True
    order.paid_at = now
    if not order.invoice_number:
        order.invoice_number = _generate_invoice_number()

    pkg = get_billing_package(order.package_code, db=db)
    if pkg:
        grant_package_wallet_entitlements(user, pkg, now=now)
        pkg_credits = int(pkg.get("credits") or 0)
        if order.credits_granted != pkg_credits:
            user.full_review_credits = max(0, (user.full_review_credits or 0) + (order.credits_granted - pkg_credits))
    else:
        user.full_review_credits = (user.full_review_credits or 0) + order.credits_granted
    record_audit_log(
        db,
        action="payment_verified",
        user_id=user.id,
        target_type="payment_order",
        target_id=order.id,
        ip_address=ip_address,
        metadata={
            "provider_order_id": order.provider_order_id,
            "provider_payment_id": payment_id,
            "credits_granted": order.credits_granted,
            "invoice_number": order.invoice_number,
        },
    )
    db.commit()
    return True


async def create_razorpay_subscription(
    db: Session,
    user: UserModel,
    ip_address: Optional[str] = None,
) -> Dict[str, Any]:
    """Creates a Razorpay recurring subscription for the Pro Researcher Monthly tier."""
    if not is_billing_configured() or not config.RAZORPAY_PRO_PLAN_ID:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Recurring subscription plan is not configured on this server.",
        )

    existing_active = (
        db.query(SubscriptionModel)
        .filter(SubscriptionModel.user_id == user.id, SubscriptionModel.status == "active")
        .first()
    )
    if existing_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You already have an active Pro Monthly subscription.",
        )

    payload = {
        "plan_id": config.RAZORPAY_PRO_PLAN_ID,
        "total_count": 12,
        "quantity": 1,
        "customer_notify": 1,
        "notes": {"user_id": user.id, "plan_code": "pro_monthly_299"},
    }
    async with httpx.AsyncClient(timeout=20.0, auth=(config.RAZORPAY_KEY_ID, config.RAZORPAY_KEY_SECRET)) as client:
        resp = await client.post(f"{RAZORPAY_API_BASE}/subscriptions", json=payload)
        if resp.status_code >= 400:
            logger.error("Razorpay subscription creation failed (%s): %s", resp.status_code, resp.text[:300])
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Unable to initialize subscription with payment gateway.",
            )
        rzp_sub = resp.json()

    sub_row = SubscriptionModel(
        id=str(uuid.uuid4()),
        user_id=user.id,
        provider="razorpay",
        provider_subscription_id=rzp_sub["id"],
        plan_code="pro_monthly_299",
        status="created",
        monthly_quota=config.PRO_MONTHLY_FULL_QUOTA,
        quota_used=0,
    )
    db.add(sub_row)
    record_audit_log(
        db,
        action="subscription_created",
        user_id=user.id,
        target_type="subscription",
        target_id=sub_row.id,
        ip_address=ip_address,
    )
    db.commit()

    return {
        "subscription_id": sub_row.id,
        "razorpay_key_id": config.RAZORPAY_KEY_ID,
        "razorpay_subscription_id": sub_row.provider_subscription_id,
    }


def process_razorpay_webhook_event(
    db: Session,
    raw_body: bytes,
    signature_header: str,
    event_id_header: Optional[str],
) -> Dict[str, Any]:
    """Verifies Razorpay webhook HMAC, deduplicates event_id, and updates orders/subscriptions."""
    if not config.RAZORPAY_WEBHOOK_SECRET:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Webhook secret is not configured.",
        )

    if not verify_razorpay_webhook_signature(raw_body, signature_header, config.RAZORPAY_WEBHOOK_SECRET):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid webhook signature.")

    data = json.loads(raw_body.decode("utf-8"))
    event_type = str(data.get("event") or "unknown")
    dedup_key = (
        (event_id_header or "").strip()
        or hashlib.sha256(raw_body).hexdigest()
    )

    already_seen = db.query(WebhookEventModel).filter(WebhookEventModel.event_id == dedup_key).first()
    if already_seen:
        return {"ok": True, "duplicate": True, "event": event_type}

    db.add(
        WebhookEventModel(
            provider="razorpay",
            event_id=dedup_key,
            event_type=event_type,
            payload_json=raw_body.decode("utf-8"),
            status="processed",
        )
    )
    db.flush()

    payload_obj = data.get("payload") or {}
    if event_type in {"order.paid", "payment.captured"}:
        payment_entity = (payload_obj.get("payment") or {}).get("entity") or {}
        order_entity = (payload_obj.get("order") or {}).get("entity") or {}
        rzp_order_id = order_entity.get("id") or payment_entity.get("order_id")
        rzp_payment_id = payment_entity.get("id") or f"pay_{dedup_key[:14]}"
        if rzp_order_id:
            order = (
                db.query(PaymentOrderModel)
                .filter(PaymentOrderModel.provider_order_id == rzp_order_id)
                .first()
            )
            if order:
                apply_verified_order_entitlement(db, order, rzp_payment_id)
                return {"ok": True, "duplicate": False, "event": event_type}

    elif event_type == "payment.failed":
        payment_entity = (payload_obj.get("payment") or {}).get("entity") or {}
        rzp_order_id = payment_entity.get("order_id")
        if rzp_order_id:
            order = (
                db.query(PaymentOrderModel)
                .filter(PaymentOrderModel.provider_order_id == rzp_order_id)
                .first()
            )
            if order and not order.entitlement_applied:
                order.status = "failed"

    elif event_type.startswith("subscription."):
        sub_entity = (payload_obj.get("subscription") or {}).get("entity") or {}
        rzp_sub_id = sub_entity.get("id")
        if rzp_sub_id:
            sub = (
                db.query(SubscriptionModel)
                .filter(SubscriptionModel.provider_subscription_id == rzp_sub_id)
                .first()
            )
            if sub:
                user = db.query(UserModel).filter(UserModel.id == sub.user_id).first()
                now = utcnow()
                if event_type in {"subscription.activated", "subscription.charged"}:
                    sub.status = "active"
                    sub.quota_used = 0
                    sub.current_period_start = now
                    sub.current_period_end = now + timedelta(days=30)
                    if user:
                        user.plan_tier = "pro_monthly"
                elif event_type in {"subscription.cancelled", "subscription.completed", "subscription.halted"}:
                    sub.status = event_type.split(".")[1]
                    if user and sub.status in {"cancelled", "completed", "halted"}:
                        user.plan_tier = "free"

    db.commit()
    return {"ok": True, "duplicate": False, "event": event_type}


# =====================================================================
# Session Entitlement Enforcement & Failure Refund
# =====================================================================

def get_active_subscription(db: Session, user_id: str) -> Optional[SubscriptionModel]:
    now = utcnow()
    sub = (
        db.query(SubscriptionModel)
        .filter(
            SubscriptionModel.user_id == user_id,
            SubscriptionModel.status.in_(["active", "past_due"]),
        )
        .order_by(SubscriptionModel.created_at.desc())
        .first()
    )
    if not sub:
        return None

    end_dt = sub.current_period_end
    if end_dt and end_dt.tzinfo is None:
        end_dt = end_dt.replace(tzinfo=timezone.utc)

    grace_dt = sub.grace_until
    if grace_dt and grace_dt.tzinfo is None:
        grace_dt = grace_dt.replace(tzinfo=timezone.utc)

    effective_end = grace_dt if (grace_dt and (not end_dt or grace_dt > end_dt)) else end_dt
    if effective_end and effective_end <= now:
        sub.status = "expired"
        sub.ended_at = now
        sub.next_billing_at = None
        db.flush()
        return None
    return sub


def reserve_session_entitlement(db: Session, user: UserModel, session_obj: SessionModel) -> str:
    """
    Verifies and atomically deducts entitlement before running AI analysis.
    Never grants paid Full Mode without verified server-side credit, active Pro subscription, or admin role.
    """
    if session_obj.entitlement_consumed and session_obj.entitlement_source:
        return session_obj.entitlement_source

    if user.role == "admin":
        session_obj.entitlement_source = "admin"
        session_obj.entitlement_consumed = True
        db.flush()
        return "admin"

    active_sub = get_active_subscription(db, user.id)

    if session_obj.mode == "quick":
        if active_sub is not None:
            session_obj.entitlement_source = "subscription"
            session_obj.entitlement_consumed = True
            db.flush()
            return "subscription"
        if user.free_quick_runs_remaining > 0:
            user.free_quick_runs_remaining -= 1
            session_obj.entitlement_source = "free_trial"
            session_obj.entitlement_consumed = True
            db.flush()
            return "free_trial"
        if user.full_review_credits > 0:
            user.full_review_credits -= 1
            session_obj.entitlement_source = "credit"
            session_obj.entitlement_consumed = True
            db.flush()
            return "credit"
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail="No remaining Quick Runs or Full Review credits. Purchase a ₹19 Full Review credit or upgrade to Pro Monthly.",
        )

    # Full Literature Review mode (up to 20 papers, 20 columns, 2 reruns, stress-test)
    if active_sub is not None and active_sub.quota_used < active_sub.monthly_quota:
        active_sub.quota_used += 1
        session_obj.entitlement_source = "subscription"
        session_obj.entitlement_consumed = True
        db.flush()
        return "subscription"

    if user.full_review_credits > 0:
        user.full_review_credits -= 1
        session_obj.entitlement_source = "credit"
        session_obj.entitlement_consumed = True
        db.flush()
        return "credit"

    raise HTTPException(
        status_code=status.HTTP_402_PAYMENT_REQUIRED,
        detail="Full Literature Review requires 1 Full Review credit (₹19) or an active Pro Monthly plan.",
    )


def refund_session_entitlement(db: Session, session_obj: SessionModel) -> None:
    """Restores a reserved credit/trial/quota if upstream AI processing fails completely."""
    if not session_obj.entitlement_consumed or not session_obj.entitlement_source:
        return
    user = db.query(UserModel).filter(UserModel.id == session_obj.user_id).first()
    src = session_obj.entitlement_source
    if user:
        if src == "credit":
            user.full_review_credits += 1
        elif src == "free_trial":
            user.free_quick_runs_remaining += 1
        elif src == "subscription":
            sub = get_active_subscription(db, user.id)
            if sub and sub.quota_used > 0:
                sub.quota_used -= 1
    session_obj.entitlement_consumed = False
    session_obj.entitlement_source = None
    db.flush()

