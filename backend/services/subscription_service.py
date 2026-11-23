"""PayU UPI AutoPay Checkout, Callback Verification, Mandate Management, Webhooks & Recurring Billing Engine."""

from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import secrets
import uuid
from typing import Any, Dict, List, Optional

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from backend import config
from backend.models import (
    InvoiceModel,
    PaymentMandateModel,
    PaymentTransactionModel,
    SubscriptionModel,
    UserModel,
    WebhookEventModel,
    utcnow,
)
from backend.security import record_audit_log
from backend.services.billing_service import (
    get_billing_package,
    grant_package_wallet_entitlements,
    validate_package_eligibility,
)
from backend.services.email_service import (
    send_mandate_activated_email,
    send_mandate_cancelled_email,
    send_pre_debit_notification_email,
    send_renewal_failed_email,
)
from backend.services.invoice_service import issue_invoice_for_transaction, serialize_invoice
from backend.services.payu_service import (
    build_si_details,
    compute_payu_standard_request_hash,
    compute_payu_subscription_request_hash,
    format_amount_inr,
    generate_payu_txnid,
    get_payu_client,
    is_payu_configured,
    parse_amount_to_paise,
    validate_indian_mobile,
    verify_payu_response_hash,
)

logger = logging.getLogger("scimatrix.subscriptions")


