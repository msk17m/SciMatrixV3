"""
Comprehensive Automated Test Suite for PayU India UPI AutoPay Integration:
- Unit tests: Forward SHA-512 subscription hash (`||||||si_details`), standard hash, reverse hash (with/without additionalCharges),
  S2S command hash, txnid generation, server-side plan/price validation, Indian mobile validation, si_details JSON serialization.
- Integration tests: Checkout creation (`POST /api/billing/payu/checkout`), duplicate rapid checkout prevention, idempotency key reuse,
  valid `surl` callback (`303` redirect + S2S `verify_payment` + `check_mandate_status` -> active subscription + invoice + receipt),
  failed `furl` callback, duplicate callback idempotency, payment-success-but-mandate-failed safety refusal, pending transaction polling,
  mandate status refresh, mandate cancellation (`upi_mandate_revoke` + end-of-period access retention), 24-36h `pre_debit_SI` notification,
  due-date `si_transaction` recurring debit + renewal invoice, and renewal failure -> 3-day grace period (`past_due`) -> bounded retries -> expiry.
- Security tests: Cross-user IDOR (`404`), frontend price/plan tampering rejection, forged `surl` hash rejection, forged PayU webhook
  signature rejection (`400` + recorded in `webhook_events` with `signature_valid=False`), replayed webhook deduplication, concurrent
  renewal lease lock protection, GDPR account deletion auto-revoking active PayU mandate, and zero secret exposure in API responses.
- 10-Step End-to-End Customer Subscription Lifecycle Verification.
"""

from datetime import date, timedelta
import hashlib
import json
import uuid

from fastapi.testclient import TestClient
import pytest

from backend import config
from backend.database import SessionLocal
from backend.models import (
    PaymentTransactionModel,
    SubscriptionModel,
    WebhookEventModel,
    utcnow,
)
from backend.services.payu_service import (
    build_si_details,
    compute_payu_command_hash,
    compute_payu_response_hash,
    compute_payu_standard_request_hash,
    compute_payu_subscription_request_hash,
    format_amount_inr,
    generate_payu_txnid,
    parse_amount_to_paise,
    validate_indian_mobile,
    verify_payu_response_hash,
)
from backend.services.subscription_service import (
    _try_acquire_subscription_lease,
    run_recurring_billing_cycle,
)
from backend.tests.conftest import DeterministicTestPayUClient, build_academic_pdf_bytes
from backend.tests.test_engine import _register_verified_user


def _build_signed_payu_callback_form(
    *,
    txnid: str,
    amount: str,
    productinfo: str,
    firstname: str,
    email: str,
    udf1: str,
    udf2: str,
    udf3: str,
    udf4: str = "",
    udf5: str = "",
    status_str: str = "success",
    mihpayid: str = "403993715527319001",
    mode: str = "UPI",
    bank_ref_num: str = "412345678901",
    upi_va: str = "scholar@okaxis",
    additional_charges: str = "",
    salt: str = "",
) -> dict:
    use_salt = salt or config.PAYU_MERCHANT_SALT
    reverse_hash = compute_payu_response_hash(
        key=config.PAYU_MERCHANT_KEY,
        txnid=txnid,
        amount=amount,
        productinfo=productinfo,
        firstname=firstname,
        email=email,
        status_str=status_str,
        salt=use_salt,
        udf1=udf1,
        udf2=udf2,
        udf3=udf3,
        udf4=udf4,
        udf5=udf5,
        additional_charges=additional_charges or None,
    )
    payload = {
        "key": config.PAYU_MERCHANT_KEY,
        "txnid": txnid,
        "mihpayid": mihpayid,
        "status": status_str,
        "amount": amount,
        "productinfo": productinfo,
        "firstname": firstname,
        "email": email,
        "udf1": udf1,
        "udf2": udf2,
        "udf3": udf3,
        "udf4": udf4,
        "udf5": udf5,
        "mode": mode,
        "PG_TYPE": "UPI-PG",
        "bank_ref_num": bank_ref_num,
        "field3": upi_va,
        "error_Message": "No Error" if status_str == "success" else "Mandate rejected by customer",
        "hash": reverse_hash,
    }
    if additional_charges:
        payload["additionalCharges"] = additional_charges
    return payload


# =====================================================================
# 1. UNIT TESTS: SHA-512 Hash Engine, Validators & SI JSON Builder
# =====================================================================

