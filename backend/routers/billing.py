"""Billing router: Pricing Catalog, PayU India UPI AutoPay Hosted Checkout, Callbacks, Mandates, Webhooks, Invoices & Legacy Razorpay Orders."""

from datetime import timedelta
import json
from typing import Any, Dict, Optional
from urllib.parse import quote
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend import config
from backend.database import get_db
from backend.models import (
    InvoiceModel,
    PaymentMandateModel,
    PaymentOrderModel,
    PaymentTransactionModel,
    SubscriptionModel,
    UserModel,
    utcnow,
)
from backend.routers.auth import serialize_user
from backend.security import (
    decode_access_token,
    get_client_ip,
    get_current_user,
    rate_limiter,
    record_audit_log,
)
from backend.services.billing_service import (
    apply_verified_order_entitlement,
    create_razorpay_order,
    create_razorpay_subscription,
    get_billing_package,
    grant_package_wallet_entitlements,
    is_billing_configured,
    is_razorpay_configured,
    process_razorpay_webhook_event,
    validate_package_eligibility,
    verify_razorpay_payment_signature,
)
from backend.services.invoice_service import serialize_invoice
from backend.services.payu_service import is_payu_configured
from backend.services.subscription_service import (
    cancel_payu_subscription_and_mandate,
    get_or_reconcile_checkout_status,
    handle_payu_callback,
    initiate_payu_subscription_checkout,
    process_payu_webhook,
    refresh_user_mandate_status,
    serialize_subscription_dashboard,
)

router = APIRouter(prefix="/api/billing", tags=["billing"])


class CreateOrderRequest(BaseModel):
    package_code: str = Field(..., min_length=3, max_length=64)


class VerifyPaymentRequest(BaseModel):
    razorpay_order_id: str = Field(..., min_length=6, max_length=128)
    razorpay_payment_id: str = Field(..., min_length=6, max_length=128)
    razorpay_signature: str = Field(..., min_length=16, max_length=256)


class PayUCheckoutRequest(BaseModel):
    plan_code: str = Field(default="pro_monthly_299", min_length=3, max_length=64)
    phone: Optional[str] = Field(default=None, max_length=24)
    idempotency_key: Optional[str] = Field(default=None, max_length=128)
    return_origin: Optional[str] = Field(default=None, max_length=256)


async def _parse_payu_request_payload(request: Request) -> tuple[Dict[str, Any], bytes]:
    """Parses either application/x-www-form-urlencoded or application/json payloads sent by PayU."""
    raw_body = await request.body()
    content_type = (request.headers.get("content-type") or "").lower()
    if "application/json" in content_type:
        try:
            data = json.loads(raw_body.decode("utf-8")) if raw_body else {}
            if isinstance(data, dict):
                return data, raw_body
        except ValueError:
            pass

    form = await request.form()
    payload: Dict[str, Any] = {k: v for k, v in form.items()}
    if not payload and raw_body:
        try:
            parsed = json.loads(raw_body.decode("utf-8"))
            if isinstance(parsed, dict):
                payload = parsed
        except ValueError:
            pass
    return payload, raw_body


def _is_complimentary_vip(email: Optional[str]) -> bool:
    return bool(email and email.strip().lower() in config.COMPLIMENTARY_VIP_EMAILS)


