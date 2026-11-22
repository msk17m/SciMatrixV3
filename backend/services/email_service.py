"""Transactional email service (Resend HTTP API, SMTP in production, local JSONL outbox in dev/test)."""

from email.message import EmailMessage
import json
import logging
import smtplib
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import quote

import httpx

from backend import config

logger = logging.getLogger("scimatrix.email")


def _write_to_dev_outbox(category: str, to_email: str, subject: str, text_body: str) -> None:
    try:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        outbox_path = config.DATA_DIR / "dev_outbox.jsonl"
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "category": category,
            "to": to_email,
            "subject": subject,
            "body": text_body,
        }
        with outbox_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        logger.info("Recorded %s email for %s in dev outbox (%s)", category, to_email, outbox_path.name)
    except Exception as outbox_exc:
        logger.error("Failed to write to dev outbox: %s", outbox_exc)


def _send_via_brevo(to_email: str, subject: str, text_body: str, html_body: Optional[str] = None) -> bool:
    """Delivers transactional email using Brevo HTTPS REST API (Port 443 — bypasses Render free tier SMTP blocks)."""
    sender_email = config.BREVO_FROM_EMAIL or config.SMTP_USER or "saqibkhan17may@gmail.com"
    sender_name = config.APP_NAME
    formatted_html = html_body or (
        "<div style=\"font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; "
        "max-width: 580px; margin: 0 auto; padding: 24px; color: #1e293b; line-height: 1.6;\">"
        f"<h2 style=\"color: #0f172a; margin-bottom: 16px;\">{config.APP_NAME}</h2>"
        f"<div style=\"white-space: pre-wrap; background: #f8fafc; border: 1px solid #e2e8f0; padding: 18px; border-radius: 8px;\">{text_body}</div>"
        f"<p style=\"font-size: 12px; color: #64748b; margin-top: 24px;\">Sent securely by {config.APP_NAME} Research Platform</p>"
        "</div>"
    )
    payload = {
        "sender": {"name": sender_name, "email": sender_email},
        "to": [{"email": to_email}],
        "subject": subject,
        "textContent": text_body,
        "htmlContent": formatted_html,
    }
    with httpx.Client(timeout=10.0) as client:
        resp = client.post(
            "https://api.brevo.com/v3/smtp/email",
            headers={
                "api-key": config.BREVO_API_KEY,
                "Content-Type": "application/json",
                "accept": "application/json",
            },
            json=payload,
        )
    if resp.status_code in {200, 201}:
        res_data = resp.json()
        logger.info("Sent email to %s via Brevo API (messageId: %s)", to_email, res_data.get("messageId"))
        return True
    else:
        logger.error("Brevo API failed (%s): %s", resp.status_code, resp.text)
        return False


def _send_via_resend(to_email: str, subject: str, text_body: str, html_body: Optional[str] = None) -> bool:
    """Delivers transactional email using Resend REST API."""
    sender = config.RESEND_FROM_EMAIL or "onboarding@resend.dev"
    formatted_html = html_body or (
        "<div style=\"font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; "
        "max-width: 580px; margin: 0 auto; padding: 24px; color: #1e293b; line-height: 1.6;\">"
        f"<h2 style=\"color: #0f172a; margin-bottom: 16px;\">{config.APP_NAME}</h2>"
        f"<div style=\"white-space: pre-wrap; background: #f8fafc; border: 1px solid #e2e8f0; padding: 18px; border-radius: 8px;\">{text_body}</div>"
        f"<p style=\"font-size: 12px; color: #64748b; margin-top: 24px;\">Sent securely by {config.APP_NAME} Research Platform</p>"
        "</div>"
    )
    payload = {
        "from": sender,
        "to": [to_email],
        "subject": subject,
        "text": text_body,
        "html": formatted_html,
    }
    with httpx.Client(timeout=10.0) as client:
        resp = client.post(
            "https://api.resend.com/emails",
            headers={
                "Authorization": f"Bearer {config.RESEND_API_KEY}",
                "Content-Type": "application/json",
            },
            json=payload,
        )
    if resp.status_code in {200, 201}:
        res_data = resp.json()
        logger.info("Sent email to %s via Resend API (id: %s)", to_email, res_data.get("id"))
        return True
    else:
        logger.error("Resend API failed (%s): %s", resp.status_code, resp.text)
        return False