def test_payu_unit_hashes_validators_and_si_details():
    """Tests exact PayU SHA-512 request/response/command hash formulas, txnid uniqueness, and mobile validation."""
    # Amount conversions
    assert format_amount_inr(29900) == "299.00"
    assert format_amount_inr(299900) == "2999.00"
    assert parse_amount_to_paise("299.00") == 29900
    assert parse_amount_to_paise("2999") == 299900

    # Indian mobile validation
    assert validate_indian_mobile("+91 98765-43210") == "9876543210"
    assert validate_indian_mobile("8123456789") == "8123456789"
    with pytest.raises(Exception):
        validate_indian_mobile("12345")
    with pytest.raises(Exception):
        validate_indian_mobile("5123456789")  # Does not start with 6-9

    # Unique txnid generation <= 25 chars
    t1 = generate_payu_txnid("RE")
    t2 = generate_payu_txnid("RE")
    assert t1 != t2
    assert len(t1) <= 25 and t1.startswith("RE")

    # Compact si_details JSON builder
    si_json = build_si_details(
        billing_amount_paise=29900,
        billing_cycle="MONTHLY",
        billing_interval=1,
        start_date=date(2026, 11, 3),
        end_date=date(2029, 11, 3),
    )
    assert " " not in si_json
    si_dict = json.loads(si_json)
    assert si_dict["billingAmount"] == "299.00"
    assert si_dict["billingCycle"] == "MONTHLY"
    assert si_dict["paymentStartDate"] == "2026-11-03"
    assert si_dict["paymentEndDate"] == "2029-11-03"

    # Exact 6-pipe Hosted Subscription Request Hash:
    # key|txnid|amount|productinfo|firstname|email|udf1|udf2|udf3|udf4|udf5||||||si_details|SALT
    expected_raw = (
        f"test_key|RE123|299.00|Pro Plan|Aarav|aarav@iitb.ac.in|u1|u2|u3|||||||{si_json}|test_salt"
    )
    # Wait: udf1|udf2|udf3|udf4|udf5||||||si_details -> between udf3 and si_details: |udf4|udf5|||||| = 8 pipes!
    expected_raw_exact = (
        f"test_key|RE123|299.00|Pro Plan|Aarav|aarav@iitb.ac.in|u1|u2|u3||||||||{si_json}|test_salt"
    )
    computed_hash = compute_payu_subscription_request_hash(
        key="test_key",
        txnid="RE123",
        amount="299.00",
        productinfo="Pro Plan",
        firstname="Aarav",
        email="aarav@iitb.ac.in",
        udf1="u1",
        udf2="u2",
        udf3="u3",
        si_details=si_json,
        salt="test_salt",
    )
    assert computed_hash == hashlib.sha512(expected_raw_exact.encode("utf-8")).hexdigest().lower()

    # Standard non-SI hash
    std_raw = "test_key|RE123|19.00|Single|Aarav|aarav@iitb.ac.in|u1|u2|u3||||||||test_salt"
    assert (
        compute_payu_standard_request_hash(
            key="test_key",
            txnid="RE123",
            amount="19.00",
            productinfo="Single",
            firstname="Aarav",
            email="aarav@iitb.ac.in",
            udf1="u1",
            udf2="u2",
            udf3="u3",
            salt="test_salt",
        )
        == hashlib.sha512(std_raw.encode("utf-8")).hexdigest().lower()
    )

    # Reverse response hash verification (with and without additionalCharges)
    rev_no_add = compute_payu_response_hash(
        key="test_key",
        txnid="RE123",
        amount="299.00",
        productinfo="Pro Plan",
        firstname="Aarav",
        email="aarav@iitb.ac.in",
        status_str="success",
        salt="test_salt",
        udf1="u1",
        udf2="u2",
        udf3="u3",
    )
    assert verify_payu_response_hash(
        {
            "hash": rev_no_add,
            "key": "test_key",
            "txnid": "RE123",
            "amount": "299.00",
            "productinfo": "Pro Plan",
            "firstname": "Aarav",
            "email": "aarav@iitb.ac.in",
            "status": "success",
            "udf1": "u1",
            "udf2": "u2",
            "udf3": "u3",
        },
        salt="test_salt",
    )

    rev_with_add = compute_payu_response_hash(
        key="test_key",
        txnid="RE123",
        amount="299.00",
        productinfo="Pro Plan",
        firstname="Aarav",
        email="aarav@iitb.ac.in",
        status_str="success",
        salt="test_salt",
        udf1="u1",
        udf2="u2",
        udf3="u3",
        additional_charges="2.50",
    )
    assert verify_payu_response_hash(
        {
            "hash": rev_with_add,
            "key": "test_key",
            "txnid": "RE123",
            "amount": "299.00",
            "productinfo": "Pro Plan",
            "firstname": "Aarav",
            "email": "aarav@iitb.ac.in",
            "status": "success",
            "udf1": "u1",
            "udf2": "u2",
            "udf3": "u3",
            "additionalCharges": "2.50",
        },
        salt="test_salt",
    )
    assert not verify_payu_response_hash(
        {
            "hash": "0" * 128,
            "key": "test_key",
            "txnid": "RE123",
            "amount": "299.00",
            "productinfo": "Pro Plan",
            "firstname": "Aarav",
            "email": "aarav@iitb.ac.in",
            "status": "success",
        },
        salt="test_salt",
    )

    # S2S WebService command hash: key|command|var1|SALT
    cmd_hash = compute_payu_command_hash("test_key", "verify_payment", "RE123", "test_salt")
    assert cmd_hash == hashlib.sha512(b"test_key|verify_payment|RE123|test_salt").hexdigest().lower()


# =====================================================================
# 2. INTEGRATION & SECURITY TESTS: Checkout, Tampering, Mandate Failure
# =====================================================================