def _ensure_tz(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _period_days_for_interval(billing_interval: str) -> int:
    bi = (billing_interval or "").upper()
    if bi == "YEARLY":
        return 365
    if bi == "QUARTERLY":
        return 90
    if bi == "FORTNIGHTLY":
        return 14
    return 30


def _period_days_for_plan(plan_code: str, billing_interval: str) -> int:
    pkg = get_billing_package(plan_code)
    if pkg and pkg.get("period_days"):
        return int(pkg["period_days"])
    return _period_days_for_interval(billing_interval)


def _plan_tier_for_code(plan_code: str) -> str:
    return "pro_yearly" if "yearly" in (plan_code or "").lower() else "pro_monthly"


# =====================================================================
# 1. Hosted Checkout Initiation (Phase 6)
# =====================================================================

def _resolve_base_url(custom_origin: Optional[str] = None) -> str:
    candidate = (custom_origin or "").strip().rstrip("/")
    if candidate.startswith("http://") or candidate.startswith("https://"):
        return candidate
    return config.APP_BASE_URL.rstrip("/")


def initiate_payu_subscription_checkout(
    db: Session,
    *,
    user: UserModel,
    plan_code: str,
    phone: Optional[str] = None,
    idempotency_key: Optional[str] = None,
    ip_address: Optional[str] = None,
    base_url: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Authenticates customer, validates server-side plan & price, prevents duplicate checkouts,
    persists Subscription + Mandate + Transaction (for recurring plans) or Transaction (for one-time credit packs)
    in pending/initiated state, and returns signed PayU Hosted Checkout form parameters.
    """
    pkg = get_billing_package(plan_code, db=db)
    if not pkg or pkg.get("kind") not in {"subscription", "credit_pack"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or unsupported billing plan.",
        )
    validate_package_eligibility(user, pkg)

    is_sub_plan = pkg.get("kind") == "subscription"

    if not is_payu_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="PayU UPI AutoPay credentials are not configured on this server.",
        )

    normalized_phone = validate_indian_mobile(phone or user.phone)
    if user.phone != normalized_phone:
        user.phone = normalized_phone
        db.flush()

    # Reject if user already has an active, non-cancelling subscription when buying a subscription plan
    if is_sub_plan:
        existing_active = (
            db.query(SubscriptionModel)
            .filter(
                SubscriptionModel.user_id == user.id,
                SubscriptionModel.status.in_(["active", "past_due"]),
                SubscriptionModel.cancel_at_period_end.is_(False),
            )
            .first()
        )
        if existing_active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="You already have an active recurring subscription.",
            )

    now = utcnow()

    # Check idempotency key or recent duplicate checkout within 15 seconds
    if idempotency_key:
        existing_txn = (
            db.query(PaymentTransactionModel)
            .filter(
                PaymentTransactionModel.idempotency_key == idempotency_key.strip(),
                PaymentTransactionModel.user_id == user.id,
            )
            .first()
        )
        if existing_txn and existing_txn.status == "initiated":
            sub = (
                db.query(SubscriptionModel).filter(SubscriptionModel.id == existing_txn.subscription_id).first()
                if existing_txn.subscription_id
                else None
            )
            mandate = (
                db.query(PaymentMandateModel).filter(PaymentMandateModel.id == existing_txn.mandate_id).first()
                if existing_txn.mandate_id
                else None
            )
            return _build_checkout_response_payload(user, pkg, sub, mandate, existing_txn, normalized_phone, base_url)

    recent_cutoff = now - timedelta(seconds=15)
    recent_pending = (
        db.query(PaymentTransactionModel)
        .filter(
            PaymentTransactionModel.user_id == user.id,
            PaymentTransactionModel.status == "initiated",
            PaymentTransactionModel.created_at >= recent_cutoff,
        )
        .first()
    )
    if recent_pending:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A checkout request was just initiated. Please complete it or wait a few seconds before retrying.",
        )

    plan_amount_paise = int(pkg["amount_paise"])
    idem_key = (idempotency_key or "").strip()

    if not is_sub_plan:
        # One-time credit pack (`single_full_19` ₹19 or `pack_5_99` ₹99) via PayU Hosted UPI Checkout
        txnid = generate_payu_txnid("repack")
        while db.query(PaymentTransactionModel).filter(PaymentTransactionModel.payu_txnid == txnid).first() is not None:
            txnid = generate_payu_txnid("repack")

        txn_row = PaymentTransactionModel(
            id=str(uuid.uuid4()),
            user_id=user.id,
            subscription_id=None,
            mandate_id=None,
            gateway="payu",
            payu_txnid=txnid,
            amount_paise=plan_amount_paise,
            currency="INR",
            payment_type=f"credit_pack:{plan_code}",
            status="initiated",
            idempotency_key=idem_key or f"chk_{txnid}_{secrets.token_hex(4)}",
            transaction_at=now,
        )
        db.add(txn_row)
        record_audit_log(
            db,
            action="payu_credit_pack_checkout_initiated",
            user_id=user.id,
            target_type="payment_transaction",
            target_id=txn_row.id,
            ip_address=ip_address,
            metadata={
                "plan_code": plan_code,
                "txnid": txnid,
                "amount_paise": plan_amount_paise,
                "credits": int(pkg.get("credits") or 0),
            },
        )
        db.commit()
        return _build_checkout_response_payload(user, pkg, None, None, txn_row, normalized_phone, base_url)

    # Mark any older abandoned pending_mandate checkouts for this user as expired
    stale_subs = (
        db.query(SubscriptionModel)
        .filter(
            SubscriptionModel.user_id == user.id,
            SubscriptionModel.status.in_(["created", "pending_mandate"]),
        )
        .all()
    )
    for old_sub in stale_subs:
        old_sub.status = "expired"
        for old_m in old_sub.mandates:
            if old_m.status == "initiated":
                old_m.status = "expired"
        for old_t in old_sub.transactions:
            if old_t.status == "initiated":
                old_t.status = "failed"
                old_t.failure_reason = "Superseded by newer checkout session"

    billing_cycle = str(pkg.get("billing_cycle") or "MONTHLY").upper()
    billing_interval = int(pkg.get("billing_interval") or 1)
    monthly_quota = int(pkg.get("monthly_quota") or config.PRO_MONTHLY_FULL_QUOTA)

    # Determine initial checkout charge vs recurring mandate amount
    if config.PAYU_SI_MODE == "1" and config.PAYU_MANDATE_ONLY_INITIAL_AMOUNT:
        initial_paise = parse_amount_to_paise(config.PAYU_MANDATE_ONLY_INITIAL_AMOUNT)
        if initial_paise < 0:
            initial_paise = plan_amount_paise
        payment_type = "mandate_consent"
    else:
        initial_paise = plan_amount_paise
        payment_type = "initial_charge"

    txnid = generate_payu_txnid("resub")
    while db.query(PaymentTransactionModel).filter(PaymentTransactionModel.payu_txnid == txnid).first() is not None:
        txnid = generate_payu_txnid("resub")

    start_date_obj = now.date()
    end_date_obj = start_date_obj + timedelta(days=365 * max(1, config.PAYU_MANDATE_VALIDITY_YEARS))

    sub_row = SubscriptionModel(
        id=str(uuid.uuid4()),
        user_id=user.id,
        provider="payu",
        provider_subscription_id=None,
        plan_code=plan_code,
        amount_paise=plan_amount_paise,
        currency="INR",
        billing_interval=billing_cycle,
        status="pending_mandate",
        monthly_quota=monthly_quota,
        quota_used=0,
        cancel_at_period_end=False,
        retry_count=0,
    )
    db.add(sub_row)
    db.flush()

    mandate_row = PaymentMandateModel(
        id=str(uuid.uuid4()),
        user_id=user.id,
        subscription_id=sub_row.id,
        gateway="payu",
        payu_txnid=txnid,
        payu_mandate_id=None,
        status="initiated",
        max_amount_paise=plan_amount_paise,
        currency="INR",
        billing_cycle=billing_cycle,
        billing_interval=billing_interval,
        mandate_start_date=start_date_obj.isoformat(),
        mandate_end_date=end_date_obj.isoformat(),
    )
    db.add(mandate_row)
    db.flush()

    txn_row = PaymentTransactionModel(
        id=str(uuid.uuid4()),
        user_id=user.id,
        subscription_id=sub_row.id,
        mandate_id=mandate_row.id,
        gateway="payu",
        payu_txnid=txnid,
        amount_paise=initial_paise,
        currency="INR",
        payment_type=payment_type,
        status="initiated",
        idempotency_key=idem_key or f"chk_{txnid}_{secrets.token_hex(4)}",
        transaction_at=now,
    )
    db.add(txn_row)

    record_audit_log(
        db,
        action="payu_checkout_initiated",
        user_id=user.id,
        target_type="subscription",
        target_id=sub_row.id,
        ip_address=ip_address,
        metadata={
            "plan_code": plan_code,
            "txnid": txnid,
            "mandate_id": mandate_row.id,
            "initial_amount_paise": initial_paise,
            "recurring_amount_paise": plan_amount_paise,
            "si_mode": config.PAYU_SI_MODE,
        },
    )
    db.commit()

    return _build_checkout_response_payload(user, pkg, sub_row, mandate_row, txn_row, normalized_phone, base_url)


def _build_checkout_response_payload(
    user: UserModel,
    pkg: Dict[str, Any],
    sub: Optional[SubscriptionModel],
    mandate: Optional[PaymentMandateModel],
    txn: PaymentTransactionModel,
    phone: str,
    base_url: Optional[str] = None,
) -> Dict[str, Any]:
    amount_str = format_amount_inr(txn.amount_paise)
    firstname = (user.full_name or user.email.split("@")[0] or "Researcher").strip()[:60]
    productinfo = pkg["code"]

    active_base = _resolve_base_url(base_url)
    surl = f"{active_base}/api/billing/payu/callback/success"
    furl = f"{active_base}/api/billing/payu/callback/failure"

    if sub is None or mandate is None:
        # One-time credit pack (`single_full_19` or `pack_5_99`) Hosted Checkout payload
        udf1 = user.id
        udf2 = ""
        udf3 = ""
        udf4 = pkg["code"]
        udf5 = txn.id

        req_hash = compute_payu_standard_request_hash(
            key=config.PAYU_MERCHANT_KEY,
            txnid=txn.payu_txnid,
            amount=amount_str,
            productinfo=productinfo,
            firstname=firstname,
            email=user.email,
            udf1=udf1,
            udf2=udf2,
            udf3=udf3,
            udf4=udf4,
            udf5=udf5,
            salt=config.PAYU_MERCHANT_SALT,
        )

        form_fields: Dict[str, str] = {
            "key": config.PAYU_MERCHANT_KEY,
            "txnid": txn.payu_txnid,
            "amount": amount_str,
            "productinfo": productinfo,
            "firstname": firstname,
            "email": user.email,
            "phone": phone,
            "surl": surl,
            "furl": furl,
            "udf1": udf1,
            "udf2": udf2,
            "udf3": udf3,
            "udf4": udf4,
            "udf5": udf5,
            "hash": req_hash,
        }
        if config.PAYU_ENFORCE_UPI_AUTOPAY:
            form_fields["enforce_paymethod"] = "upi"

        return {
            "action_url": config.PAYU_HOSTED_CHECKOUT_URL,
            "method": "POST",
            "fields": form_fields,
            "txnid": txn.payu_txnid,
            "subscription_id": None,
            "mandate_id": None,
            "transaction_id": txn.id,
            "summary": {
                "brand": config.APP_NAME,
                "plan_code": pkg["code"],
                "plan_name": pkg["name"],
                "kind": "credit_pack",
                "credits": int(pkg.get("credits") or 0),
                "initial_amount_inr": amount_str,
                "recurring_amount_inr": None,
                "billing_cycle": "ONCE",
                "billing_interval": 1,
                "next_billing_date": None,
                "mandate_start_date": None,
                "mandate_end_date": None,
            },
        }

    start_dt = datetime.strptime(mandate.mandate_start_date, "%Y-%m-%d").date()
    end_dt = datetime.strptime(mandate.mandate_end_date, "%Y-%m-%d").date()

    si_cycle = (mandate.billing_cycle or "MONTHLY").upper()
    si_interval = int(mandate.billing_interval or 1)
    if si_cycle == "FORTNIGHTLY":
        si_cycle = "WEEKLY"
        si_interval = max(1, si_interval) * 2
    elif si_cycle == "QUARTERLY":
        si_cycle = "MONTHLY"
        si_interval = max(1, si_interval) * 3

    si_details_str = build_si_details(
        billing_amount_paise=mandate.max_amount_paise,
        billing_cycle=si_cycle,
        billing_interval=si_interval,
        start_date=start_dt,
        end_date=end_dt,
        currency=mandate.currency,
    )

    udf1 = user.id
    udf2 = sub.id
    udf3 = mandate.id
    udf4 = sub.plan_code
    udf5 = txn.id

    req_hash = compute_payu_subscription_request_hash(
        key=config.PAYU_MERCHANT_KEY,
        txnid=txn.payu_txnid,
        amount=amount_str,
        productinfo=productinfo,
        firstname=firstname,
        email=user.email,
        udf1=udf1,
        udf2=udf2,
        udf3=udf3,
        udf4=udf4,
        udf5=udf5,
        si_details=si_details_str,
        salt=config.PAYU_MERCHANT_SALT,
    )

    form_fields = {
        "key": config.PAYU_MERCHANT_KEY,
        "txnid": txn.payu_txnid,
        "amount": amount_str,
        "productinfo": productinfo,
        "firstname": firstname,
        "email": user.email,
        "phone": phone,
        "surl": surl,
        "furl": furl,
        "udf1": udf1,
        "udf2": udf2,
        "udf3": udf3,
        "udf4": udf4,
        "udf5": udf5,
        "si": config.PAYU_SI_MODE,
        "api_version": "7",
        "si_details": si_details_str,
        "hash": req_hash,
    }
    if config.PAYU_ENFORCE_UPI_AUTOPAY:
        form_fields["enforce_paymethod"] = "upi"

    period_days = _period_days_for_plan(sub.plan_code, mandate.billing_cycle)
    next_billing_preview = (utcnow() + timedelta(days=period_days)).strftime("%Y-%m-%d")

    return {
        "action_url": config.PAYU_HOSTED_CHECKOUT_URL,
        "method": "POST",
        "fields": form_fields,
        "txnid": txn.payu_txnid,
        "subscription_id": sub.id,
        "mandate_id": mandate.id,
        "transaction_id": txn.id,
        "summary": {
            "brand": config.APP_NAME,
            "plan_code": sub.plan_code,
            "plan_name": pkg["name"],
            "kind": "subscription",
            "credits": 0,
            "initial_amount_inr": amount_str,
            "recurring_amount_inr": format_amount_inr(mandate.max_amount_paise),
            "billing_cycle": mandate.billing_cycle,
            "billing_interval": mandate.billing_interval,
            "next_billing_date": next_billing_preview,
            "mandate_start_date": mandate.mandate_start_date,
            "mandate_end_date": mandate.mandate_end_date,
        },
    }


# =====================================================================
# 2. Callback Handling & Independent S2S Verification (Phase 6)
# =====================================================================

async def handle_payu_callback(
    db: Session,
    *,
    payload: Dict[str, Any],
    callback_kind: str,
    ip_address: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Processes PayU `surl` / `furl` POST callbacks safely:
    1. Matches internal `PaymentTransactionModel` by `txnid`.
    2. Validates merchant `key`, reverse SHA-512 `hash`, `amount`, and `udf1..udf5` bindings.
    3. Independently queries PayU S2S `verify_payment` AND `check_mandate_status`.
    4. Activates subscription ONLY if both transaction verification AND mandate registration are confirmed.
    """
    txnid = str(payload.get("txnid") or "").strip()
    if not txnid:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Missing txnid in callback.")

    txn = (
        db.query(PaymentTransactionModel)
        .filter(PaymentTransactionModel.payu_txnid == txnid)
        .first()
    )
    if not txn:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction reference not found.")

    posted_key = str(payload.get("key") or "").strip()
    if posted_key != config.PAYU_MERCHANT_KEY:
        record_audit_log(
            db,
            action="payu_callback_key_mismatch",
            user_id=txn.user_id,
            target_type="payment_transaction",
            target_id=txn.id,
            ip_address=ip_address,
            metadata={"txnid": txnid, "posted_key": posted_key[:8]},
        )
        db.commit()
        return {"ok": False, "txnid": txnid, "state": "invalid_signature"}

    if not verify_payu_response_hash(payload):
        record_audit_log(
            db,
            action="payu_callback_invalid_hash",
            user_id=txn.user_id,
            target_type="payment_transaction",
            target_id=txn.id,
            ip_address=ip_address,
            metadata={"txnid": txnid, "callback_kind": callback_kind},
        )
        # Never overwrite an already-verified transaction if a forged callback arrives later
        if txn.status == "initiated":
            txn.status = "failed"
            txn.failure_reason = "Invalid PayU callback response hash."
        db.commit()
        return {"ok": False, "txnid": txnid, "state": "invalid_signature"}

    # Validate amount and UDF bindings against internal records
    posted_paise = parse_amount_to_paise(payload.get("amount"))
    udf_user_id = str(payload.get("udf1") or "").strip()
    udf_sub_id = str(payload.get("udf2") or "").strip()

    if (
        posted_paise != txn.amount_paise
        or (udf_user_id and udf_user_id != txn.user_id)
        or (udf_sub_id and txn.subscription_id and udf_sub_id != txn.subscription_id)
    ):
        record_audit_log(
            db,
            action="payu_callback_parameter_mismatch",
            user_id=txn.user_id,
            target_type="payment_transaction",
            target_id=txn.id,
            ip_address=ip_address,
            metadata={
                "txnid": txnid,
                "expected_paise": txn.amount_paise,
                "posted_paise": posted_paise,
            },
        )
        if txn.status == "initiated":
            txn.status = "failed"
            txn.failure_reason = "Callback amount or customer binding mismatch."
        db.commit()
        return {"ok": False, "txnid": txnid, "state": "parameter_mismatch"}

    # Duplicate callback check: if already terminal & verified, return idempotently
    sub = (
        db.query(SubscriptionModel).filter(SubscriptionModel.id == txn.subscription_id).first()
        if txn.subscription_id
        else None
    )
    mandate = (
        db.query(PaymentMandateModel).filter(PaymentMandateModel.id == txn.mandate_id).first()
        if txn.mandate_id
        else None
    )
    if txn.status == "success":
        if txn.payment_type.startswith("credit_pack:"):
            return {"ok": True, "txnid": txnid, "state": "payment_success", "duplicate": True}
        if sub and sub.status == "active" and mandate and mandate.status == "active":
            return {"ok": True, "txnid": txnid, "state": "mandate_active", "duplicate": True}

    return await _verify_and_reconcile_transaction(
        db=db,
        txn=txn,
        callback_payload=payload,
        ip_address=ip_address,
    )


async def _verify_and_reconcile_transaction(
    db: Session,
    *,
    txn: PaymentTransactionModel,
    callback_payload: Optional[Dict[str, Any]] = None,
    ip_address: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Performs independent server-to-server verification (`verify_payment` + `check_mandate_status` for subscriptions,
    or `verify_payment` + atomic credit grant for one-time credit packs) and updates transaction, mandate,
    subscription/credits, and invoice state.
    """
    sub = (
        db.query(SubscriptionModel).filter(SubscriptionModel.id == txn.subscription_id).first()
        if txn.subscription_id
        else None
    )
    mandate = (
        db.query(PaymentMandateModel).filter(PaymentMandateModel.id == txn.mandate_id).first()
        if txn.mandate_id
        else None
    )
    user = db.query(UserModel).filter(UserModel.id == txn.user_id).first()
    is_credit_pack_txn = txn.payment_type.startswith("credit_pack:")

    if not user or (not is_credit_pack_txn and not (sub and mandate)):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Linked subscription records not found.")

    client = get_payu_client()
    verify_res = await client.verify_payment(txn.payu_txnid)
    now = utcnow()

    mihpayid = (
        verify_res.get("mihpayid")
        or (str(callback_payload.get("mihpayid") or "").strip() if callback_payload else None)
        or txn.payu_payment_id
    )
    if mihpayid:
        txn.payu_payment_id = mihpayid
    if verify_res.get("bank_ref_num"):
        txn.bank_ref_num = verify_res["bank_ref_num"]
    txn.gateway_response_ref = mihpayid or txn.payu_txnid

    upi_va = verify_res.get("upi_va") or (callback_payload.get("PG_TYPE") if callback_payload else None)
    if mandate and upi_va and "@" in str(upi_va):
        local_part, _, handle_domain = str(upi_va).partition("@")
        masked_local = (local_part[:2] + "***") if len(local_part) > 2 else "***"
        mandate.upi_handle_masked = f"{masked_local}@{handle_domain}"[:128]

    s2s_status = verify_res.get("status")
    s2s_amount = verify_res.get("amount_paise", -1)

    if s2s_status == "pending":
        txn.status = "pending"
        db.commit()
        return {
            "ok": True,
            "txnid": txn.payu_txnid,
            "state": "authorisation_pending",
            "payment_status": "pending",
            "mandate_status": mandate.status if mandate else None,
            "subscription_status": sub.status if sub else None,
        }

    if s2s_status != "success" or (s2s_amount >= 0 and s2s_amount != txn.amount_paise):
        reason = (
            verify_res.get("error_message")
            or (str(callback_payload.get("error_Message") or callback_payload.get("field9") or "") if callback_payload else "")
            or "Payment authorisation declined or failed at gateway."
        )
        if s2s_amount >= 0 and s2s_amount != txn.amount_paise:
            reason = f"Settled amount mismatch ({s2s_amount} vs expected {txn.amount_paise} paise)."

        txn.status = "failed"
        txn.failure_reason = reason[:512]
        if mandate and mandate.status == "initiated":
            mandate.status = "failed"
        if sub and sub.status in {"created", "pending_mandate"}:
            sub.status = "expired"

        record_audit_log(
            db,
            action="payu_payment_failed",
            user_id=user.id,
            target_type="payment_transaction",
            target_id=txn.id,
            ip_address=ip_address,
            metadata={"txnid": txn.payu_txnid, "reason": txn.failure_reason},
        )
        db.commit()
        return {
            "ok": False,
            "txnid": txn.payu_txnid,
            "state": "payment_failed",
            "payment_status": "failed",
            "mandate_status": mandate.status if mandate else None,
            "subscription_status": sub.status if sub else None,
            "failure_reason": txn.failure_reason,
        }

    # One-time credit pack / modular / bundle pack verified via S2S `verify_payment`!
    if is_credit_pack_txn:
        pack_code = txn.payment_type.split(":", 1)[1]
        pkg = get_billing_package(pack_code) or {}
        credits_to_grant = int(pkg.get("credits") or 0)
        was_already_paid = txn.status == "success" and txn.verified_at is not None

        txn.status = "success"
        if not txn.verified_at:
            txn.verified_at = now
        if not was_already_paid and pkg:
            grant_package_wallet_entitlements(user, pkg, now=now)

        invoice = issue_invoice_for_transaction(
            db,
            user=user,
            subscription=None,
            transaction=txn,
            plan_code=pack_code,
            send_email=not was_already_paid,
        )
        record_audit_log(
            db,
            action="payu_credit_pack_paid",
            user_id=user.id,
            target_type="payment_transaction",
            target_id=txn.id,
            ip_address=ip_address,
            metadata={
                "txnid": txn.payu_txnid,
                "mihpayid": mihpayid,
                "plan_code": pack_code,
                "credits_granted": credits_to_grant if not was_already_paid else 0,
                "search_credits_granted": int(pkg.get("search_credits") or 0) if not was_already_paid else 0,
                "studio_credits_granted": int(pkg.get("studio_credits") or 0) if not was_already_paid else 0,
                "audit_credits_granted": int(pkg.get("audit_credits") or 0) if not was_already_paid else 0,
                "invoice_number": invoice.invoice_number,
            },
        )
        db.commit()
        return {
            "ok": True,
            "txnid": txn.payu_txnid,
            "state": "payment_success",
            "payment_status": "success",
            "mandate_status": None,
            "subscription_status": None,
            "credits_granted": credits_to_grant,
            "invoice_number": invoice.invoice_number,
            "mihpayid": mihpayid,
        }

    # Payment itself succeeded; mark transaction success and now verify mandate status independently
    was_txn_already_paid = txn.status == "success" and txn.verified_at is not None
    txn.status = "success"
    if not txn.verified_at:
        txn.verified_at = now

    if not mihpayid:
        mandate.status = "failed"
        sub.status = "halted"
        txn.failure_reason = "Missing PayU mandate reference (mihpayid) in verified payment."
        db.commit()
        return {
            "ok": False,
            "txnid": txn.payu_txnid,
            "state": "mandate_failed",
            "payment_status": "success",
            "mandate_status": "failed",
            "subscription_status": sub.status,
            "failure_reason": txn.failure_reason,
        }

    auth_payu_id = mandate.payu_mandate_id or mihpayid
    mandate_check = await client.check_mandate_status(auth_payu_id)
    if not mandate.payu_mandate_id:
        mandate.payu_mandate_id = auth_payu_id
    mandate.last_checked_at = now
    m_state = mandate_check.get("mandate_status", "failed")

    if m_state == "pending":
        mandate.status = "initiated"
        db.commit()
        return {
            "ok": True,
            "txnid": txn.payu_txnid,
            "state": "verification_in_progress",
            "payment_status": "success",
            "mandate_status": "pending",
            "subscription_status": sub.status,
        }

    if m_state != "active":
        # Crucial rule: Do NOT confuse initial payment success with mandate registration success!
        mandate.status = "failed" if m_state == "failed" else m_state
        if sub.status in {"created", "pending_mandate"}:
            sub.status = "halted"
        txn.failure_reason = f"Initial payment succeeded, but UPI AutoPay mandate state is '{m_state}'."
        record_audit_log(
            db,
            action="payu_mandate_registration_failed",
            user_id=user.id,
            target_type="payment_mandate",
            target_id=mandate.id,
            ip_address=ip_address,
            metadata={"txnid": txn.payu_txnid, "mihpayid": mihpayid, "mandate_status": m_state},
        )
        db.commit()
        return {
            "ok": False,
            "txnid": txn.payu_txnid,
            "state": "mandate_failed",
            "payment_status": "success",
            "mandate_status": mandate.status,
            "subscription_status": sub.status,
            "failure_reason": txn.failure_reason,
        }

    # Both transaction and UPI AutoPay mandate are verified active!
    mandate.status = "active"
    period_days = _period_days_for_plan(sub.plan_code, sub.billing_interval)
    sub_pkg = get_billing_package(sub.plan_code) or {}

    was_already_active = sub.status == "active" and sub.current_period_end and _ensure_tz(sub.current_period_end) > now
    should_grant_cycle_entitlements = (not was_already_active) or (
        txn.payment_type == "recurring_debit" and not was_txn_already_paid
    )
    if not was_already_active or txn.payment_type == "recurring_debit":
        sub.provider = "payu"
        if not sub.provider_subscription_id:
            sub.provider_subscription_id = auth_payu_id
        sub.status = "active"
        if not sub.start_date:
            sub.start_date = now
        sub.current_period_start = now
        sub.current_period_end = now + timedelta(days=period_days)
        sub.next_billing_at = sub.current_period_end
        sub.grace_until = None
        sub.retry_count = 0
        sub.quota_used = 0
        user.plan_tier = _plan_tier_for_code(sub.plan_code)
    if should_grant_cycle_entitlements and sub_pkg:
        grant_package_wallet_entitlements(user, sub_pkg, now=now)

    invoice = issue_invoice_for_transaction(
        db,
        user=user,
        subscription=sub,
        transaction=txn,
        plan_code=sub.plan_code,
        send_email=True,
    )

    if txn.payment_type in {"initial_charge", "mandate_consent"} and not was_already_active:
        send_mandate_activated_email(
            to_email=user.email,
            full_name=user.full_name,
            plan_name=sub_pkg.get("name") or sub.plan_code,
            amount_inr=format_amount_inr(sub.amount_paise),
            billing_cycle=sub.billing_interval,
            mandate_id=mihpayid,
            next_billing_date=sub.next_billing_at.strftime("%Y-%m-%d") if sub.next_billing_at else "",
        )

    record_audit_log(
        db,
        action="payu_subscription_activated",
        user_id=user.id,
        target_type="subscription",
        target_id=sub.id,
        ip_address=ip_address,
        metadata={
            "txnid": txn.payu_txnid,
            "mihpayid": mihpayid,
            "invoice_number": invoice.invoice_number,
            "plan_code": sub.plan_code,
        },
    )
    db.commit()

    return {
        "ok": True,
        "txnid": txn.payu_txnid,
        "state": "mandate_active",
        "payment_status": "success",
        "mandate_status": "active",
        "subscription_status": "active",
        "invoice_number": invoice.invoice_number,
        "mihpayid": mihpayid,
    }


# =====================================================================
# 3. Payment Return Polling & Subscription Dashboard Queries (Phase 8 & 10)
# =====================================================================

async def get_or_reconcile_checkout_status(
    db: Session,
    *,
    user: UserModel,
    txnid: str,
) -> Dict[str, Any]:
    """
    User-scoped status polling endpoint for the SPA return screen.
    If transaction or mandate is still pending/initiated, reconciles via PayU S2S APIs.
    """
    txn = (
        db.query(PaymentTransactionModel)
        .filter(
            PaymentTransactionModel.payu_txnid == txnid.strip(),
            PaymentTransactionModel.user_id == user.id,
        )
        .first()
    )
    if not txn:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment transaction not found.")

    sub = db.query(SubscriptionModel).filter(SubscriptionModel.id == txn.subscription_id).first()
    mandate = db.query(PaymentMandateModel).filter(PaymentMandateModel.id == txn.mandate_id).first()

    if txn.status in {"initiated", "pending"} or (
        txn.status == "success" and mandate and mandate.status in {"initiated", "pending"}
    ):
        try:
            await _verify_and_reconcile_transaction(db=db, txn=txn)
            db.refresh(txn)
            if sub:
                db.refresh(sub)
            if mandate:
                db.refresh(mandate)
        except HTTPException:
            # If gateway is temporarily unreachable during polling, return current DB state safely
            pass

    if txn.status == "success" and txn.payment_type.startswith("credit_pack:"):
        ui_state = "payment_success"
    elif txn.status == "success" and mandate and mandate.status == "active" and sub and sub.status == "active":
        ui_state = "mandate_active"
    elif txn.status == "success" and mandate and mandate.status in {"failed", "revoked", "expired"}:
        ui_state = "mandate_failed"
    elif txn.status == "failed":
        ui_state = "payment_failed"
    elif txn.status == "success" and mandate and mandate.status in {"initiated", "pending"}:
        ui_state = "verification_in_progress"
    else:
        ui_state = "authorisation_pending"

    inv = db.query(InvoiceModel).filter(InvoiceModel.transaction_id == txn.id).first()
    pack_credits = 0
    if txn.payment_type.startswith("credit_pack:"):
        pack_code = txn.payment_type.split(":", 1)[1]
        pack_credits = int((get_billing_package(pack_code) or {}).get("credits") or 0)

    return {
        "txnid": txn.payu_txnid,
        "ui_state": ui_state,
        "payment_status": txn.status,
        "mandate_status": mandate.status if mandate else None,
        "subscription_status": sub.status if sub else None,
        "credits_granted": pack_credits if txn.status == "success" else 0,
        "amount_inr": round(txn.amount_paise / 100.0, 2),
        "failure_reason": txn.failure_reason,
        "invoice_number": inv.invoice_number if inv else None,
        "next_billing_at": sub.next_billing_at.isoformat() if sub and sub.next_billing_at else None,
    }


def serialize_subscription_dashboard(db: Session, user: UserModel) -> Dict[str, Any]:
    """Returns full subscription, mandate, transaction, and invoice overview for the user."""
    sub = (
        db.query(SubscriptionModel)
        .filter(SubscriptionModel.user_id == user.id)
        .order_by(SubscriptionModel.created_at.desc())
        .first()
    )
    mandate = None
    if sub:
        mandate = (
            db.query(PaymentMandateModel)
            .filter(PaymentMandateModel.subscription_id == sub.id)
            .order_by(PaymentMandateModel.created_at.desc())
            .first()
        )

    txns = (
        db.query(PaymentTransactionModel)
        .filter(PaymentTransactionModel.user_id == user.id)
        .order_by(PaymentTransactionModel.created_at.desc())
        .limit(30)
        .all()
    )
    invoices = (
        db.query(InvoiceModel)
        .filter(InvoiceModel.user_id == user.id)
        .order_by(InvoiceModel.issued_at.desc())
        .limit(30)
        .all()
    )

    pkg = (get_billing_package(sub.plan_code) or {}) if sub else {}

    return {
        "subscription": (
            {
                "id": sub.id,
                "provider": sub.provider,
                "plan_code": sub.plan_code,
                "plan_name": pkg.get("name") or sub.plan_code,
                "status": sub.status,
                "amount_paise": sub.amount_paise,
                "amount_inr": round(sub.amount_paise / 100.0, 2),
                "currency": sub.currency,
                "billing_interval": sub.billing_interval,
                "monthly_quota": sub.monthly_quota,
                "quota_used": sub.quota_used,
                "start_date": sub.start_date.isoformat() if sub.start_date else None,
                "current_period_start": sub.current_period_start.isoformat() if sub.current_period_start else None,
                "current_period_end": sub.current_period_end.isoformat() if sub.current_period_end else None,
                "next_billing_at": sub.next_billing_at.isoformat() if sub.next_billing_at else None,
                "grace_until": sub.grace_until.isoformat() if sub.grace_until else None,
                "cancel_at_period_end": sub.cancel_at_period_end,
                "cancelled_at": sub.cancelled_at.isoformat() if sub.cancelled_at else None,
                "ended_at": sub.ended_at.isoformat() if sub.ended_at else None,
                "retry_count": sub.retry_count,
            }
            if sub
            else None
        ),
        "mandate": (
            {
                "id": mandate.id,
                "gateway": mandate.gateway,
                "payu_txnid": mandate.payu_txnid,
                "payu_mandate_id": mandate.payu_mandate_id,
                "upi_handle_masked": mandate.upi_handle_masked,
                "status": mandate.status,
                "max_amount_inr": round(mandate.max_amount_paise / 100.0, 2),
                "currency": mandate.currency,
                "billing_cycle": mandate.billing_cycle,
                "billing_interval": mandate.billing_interval,
                "mandate_start_date": mandate.mandate_start_date,
                "mandate_end_date": mandate.mandate_end_date,
                "revoked_at": mandate.revoked_at.isoformat() if mandate.revoked_at else None,
                "last_checked_at": mandate.last_checked_at.isoformat() if mandate.last_checked_at else None,
            }
            if mandate
            else None
        ),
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
        ],
        "invoices": [serialize_invoice(inv) for inv in invoices],
    }


# =====================================================================
# 4. Mandate Status Refresh & S2S Mandate Cancellation (Phase 8)
# =====================================================================

async def refresh_user_mandate_status(
    db: Session,
    *,
    user: UserModel,
    ip_address: Optional[str] = None,
) -> Dict[str, Any]:
    """Queries PayU `check_mandate_status` for the user's latest mandate and syncs local state."""
    mandate = (
        db.query(PaymentMandateModel)
        .filter(PaymentMandateModel.user_id == user.id)
        .order_by(PaymentMandateModel.created_at.desc())
        .first()
    )
    if not mandate or not mandate.payu_mandate_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No registered PayU UPI AutoPay mandate found for your account.",
        )

    client = get_payu_client()
    res = await client.check_mandate_status(mandate.payu_mandate_id)
    now = utcnow()
    m_state = res.get("mandate_status", mandate.status)

    mandate.status = m_state
    mandate.last_checked_at = now
    if m_state == "revoked" and not mandate.revoked_at:
        mandate.revoked_at = now

    sub = db.query(SubscriptionModel).filter(SubscriptionModel.id == mandate.subscription_id).first()
    if sub and m_state in {"revoked", "expired"}:
        sub.cancel_at_period_end = True
        sub.next_billing_at = None
        if not sub.cancelled_at:
            sub.cancelled_at = now

    record_audit_log(
        db,
        action="payu_mandate_status_checked",
        user_id=user.id,
        target_type="payment_mandate",
        target_id=mandate.id,
        ip_address=ip_address,
        metadata={"payu_mandate_id": mandate.payu_mandate_id, "mandate_status": m_state},
    )
    db.commit()
    return serialize_subscription_dashboard(db, user)


async def cancel_payu_subscription_and_mandate(
    db: Session,
    *,
    user: UserModel,
    ip_address: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Cancels the customer's subscription and revokes their PayU UPI AutoPay mandate:
    1. Checks current subscription and any in-flight pending renewal.
    2. Checks current mandate status via PayU S2S API.
    3. Calls PayU `upi_mandate_revoke` API and verifies confirmation before marking revoked.
    4. Updates mandate (`revoked`) and subscription (`cancel_at_period_end = True`, `next_billing_at = None`),
       preserving paid Pro access until `current_period_end`.
    5. Sends cancellation confirmation email.
    """
    sub = (
        db.query(SubscriptionModel)
        .filter(
            SubscriptionModel.user_id == user.id,
            SubscriptionModel.status.in_(["active", "past_due"]),
        )
        .order_by(SubscriptionModel.created_at.desc())
        .first()
    )
    if not sub:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No active subscription found.")

    # Guard against cancelling while a recurring debit is actively pending settlement
    pending_renewal = (
        db.query(PaymentTransactionModel)
        .filter(
            PaymentTransactionModel.subscription_id == sub.id,
            PaymentTransactionModel.payment_type == "recurring_debit",
            PaymentTransactionModel.status == "pending",
        )
        .first()
    )
    if pending_renewal:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A recurring renewal payment is currently pending bank settlement. Please wait for verification before cancelling.",
        )

    mandate = (
        db.query(PaymentMandateModel)
        .filter(PaymentMandateModel.subscription_id == sub.id)
        .order_by(PaymentMandateModel.created_at.desc())
        .first()
    )

    now = utcnow()
    revoked_mandate_ref = "N/A"

    if mandate and mandate.payu_mandate_id and is_payu_configured():
        client = get_payu_client()
        status_res = await client.check_mandate_status(mandate.payu_mandate_id)
        current_m_state = status_res.get("mandate_status")
        mandate.last_checked_at = now

        if current_m_state not in {"revoked", "cancelled", "expired"}:
            revoke_res = await client.revoke_upi_mandate(mandate.payu_mandate_id)
            if not revoke_res.get("ok"):
                logger.error(
                    "PayU mandate revocation rejected for mandate %s: %s",
                    mandate.id,
                    revoke_res.get("message"),
                )
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="PayU could not confirm UPI AutoPay mandate revocation. Please try again.",
                )

        mandate.status = "revoked"
        mandate.revoked_at = now
        revoked_mandate_ref = mandate.payu_mandate_id
    elif mandate:
        mandate.status = "revoked"
        mandate.revoked_at = now
        revoked_mandate_ref = mandate.payu_mandate_id or mandate.payu_txnid

    sub.cancel_at_period_end = True
    sub.cancelled_at = now
    sub.next_billing_at = None

    # If subscription was past_due without a valid paid period remaining, end immediately
    if sub.status == "past_due" and (not sub.current_period_end or _ensure_tz(sub.current_period_end) <= now):
        sub.status = "cancelled"
        sub.ended_at = now
        user.plan_tier = "free"

    pkg = get_billing_package(sub.plan_code) or {}
    access_until_str = (
        sub.current_period_end.strftime("%Y-%m-%d")
        if sub.current_period_end
        else now.strftime("%Y-%m-%d")
    )
    send_mandate_cancelled_email(
        to_email=user.email,
        full_name=user.full_name,
        plan_name=pkg.get("name") or sub.plan_code,
        mandate_id=revoked_mandate_ref,
        access_until=access_until_str,
    )

    record_audit_log(
        db,
        action="payu_mandate_cancelled",
        user_id=user.id,
        target_type="subscription",
        target_id=sub.id,
        ip_address=ip_address,
        metadata={
            "mandate_id": mandate.id if mandate else None,
            "payu_mandate_id": revoked_mandate_ref,
            "cancel_at_period_end": sub.cancel_at_period_end,
            "access_until": access_until_str,
        },
    )
    db.commit()

    return {
        "ok": True,
        "subscription_id": sub.id,
        "mandate_status": mandate.status if mandate else "revoked",
        "cancel_at_period_end": sub.cancel_at_period_end,
        "current_period_end": sub.current_period_end.isoformat() if sub.current_period_end else None,
    }


async def revoke_active_mandates_for_user_deletion(
    db: Session,
    *,
    user: UserModel,
    ip_address: Optional[str] = None,
) -> None:
    """
    Ensures any active PayU UPI AutoPay mandate is revoked at PayU before an account is deleted (`DELETE /api/users/me`).
    """
    active_mandates = (
        db.query(PaymentMandateModel)
        .filter(
            PaymentMandateModel.user_id == user.id,
            PaymentMandateModel.status.in_(["active", "paused"]),
        )
        .all()
    )
    if not active_mandates:
        return

    client = get_payu_client()
    now = utcnow()
    for m in active_mandates:
        if m.payu_mandate_id and is_payu_configured():
            revoke_res = await client.revoke_upi_mandate(m.payu_mandate_id)
            if not revoke_res.get("ok"):
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="Cannot delete account while active UPI AutoPay mandate revocation failed at PayU.",
                )
        m.status = "revoked"
        m.revoked_at = now
        record_audit_log(
            db,
            action="payu_mandate_revoked_on_account_delete",
            user_id=None,
            target_type="payment_mandate",
            target_id=m.id,
            ip_address=ip_address,
            metadata={"payu_mandate_id": m.payu_mandate_id},
        )
    db.flush()


# =====================================================================
# 5. Recurring Billing Engine: 24–36h Pre-Debit + Due-Date Execution (Phase 7)
# =====================================================================

def _try_acquire_subscription_lease(db: Session, sub_id: str, lease_seconds: int = 300) -> bool:
    """
    Atomically claims a time-bounded lease on a subscription row so concurrent workers
    cannot send duplicate pre-debit notices or execute duplicate recurring charges.
    """
    now = utcnow()
    lease_until = now + timedelta(seconds=lease_seconds)
    updated = (
        db.query(SubscriptionModel)
        .filter(
            SubscriptionModel.id == sub_id,
            (SubscriptionModel.locked_until.is_(None)) | (SubscriptionModel.locked_until <= now),
        )
        .update({"locked_until": lease_until}, synchronize_session=False)
    )
    db.commit()
    return updated == 1


def _release_subscription_lease(db: Session, sub_id: str) -> None:
    db.query(SubscriptionModel).filter(SubscriptionModel.id == sub_id).update(
        {"locked_until": None}, synchronize_session=False
    )
    db.commit()


async def run_recurring_billing_cycle(db: Session) -> Dict[str, Any]:
    """
    Executes the full 12-step PayU UPI AutoPay recurring billing lifecycle:
    1. Identifies subscriptions in the 24–36h pre-debit notification window and dispatches `pre_debit_SI`.
    2. Identifies subscriptions due for renewal (`next_billing_at <= now`) with a verified >=24h pre-debit notice
       and executes `si_transaction` + `verify_payment`.
    3. Handles failed renewals using bounded retries and grace-period rules.
    4. Reconciles pending transactions and expires elapsed cancelled/past-due subscriptions.
    """
    summary = {
        "pre_debit_sent": 0,
        "pre_debit_failed": 0,
        "renewals_succeeded": 0,
        "renewals_pending": 0,
        "renewals_failed": 0,
        "subscriptions_expired": 0,
        "pending_reconciled": 0,
    }
    if not is_payu_configured():
        return summary

    now = utcnow()
    client = get_payu_client()

    # Pass 0: Expire subscriptions whose period/grace has ended and are cancelled or exhausted
    active_or_past_due = (
        db.query(SubscriptionModel)
        .filter(SubscriptionModel.status.in_(["active", "past_due"]))
        .all()
    )
    for sub in active_or_past_due:
        period_end = _ensure_tz(sub.current_period_end)
        grace_end = _ensure_tz(sub.grace_until)
        if sub.cancel_at_period_end and period_end and period_end <= now:
            sub.status = "expired"
            sub.ended_at = now
            sub.next_billing_at = None
            user = db.query(UserModel).filter(UserModel.id == sub.user_id).first()
            if user:
                user.plan_tier = "free"
            summary["subscriptions_expired"] += 1
        elif sub.status == "past_due" and grace_end and grace_end <= now:
            sub.status = "expired"
            sub.ended_at = now
            sub.next_billing_at = None
            user = db.query(UserModel).filter(UserModel.id == sub.user_id).first()
            if user:
                user.plan_tier = "free"
            summary["subscriptions_expired"] += 1
    db.commit()

    # Pass 1: Mandatory 24–36h Pre-Debit Notification Window (`pre_debit_SI`)
    min_window = now + timedelta(hours=config.PRE_DEBIT_WINDOW_MIN_HOURS)
    max_window = now + timedelta(hours=config.PRE_DEBIT_WINDOW_MAX_HOURS)

    pre_debit_candidates: List[SubscriptionModel] = (
        db.query(SubscriptionModel)
        .filter(
            SubscriptionModel.provider == "payu",
            SubscriptionModel.status == "active",
            SubscriptionModel.cancel_at_period_end.is_(False),
            SubscriptionModel.next_billing_at.isnot(None),
            SubscriptionModel.next_billing_at >= min_window,
            SubscriptionModel.next_billing_at <= max_window,
        )
        .all()
    )

    for candidate in pre_debit_candidates:
        if not _try_acquire_subscription_lease(db, candidate.id):
            continue
        try:
            sub = db.query(SubscriptionModel).filter(SubscriptionModel.id == candidate.id).first()
            if not sub or not sub.next_billing_at:
                continue
            mandate = (
                db.query(PaymentMandateModel)
                .filter(
                    PaymentMandateModel.subscription_id == sub.id,
                    PaymentMandateModel.status == "active",
                )
                .order_by(PaymentMandateModel.created_at.desc())
                .first()
            )
            user = db.query(UserModel).filter(UserModel.id == sub.user_id).first()
            if not (mandate and mandate.payu_mandate_id and user):
                continue

            cycle_tag = _ensure_tz(sub.next_billing_at).strftime("%Y%m%d")
            idem_key = f"rec_{sub.id}_{cycle_tag}_try{sub.retry_count}"

            existing_txn = (
                db.query(PaymentTransactionModel)
                .filter(PaymentTransactionModel.idempotency_key == idem_key)
                .first()
            )
            if existing_txn and existing_txn.pre_debit_notified_at is not None:
                continue

            # Confirm mandate is still active before sending pre-debit notification
            m_check = await client.check_mandate_status(mandate.payu_mandate_id)
            mandate.last_checked_at = utcnow()
            if m_check.get("mandate_status") != "active":
                mandate.status = m_check.get("mandate_status") or "paused"
                if mandate.status in {"revoked", "expired"}:
                    sub.cancel_at_period_end = True
                    sub.next_billing_at = None
                db.commit()
                summary["pre_debit_failed"] += 1
                continue

            req_id = f"pre_{secrets.token_hex(8)}"
            inv_display = f"INV-{cycle_tag}-{sub.id[:6].upper()}"
            debit_date = _ensure_tz(sub.next_billing_at).date()

            pre_res = await client.send_pre_debit_notification(
                auth_payu_id=mandate.payu_mandate_id,
                request_id=req_id,
                amount_paise=sub.amount_paise,
                debit_date=debit_date,
                invoice_display_number=inv_display,
            )

            if pre_res.get("ok"):
                if not existing_txn:
                    rec_txnid = generate_payu_txnid("rerec")
                    existing_txn = PaymentTransactionModel(
                        id=str(uuid.uuid4()),
                        user_id=user.id,
                        subscription_id=sub.id,
                        mandate_id=mandate.id,
                        gateway="payu",
                        payu_txnid=rec_txnid,
                        amount_paise=sub.amount_paise,
                        currency=sub.currency,
                        payment_type="recurring_debit",
                        status="initiated",
                        idempotency_key=idem_key,
                        pre_debit_request_id=req_id,
                        pre_debit_notified_at=utcnow(),
                        transaction_at=utcnow(),
                    )
                    db.add(existing_txn)
                else:
                    existing_txn.pre_debit_request_id = req_id
                    existing_txn.pre_debit_notified_at = utcnow()

                pkg = get_billing_package(sub.plan_code) or {}
                send_pre_debit_notification_email(
                    to_email=user.email,
                    full_name=user.full_name,
                    plan_name=pkg.get("name") or sub.plan_code,
                    amount_inr=format_amount_inr(sub.amount_paise),
                    debit_date=debit_date.isoformat(),
                    mandate_id=mandate.payu_mandate_id,
                )
                record_audit_log(
                    db,
                    action="payu_pre_debit_notified",
                    user_id=user.id,
                    target_type="subscription",
                    target_id=sub.id,
                    metadata={"request_id": req_id, "debit_date": debit_date.isoformat()},
                )
                db.commit()
                summary["pre_debit_sent"] += 1
            else:
                summary["pre_debit_failed"] += 1
        finally:
            _release_subscription_lease(db, candidate.id)

    # Pass 2: Recurring Debit Execution (`next_billing_at <= now`)
    due_candidates: List[SubscriptionModel] = (
        db.query(SubscriptionModel)
        .filter(
            SubscriptionModel.provider == "payu",
            SubscriptionModel.status.in_(["active", "past_due"]),
            SubscriptionModel.cancel_at_period_end.is_(False),
            SubscriptionModel.next_billing_at.isnot(None),
            SubscriptionModel.next_billing_at <= now,
        )
        .all()
    )

    for candidate in due_candidates:
        if not _try_acquire_subscription_lease(db, candidate.id):
            continue
        try:
            sub = db.query(SubscriptionModel).filter(SubscriptionModel.id == candidate.id).first()
            if not sub or not sub.next_billing_at:
                continue

            # Enforce minimum retry spacing (`SUBSCRIPTION_RETRY_INTERVAL_HOURS`, default 24h)
            if sub.last_retry_at:
                next_allowed_retry = _ensure_tz(sub.last_retry_at) + timedelta(
                    hours=config.SUBSCRIPTION_RETRY_INTERVAL_HOURS
                )
                if next_allowed_retry > now:
                    continue

            mandate = (
                db.query(PaymentMandateModel)
                .filter(PaymentMandateModel.subscription_id == sub.id)
                .order_by(PaymentMandateModel.created_at.desc())
                .first()
            )
            user = db.query(UserModel).filter(UserModel.id == sub.user_id).first()
            if not (mandate and mandate.payu_mandate_id and user):
                continue

            # Step 3: Verify UPI mandate is still active at PayU
            m_check = await client.check_mandate_status(mandate.payu_mandate_id)
            mandate.last_checked_at = utcnow()
            m_state = m_check.get("mandate_status", "failed")
            if m_state != "active":
                mandate.status = m_state
                _handle_failed_renewal_attempt(
                    db=db,
                    sub=sub,
                    user=user,
                    txn=None,
                    reason=f"UPI AutoPay mandate is '{m_state}'.",
                    force_expire=(m_state in {"revoked", "expired"}),
                )
                db.commit()
                if sub.status == "expired":
                    summary["subscriptions_expired"] += 1
                else:
                    summary["renewals_failed"] += 1
                continue

            cycle_anchor = _ensure_tz(sub.current_period_end or sub.next_billing_at)
            cycle_tag = cycle_anchor.strftime("%Y%m%d")
            idem_key = f"rec_{sub.id}_{cycle_tag}_try{sub.retry_count}"

            txn = (
                db.query(PaymentTransactionModel)
                .filter(PaymentTransactionModel.idempotency_key == idem_key)
                .first()
            )
            if txn and txn.status == "success":
                continue

            # Enforce NPCI 24h pre-debit notification prerequisite before calling `si_transaction`
            if not txn or not txn.pre_debit_notified_at:
                req_id = f"pre_{secrets.token_hex(8)}"
                debit_dt = (now + timedelta(hours=config.PRE_DEBIT_WINDOW_MIN_HOURS)).date()
                inv_disp = f"INV-{cycle_tag}-{sub.id[:6].upper()}"
                pre_res = await client.send_pre_debit_notification(
                    auth_payu_id=mandate.payu_mandate_id,
                    request_id=req_id,
                    amount_paise=sub.amount_paise,
                    debit_date=debit_dt,
                    invoice_display_number=inv_disp,
                )
                if pre_res.get("ok"):
                    rec_txnid = generate_payu_txnid("rerec")
                    txn = PaymentTransactionModel(
                        id=str(uuid.uuid4()),
                        user_id=user.id,
                        subscription_id=sub.id,
                        mandate_id=mandate.id,
                        gateway="payu",
                        payu_txnid=rec_txnid,
                        amount_paise=sub.amount_paise,
                        currency=sub.currency,
                        payment_type="recurring_debit",
                        status="initiated",
                        idempotency_key=idem_key,
                        pre_debit_request_id=req_id,
                        pre_debit_notified_at=now,
                        transaction_at=now,
                    )
                    db.add(txn)
                    sub.next_billing_at = now + timedelta(hours=config.PRE_DEBIT_WINDOW_MIN_HOURS)
                    db.commit()
                    summary["pre_debit_sent"] += 1
                else:
                    summary["pre_debit_failed"] += 1
                continue

            if (_ensure_tz(txn.pre_debit_notified_at) + timedelta(hours=config.PRE_DEBIT_WINDOW_MIN_HOURS)) > now:
                continue

            # Step 6: Execute recurring debit (`si_transaction`)
            inv_display = f"INV-{cycle_tag}-{sub.id[:6].upper()}"
            debit_res = await client.execute_recurring_debit(
                auth_payu_id=mandate.payu_mandate_id,
                txnid=txn.payu_txnid,
                amount_paise=sub.amount_paise,
                invoice_display_number=inv_display,
                phone=user.phone or "9999999999",
                email=user.email,
            )

            d_status = debit_res.get("status")
            if debit_res.get("mihpayid"):
                txn.payu_payment_id = debit_res["mihpayid"]
            if debit_res.get("bank_ref_num"):
                txn.bank_ref_num = debit_res["bank_ref_num"]

            if d_status == "success":
                reconciled = await _verify_and_reconcile_transaction(db=db, txn=txn)
                if reconciled.get("ok"):
                    summary["renewals_succeeded"] += 1
                elif reconciled.get("payment_status") == "pending":
                    summary["renewals_pending"] += 1
                else:
                    summary["renewals_failed"] += 1
            elif d_status == "pending":
                txn.status = "pending"
                db.commit()
                summary["renewals_pending"] += 1
            else:
                reason = debit_res.get("failure_reason") or "Recurring UPI AutoPay debit declined."
                _handle_failed_renewal_attempt(
                    db=db,
                    sub=sub,
                    user=user,
                    txn=txn,
                    reason=reason,
                    force_expire=False,
                )
                db.commit()
                if sub.status == "expired":
                    summary["subscriptions_expired"] += 1
                else:
                    summary["renewals_failed"] += 1
        finally:
            _release_subscription_lease(db, candidate.id)

    # Pass 3: Reconcile pending transactions
    pending_txns = (
        db.query(PaymentTransactionModel)
        .filter(PaymentTransactionModel.status == "pending")
        .all()
    )
    for p_txn in pending_txns:
        try:
            res = await _verify_and_reconcile_transaction(db=db, txn=p_txn)
            if res.get("payment_status") in {"success", "failed"}:
                summary["pending_reconciled"] += 1
        except HTTPException:
            pass

    return summary


def _handle_failed_renewal_attempt(
    db: Session,
    *,
    sub: SubscriptionModel,
    user: UserModel,
    txn: Optional[PaymentTransactionModel],
    reason: str,
    force_expire: bool = False,
) -> None:
    """Applies bounded retry, 3-day grace period, and expiry rules on failed renewal."""
    now = utcnow()
    if txn:
        txn.status = "failed"
        txn.failure_reason = reason[:512]

    sub.retry_count = (sub.retry_count or 0) + 1
    sub.last_retry_at = now

    if not sub.grace_until:
        base_end = _ensure_tz(sub.current_period_end) or now
        sub.grace_until = base_end + timedelta(days=config.SUBSCRIPTION_GRACE_DAYS)

    grace_end = _ensure_tz(sub.grace_until)
    exhausted = (
        force_expire
        or sub.retry_count > config.SUBSCRIPTION_MAX_RETRIES
        or (grace_end is not None and grace_end <= now)
    )

    if exhausted:
        sub.status = "expired"
        sub.ended_at = now
        sub.next_billing_at = None
        user.plan_tier = "free"
    else:
        sub.status = "past_due"
        sub.next_billing_at = now + timedelta(hours=config.SUBSCRIPTION_RETRY_INTERVAL_HOURS)

    pkg = get_billing_package(sub.plan_code) or {}
    send_renewal_failed_email(
        to_email=user.email,
        full_name=user.full_name,
        plan_name=pkg.get("name") or sub.plan_code,
        amount_inr=format_amount_inr(sub.amount_paise),
        reason=reason,
        grace_until=grace_end.strftime("%Y-%m-%d") if grace_end and not exhausted else "Expired",
    )

    record_audit_log(
        db,
        action="payu_renewal_failed",
        user_id=user.id,
        target_type="subscription",
        target_id=sub.id,
        metadata={
            "retry_count": sub.retry_count,
            "new_status": sub.status,
            "grace_until": grace_end.isoformat() if grace_end else None,
            "reason": reason[:200],
        },
    )


# =====================================================================
# 6. PayU Webhooks & Idempotent Reconciliation (Phase 9)
# =====================================================================

async def process_payu_webhook(
    db: Session,
    *,
    payload: Dict[str, Any],
    raw_body: bytes,
    event_id_header: Optional[str] = None,
    ip_address: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Processes PayU S2S webhooks with reverse SHA-512 verification, event deduplication,
    out-of-order safety, and S2S transaction/mandate reconciliation.
    """
    txnid = str(payload.get("txnid") or "").strip()
    mihpayid = str(payload.get("mihpayid") or payload.get("authpayuid") or "").strip()
    status_str = str(payload.get("status") or "unknown").strip().lower()
    event_type = str(payload.get("event") or f"payu.{status_str}")
    gateway_ref = mihpayid or txnid or "unknown"

    dedup_key = (
        (event_id_header or "").strip()
        or (f"payu_{mihpayid}_{txnid}_{status_str}" if (mihpayid or txnid) else "")
        or f"payu_{hashlib.sha256(raw_body).hexdigest()[:32]}"
    )

    already_seen = db.query(WebhookEventModel).filter(WebhookEventModel.event_id == dedup_key).first()
    if already_seen and already_seen.signature_valid and already_seen.status == "processed":
        return {"ok": True, "duplicate": True, "event_id": dedup_key, "event": event_type}

    webhook_salt = config.PAYU_WEBHOOK_SECRET or config.PAYU_MERCHANT_SALT
    sig_valid = verify_payu_response_hash(payload, salt=webhook_salt)
    now = utcnow()

    if not sig_valid:
        if not already_seen:
            db.add(
                WebhookEventModel(
                    provider="payu",
                    event_id=f"invalid_{secrets.token_hex(8)}_{dedup_key[:64]}",
                    event_type=event_type,
                    gateway_reference=gateway_ref,
                    payload_json=raw_body.decode("utf-8", errors="replace"),
                    signature_valid=False,
                    status="rejected",
                    received_at=now,
                    processed_at=None,
                )
            )
            record_audit_log(
                db,
                action="payu_webhook_invalid_signature",
                target_type="webhook",
                target_id=gateway_ref,
                ip_address=ip_address,
            )
            db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid PayU webhook signature.",
        )

    wh_row = already_seen or WebhookEventModel(
        provider="payu",
        event_id=dedup_key,
        event_type=event_type,
        gateway_reference=gateway_ref,
        payload_json=raw_body.decode("utf-8", errors="replace"),
        signature_valid=True,
        status="received",
        received_at=now,
        processed_at=None,
    )
    if not already_seen:
        db.add(wh_row)
        db.flush()

    txn = None
    if txnid:
        txn = (
            db.query(PaymentTransactionModel)
            .filter(PaymentTransactionModel.payu_txnid == txnid)
            .first()
        )
    if not txn and mihpayid:
        txn = (
            db.query(PaymentTransactionModel)
            .filter(PaymentTransactionModel.payu_payment_id == mihpayid)
            .first()
        )

    if txn:
        # Out-of-order guard: if transaction is already verified 'success' and subscription is 'active',
        # do not downgrade on a delayed/stale failure or pending webhook.
        if txn.status == "success" and status_str != "success":
            wh_row.status = "processed"
            wh_row.processed_at = utcnow()
            db.commit()
            return {"ok": True, "duplicate": False, "ignored_stale": True, "event": event_type}

        await _verify_and_reconcile_transaction(
            db=db,
            txn=txn,
            callback_payload=payload,
            ip_address=ip_address,
        )

    wh_row.status = "processed"
    wh_row.processed_at = utcnow()
    db.commit()
    return {"ok": True, "duplicate": False, "event_id": dedup_key, "event": event_type}
