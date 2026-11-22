"""PayU India UPI AutoPay Hosted Checkout, SHA-512 Hash Engine, and S2S WebService Client."""

from datetime import date, datetime, timedelta, timezone
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from typing import Any, Dict, Optional

from fastapi import HTTPException, status
import httpx

from backend import config

logger = logging.getLogger("scimatrix.payu")

INDIAN_MOBILE_RE = re.compile(r"^[6-9]\d{9}$")


def is_payu_configured() -> bool:
    """Returns True when server-side PayU Merchant Key and Salt are configured."""
    return bool(config.PAYU_MERCHANT_KEY and config.PAYU_MERCHANT_SALT)


def format_amount_inr(amount_paise: int) -> str:
    """Formats integer paise as an exact 2-decimal INR string (e.g., 29900 -> '299.00')."""
    if amount_paise < 0:
        raise ValueError("Amount in paise cannot be negative.")
    rupees = amount_paise / 100.0
    return f"{rupees:.2f}"


def parse_amount_to_paise(amount_str: Any) -> int:
    """Safely parses a PayU decimal amount string (e.g. '299.00') into integer paise."""
    try:
        val = float(str(amount_str).strip())
        return int(round(val * 100))
    except (ValueError, TypeError):
        return -1


def validate_indian_mobile(raw_phone: Optional[str]) -> str:
    """Validates and normalizes a 10-digit Indian mobile number required for UPI AutoPay."""
    cleaned = re.sub(r"[\s\-\(\)]+", "", (raw_phone or "").strip())
    if cleaned.startswith("+91"):
        cleaned = cleaned[3:]
    elif cleaned.startswith("91") and len(cleaned) == 12:
        cleaned = cleaned[2:]
    elif cleaned.startswith("0") and len(cleaned) == 11:
        cleaned = cleaned[1:]

    if not INDIAN_MOBILE_RE.match(cleaned):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Enter a valid 10-digit Indian mobile number for UPI AutoPay.",
        )
    return cleaned


def generate_payu_txnid(prefix: str = "resub") -> str:
    """Generates a unique, collision-resistant PayU txnid (<= 25 alphanumeric/underscore chars)."""
    clean_prefix = re.sub(r"[^a-zA-Z0-9]", "", prefix)[:6] or "resub"
    ts_hex = format(int(time.time() * 1000), "x")[-9:]
    rand_hex = secrets.token_hex(4)
    return f"{clean_prefix}_{ts_hex}_{rand_hex}"[:25]


def serialize_compact_json(payload: Dict[str, Any]) -> str:
    """Serializes a dictionary into a compact JSON string without whitespace for PayU hashing."""
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)


def build_si_details(
    billing_amount_paise: int,
    billing_cycle: str = "MONTHLY",
    billing_interval: int = 1,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    currency: str = "INR",
) -> str:
    """
    Constructs the compact JSON `si_details` string for PayU Hosted Subscription / Pay & Subscribe.
    """
    cycle = billing_cycle.strip().upper()
    if cycle not in {"DAILY", "WEEKLY", "MONTHLY", "YEARLY", "ONCE", "ADHOC"}:
        raise ValueError(f"Unsupported PayU billingCycle: {cycle}")

    today_utc = datetime.now(timezone.utc).date()
    s_date = start_date or today_utc
    e_date = end_date or (s_date + timedelta(days=365 * max(1, config.PAYU_MANDATE_VALIDITY_YEARS)))

    si_obj: Dict[str, Any] = {
        "billingAmount": format_amount_inr(billing_amount_paise),
        "billingCurrency": currency.strip().upper(),
        "billingCycle": cycle,
        "billingInterval": int(billing_interval),
        "paymentStartDate": s_date.isoformat(),
        "paymentEndDate": e_date.isoformat(),
    }
    return serialize_compact_json(si_obj)


# =====================================================================
# Official PayU SHA-512 Hash Generation & Verification
# =====================================================================

def compute_payu_subscription_request_hash(
    *,
    key: str,
    txnid: str,
    amount: str,
    productinfo: str,
    firstname: str,
    email: str,
    udf1: str = "",
    udf2: str = "",
    udf3: str = "",
    udf4: str = "",
    udf5: str = "",
    si_details: str,
    salt: str,
) -> str:
    """
    Computes the official PayU SHA-512 request hash for Hosted Subscription / SI registration (api_version=7):
    SHA512(key|txnid|amount|productinfo|firstname|email|udf1|udf2|udf3|udf4|udf5||||||si_details|SALT)
    Notice the exact 6 pipes (`||||||`) between `udf5` and `si_details` representing empty udf6..udf10.
    """
    if not (key and txnid and amount and productinfo and email and si_details and salt):
        raise ValueError("Missing mandatory fields for PayU subscription request hash.")

    hash_sequence = (
        f"{key}|{txnid}|{amount}|{productinfo}|{firstname}|{email}|"
        f"{udf1}|{udf2}|{udf3}|{udf4}|{udf5}||||||{si_details}|{salt}"
    )
    return hashlib.sha512(hash_sequence.encode("utf-8")).hexdigest().lower()