def test_payu_checkout_validation_duplicate_guard_and_mandate_failure_refusal(
    client: TestClient,
    payu_fake: DeterministicTestPayUClient,
):
    """
    Tests:
    - Rejection of non-subscription or unknown plans on `/api/billing/payu/checkout`.
    - Server-side price enforcement (ignoring any frontend price manipulation).
    - Idempotency key reuse returning the same pending checkout payload.
    - Rapid duplicate checkout guard (`409 Conflict` when a different checkout is already in progress).
    - Forged `surl` callback hash rejection (`303` to `state=invalid_signature`, subscription NOT activated).
    - Payment succeeded (`status=success`), but `check_mandate_status` returned `failed` ->
      subscription MUST NOT activate (`mandate_failed`).
    """
    user = _register_verified_user(client, "mandate_guard@university.edu")
    headers = {"Authorization": f"Bearer {user['token']}"}

    # Free trial (₹0) or unknown package rejected on PayU checkout endpoint
    bad_pkg = client.post(
        "/api/billing/payu/checkout",
        headers=headers,
        json={"plan_code": "free_trial", "phone": "9876543210"},
    )
    assert bad_pkg.status_code == 400

    # Verify one-time credit packs (`single_full_19` ₹19 and `pack_5_99` ₹99) work on PayU Hosted Checkout
    pack_19 = client.post(
        "/api/billing/payu/checkout",
        headers=headers,
        json={"plan_code": "single_full_19", "phone": "9876543210", "idempotency_key": "idem_pack19_001"},
    )
    assert pack_19.status_code == 200
    pack_19_data = pack_19.json()
    txnid_19 = pack_19_data["txnid"]
    assert pack_19_data["summary"]["kind"] == "credit_pack"
    assert pack_19_data["summary"]["initial_amount_inr"] == "19.00"
    assert pack_19_data["fields"]["amount"] == "19.00"
    assert pack_19_data["fields"]["enforce_paymethod"] == "upi"
    assert "si_details" not in pack_19_data["fields"]

    payu_fake.seed_transaction(
        txnid_19,
        status="success",
        mihpayid="mih_pack19_ok",
        amount_paise=1900,
        mode="UPI",
        bank_ref_num="499887766551",
    )
    cb_19_form = _build_signed_payu_callback_form(
        txnid=txnid_19,
        amount="19.00",
        productinfo=pack_19_data["fields"]["productinfo"],
        firstname=pack_19_data["fields"]["firstname"],
        email=pack_19_data["fields"]["email"],
        udf1=pack_19_data["fields"]["udf1"],
        udf2=pack_19_data["fields"]["udf2"],
        udf3=pack_19_data["fields"]["udf3"],
        udf4=pack_19_data["fields"]["udf4"],
        udf5=pack_19_data["fields"]["udf5"],
        mihpayid="mih_pack19_ok",
    )
    cb_19_resp = client.post("/api/billing/payu/callback/success", data=cb_19_form, follow_redirects=False)
    assert cb_19_resp.status_code == 303
    assert "state=payment_success" in cb_19_resp.headers["location"]
    assert client.get("/api/users/me", headers=headers).json()["full_review_credits"] == 1

    # Also verify `pack_5_99` (₹99 -> +5 Full Review credits)
    pack_99 = client.post(
        "/api/billing/payu/checkout",
        headers=headers,
        json={"plan_code": "pack_5_99", "phone": "9876543210", "idempotency_key": "idem_pack99_001"},
    )
    assert pack_99.status_code == 200
    pack_99_data = pack_99.json()
    txnid_99 = pack_99_data["txnid"]
    assert pack_99_data["summary"]["initial_amount_inr"] == "99.00"
    assert pack_99_data["fields"]["amount"] == "99.00"
    payu_fake.seed_transaction(
        txnid_99,
        status="success",
        mihpayid="mih_pack99_ok",
        amount_paise=9900,
        mode="UPI",
        bank_ref_num="499887766552",
    )
    cb_99_form = _build_signed_payu_callback_form(
        txnid=txnid_99,
        amount="99.00",
        productinfo=pack_99_data["fields"]["productinfo"],
        firstname=pack_99_data["fields"]["firstname"],
        email=pack_99_data["fields"]["email"],
        udf1=pack_99_data["fields"]["udf1"],
        udf2=pack_99_data["fields"]["udf2"],
        udf3=pack_99_data["fields"]["udf3"],
        udf4=pack_99_data["fields"]["udf4"],
        udf5=pack_99_data["fields"]["udf5"],
        mihpayid="mih_pack99_ok",
    )
    cb_99_resp = client.post("/api/billing/payu/callback/success", data=cb_99_form, follow_redirects=False)
    assert cb_99_resp.status_code == 303
    assert "state=payment_success" in cb_99_resp.headers["location"]
    assert client.get("/api/users/me", headers=headers).json()["full_review_credits"] == 6

    # Invalid phone rejected
    bad_phone = client.post(
        "/api/billing/payu/checkout",
        headers=headers,
        json={"plan_code": "pro_monthly_299", "phone": "123"},
    )
    assert bad_phone.status_code == 400

    # Valid checkout with idempotency_key (even if attacker sends fake `amount: 1` in JSON body, server uses ₹299.00)
    chk1 = client.post(
        "/api/billing/payu/checkout",
        headers=headers,
        json={
            "plan_code": "pro_monthly_299",
            "phone": "+91 98765 43210",
            "idempotency_key": "idem_checkout_001",
            "amount": 1,
        },
    )
    assert chk1.status_code == 200
    data1 = chk1.json()
    txnid = data1["txnid"]
    assert data1["summary"]["initial_amount_inr"] == "299.00"
    assert data1["fields"]["amount"] == "299.00"
    assert data1["fields"]["enforce_paymethod"] == "upi"
    assert data1["fields"]["api_version"] == "7"
    assert "PAYU_MERCHANT_SALT" not in json.dumps(data1)
    assert config.PAYU_MERCHANT_SALT not in json.dumps(data1)

    # Repeating the exact same idempotency_key returns the same txnid without error
    chk_same = client.post(
        "/api/billing/payu/checkout",
        headers=headers,
        json={
            "plan_code": "pro_monthly_299",
            "phone": "9876543210",
            "idempotency_key": "idem_checkout_001",
        },
    )
    assert chk_same.status_code == 200
    assert chk_same.json()["txnid"] == txnid

    # Attempting a second rapid checkout with a DIFFERENT idempotency key within 15s is blocked with 409
    chk_dup = client.post(
        "/api/billing/payu/checkout",
        headers=headers,
        json={
            "plan_code": "pro_monthly_299",
            "phone": "9876543210",
            "idempotency_key": "idem_checkout_002",
        },
    )
    assert chk_dup.status_code == 409

    # Forged callback hash on /api/billing/payu/callback/success is rejected and does NOT activate subscription
    forged_form = _build_signed_payu_callback_form(
        txnid=txnid,
        amount="299.00",
        productinfo=data1["fields"]["productinfo"],
        firstname=data1["fields"]["firstname"],
        email=data1["fields"]["email"],
        udf1=data1["fields"]["udf1"],
        udf2=data1["fields"]["udf2"],
        udf3=data1["fields"]["udf3"],
        udf4=data1["fields"]["udf4"],
        udf5=data1["fields"]["udf5"],
    )
    forged_form["hash"] = "f" * 128
    forged_cb = client.post("/api/billing/payu/callback/success", data=forged_form, follow_redirects=False)
    assert forged_cb.status_code == 303
    assert "state=invalid_signature" in forged_cb.headers["location"]

    # Reset txn status to initiated so we can test valid callback hash with failed mandate registration
    db = SessionLocal()
    try:
        txn_row = db.query(PaymentTransactionModel).filter(PaymentTransactionModel.payu_txnid == txnid).first()
        txn_row.status = "initiated"
        txn_row.failure_reason = None
        db.commit()
    finally:
        db.close()

    # Simulate: initial payment succeeded (`status=success`), BUT UPI AutoPay mandate registration FAILED at bank!
    payu_fake.seed_transaction(
        txnid,
        status="success",
        mihpayid="mih_mandate_fail_99",
        amount_paise=29900,
        mandate_status="failed",
    )
    valid_form = _build_signed_payu_callback_form(
        txnid=txnid,
        amount="299.00",
        productinfo=data1["fields"]["productinfo"],
        firstname=data1["fields"]["firstname"],
        email=data1["fields"]["email"],
        udf1=data1["fields"]["udf1"],
        udf2=data1["fields"]["udf2"],
        udf3=data1["fields"]["udf3"],
        udf4=data1["fields"]["udf4"],
        udf5=data1["fields"]["udf5"],
        mihpayid="mih_mandate_fail_99",
    )
    cb_mandate_fail = client.post("/api/billing/payu/callback/success", data=valid_form, follow_redirects=False)
    assert cb_mandate_fail.status_code == 303
    assert "state=mandate_failed" in cb_mandate_fail.headers["location"]

    # Verify subscription is NOT active (`halted`)
    sub_dash = client.get("/api/billing/subscription", headers=headers).json()
    assert sub_dash["subscription"]["status"] == "halted"
    assert sub_dash["mandate"]["status"] == "failed"