def _deliver_email(to_email: str, subject: str, text_body: str, category: str, html_body: Optional[str] = None) -> bool:
    """Delivers transactional email via Resend API, SMTP, or writes to development outbox."""
    # Automated tests always write to local JSONL outbox to remain fast, deterministic, and offline
    if config.APP_ENV == "test":
        _write_to_dev_outbox(category, to_email, subject, text_body)
        return True

    # In local development, record to outbox for inspection
    if config.APP_ENV == "development":
        _write_to_dev_outbox(category, to_email, subject, text_body)

    # 1. Brevo HTTP API (Port 443 — works across Render free/paid tiers)
    if config.BREVO_API_KEY:
        try:
            if _send_via_brevo(to_email, subject, text_body, html_body):
                logger.info("Sent %s email to %s via Brevo API", category, to_email)
                return True
        except Exception as brevo_exc:
            logger.error("Failed to deliver %s email to %s via Brevo API: %s", category, to_email, brevo_exc)

    # 2. SMTP (if configured)
    if config.SMTP_HOST:
        try:
            msg = EmailMessage()
            msg["Subject"] = subject
            msg["From"] = config.SMTP_FROM_EMAIL
            msg["To"] = to_email
            msg.set_content(text_body)
            if html_body:
                msg.add_alternative(html_body, subtype="html")

            with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=10) as server:
                if config.SMTP_USE_TLS:
                    server.starttls()
                if config.SMTP_USER and config.SMTP_PASSWORD:
                    server.login(config.SMTP_USER, config.SMTP_PASSWORD)
                server.send_message(msg)
            logger.info("Sent %s email to %s via SMTP", category, to_email)
            return True
        except Exception as smtp_exc:
            logger.error("Failed to deliver %s email to %s via SMTP (%s): %s", category, to_email, config.SMTP_HOST, smtp_exc)

    # 2. Secondary delivery: Resend HTTP API
    if config.RESEND_API_KEY:
        try:
            if _send_via_resend(to_email, subject, text_body, html_body):
                logger.info("Sent %s email to %s via Resend API", category, to_email)
                return True
        except Exception as resend_exc:
            logger.error("Failed to deliver %s email to %s via Resend API: %s", category, to_email, resend_exc)

    # In development mode, dev outbox recording is sufficient if no real provider is available
    if config.APP_ENV == "development":
        return True

    logger.error("No working email provider configured in %s; could not deliver %s email to %s", config.APP_ENV, category, to_email)
    return False


def send_verification_email(to_email: str, full_name: str, raw_token: str) -> bool:
    """Sends cryptographic email-verification link."""
    verify_url = f"{config.APP_BASE_URL}/?action=verify-email&token={quote(raw_token)}"
    greeting = full_name.strip() or "Researcher"
    body = (
        f"Hello {greeting},\n\n"
        f"Verify your {config.APP_NAME} email address to activate your account and unlock "
        f"your complimentary Quick Literature Review:\n\n"
        f"{verify_url}\n\n"
        f"Verification token: {raw_token}\n\n"
        f"This link expires in {config.EMAIL_VERIFY_EXPIRE_HOURS} hours.\n"
        f"If you did not create an account, you can safely ignore this message.\n"
    )
    return _deliver_email(
        to_email=to_email,
        subject=f"Verify your {config.APP_NAME} account",
        text_body=body,
        category="verify_email",
    )


def send_password_reset_email(to_email: str, full_name: str, raw_token: str) -> bool:
    """Sends time-limited password recovery link."""
    reset_url = f"{config.APP_BASE_URL}/?action=reset-password&token={quote(raw_token)}"
    greeting = full_name.strip() or "Researcher"
    body = (
        f"Hello {greeting},\n\n"
        f"A password reset was requested for your {config.APP_NAME} account.\n"
        f"Use the link below within {config.PASSWORD_RESET_EXPIRE_MINUTES} minutes to set a new password:\n\n"
        f"{reset_url}\n\n"
        f"Reset token: {raw_token}\n\n"
        f"If you did not request this change, ignore this email — your password remains unchanged.\n"
    )
    return _deliver_email(
        to_email=to_email,
        subject=f"Reset your {config.APP_NAME} password",
        text_body=body,
        category="reset_password",
    )