def _activate_complimentary_pack(
    db: Session,
    user: UserModel,
    plan_code: str,
    ip_address: Optional[str] = None,
) -> Dict[str, Any]:
    """Instantly activates any credit pack or subscription at ₹0 for complimentary VIP accounts."""
    pkg = get_billing_package(plan_code)
    if not pkg:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid billing package.")
    validate_package_eligibility(user, pkg)

    now = utcnow()
    kind = pkg.get("kind")

    if kind == "free_trial":
        user.email_verified = True
        user.free_quick_runs_remaining += max(int(pkg.get("quick_runs") or 1), 1)
        msg = "Complimentary Quick Trial activated (₹0). Added 1 Free Quick Run."
    elif kind == "credit_pack":
        grant_package_wallet_entitlements(user, pkg, now=now)
        credits = int(pkg.get("credits") or 0)
        msg = f"{pkg['name']} activated for free (₹0)."
        if credits > 0:
            msg += f" Added {credits} Full Review credit(s)."
    else:
        # Recurring / pass subscription plan (`fortnight_199`, `fortnight_249`, `pro_monthly_299`, `pro_monthly_349`, `thesis_pass_899`, `pro_yearly_2999`)
        period_days = int(pkg.get("period_days") or 30)
        quota = int(pkg.get("monthly_quota") or 15)
        existing_sub = (
            db.query(SubscriptionModel)
            .filter(
                SubscriptionModel.user_id == user.id,
                SubscriptionModel.status.in_(["active", "past_due"]),
            )
            .first()
        )
        if existing_sub:
            existing_sub.plan_code = plan_code
            existing_sub.status = "active"
            existing_sub.amount_paise = 0
            existing_sub.monthly_quota = quota
            existing_sub.quota_used = 0
            existing_sub.cancel_at_period_end = False
            existing_sub.current_period_start = now
            existing_sub.current_period_end = now + timedelta(days=period_days)
            existing_sub.next_billing_at = now + timedelta(days=period_days)
        else:
            sub = SubscriptionModel(
                id=str(uuid.uuid4()),
                user_id=user.id,
                plan_code=plan_code,
                provider="complimentary_vip",
                status="active",
                amount_paise=0,
                currency="INR",
                billing_interval=pkg.get("billing_cycle") or "MONTHLY",
                monthly_quota=quota,
                quota_used=0,
                current_period_start=now,
                current_period_end=now + timedelta(days=period_days),
                next_billing_at=now + timedelta(days=period_days),
                cancel_at_period_end=False,
            )
            db.add(sub)
        grant_package_wallet_entitlements(user, pkg, now=now)
        user.plan_tier = "pro_yearly" if "yearly" in plan_code.lower() else "pro_monthly"
        msg = f"{pkg['name']} activated for free (₹0). {quota} Full Reviews + Unlimited Quick Reviews unlocked."

    record_audit_log(
        db,
        action="complimentary_vip_pack_activated",
        user_id=user.id,
        ip_address=ip_address,
        metadata={"plan_code": plan_code, "amount_paise": 0},
    )
    db.commit()
    db.refresh(user)
    return {
        "ok": True,
        "free_activated": True,
        "plan_code": plan_code,
        "message": msg,
        "user": serialize_user(db, user),
    }


@router.get("/plans")
def list_billing_plans(request: Request, db: Session = Depends(get_db)):
    """Returns server-authoritative INR pricing packages, v3 modular/bundle catalogs, and gateway availability."""
    payu_ok = is_payu_configured()
    rzp_ok = is_razorpay_configured()

    auth_user: Optional[UserModel] = None
    is_vip = False
    student_verified = False
    auth_header = request.headers.get("authorization") or ""
    if auth_header.lower().startswith("bearer "):
        try:
            payload = decode_access_token(auth_header.split(" ", 1)[1].strip())
            auth_user = db.query(UserModel).filter(UserModel.id == payload.get("sub")).first()
            if auth_user:
                is_vip = _is_complimentary_vip(auth_user.email)
                student_verified = bool(auth_user.student_verified)
        except Exception:
            pass

    packages = []
    for pkg in config.BILLING_PACKAGES.values():
        item = dict(pkg)
        item["amount_inr"] = round(item.get("amount_paise", 0) / 100, 2)
        item["regular_inr"] = round(item.get("regular_paise", 0) / 100, 2)
        if is_vip:
            item["is_complimentary_vip"] = True
        packages.append(item)

    modular_packages = []
    for pkg in config.V3_MODULAR_PACKAGES.values():
        item = dict(pkg)
        item["amount_inr"] = round(item.get("amount_paise", 0) / 100, 2)
        item["regular_inr"] = round(item.get("regular_paise", 0) / 100, 2)
        if pkg.get("one_time_per_user") and auth_user and bool(auth_user.welcome_pass_used):
            item["already_used"] = True
        if is_vip:
            item["is_complimentary_vip"] = True
        modular_packages.append(item)

    bundle_packages = []
    for pkg in config.V3_BUNDLE_PACKAGES.values():
        item = dict(pkg)
        item["amount_inr"] = round(item.get("amount_paise", 0) / 100, 2)
        item["regular_inr"] = round(item.get("regular_paise", 0) / 100, 2)
        if item.get("student_amount_paise") is not None:
            item["student_amount_inr"] = round(item["student_amount_paise"] / 100, 2)
        item["effective_code"] = (
            item["student_code"] if (student_verified and item.get("student_code")) else item["code"]
        )
        item["effective_amount_inr"] = (
            item.get("student_amount_inr", item["amount_inr"]) if student_verified else item["amount_inr"]
        )
        if is_vip:
            item["is_complimentary_vip"] = True
        bundle_packages.append(item)

    return {
        "currency": "INR",
        "billing_configured": True if is_vip else is_billing_configured(),
        "payu_configured": True if is_vip else payu_ok,
        "razorpay_configured": rzp_ok,
        "subscription_gateway": "payu",
        "subscriptions_configured": True if is_vip else bool(payu_ok or (rzp_ok and config.RAZORPAY_PRO_PLAN_ID)),
        "is_complimentary_vip": is_vip,
        "student_verified": student_verified,
        "student_discount_percent": config.STUDENT_DISCOUNT_PERCENT,
        "payu_si_mode": config.PAYU_SI_MODE,
        "enforce_upi_autopay": config.PAYU_ENFORCE_UPI_AUTOPAY,
        "grace_days": config.SUBSCRIPTION_GRACE_DAYS,
        "packages": packages,
        "modular_packages": modular_packages,
        "bundle_packages": bundle_packages,
    }