def compute_payu_standard_request_hash(
    *,
    key: str,
    txnid: str,
    amount: str,
    productinfo: str,
    firstname: str,
    email: str,
    udf1: str = "",
    udf2: str = "",
    udf3: str = "",
    udf4: str = "",
    udf5: str = "",
    salt: str,
) -> str:
    """
    Computes the standard PayU SHA-512 request hash (without si_details):
    SHA512(key|txnid|amount|productinfo|firstname|email|udf1|udf2|udf3|udf4|udf5||||||SALT)
    """
    hash_sequence = (
        f"{key}|{txnid}|{amount}|{productinfo}|{firstname}|{email}|"
        f"{udf1}|{udf2}|{udf3}|{udf4}|{udf5}||||||{salt}"
    )
    return hashlib.sha512(hash_sequence.encode("utf-8")).hexdigest().lower()


def compute_payu_response_hash(
    *,
    salt: str,
    status_str: str,
    key: str,
    txnid: str,
    amount: str,
    productinfo: str,
    firstname: str,
    email: str,
    udf1: str = "",
    udf2: str = "",
    udf3: str = "",
    udf4: str = "",
    udf5: str = "",
    additional_charges: Optional[str] = None,
) -> str:
    """
    Computes the official PayU Reverse Response / Webhook SHA-512 hash:
    Without additionalCharges:
      SHA512(SALT|status||||||udf5|udf4|udf3|udf2|udf1|email|firstname|productinfo|amount|txnid|key)
    With additionalCharges:
      SHA512(additionalCharges|SALT|status||||||udf5|udf4|udf3|udf2|udf1|email|firstname|productinfo|amount|txnid|key)
    """
    core = (
        f"{salt}|{status_str}||||||"
        f"{udf5}|{udf4}|{udf3}|{udf2}|{udf1}|"
        f"{email}|{firstname}|{productinfo}|{amount}|{txnid}|{key}"
    )
    if additional_charges is not None and str(additional_charges).strip() != "":
        core = f"{str(additional_charges).strip()}|{core}"
    return hashlib.sha512(core.encode("utf-8")).hexdigest().lower()


def verify_payu_response_hash(
    payload: Dict[str, Any],
    salt: Optional[str] = None,
) -> bool:
    """Verifies a PayU callback or webhook reverse SHA-512 hash in constant time."""
    secret_salt = (salt if salt is not None else config.PAYU_MERCHANT_SALT).strip()
    posted_hash = str(payload.get("hash") or "").strip().lower()
    if not (secret_salt and posted_hash):
        return False

    expected = compute_payu_response_hash(
        salt=secret_salt,
        status_str=str(payload.get("status") or ""),
        key=str(payload.get("key") or ""),
        txnid=str(payload.get("txnid") or ""),
        amount=str(payload.get("amount") or ""),
        productinfo=str(payload.get("productinfo") or ""),
        firstname=str(payload.get("firstname") or ""),
        email=str(payload.get("email") or ""),
        udf1=str(payload.get("udf1") or ""),
        udf2=str(payload.get("udf2") or ""),
        udf3=str(payload.get("udf3") or ""),
        udf4=str(payload.get("udf4") or ""),
        udf5=str(payload.get("udf5") or ""),
        additional_charges=payload.get("additionalCharges") or payload.get("additional_charges"),
    )
    return hmac.compare_digest(expected, posted_hash)


def compute_payu_command_hash(key: str, command: str, var1: str, salt: str) -> str:
    """
    Computes the official PayU WebService S2S command hash:
    SHA512(key|command|var1|SALT)
    """
    raw = f"{key}|{command}|{var1}|{salt}"
    return hashlib.sha512(raw.encode("utf-8")).hexdigest().lower()


# =====================================================================
# PayU Server-to-Server (S2S) Postservice Gateway Client
# =====================================================================