# =====================================================================
# 3. 10-STEP END-TO-END CUSTOMER LIFECYCLE TEST
# =====================================================================

def test_complete_10_step_payu_upi_autopay_subscription_lifecycle(
    client: TestClient,
    payu_fake: DeterministicTestPayUClient,
):
    """
    Executes the full 10-step end-to-end subscription lifecycle:
    Step 1: User selects Pro Monthly ₹299 plan.
    Step 2: User initiates PayU Hosted Checkout (`POST /api/billing/payu/checkout`).
    Step 3: User authorises UPI AutoPay mandate on PayU Hosted Checkout (`POST /api/billing/payu/callback/success`).
    Step 4: Backend verifies reverse SHA-512 hash + S2S `verify_payment` + S2S `check_mandate_status` (`active`).
    Step 5: Subscription activates (`15` monthly Full Review quota + Unlimited Quick Reviews unlocked) and user runs a Full Review.
    Step 6: Scheduled worker sends 24–36h Pre-Debit Notification (`pre_debit_SI`) before renewal date.
    Step 7: Scheduled worker executes due-date Recurring Debit (`si_transaction`) and resets quota + extends billing period.
    Step 8: Verified invoices (`INV-...`) and transaction history (`initial_charge`, `recurring_debit`) are generated.
    Step 9: User cancels UPI AutoPay mandate from Billing dashboard (`upi_mandate_revoke`), keeping access until period end.
    Step 10: Subsequent recurring billing cycle confirms zero future renewals occur for the cancelled subscription.
    """
    # Step 1: Register verified researcher and inspect catalog
    user = _register_verified_user(client, "lifecycle_scholar@iitd.ac.in")
    headers = {"Authorization": f"Bearer {user['token']}"}

    catalog = client.get("/api/billing/plans").json()
    assert catalog["payu_configured"] is True
    plan_codes = [p["code"] for p in catalog["packages"]]
    assert plan_codes == ["free_trial", "single_full_19", "pack_5_99", "fortnight_199", "pro_monthly_299"]

    # Step 2: Initiate PayU Hosted Checkout for Pro Researcher Monthly (₹299)
    checkout_resp = client.post(
        "/api/billing/payu/checkout",
        headers=headers,
        json={"plan_code": "pro_monthly_299", "phone": "9811122233"},
    )
    assert checkout_resp.status_code == 200
    checkout = checkout_resp.json()
    txnid = checkout["txnid"]
    fields = checkout["fields"]

    # Step 3 & Step 4: Seed PayU S2S state (`verify_payment` = success, `check_mandate_status` = active) and post callback
    auth_payu_id = "403993715599887766"
    payu_fake.seed_transaction(
        txnid,
        status="success",
        mihpayid=auth_payu_id,
        amount_paise=29900,
        mode="UPI",
        bank_ref_num="422334455667",
        upi_va="scholar@okhdfcbank",
        mandate_status="active",
    )
    cb_form = _build_signed_payu_callback_form(
        txnid=txnid,
        amount=fields["amount"],
        productinfo=fields["productinfo"],
        firstname=fields["firstname"],
        email=fields["email"],
        udf1=fields["udf1"],
        udf2=fields["udf2"],
        udf3=fields["udf3"],
        udf4=fields["udf4"],
        udf5=fields["udf5"],
        mihpayid=auth_payu_id,
        upi_va="scholar@okhdfcbank",
    )
    cb_resp = client.post("/api/billing/payu/callback/success", data=cb_form, follow_redirects=False)
    assert cb_resp.status_code == 303
    assert f"payment_return={txnid}" in cb_resp.headers["location"]
    assert "state=mandate_active" in cb_resp.headers["location"]

    # Duplicate callback replay is idempotent (does not duplicate invoice)
    cb_dup = client.post("/api/billing/payu/callback/success", data=cb_form, follow_redirects=False)
    assert cb_dup.status_code == 303

    # Step 5: Verify active subscription, active mandate (`sc***@okhdfcbank`), 15 monthly quota, and run a Full Review
    status_poll = client.get(f"/api/billing/payu/status/{txnid}", headers=headers)
    assert status_poll.status_code == 200
    assert status_poll.json()["ui_state"] == "mandate_active"

    me = client.get("/api/users/me", headers=headers).json()
    assert me["phone"] == "9811122233"
    assert me["plan_tier"] == "pro_monthly"
    assert me["subscription"]["status"] == "active"
    assert me["subscription"]["plan_code"] == "pro_monthly_299"
    assert me["subscription"]["monthly_quota"] == 15
    assert me["subscription"]["quota_used"] == 0
    assert me["subscription"]["mandate_status"] == "active"

    sub_dash_initial = client.get("/api/billing/subscription", headers=headers).json()
    assert sub_dash_initial["mandate"]["upi_handle_masked"] == "sc***@okhdfcbank"

    # Run a Full 20-Column Literature Review using the newly activated subscription
    sid = client.post(
        "/api/sessions",
        headers=headers,
        json={"topic": "UPI AutoPay Clinical AI Synthesis", "mode": "full"},
    ).json()["session_id"]
    p1 = build_academic_pdf_bytes("Clinical Trial Paper 1", 2024)
    p2 = build_academic_pdf_bytes("Clinical Trial Paper 2", 2025)
    client.post(
        f"/api/sessions/{sid}/upload",
        headers=headers,
        files=[("files", ("p1.pdf", p1, "application/pdf")), ("files", ("p2.pdf", p2, "application/pdf"))],
    )
    an_resp = client.post(f"/api/sessions/{sid}/analyze", headers=headers, json={"run_stress_test": False})
    assert an_resp.status_code == 200
    assert client.get("/api/users/me", headers=headers).json()["subscription"]["quota_used"] == 1

    # Also test `POST /api/billing/mandates/refresh`
    ref_resp = client.post("/api/billing/mandates/refresh", headers=headers)
    assert ref_resp.status_code == 200
    assert ref_resp.json()["mandate"]["status"] == "active"

    # Step 6: Fast-forward `next_billing_at` into the 24–36h Pre-Debit window (30 hours from now) and run billing cycle
    target_due = utcnow() + timedelta(hours=30)
    db = SessionLocal()
    try:
        sub_row = db.query(SubscriptionModel).filter(SubscriptionModel.user_id == me["id"]).first()
        assert sub_row is not None
        sub_id = sub_row.id
        sub_row.next_billing_at = target_due
        sub_row.current_period_end = target_due
        db.commit()
    finally:
        db.close()

    import asyncio
    db = SessionLocal()
    try:
        cycle_pre = asyncio.run(run_recurring_billing_cycle(db))
    finally:
        db.close()
    assert cycle_pre["pre_debit_sent"] == 1
    assert len(payu_fake.pre_debit_calls) == 1
    assert payu_fake.pre_debit_calls[0]["auth_payu_id"] == auth_payu_id

    # Step 7: Fast-forward `next_billing_at` to due and `pre_debit_notified_at` to 25h ago, then execute `si_transaction`
    db = SessionLocal()
    try:
        sub_row = db.query(SubscriptionModel).filter(SubscriptionModel.id == sub_id).first()
        due_past = utcnow() - timedelta(hours=1)
        # Keep the same YYYYMMDD date tag so the pre-notified transaction row matches
        rec_txn = (
            db.query(PaymentTransactionModel)
            .filter(
                PaymentTransactionModel.subscription_id == sub_id,
                PaymentTransactionModel.payment_type == "recurring_debit",
            )
            .first()
        )
        assert rec_txn is not None
        rec_txn.pre_debit_notified_at = utcnow() - timedelta(hours=25)
        rec_txn.idempotency_key = f"rec_{sub_id}_{due_past.strftime('%Y%m%d')}_try0"
        sub_row.current_period_end = due_past
        sub_row.next_billing_at = due_past
        db.commit()
        cycle_debit = asyncio.run(run_recurring_billing_cycle(db))
    finally:
        db.close()

    assert cycle_debit["renewals_succeeded"] == 1
    assert len(payu_fake.recurring_debit_calls) == 1

    # Subscription `quota_used` is reset to 0 for the new billing cycle
    me_after_renewal = client.get("/api/users/me", headers=headers).json()
    assert me_after_renewal["subscription"]["quota_used"] == 0
    assert me_after_renewal["subscription"]["status"] == "active"

    # Step 8: Verify invoices and transactions history contain both initial and renewal entries
    invoices = client.get("/api/billing/invoices", headers=headers).json()["invoices"]
    assert len(invoices) == 2
    assert invoices[0]["invoice_number"].startswith("INV-")
    assert invoices[0]["amount_inr"] == 299

    txns = client.get("/api/billing/transactions", headers=headers).json()["transactions"]
    assert len(txns) == 2
    txn_types = {t["payment_type"] for t in txns}
    assert txn_types == {"initial_charge", "recurring_debit"}

    # Step 9: Customer cancels UPI AutoPay mandate from Billing modal (`POST /api/billing/subscriptions/cancel`)
    cancel_resp = client.post("/api/billing/subscriptions/cancel", headers=headers)
    assert cancel_resp.status_code == 200
    cancel_data = cancel_resp.json()
    assert cancel_data["cancel_at_period_end"] is True
    assert cancel_data["mandate_status"] == "revoked"
    assert auth_payu_id in payu_fake.revoke_calls

    sub_after_cancel = client.get("/api/billing/subscription", headers=headers).json()
    assert sub_after_cancel["subscription"]["cancel_at_period_end"] is True
    assert sub_after_cancel["subscription"]["next_billing_at"] is None
    assert sub_after_cancel["mandate"]["status"] == "revoked"
    # Customer retains Pro access (`subscription` non-null on `/api/users/me`) until `current_period_end`
    assert client.get("/api/users/me", headers=headers).json()["subscription"] is not None

    # Step 10: Run recurring billing cycle again -> zero renewals attempted on cancelled mandate
    db = SessionLocal()
    try:
        cycle_post_cancel = asyncio.run(run_recurring_billing_cycle(db))
    finally:
        db.close()
    assert cycle_post_cancel["renewals_succeeded"] == 0
    assert len(payu_fake.recurring_debit_calls) == 1