# =====================================================================
# PayU India UPI AutoPay Hosted Checkout, Callbacks & Mandate Endpoints
# =====================================================================

@router.post("/payu/checkout")
def create_payu_checkout_endpoint(
    req: PayUCheckoutRequest,
    request: Request,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Initiates a PayU India Hosted Checkout UPI AutoPay subscription session."""
    if _is_complimentary_vip(current_user.email):
        return _activate_complimentary_pack(
            db=db,
            user=current_user,
            plan_code=req.plan_code.strip(),
            ip_address=get_client_ip(request),
        )
    rate_limiter.check("payu_checkout", current_user.id, limit=8, window_seconds=60)

    # Detect calling origin (e.g. Vercel deployment) so PayU redirects back to the active frontend
    detected_origin = (
        (req.return_origin or "").strip()
        or (request.headers.get("origin") or "").strip()
        or (
            request.headers.get("referer", "").split("/")[0]
            + "//"
            + request.headers.get("referer", "").split("/")[2]
            if "://" in request.headers.get("referer", "")
            else ""
        )
        or (
            f"{request.headers.get('x-forwarded-proto', 'https')}://{request.headers.get('x-forwarded-host')}"
            if request.headers.get("x-forwarded-host")
            else ""
        )
        or None
    )

    return initiate_payu_subscription_checkout(
        db=db,
        user=current_user,
        plan_code=req.plan_code.strip(),
        phone=req.phone,
        idempotency_key=req.idempotency_key,
        ip_address=get_client_ip(request),
        base_url=detected_origin,
    )


def _build_payment_return_url(txnid: str, state: str, request: Optional[Request] = None) -> str:
    """Builds redirect URL back to the SPA, honoring standalone frontend host (e.g. Vercel) if configured."""
    host_header = (
        request.headers.get("x-forwarded-host")
        or request.headers.get("host")
        if request
        else None
    )
    proto_header = (
        request.headers.get("x-forwarded-proto")
        or "https"
        if request
        else "https"
    )

    if host_header and "onrender.com" not in host_header and "localhost" not in host_header:
        base = f"{proto_header}://{host_header}".rstrip("/")
        return f"{base}/?payment_return={quote(txnid)}&state={quote(state)}"

    base = (
        config.APP_BASE_URL.rstrip("/")
        if config.APP_BASE_URL and not config.APP_BASE_URL.startswith("http://localhost")
        else ""
    )
    return f"{base}/?payment_return={quote(txnid)}&state={quote(state)}"


@router.post("/payu/callback/success")
async def payu_success_callback_endpoint(
    request: Request,
    db: Session = Depends(get_db),
):
    """
    PayU Hosted Checkout `surl` POST callback.
    Never activates a subscription from browser redirect alone: validates reverse SHA-512 hash,
    independently verifies via PayU S2S `verify_payment` + `check_mandate_status`, and issues
    a 303 See Other redirect back to the SPA return view.
    """
    rate_limiter.check("payu_callback", get_client_ip(request), limit=30, window_seconds=60)
    payload, _ = await _parse_payu_request_payload(request)
    txnid = str(payload.get("txnid") or "").strip()
    if not txnid:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Missing txnid in callback.")

    result = await handle_payu_callback(
        db=db,
        payload=payload,
        callback_kind="success",
        ip_address=get_client_ip(request),
    )
    return_url = _build_payment_return_url(txnid, str(result.get("state") or "pending"), request)
    return RedirectResponse(
        url=return_url,
        status_code=status.HTTP_303_SEE_OTHER,
        headers={"X-Payment-State": str(result.get("state") or "pending")},
    )


@router.post("/payu/callback/failure")
async def payu_failure_callback_endpoint(
    request: Request,
    db: Session = Depends(get_db),
):
    """PayU Hosted Checkout `furl` POST callback."""
    rate_limiter.check("payu_callback", get_client_ip(request), limit=30, window_seconds=60)
    payload, _ = await _parse_payu_request_payload(request)
    txnid = str(payload.get("txnid") or "").strip()
    if not txnid:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Missing txnid in callback.")

    result = await handle_payu_callback(
        db=db,
        payload=payload,
        callback_kind="failure",
        ip_address=get_client_ip(request),
    )
    return_url = _build_payment_return_url(txnid, str(result.get("state") or "payment_failed"), request)
    return RedirectResponse(
        url=return_url,
        status_code=status.HTTP_303_SEE_OTHER,
        headers={"X-Payment-State": str(result.get("state") or "payment_failed")},
    )


@router.get("/payu/status/{txnid}")
async def get_payu_checkout_status_endpoint(
    txnid: str,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Polls and reconciles a customer's PayU UPI AutoPay checkout transaction status."""
    rate_limiter.check("payu_status", current_user.id, limit=30, window_seconds=60)
    status_data = await get_or_reconcile_checkout_status(
        db=db,
        user=current_user,
        txnid=txnid,
    )
    db.refresh(current_user)
    status_data["user"] = serialize_user(db, current_user)
    return status_data


@router.get("/subscription")
def get_subscription_dashboard_endpoint(
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Returns current subscription, UPI AutoPay mandate, transaction history, and invoices."""
    return serialize_subscription_dashboard(db, current_user)


@router.post("/mandates/refresh")
async def refresh_mandate_status_endpoint(
    request: Request,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Queries PayU `check_mandate_status` S2S API to sync the customer's UPI AutoPay mandate state."""
    rate_limiter.check("payu_mandate_refresh", current_user.id, limit=10, window_seconds=60)
    return await refresh_user_mandate_status(
        db=db,
        user=current_user,
        ip_address=get_client_ip(request),
    )


@router.post("/subscriptions/cancel")
async def cancel_subscription_endpoint(
    request: Request,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Cancels the customer's recurring subscription and revokes their PayU UPI AutoPay mandate
    via PayU's `upi_mandate_revoke` S2S API while preserving paid access until `current_period_end`.
    """
    rate_limiter.check("billing_cancel", current_user.id, limit=10, window_seconds=60)
    return await cancel_payu_subscription_and_mandate(
        db=db,
        user=current_user,
        ip_address=get_client_ip(request),
    )


@router.post("/webhooks/payu")
async def payu_webhook_endpoint(
    request: Request,
    x_payu_event_id: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    """Processes PayU S2S webhooks with reverse SHA-512 verification and idempotency."""
    rate_limiter.check("payu_webhook", get_client_ip(request), limit=60, window_seconds=60)
    payload, raw_body = await _parse_payu_request_payload(request)
    if not payload:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Empty PayU webhook payload.")
    return await process_payu_webhook(
        db=db,
        payload=payload,
        raw_body=raw_body,
        event_id_header=x_payu_event_id,
        ip_address=get_client_ip(request),
    )


@router.get("/transactions")
def list_user_transactions(
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Lists the authenticated customer's PayU UPI AutoPay transactions."""
    txns = (
        db.query(PaymentTransactionModel)
        .filter(PaymentTransactionModel.user_id == current_user.id)
        .order_by(PaymentTransactionModel.created_at.desc())
        .limit(50)
        .all()
    )
    return {
        "transactions": [
            {
                "id": t.id,
                "payu_txnid": t.payu_txnid,
                "payu_payment_id": t.payu_payment_id,
                "bank_ref_num": t.bank_ref_num,
                "amount_paise": t.amount_paise,
                "amount_inr": round(t.amount_paise / 100.0, 2),
                "currency": t.currency,
                "payment_type": t.payment_type,
                "status": t.status,
                "failure_reason": t.failure_reason,
                "pre_debit_notified_at": t.pre_debit_notified_at.isoformat() if t.pre_debit_notified_at else None,
                "transaction_at": t.transaction_at.isoformat() if t.transaction_at else None,
                "verified_at": t.verified_at.isoformat() if t.verified_at else None,
            }
            for t in txns
        ]
    }


# =====================================================================
# Legacy Credit-Pack Order & Razorpay Endpoints (Backward-Compatible)
# =====================================================================

@router.post("/orders")
async def create_order_endpoint(
    req: CreateOrderRequest,
    request: Request,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rate_limiter.check("billing_orders", current_user.id, limit=10, window_seconds=60)
    return await create_razorpay_order(
        db=db,
        user=current_user,
        package_code=req.package_code.strip(),
        ip_address=get_client_ip(request),
    )


@router.post("/verify-payment")
def verify_payment_endpoint(
    req: VerifyPaymentRequest,
    request: Request,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Verifies Razorpay HMAC-SHA256 payment signature server-side before granting credits.
    Never trusts client-only success callbacks.
    """
    rate_limiter.check("billing_verify", current_user.id, limit=15, window_seconds=60)
    if not config.RAZORPAY_KEY_SECRET:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Payment verification secret is not configured.",
        )

    order = (
        db.query(PaymentOrderModel)
        .filter(
            PaymentOrderModel.provider_order_id == req.razorpay_order_id.strip(),
            PaymentOrderModel.user_id == current_user.id,
        )
        .first()
    )
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment order not found.")

    if not verify_razorpay_payment_signature(
        order_id=req.razorpay_order_id.strip(),
        payment_id=req.razorpay_payment_id.strip(),
        signature=req.razorpay_signature.strip(),
        secret=config.RAZORPAY_KEY_SECRET,
    ):
        record_audit_log(
            db,
            action="payment_signature_invalid",
            user_id=current_user.id,
            target_type="payment_order",
            target_id=order.id,
            ip_address=get_client_ip(request),
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Payment signature verification failed.",
        )

    newly_applied = apply_verified_order_entitlement(
        db=db,
        order=order,
        payment_id=req.razorpay_payment_id.strip(),
        signature=req.razorpay_signature.strip(),
        ip_address=get_client_ip(request),
    )
    db.refresh(current_user)
    db.refresh(order)

    return {
        "ok": True,
        "already_applied": not newly_applied,
        "invoice_number": order.invoice_number,
        "credits_granted": order.credits_granted,
        "user": serialize_user(db, current_user),
    }


@router.post("/subscriptions")
async def create_subscription_endpoint(
    request: Request,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rate_limiter.check("billing_sub", current_user.id, limit=5, window_seconds=60)
    if is_payu_configured():
        return initiate_payu_subscription_checkout(
            db=db,
            user=current_user,
            plan_code="pro_monthly_299",
            phone=current_user.phone,
            ip_address=get_client_ip(request),
        )
    return await create_razorpay_subscription(
        db=db,
        user=current_user,
        ip_address=get_client_ip(request),
    )


@router.post("/webhooks/razorpay")
async def razorpay_webhook_endpoint(
    request: Request,
    x_razorpay_signature: Optional[str] = Header(default=None),
    x_razorpay_event_id: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    if not x_razorpay_signature:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Missing webhook signature header.")
    raw_body = await request.body()
    return process_razorpay_webhook_event(
        db=db,
        raw_body=raw_body,
        signature_header=x_razorpay_signature,
        event_id_header=x_razorpay_event_id,
    )


@router.get("/invoices")
def list_user_invoices(
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Returns unified invoice list combining PayU subscription invoices and one-time credit orders."""
    sub_invoices = (
        db.query(InvoiceModel)
        .filter(InvoiceModel.user_id == current_user.id)
        .order_by(InvoiceModel.issued_at.desc())
        .limit(50)
        .all()
    )
    orders = (
        db.query(PaymentOrderModel)
        .filter(PaymentOrderModel.user_id == current_user.id)
        .order_by(PaymentOrderModel.created_at.desc())
        .limit(50)
        .all()
    )

    combined = [serialize_invoice(inv) for inv in sub_invoices]
    for o in orders:
        combined.append(
            {
                "id": o.id,
                "invoice_number": o.invoice_number,
                "package_code": o.package_code,
                "plan_code": o.package_code,
                "subtotal_paise": o.amount_paise,
                "tax_paise": 0,
                "amount_inr": round(o.amount_paise / 100, 2),
                "amount_paise": o.amount_paise,
                "currency": o.currency,
                "credits_granted": o.credits_granted,
                "status": o.status,
                "provider_order_id": o.provider_order_id,
                "provider_payment_id": o.provider_payment_id,
                "created_at": o.created_at.isoformat() if o.created_at else None,
                "paid_at": o.paid_at.isoformat() if o.paid_at else None,
            }
        )
    combined.sort(key=lambda item: item.get("created_at") or "", reverse=True)
    return {"invoices": combined[:50]}