class PayUGatewayClient:
    """
    Executes authenticated server-to-server commands against PayU India's postservice API:
    - verify_payment
    - check_mandate_status
    - pre_debit_SI
    - si_transaction
    - upi_mandate_revoke
    Never logs merchant salt or full secret credentials.
    """

    def __init__(
        self,
        merchant_key: Optional[str] = None,
        merchant_salt: Optional[str] = None,
        postservice_url: Optional[str] = None,
    ) -> None:
        self.merchant_key = (merchant_key if merchant_key is not None else config.PAYU_MERCHANT_KEY).strip()
        self.merchant_salt = (merchant_salt if merchant_salt is not None else config.PAYU_MERCHANT_SALT).strip()
        self.postservice_url = (postservice_url if postservice_url is not None else config.PAYU_POSTSERVICE_URL).strip()

    def _require_credentials(self) -> tuple[str, str, str]:
        key = self.merchant_key or config.PAYU_MERCHANT_KEY
        salt = self.merchant_salt or config.PAYU_MERCHANT_SALT
        url = self.postservice_url or config.PAYU_POSTSERVICE_URL
        if not (key and salt):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="PayU merchant credentials are not configured on this server.",
            )
        return key, salt, url

    async def _post_command(self, command: str, var1: str) -> Dict[str, Any]:
        key, salt, url = self._require_credentials()
        cmd_hash = compute_payu_command_hash(key=key, command=command, var1=var1, salt=salt)
        form_data = {
            "key": key,
            "command": command,
            "var1": var1,
            "hash": cmd_hash,
        }
        try:
            async with httpx.AsyncClient(timeout=25.0) as client:
                resp = await client.post(
                    url,
                    data=form_data,
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                )
                resp.raise_for_status()
                return resp.json()
        except httpx.HTTPError as exc:
            logger.error("PayU S2S command %s failed with HTTP error: %s", command, type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Unable to reach PayU verification service ({command}).",
            ) from exc
        except ValueError as exc:
            logger.error("PayU S2S command %s returned non-JSON payload", command)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Invalid response from PayU verification service ({command}).",
            ) from exc

    async def verify_payment(self, txnid: str) -> Dict[str, Any]:
        """
        Independently verifies a transaction by txnid via PayU's `verify_payment` S2S API.
        Returns normalized dictionary:
          {
            "verified": bool,
            "status": "success" | "pending" | "failure",
            "txnid": str,
            "mihpayid": str | None,
            "amount_paise": int,
            "mode": str,
            "bank_ref_num": str | None,
            "upi_va": str | None,
            "error_message": str | None,
            "raw": dict
          }
        """
        raw = await self._post_command("verify_payment", txnid)
        txn_map = raw.get("transaction_details") or {}
        details = txn_map.get(txnid) or {}
        if not details and isinstance(txn_map, dict) and len(txn_map) == 1:
            details = next(iter(txn_map.values())) or {}

        raw_status = str(details.get("status") or "").strip().lower()
        if raw_status == "success":
            norm_status = "success"
        elif raw_status in {"pending", "in progress", "initiated"}:
            norm_status = "pending"
        else:
            norm_status = "failure"

        amt_str = details.get("amt") or details.get("transaction_amount") or details.get("amount") or "0.00"
        amount_paise = parse_amount_to_paise(amt_str)

        return {
            "verified": int(raw.get("status", 0)) == 1 and bool(details),
            "status": norm_status,
            "txnid": str(details.get("txnid") or txnid),
            "mihpayid": str(details.get("mihpayid") or "") or None,
            "amount_paise": amount_paise,
            "mode": str(details.get("mode") or ""),
            "bank_ref_num": str(details.get("bank_ref_num") or "") or None,
            "upi_va": str(details.get("field3") or details.get("upi_va") or "") or None,
            "error_message": str(details.get("error_Message") or details.get("field9") or "") or None,
            "raw": raw,
        }

    async def check_mandate_status(self, auth_payu_id: str, request_id: Optional[str] = None) -> Dict[str, Any]:
        """
        Queries PayU `check_mandate_status` S2S API to confirm the actual UPI AutoPay mandate state.
        Returns normalized dictionary:
          {
            "mandate_status": "active" | "paused" | "revoked" | "expired" | "pending" | "failed",
            "authpayuid": str,
            "raw": dict
          }
        """
        req_id = request_id or f"chk_{secrets.token_hex(8)}"
        var1 = serialize_compact_json({"authPayuId": str(auth_payu_id), "requestId": req_id})
        raw = await self._post_command("check_mandate_status", var1)

        raw_state = str(
            raw.get("mandate_status")
            or raw.get("status_desc")
            or (raw.get("details") or {}).get("status")
            or raw.get("status")
            or ""
        ).strip().lower()

        if raw_state in {"active", "1", "success", "registered"}:
            norm = "active"
        elif raw_state in {"paused", "pause", "suspended"}:
            norm = "paused"
        elif raw_state in {"revoked", "cancelled", "canceled", "deleted"}:
            norm = "revoked"
        elif raw_state in {"expired"}:
            norm = "expired"
        elif raw_state in {"pending", "initiated", "in_progress"}:
            norm = "pending"
        else:
            norm = "failed"

        return {
            "mandate_status": norm,
            "authpayuid": str(auth_payu_id),
            "request_id": req_id,
            "raw": raw,
        }

    async def send_pre_debit_notification(
        self,
        *,
        auth_payu_id: str,
        request_id: str,
        amount_paise: int,
        debit_date: date,
        invoice_display_number: str,
    ) -> Dict[str, Any]:
        """
        Sends mandatory 24–36h Pre-Debit Notification (`pre_debit_SI`) to PayU.
        """
        var1 = serialize_compact_json(
            {
                "authpayuid": str(auth_payu_id),
                "requestId": str(request_id),
                "amount": format_amount_inr(amount_paise),
                "debitDate": debit_date.isoformat(),
                "invoiceDisplayNumber": str(invoice_display_number),
            }
        )
        raw = await self._post_command("pre_debit_SI", var1)
        status_flag = str(raw.get("status") or "").strip().lower()
        ok = status_flag in {"1", "success", "true"} or int(raw.get("status", 0) or 0) == 1
        return {
            "ok": ok,
            "request_id": request_id,
            "message": str(raw.get("message") or raw.get("msg") or ""),
            "raw": raw,
        }

    async def execute_recurring_debit(
        self,
        *,
        auth_payu_id: str,
        txnid: str,
        amount_paise: int,
        invoice_display_number: str,
        phone: str,
        email: str,
    ) -> Dict[str, Any]:
        """
        Executes a recurring UPI AutoPay debit (`si_transaction`) against an active mandate.
        """
        var1 = serialize_compact_json(
            {
                "authpayuid": str(auth_payu_id),
                "invoiceDisplayNumber": str(invoice_display_number),
                "amount": format_amount_inr(amount_paise),
                "txnid": str(txnid),
                "phone": str(phone),
                "email": str(email),
                "udf2": "",
                "udf3": "",
                "udf4": "",
                "udf5": "",
            }
        )
        raw = await self._post_command("si_transaction", var1)
        details = (raw.get("details") or {}).get(txnid) or raw.get("details") or raw
        raw_status = str(
            details.get("status") if isinstance(details, dict) else raw.get("status") or ""
        ).strip().lower()

        if raw_status in {"captured", "success", "1"}:
            norm_status = "success"
        elif raw_status in {"pending", "in progress", "initiated", "queued"}:
            norm_status = "pending"
        else:
            norm_status = "failed"

        mihpayid = None
        bank_ref = None
        reason = None
        if isinstance(details, dict):
            mihpayid = str(details.get("mihpayid") or details.get("payu_id") or "") or None
            bank_ref = str(details.get("bank_ref_num") or "") or None
            reason = str(details.get("error_Message") or details.get("field9") or raw.get("msg") or "") or None

        return {
            "status": norm_status,
            "txnid": txnid,
            "mihpayid": mihpayid,
            "bank_ref_num": bank_ref,
            "failure_reason": reason,
            "raw": raw,
        }

    async def revoke_upi_mandate(self, auth_payu_id: str, request_id: Optional[str] = None) -> Dict[str, Any]:
        """
        Cancels/revokes a UPI AutoPay mandate at PayU via `upi_mandate_revoke`.
        """
        req_id = request_id or f"rev_{secrets.token_hex(8)}"
        var1 = serialize_compact_json({"authPayuId": str(auth_payu_id), "requestId": req_id})
        raw = await self._post_command("upi_mandate_revoke", var1)
        status_val = str(raw.get("status") or "").strip().lower()
        ok = status_val in {"1", "success", "true", "revoked", "cancelled"}
        return {
            "ok": ok,
            "request_id": req_id,
            "message": str(raw.get("message") or raw.get("msg") or ""),
            "raw": raw,
        }


_payu_client_instance: Optional[PayUGatewayClient] = None


def get_payu_client() -> PayUGatewayClient:
    """Returns active PayUGatewayClient instance (supports test injection)."""
    global _payu_client_instance
    if _payu_client_instance is None:
        _payu_client_instance = PayUGatewayClient()
    return _payu_client_instance


def set_payu_client(client: Optional[PayUGatewayClient]) -> None:
    """Overrides PayUGatewayClient instance for isolated testing."""
    global _payu_client_instance
    _payu_client_instance = client