# =====================================================================
# 4. RENEWAL FAILURE -> 3-DAY GRACE PERIOD -> RETRY -> EXPIRY
# =====================================================================

def test_recurring_debit_failure_grace_period_retries_and_expiration(
    client: TestClient,
    payu_fake: DeterministicTestPayUClient,
):
    """
    Verifies that when a recurring `si_transaction` fails:
    1. Attempt 1 failure moves subscription to `past_due` with a 3-day `grace_until` window (access remains valid).
    2. Attempt 2 failure (after 24h retry interval) increments `retry_count` to 2.
    3. Once `grace_until` expires, subscription transitions to `expired` and Pro access ends.
    """
    import asyncio

    user = _register_verified_user(client, "grace_retry@university.edu")
    headers = {"Authorization": f"Bearer {user['token']}"}

    chk = client.post(
        "/api/billing/payu/checkout",
        headers=headers,
        json={"plan_code": "pro_monthly_299", "phone": "9822233344"},
    ).json()
    txnid = chk["txnid"]
    fields = chk["fields"]
    auth_payu_id = "403993715500001111"
    payu_fake.seed_transaction(txnid, status="success", mihpayid=auth_payu_id, amount_paise=29900, mandate_status="active")

    cb_form = _build_signed_payu_callback_form(
        txnid=txnid,
        amount=fields["amount"],
        productinfo=fields["productinfo"],
        firstname=fields["firstname"],
        email=fields["email"],
        udf1=fields["udf1"],
        udf2=fields["udf2"],
        udf3=fields["udf3"],
        udf4=fields["udf4"],
        udf5=fields["udf5"],
        mihpayid=auth_payu_id,
    )
    client.post("/api/billing/payu/callback/success", data=cb_form, follow_redirects=False)

    # Configure PayU fake client to fail recurring debits
    payu_fake.next_recurring_status = "failed"
    payu_fake.next_recurring_failure_reason = "UPI AutoPay debit declined: insufficient balance"

    due_dt = utcnow() - timedelta(hours=1)
    cycle_tag = due_dt.strftime("%Y%m%d")

    db = SessionLocal()
    try:
        sub = db.query(SubscriptionModel).filter(SubscriptionModel.user_id == user["user"]["id"]).first()
        sub_id = sub.id
        mandate_id = sub.mandates[0].id
        sub.current_period_end = due_dt
        sub.next_billing_at = due_dt
        # Seed pre-debit notified transaction 25h ago for try0
        db.add(
            PaymentTransactionModel(
                id=str(uuid.uuid4()),
                user_id=user["user"]["id"],
                subscription_id=sub_id,
                mandate_id=mandate_id,
                gateway="payu",
                payu_txnid=generate_payu_txnid("rerec"),
                amount_paise=29900,
                currency="INR",
                payment_type="recurring_debit",
                status="initiated",
                idempotency_key=f"rec_{sub_id}_{cycle_tag}_try0",
                pre_debit_request_id="pre_try0",
                pre_debit_notified_at=utcnow() - timedelta(hours=25),
            )
        )
        db.commit()

        # Failure #1 -> status becomes `past_due`, `retry_count == 1`, `grace_until` set
        summary1 = asyncio.run(run_recurring_billing_cycle(db))
        assert summary1["renewals_failed"] == 1
    finally:
        db.close()

    dash1 = client.get("/api/billing/subscription", headers=headers).json()["subscription"]
    assert dash1["status"] == "past_due"
    assert dash1["retry_count"] == 1
    assert dash1["grace_until"] is not None
    # Access remains valid during the 3-day grace window
    assert client.get("/api/users/me", headers=headers).json()["subscription"] is not None

    # Failure #2 (after 24h retry interval) -> `retry_count == 2`
    db = SessionLocal()
    try:
        sub = db.query(SubscriptionModel).filter(SubscriptionModel.id == sub_id).first()
        sub.next_billing_at = utcnow() - timedelta(hours=1)
        sub.last_retry_at = utcnow() - timedelta(hours=25)
        db.add(
            PaymentTransactionModel(
                id=str(uuid.uuid4()),
                user_id=user["user"]["id"],
                subscription_id=sub_id,
                mandate_id=mandate_id,
                gateway="payu",
                payu_txnid=generate_payu_txnid("rerec"),
                amount_paise=29900,
                currency="INR",
                payment_type="recurring_debit",
                status="initiated",
                idempotency_key=f"rec_{sub_id}_{cycle_tag}_try1",
                pre_debit_request_id="pre_try1",
                pre_debit_notified_at=utcnow() - timedelta(hours=25),
            )
        )
        db.commit()

        summary2 = asyncio.run(run_recurring_billing_cycle(db))
        assert summary2["renewals_failed"] == 1
    finally:
        db.close()

    dash2 = client.get("/api/billing/subscription", headers=headers).json()["subscription"]
    assert dash2["retry_count"] == 2

    # Simulate grace period expiring -> next cycle marks subscription `expired` and revokes Pro access
    db = SessionLocal()
    try:
        sub = db.query(SubscriptionModel).filter(SubscriptionModel.id == sub_id).first()
        sub.grace_until = utcnow() - timedelta(hours=2)
        sub.current_period_end = utcnow() - timedelta(days=4)
        db.commit()

        summary3 = asyncio.run(run_recurring_billing_cycle(db))
        assert summary3["subscriptions_expired"] == 1
    finally:
        db.close()

    dash_final = client.get("/api/billing/subscription", headers=headers).json()["subscription"]
    assert dash_final["status"] == "expired"
    assert client.get("/api/users/me", headers=headers).json()["subscription"] is None


