"""Invoice generation and optional GST calculation service for confirmed payments."""

from datetime import datetime, timezone
import json
import secrets
import uuid
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from backend import config
from backend.models import InvoiceModel, PaymentTransactionModel, SubscriptionModel, UserModel, utcnow
from backend.services.email_service import send_payment_receipt_email
from backend.services.payu_service import format_amount_inr


def generate_invoice_number() -> str:
    """Generates a unique human-readable invoice number (INV-YYYYMMDD-XXXXXX)."""
    date_part = datetime.now(timezone.utc).strftime("%Y%m%d")
    rand_part = secrets.token_hex(3).upper()
    return f"INV-{date_part}-{rand_part}"


def compute_tax_breakdown(total_paise: int) -> tuple[int, int, Optional[str]]:
    """
    Computes subtotal_paise, tax_paise, and tax_details_json.
    When `MERCHANT_GSTIN` is configured, treats `total_paise` as GST-inclusive at `GST_RATE_PERCENT` (default 18%).
    Otherwise returns zero tax (non-GST receipt/invoice).
    """
    if not config.MERCHANT_GSTIN or config.GST_RATE_PERCENT <= 0:
        return total_paise, 0, None

    rate = config.GST_RATE_PERCENT
    subtotal_paise = int(round((total_paise * 100.0) / (100.0 + rate)))
    tax_paise = max(0, total_paise - subtotal_paise)
    half_tax = tax_paise // 2
    other_half = tax_paise - half_tax

    tax_meta: Dict[str, Any] = {
        "gst_enabled": True,
        "merchant_legal_name": config.MERCHANT_LEGAL_NAME,
        "merchant_gstin": config.MERCHANT_GSTIN,
        "merchant_state_code": config.MERCHANT_STATE_CODE,
        "sac_code": config.GST_SAC_CODE,
        "gst_rate_percent": rate,
        "cgst_paise": half_tax,
        "sgst_paise": other_half,
    }
    return subtotal_paise, tax_paise, json.dumps(tax_meta, ensure_ascii=False)


def issue_invoice_for_transaction(
    db: Session,
    *,
    user: UserModel,
    subscription: Optional[SubscriptionModel],
    transaction: PaymentTransactionModel,
    plan_code: str,
    send_email: bool = True,
) -> InvoiceModel:
    """
    Idempotently creates an `InvoiceModel` for a verified `PaymentTransactionModel`
    and optionally emails the payment receipt to the customer.
    """
    existing = (
        db.query(InvoiceModel)
        .filter(InvoiceModel.transaction_id == transaction.id)
        .first()
    )
    if existing:
        return existing

    subtotal_paise, tax_paise, tax_json = compute_tax_breakdown(transaction.amount_paise)
    now = utcnow()
    inv_no = generate_invoice_number()

    invoice = InvoiceModel(
        id=str(uuid.uuid4()),
        invoice_number=inv_no,
        user_id=user.id,
        customer_email=user.email,
        customer_name=user.full_name or "Researcher",
        subscription_id=subscription.id if subscription else transaction.subscription_id,
        transaction_id=transaction.id,
        plan_code=plan_code,
        subtotal_paise=subtotal_paise,
        tax_paise=tax_paise,
        total_paise=transaction.amount_paise,
        currency=transaction.currency or "INR",
        tax_details_json=tax_json,
        status="paid",
        issued_at=now,
        paid_at=transaction.verified_at or now,
    )
    db.add(invoice)
    db.flush()

    if send_email and transaction.amount_paise > 0:
        pkg = config.BILLING_PACKAGES.get(plan_code) or {}
        plan_name = pkg.get("name") or plan_code
        period_end_str = (
            subscription.current_period_end.strftime("%Y-%m-%d")
            if subscription and subscription.current_period_end
            else now.strftime("%Y-%m-%d")
        )
        send_payment_receipt_email(
            to_email=user.email,
            full_name=user.full_name,
            invoice_number=invoice.invoice_number,
            plan_name=plan_name,
            amount_inr=format_amount_inr(invoice.total_paise),
            txnid=transaction.payu_txnid,
            payu_payment_id=transaction.payu_payment_id or "Verified",
            period_end_date=period_end_str,
        )

    return invoice


def serialize_invoice(inv: InvoiceModel) -> Dict[str, Any]:
    """Serializes an `InvoiceModel` for API responses."""
    tax_details = None
    if inv.tax_details_json:
        try:
            tax_details = json.loads(inv.tax_details_json)
        except ValueError:
            tax_details = None

    return {
        "id": inv.id,
        "invoice_number": inv.invoice_number,
        "package_code": inv.plan_code,
        "plan_code": inv.plan_code,
        "customer_email": inv.customer_email,
        "customer_name": inv.customer_name,
        "subtotal_paise": inv.subtotal_paise,
        "tax_paise": inv.tax_paise,
        "amount_paise": inv.total_paise,
        "amount_inr": round(inv.total_paise / 100.0, 2),
        "currency": inv.currency,
        "credits_granted": 0,
        "status": inv.status,
        "subscription_id": inv.subscription_id,
        "transaction_id": inv.transaction_id,
        "tax_details": tax_details,
        "created_at": inv.issued_at.isoformat() if inv.issued_at else None,
        "paid_at": inv.paid_at.isoformat() if inv.paid_at else None,
    }