def send_mandate_activated_email(
    *,
    to_email: str,
    full_name: str,
    plan_name: str,
    amount_inr: str,
    billing_cycle: str,
    mandate_id: str,
    next_billing_date: str,
) -> bool:
    """Sends UPI AutoPay mandate registration confirmation email."""
    greeting = full_name.strip() or "Researcher"
    body = (
        f"Hello {greeting},\n\n"
        f"Your {config.APP_NAME} UPI AutoPay mandate has been registered and verified.\n\n"
        f"Plan: {plan_name}\n"
        f"Recurring Amount: INR {amount_inr} ({billing_cycle})\n"
        f"PayU Mandate Reference: {mandate_id}\n"
        f"Next Scheduled Billing Date: {next_billing_date}\n\n"
        f"You can view your subscription, download invoices, or cancel your UPI AutoPay mandate "
        f"at any time from your {config.APP_NAME} Billing dashboard:\n"
        f"{config.APP_BASE_URL}\n"
    )
    return _deliver_email(
        to_email=to_email,
        subject=f"UPI AutoPay Mandate Active — {config.APP_NAME}",
        text_body=body,
        category="mandate_activated",
    )


def send_payment_receipt_email(
    *,
    to_email: str,
    full_name: str,
    invoice_number: str,
    plan_name: str,
    amount_inr: str,
    txnid: str,
    payu_payment_id: str,
    period_end_date: str,
) -> bool:
    """Sends confirmed payment receipt and invoice notification email."""
    greeting = full_name.strip() or "Researcher"
    body = (
        f"Hello {greeting},\n\n"
        f"Thank you for your payment to {config.APP_NAME}.\n\n"
        f"Invoice Number: {invoice_number}\n"
        f"Plan: {plan_name}\n"
        f"Amount Paid: INR {amount_inr}\n"
        f"Transaction Reference: {txnid}\n"
        f"Gateway Payment ID: {payu_payment_id}\n"
        f"Current Billing Period Valid Until: {period_end_date}\n\n"
        f"Access your invoice history inside {config.APP_NAME}:\n"
        f"{config.APP_BASE_URL}\n"
    )
    return _deliver_email(
        to_email=to_email,
        subject=f"Payment Receipt {invoice_number} — {config.APP_NAME}",
        text_body=body,
        category="payment_receipt",
    )


def send_pre_debit_notification_email(
    *,
    to_email: str,
    full_name: str,
    plan_name: str,
    amount_inr: str,
    debit_date: str,
    mandate_id: str,
) -> bool:
    """Sends 24–36h advance pre-debit notification email before a scheduled UPI AutoPay renewal."""
    greeting = full_name.strip() or "Researcher"
    body = (
        f"Hello {greeting},\n\n"
        f"This is an advance notice that your {config.APP_NAME} subscription ({plan_name}) "
        f"is scheduled for automatic renewal via UPI AutoPay.\n\n"
        f"Scheduled Debit Amount: INR {amount_inr}\n"
        f"Scheduled Debit Date: {debit_date}\n"
        f"Mandate Reference: {mandate_id}\n\n"
        f"If you wish to cancel before renewal, visit your {config.APP_NAME} Billing settings:\n"
        f"{config.APP_BASE_URL}\n"
    )
    return _deliver_email(
        to_email=to_email,
        subject=f"Upcoming UPI AutoPay Renewal on {debit_date} — {config.APP_NAME}",
        text_body=body,
        category="pre_debit_notice",
    )


def send_renewal_failed_email(
    *,
    to_email: str,
    full_name: str,
    plan_name: str,
    amount_inr: str,
    reason: str,
    grace_until: str,
) -> bool:
    """Notifies the customer when a recurring UPI AutoPay debit fails and indicates grace-period status."""
    greeting = full_name.strip() or "Researcher"
    body = (
        f"Hello {greeting},\n\n"
        f"We could not process the scheduled UPI AutoPay renewal for your {config.APP_NAME} "
        f"subscription ({plan_name}, INR {amount_inr}).\n\n"
        f"Reason reported by gateway: {reason}\n"
        f"Grace Period Access Until: {grace_until}\n\n"
        f"Please ensure your UPI AutoPay mandate is active and funded, or update your subscription "
        f"in {config.APP_NAME}:\n"
        f"{config.APP_BASE_URL}\n"
    )
    return _deliver_email(
        to_email=to_email,
        subject=f"Action Required: Subscription Renewal Failed — {config.APP_NAME}",
        text_body=body,
        category="renewal_failed",
    )