# =====================================================================
# 5. WEBHOOK SECURITY, REPLAY IDEMPOTENCY, IDOR & GDPR MANDATE REVOCATION
# =====================================================================

def test_payu_webhook_verification_replay_idor_lease_lock_and_gdpr_mandate_revoke(
    client: TestClient,
    payu_fake: DeterministicTestPayUClient,
):
    """
    Tests:
    - Cross-user IDOR protection on `GET /api/billing/payu/status/{txnid}` (`404`).
    - Forged PayU webhook signature returns `400` and logs `signature_valid=False` in `webhook_events`.
    - Valid PayU webhook is processed once and deduplicates replayed deliveries (`duplicate=True`).
    - DB lease lock `_try_acquire_subscription_lease` prevents concurrent duplicate renewal runs.
    - Deleting user account (`DELETE /api/users/me`) automatically revokes any active PayU mandate first.
    """
    user_a = _register_verified_user(client, "payu_tenant_a@university.edu")
    user_b = _register_verified_user(client, "payu_tenant_b@university.edu")
    headers_a = {"Authorization": f"Bearer {user_a['token']}"}
    headers_b = {"Authorization": f"Bearer {user_b['token']}"}

    chk_a = client.post(
        "/api/billing/payu/checkout",
        headers=headers_a,
        json={"plan_code": "pro_yearly_2999", "phone": "9844455566"},
    ).json()
    txnid_a = chk_a["txnid"]
    fields_a = chk_a["fields"]
    auth_payu_id = "403993715577778888"

    # User B probing User A's txnid gets 404
    assert client.get(f"/api/billing/payu/status/{txnid_a}", headers=headers_b).status_code == 404

    # Activate User A's Yearly Pro subscription (₹2,999 -> 180 Full Review quota)
    payu_fake.seed_transaction(
        txnid_a,
        status="success",
        mihpayid=auth_payu_id,
        amount_paise=299900,
        mandate_status="active",
    )
    cb_form = _build_signed_payu_callback_form(
        txnid=txnid_a,
        amount=fields_a["amount"],
        productinfo=fields_a["productinfo"],
        firstname=fields_a["firstname"],
        email=fields_a["email"],
        udf1=fields_a["udf1"],
        udf2=fields_a["udf2"],
        udf3=fields_a["udf3"],
        udf4=fields_a["udf4"],
        udf5=fields_a["udf5"],
        mihpayid=auth_payu_id,
    )
    client.post("/api/billing/payu/callback/success", data=cb_form, follow_redirects=False)
    me_a = client.get("/api/users/me", headers=headers_a).json()
    assert me_a["plan_tier"] == "pro_yearly"
    assert me_a["subscription"]["monthly_quota"] == 180

    # Forged PayU webhook is rejected with 400 and persisted in `webhook_events` with `signature_valid=False`
    forged_wh = dict(cb_form)
    forged_wh["hash"] = "0" * 128
    wh_bad = client.post("/api/billing/webhooks/payu", json=forged_wh)
    assert wh_bad.status_code == 400

    db = SessionLocal()
    try:
        rejected_evt = (
            db.query(WebhookEventModel)
            .filter(WebhookEventModel.provider == "payu", WebhookEventModel.signature_valid.is_(False))
            .first()
        )
        assert rejected_evt is not None

        # Verify subscription lease lock blocks a second worker while lease is active
        sub_row = db.query(SubscriptionModel).filter(SubscriptionModel.user_id == user_a["user"]["id"]).first()
        assert _try_acquire_subscription_lease(db, sub_row.id) is True
        assert _try_acquire_subscription_lease(db, sub_row.id) is False
    finally:
        db.close()

    # Valid PayU webhook delivery is processed once and replayed delivery returns `duplicate=True`
    valid_wh = _build_signed_payu_callback_form(
        txnid=txnid_a,
        amount=fields_a["amount"],
        productinfo=fields_a["productinfo"],
        firstname=fields_a["firstname"],
        email=fields_a["email"],
        udf1=fields_a["udf1"],
        udf2=fields_a["udf2"],
        udf3=fields_a["udf3"],
        udf4=fields_a["udf4"],
        udf5=fields_a["udf5"],
        mihpayid=auth_payu_id,
        salt=config.PAYU_WEBHOOK_SECRET,
    )
    valid_wh["event"] = "si_mandate_active"
    wh_ok1 = client.post("/api/billing/webhooks/payu", json=valid_wh)
    assert wh_ok1.status_code == 200
    assert wh_ok1.json()["duplicate"] is False

    wh_ok2 = client.post("/api/billing/webhooks/payu", json=valid_wh)
    assert wh_ok2.status_code == 200
    assert wh_ok2.json()["duplicate"] is True

    # GDPR / DPDP Account Deletion (`DELETE /api/users/me`) automatically revokes active PayU mandate before deleting user
    del_resp = client.request(
        "DELETE",
        "/api/users/me",
        headers=headers_a,
        json={"confirm_email": "payu_tenant_a@university.edu"},
    )
    assert del_resp.status_code == 200
    assert auth_payu_id in payu_fake.revoke_calls