def send_mandate_cancelled_email(
    *,
    to_email: str,
    full_name: str,
    plan_name: str,
    mandate_id: str,
    access_until: str,
) -> bool:
    """Confirms that the customer's UPI AutoPay mandate has been revoked at PayU."""
    greeting = full_name.strip() or "Researcher"
    body = (
        f"Hello {greeting},\n\n"
        f"Your {config.APP_NAME} UPI AutoPay mandate ({mandate_id}) for {plan_name} has been "
        f"cancelled and revoked. No future recurring charges will be initiated.\n\n"
        f"Your paid subscription benefits remain active until: {access_until}\n\n"
        f"Dashboard: {config.APP_BASE_URL}\n"
    )
    return _deliver_email(
        to_email=to_email,
        subject=f"UPI AutoPay Mandate Cancelled — {config.APP_NAME}",
        text_body=body,
        category="mandate_cancelled",
    )


def diagnose_email_delivery(to_email: str) -> dict:
    """Runs a live dispatch attempt and returns transmission diagnostics for all configured channels."""
    details = {
        "to_email": to_email,
        "brevo": {"configured": bool(config.BREVO_API_KEY), "status": "skipped", "error": None},
        "smtp": {
            "configured": bool(config.SMTP_HOST),
            "host": config.SMTP_HOST,
            "port": config.SMTP_PORT,
            "user": config.SMTP_USER,
            "status": "skipped",
            "error": None,
        },
        "resend": {"configured": bool(config.RESEND_API_KEY), "status": "skipped", "error": None},
    }

    # 1. Brevo test
    if config.BREVO_API_KEY:
        try:
            if _send_via_brevo(to_email, f"SciMatrix Test via Brevo ({datetime.now(timezone.utc).strftime('%H:%M:%S UTC')})", "This is a diagnostic test email."):
                details["brevo"]["status"] = "success"
                return {"ok": True, "provider": "brevo", "message": f"Successfully delivered test email to {to_email} via Brevo HTTP API", "details": details}
            else:
                details["brevo"]["status"] = "failed"
                details["brevo"]["error"] = "API returned error (check Brevo logs / API key)"
        except Exception as exc:
            details["brevo"]["status"] = "error"
            details["brevo"]["error"] = f"{type(exc).__name__}: {exc}"

    # 2. SMTP test
    if config.SMTP_HOST:
        try:
            msg = EmailMessage()
            msg["Subject"] = f"SciMatrix Test via SMTP ({datetime.now(timezone.utc).strftime('%H:%M:%S UTC')})"
            msg["From"] = config.SMTP_FROM_EMAIL
            msg["To"] = to_email
            msg.set_content("This is a diagnostic test email from SciMatrix.")
            with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=8) as server:
                if config.SMTP_USE_TLS:
                    server.starttls()
                if config.SMTP_USER and config.SMTP_PASSWORD:
                    server.login(config.SMTP_USER, config.SMTP_PASSWORD)
                server.send_message(msg)
            details["smtp"]["status"] = "success"
            return {"ok": True, "provider": "smtp", "message": f"Successfully delivered test email to {to_email} via SMTP ({config.SMTP_HOST})", "details": details}
        except Exception as exc:
            details["smtp"]["status"] = "failed"
            details["smtp"]["error"] = f"{type(exc).__name__}: {exc}"

    # 3. Resend test
    if config.RESEND_API_KEY:
        try:
            if _send_via_resend(to_email, f"SciMatrix Test via Resend ({datetime.now(timezone.utc).strftime('%H:%M:%S UTC')})", "This is a diagnostic test email."):
                details["resend"]["status"] = "success"
                return {"ok": True, "provider": "resend", "message": f"Successfully delivered test email to {to_email} via Resend API", "details": details}
            else:
                details["resend"]["status"] = "failed"
                details["resend"]["error"] = "Resend API returned non-200 (if unverified domain, only account owner can receive)"
        except Exception as exc:
            details["resend"]["status"] = "error"
            details["resend"]["error"] = f"{type(exc).__name__}: {exc}"

    return {"ok": False, "provider": None, "message": "Failed to send email across all configured channels", "details": details}


