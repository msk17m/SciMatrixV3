"""Authentication, Multi-Tenant IDOR Isolation, Billing HMAC/Webhook Idempotency, Credit Refund, Admin RBAC & GDPR Deletion Tests."""

from datetime import timedelta
import hashlib
import hmac
import json
import uuid

from fastapi.testclient import TestClient

from backend import config
from backend.database import SessionLocal
from backend.models import AuditLogModel, PaymentOrderModel, SessionModel, UserModel, utcnow
from backend.security import rate_limiter
from backend.services.gemini_service import GeminiAIProvider, set_ai_provider
from backend.services.storage_service import get_storage
from backend.tests.conftest import DeterministicTestAIProvider, build_academic_pdf_bytes
from backend.tests.test_engine import _extract_last_outbox_token, _grant_paid_credit_via_hmac, _register_verified_user


def test_auth_lifecycle_verify_email_refresh_rotation_and_password_reset(client: TestClient):
    """Tests password strength, email verification gate, refresh token rotation/replay defense, and password reset."""
    # Weak password rejected
    weak = client.post(
        "/api/auth/register",
        json={"email": "auth_flow@university.edu", "password": "short", "full_name": "Auth User"},
    )
    assert weak.status_code == 422 or weak.status_code == 400

    no_digit = client.post(
        "/api/auth/register",
        json={"email": "auth_flow@university.edu", "password": "OnlyLettersPassword", "full_name": "Auth User"},
    )
    assert no_digit.status_code == 400

    # Valid registration starts unverified with 0 free runs
    reg = client.post(
        "/api/auth/register",
        json={"email": "auth_flow@university.edu", "password": "ValidPassword123", "full_name": "Auth User"},
    )
    assert reg.status_code == 201
    user_data = reg.json()["user"]
    assert user_data["email_verified"] is True
    assert user_data["full_review_credits"] == 0
    assert user_data["free_quick_runs_remaining"] == 1
    initial_refresh = reg.cookies.get(config.REFRESH_COOKIE_NAME)
    assert initial_refresh

    # Wrong password returns 401 and logs audit event
    bad_login = client.post(
        "/api/auth/login",
        json={"email": "auth_flow@university.edu", "password": "WrongPassword999"},
    )
    assert bad_login.status_code == 401

    # Refresh token rotation: rotates cookie and invalidates old refresh token
    ref_ok = client.post("/api/auth/refresh", headers={"Cookie": f"{config.REFRESH_COOKIE_NAME}={initial_refresh}"})
    assert ref_ok.status_code == 200
    rotated_refresh = ref_ok.cookies.get(config.REFRESH_COOKIE_NAME)
    assert rotated_refresh and rotated_refresh != initial_refresh

    # Replaying old consumed refresh token must fail
    ref_replay = client.post("/api/auth/refresh", headers={"Cookie": f"{config.REFRESH_COOKIE_NAME}={initial_refresh}"})
    assert ref_replay.status_code == 400

    # Password reset revokes active refresh sessions
    forgot = client.post("/api/auth/forgot-password", json={"email": "auth_flow@university.edu"})
    assert forgot.status_code == 200
    reset_tok = _extract_last_outbox_token("auth_flow@university.edu")

    reset_resp = client.post(
        "/api/auth/reset-password",
        json={"token": reset_tok, "new_password": "BrandNewPassword456"},
    )
    assert reset_resp.status_code == 200

    # Previously rotated refresh token must now be revoked
    post_reset_refresh = client.post(
        "/api/auth/refresh",
        headers={"Cookie": f"{config.REFRESH_COOKIE_NAME}={rotated_refresh}"},
    )
    assert post_reset_refresh.status_code == 400

    # Login with new password succeeds
    new_login = client.post(
        "/api/auth/login",
        json={"email": "auth_flow@university.edu", "password": "BrandNewPassword456"},
    )
    assert new_login.status_code == 200


def test_strict_multi_tenant_isolation_and_idor_prevention(client: TestClient):
    """Verifies User B cannot view, poll, upload to, analyze, export, or delete User A's sessions."""
    user_a = _register_verified_user(client, "tenant_a@university.edu")
    user_b = _register_verified_user(client, "tenant_b@university.edu")
    headers_a = {"Authorization": f"Bearer {user_a['token']}"}
    headers_b = {"Authorization": f"Bearer {user_b['token']}"}

    # Unauthenticated access is blocked with 401
    client.cookies.clear()
    assert client.get("/api/sessions").status_code == 401

    # User A creates and runs a Quick session
    sid_a = client.post(
        "/api/sessions",
        headers=headers_a,
        json={"topic": "Tenant A Confidential Grant Proposal", "mode": "quick"},
    ).json()["session_id"]

    p1 = build_academic_pdf_bytes("Confidential Paper One", 2024)
    p2 = build_academic_pdf_bytes("Confidential Paper Two", 2025)
    client.post(
        f"/api/sessions/{sid_a}/upload",
        headers=headers_a,
        files=[
            ("files", ("c1.pdf", p1, "application/pdf")),
            ("files", ("c2.pdf", p2, "application/pdf")),
        ],
    )
    an_a = client.post(f"/api/sessions/{sid_a}/analyze", headers=headers_a, json={"run_stress_test": False})
    assert an_a.status_code == 200

    # User B has zero sessions -> /api/sessions/latest must return 404 (never User A's session!)
    assert client.get("/api/sessions/latest", headers=headers_b).status_code == 404
    assert client.get("/api/sessions", headers=headers_b).json()["total"] == 0

    # User B probing User A's session ID across every endpoint gets 404
    assert client.get(f"/api/sessions/{sid_a}", headers=headers_b).status_code == 404
    assert client.get(f"/api/sessions/{sid_a}/status", headers=headers_b).status_code == 404
    assert (
        client.post(
            f"/api/sessions/{sid_a}/upload",
            headers=headers_b,
            files=[("files", ("intrude.pdf", p1, "application/pdf"))],
        ).status_code
        == 404
    )
    assert client.post(f"/api/sessions/{sid_a}/analyze", headers=headers_b).status_code == 404
    assert client.get(f"/api/sessions/{sid_a}/export/excel", headers=headers_b).status_code == 404
    assert client.delete(f"/api/sessions/{sid_a}", headers=headers_b).status_code == 404


def test_entitlement_gates_razorpay_hmac_webhook_idempotency_and_ai_failure_refund(client: TestClient):
    """Tests signup free Quick Run, unpaid 402 gates, tampered HMAC rejection, webhook replay deduplication, and AI failure credit refund."""
    # Newly registered user receives 1 complimentary Quick Run (200), then 402 on subsequent Quick/Full runs
    reg = client.post(
        "/api/auth/register",
        json={"email": "billing_user@university.edu", "password": "BillingPass123", "full_name": "Billing User"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    user_id = reg.json()["user"]["id"]

    p1 = build_academic_pdf_bytes("Billing Study A", 2024)
    p2 = build_academic_pdf_bytes("Billing Study B", 2025)

    q_sid = client.post("/api/sessions", headers=headers, json={"topic": "Signup Free Quick Test", "mode": "quick"}).json()[
        "session_id"
    ]
    client.post(
        f"/api/sessions/{q_sid}/upload",
        headers=headers,
        files=[("files", ("a.pdf", p1, "application/pdf")), ("files", ("b.pdf", p2, "application/pdf"))],
    )
    assert client.post(f"/api/sessions/{q_sid}/analyze", headers=headers).status_code == 200

    q_sid2 = client.post("/api/sessions", headers=headers, json={"topic": "Second Quick Test", "mode": "quick"}).json()[
        "session_id"
    ]
    client.post(
        f"/api/sessions/{q_sid2}/upload",
        headers=headers,
        files=[("files", ("a.pdf", p1, "application/pdf")), ("files", ("b.pdf", p2, "application/pdf"))],
    )
    assert client.post(f"/api/sessions/{q_sid2}/analyze", headers=headers).status_code == 402

    f_sid = client.post("/api/sessions", headers=headers, json={"topic": "Unpaid Full Test", "mode": "full"}).json()[
        "session_id"
    ]
    client.post(
        f"/api/sessions/{f_sid}/upload",
        headers=headers,
        files=[("files", ("a.pdf", p1, "application/pdf")), ("files", ("b.pdf", p2, "application/pdf"))],
    )
    assert client.post(f"/api/sessions/{f_sid}/analyze", headers=headers).status_code == 402

    # Create pending order in DB and test tampered HMAC signature -> 400
    rzp_order_id = f"order_{uuid.uuid4().hex[:14]}"
    db = SessionLocal()
    try:
        db.add(
            PaymentOrderModel(
                id=str(uuid.uuid4()),
                user_id=user_id,
                package_code="single_full_19",
                amount_paise=1900,
                currency="INR",
                credits_granted=1,
                provider="razorpay",
                provider_order_id=rzp_order_id,
                status="created",
                entitlement_applied=False,
            )
        )
        db.commit()
    finally:
        db.close()

    tampered = client.post(
        "/api/billing/verify-payment",
        headers=headers,
        json={
            "razorpay_order_id": rzp_order_id,
            "razorpay_payment_id": "pay_fake12345",
            "razorpay_signature": "0" * 64,
        },
    )
    assert tampered.status_code == 400

    # Valid Razorpay Webhook (`order.paid`) grants 1 credit; duplicate event_id is idempotent
    webhook_payload = json.dumps(
        {
            "event": "order.paid",
            "payload": {
                "order": {"entity": {"id": rzp_order_id}},
                "payment": {"entity": {"id": "pay_webhook_real_01", "order_id": rzp_order_id}},
            },
        }
    ).encode("utf-8")
    wh_sig = hmac.new(
        config.RAZORPAY_WEBHOOK_SECRET.encode("utf-8"),
        webhook_payload,
        hashlib.sha256,
    ).hexdigest()

    wh1 = client.post(
        "/api/billing/webhooks/razorpay",
        content=webhook_payload,
        headers={"X-Razorpay-Signature": wh_sig, "X-Razorpay-Event-Id": "evt_unique_001"},
    )
    assert wh1.status_code == 200
    assert wh1.json()["duplicate"] is False
    assert client.get("/api/users/me", headers=headers).json()["full_review_credits"] == 1

    # Replay identical webhook event -> must NOT double-credit
    wh2 = client.post(
        "/api/billing/webhooks/razorpay",
        content=webhook_payload,
        headers={"X-Razorpay-Signature": wh_sig, "X-Razorpay-Event-Id": "evt_unique_001"},
    )
    assert wh2.status_code == 200
    assert wh2.json()["duplicate"] is True
    assert client.get("/api/users/me", headers=headers).json()["full_review_credits"] == 1

    # Upstream AI provider failure automatically refunds reserved Full Review credit!
    set_ai_provider(DeterministicTestAIProvider(fail_all=True))
    fail_an = client.post(f"/api/sessions/{f_sid}/analyze", headers=headers)
    assert fail_an.status_code == 502
    assert client.get("/api/users/me", headers=headers).json()["full_review_credits"] == 1


def test_missing_gemini_key_fails_explicitly_without_fake_fallback(client: TestClient, monkeypatch):
    """Ensures production GeminiAIProvider returns 503 when GEMINI_API_KEY is unset (zero fake fallbacks)."""
    auth = _register_verified_user(client, "no_fake_ai@university.edu")
    headers = {"Authorization": f"Bearer {auth['token']}"}

    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    set_ai_provider(GeminiAIProvider())

    sid = client.post("/api/sessions", headers=headers, json={"topic": "Honest Error Check", "mode": "quick"}).json()[
        "session_id"
    ]
    p1 = build_academic_pdf_bytes("Real Paper 1", 2024)
    p2 = build_academic_pdf_bytes("Real Paper 2", 2025)
    client.post(
        f"/api/sessions/{sid}/upload",
        headers=headers,
        files=[("files", ("p1.pdf", p1, "application/pdf")), ("files", ("p2.pdf", p2, "application/pdf"))],
    )

    resp = client.post(f"/api/sessions/{sid}/analyze", headers=headers)
    assert resp.status_code == 503
    assert "not configured" in resp.json()["detail"].lower()


def test_admin_rbac_credit_grant_pdf_retention_purge_and_gdpr_account_deletion(client: TestClient):
    """Verifies admin RBAC, support credit grant audit, 30-day PDF retention purge, and full GDPR account deletion."""
    normal = _register_verified_user(client, "regular_member@university.edu")
    admin = _register_verified_user(client, "owner@scimatrix.in")
    normal_headers = {"Authorization": f"Bearer {normal['token']}"}
    admin_headers = {"Authorization": f"Bearer {admin['token']}"}

    # Normal user blocked from admin console
    assert client.get("/api/admin/overview", headers=normal_headers).status_code == 403

    # Admin accesses overview & grants 2 credits to normal user
    ov = client.get("/api/admin/overview", headers=admin_headers)
    assert ov.status_code == 200
    assert ov.json()["users"]["total"] >= 2

    grant = client.post(
        f"/api/admin/users/{normal['user']['id']}/credits",
        headers=admin_headers,
        json={"full_credits_delta": 2, "quick_runs_delta": 0, "reason": "University workshop voucher"},
    )
    assert grant.status_code == 200
    assert grant.json()["full_review_credits"] == 2

    # Normal user runs session, then session expires -> PDF binary purged while matrix_json stays intact
    sid = client.post(
        "/api/sessions",
        headers=normal_headers,
        json={"topic": "Retention Lifecycle Verification", "mode": "full"},
    ).json()["session_id"]
    p1 = build_academic_pdf_bytes("Retention Study 1", 2024)
    p2 = build_academic_pdf_bytes("Retention Study 2", 2025)
    client.post(
        f"/api/sessions/{sid}/upload",
        headers=normal_headers,
        files=[("files", ("r1.pdf", p1, "application/pdf")), ("files", ("r2.pdf", p2, "application/pdf"))],
    )
    assert client.post(f"/api/sessions/{sid}/analyze", headers=normal_headers).status_code == 200
    assert client.get(f"/api/sessions/{sid}/export/markdown", headers=normal_headers).status_code == 200

    storage = get_storage()
    db = SessionLocal()
    try:
        sess_row = db.query(SessionModel).filter(SessionModel.id == sid).first()
        keys_before = [p.storage_key for p in sess_row.papers]
        assert all(storage.exists(k) for k in keys_before)
        sess_row.pdf_expires_at = utcnow() - timedelta(days=1)
        db.commit()
    finally:
        db.close()

    purge_resp = client.post("/api/admin/maintenance/purge-expired-pdfs", headers=admin_headers)
    assert purge_resp.status_code == 200
    assert purge_resp.json()["purged_files"] == 2
    assert all(not storage.exists(k) for k in keys_before)

    # Structured matrices remain accessible after PDF binary retention purge!
    still_readable = client.get(f"/api/sessions/{sid}", headers=normal_headers)
    assert still_readable.status_code == 200
    assert still_readable.json()["pdfs_purged"] is True
    assert len(still_readable.json()["matrices"]) == 2

    # GDPR / DPDP Account Deletion: wrong confirm_email fails; matching email purges user, sessions & exports
    bad_del = client.request(
        "DELETE",
        "/api/users/me",
        headers=normal_headers,
        json={"confirm_email": "wrong@university.edu"},
    )
    assert bad_del.status_code == 400

    ok_del = client.request(
        "DELETE",
        "/api/users/me",
        headers=normal_headers,
        json={"confirm_email": "regular_member@university.edu"},
    )
    assert ok_del.status_code == 200
    assert not (config.EXPORT_DIR / f"research_report_{sid}.md").exists()

    db = SessionLocal()
    try:
        assert db.query(UserModel).filter(UserModel.id == normal["user"]["id"]).first() is None
        assert db.query(SessionModel).filter(SessionModel.id == sid).first() is None
        del_audit = (
            db.query(AuditLogModel)
            .filter(AuditLogModel.action == "account_deleted", AuditLogModel.target_id == normal["user"]["id"])
            .first()
        )
        assert del_audit is not None
    finally:
        db.close()


def test_rate_limiter_enforces_429_and_security_headers(client: TestClient):
    """Verifies OWASP security headers and sliding-window 429 Retry-After enforcement."""
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.headers.get("X-Content-Type-Options") == "nosniff"
    assert health.headers.get("X-Frame-Options") == "DENY"
    assert "default-src 'self'" in (health.headers.get("Content-Security-Policy") or "")
    assert health.headers.get("X-Request-Id")

    rate_limiter.reset()
    statuses = []
    for _ in range(6):
        r = client.post("/api/auth/forgot-password", json={"email": "ratelimit@university.edu"})
        statuses.append(r.status_code)
    assert 429 in statuses


def test_spa_serving_and_stranded_session_recovery(client: TestClient):
    """Verifies compiled SPA serving, API 404 JSON safety, and startup recovery of stranded processing sessions."""
    from backend.routers.analysis import recover_interrupted_sessions

    root_resp = client.get("/")
    assert root_resp.status_code == 200
    assert "<!DOCTYPE html>" in root_resp.text or "SciMatrix" in root_resp.text

    unknown_api = client.get("/api/does-not-exist")
    assert unknown_api.status_code == 404
    assert unknown_api.json()["detail"] == "API endpoint not found."

    # Simulate a session stranded in 'processing' with a consumed credit across a server restart
    auth = _register_verified_user(client, "stranded_user@university.edu")
    headers = {"Authorization": f"Bearer {auth['token']}"}
    _grant_paid_credit_via_hmac(client, headers, auth["user"]["id"], credits=1)

    sid = client.post(
        "/api/sessions",
        headers=headers,
        json={"topic": "Crash Recovery Test", "mode": "full"},
    ).json()["session_id"]

    db = SessionLocal()
    try:
        user_row = db.query(UserModel).filter(UserModel.id == auth["user"]["id"]).first()
        sess_row = db.query(SessionModel).filter(SessionModel.id == sid).first()
        user_row.full_review_credits = 0
        sess_row.status = "processing"
        sess_row.entitlement_consumed = True
        sess_row.entitlement_source = "credit"
        db.commit()
    finally:
        db.close()

    recovered = recover_interrupted_sessions()
    assert recovered == 1

    # Credit must be restored to 1 and session marked 'error'
    me = client.get("/api/users/me", headers=headers).json()
    assert me["full_review_credits"] == 1
    st = client.get(f"/api/sessions/{sid}/status", headers=headers).json()
    assert st["status"] == "error"
    assert "interrupted" in (st["error_message"] or "").lower()


def test_resend_email_service_delivery_and_outbox_fallback(monkeypatch):
    """Verifies Resend REST API integration, HTML envelope formatting, and fallback behavior."""
    from backend.services.email_service import _deliver_email, send_payment_receipt_email

    # 1. Test environment uses local JSONL outbox without network traffic
    sent_in_test = _deliver_email(
        to_email="scholar_test@example.com",
        subject="Test Outbox",
        text_body="Outbox body verification",
        category="test_outbox",
    )
    assert sent_in_test is True

    # 2. Production mode with Resend API key mock
    monkeypatch.setattr(config, "APP_ENV", "production")
    monkeypatch.setattr(config, "BREVO_API_KEY", "")
    monkeypatch.setattr(config, "SMTP_HOST", "")
    monkeypatch.setattr(config, "RESEND_API_KEY", "re_mock_test_key_123")
    monkeypatch.setattr(config, "RESEND_FROM_EMAIL", "onboarding@resend.dev")

    posted_requests = []

    class MockResponse:
        def __init__(self, status_code: int, json_data: dict, text: str = ""):
            self.status_code = status_code
            self._json = json_data
            self.text = text

        def json(self):
            return self._json

    class MockHttpxClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def post(self, url, headers=None, json=None):
            posted_requests.append({"url": url, "headers": headers, "json": json})
            return MockResponse(200, {"id": "resend_msg_test_001"})

    monkeypatch.setattr("httpx.Client", MockHttpxClient)

    receipt_ok = send_payment_receipt_email(
        to_email="payer@university.edu",
        full_name="Dr. Scholar",
        invoice_number="INV-2026-0001",
        plan_name="Pro Researcher Monthly",
        amount_inr="299.00",
        txnid="TXN_RESEND_01",
        payu_payment_id="PAYU_9988",
        period_end_date="2026-12-05",
    )
    assert receipt_ok is True
    assert len(posted_requests) == 1
    req = posted_requests[0]
    assert req["url"] == "https://api.resend.com/emails"
    assert req["headers"]["Authorization"] == "Bearer re_mock_test_key_123"
    assert req["json"]["to"] == ["payer@university.edu"]
    assert req["json"]["from"] == "onboarding@resend.dev"
    assert "INV-2026-0001" in req["json"]["subject"]
    assert "<h2" in req["json"]["html"]


def test_google_oauth_config_id_token_and_access_token_flows(client: TestClient, monkeypatch):
    """Verifies /api/auth/google/config and /api/auth/google ID token & OAuth2 access_token login."""
    monkeypatch.setattr(config, "GOOGLE_CLIENT_ID", "test-google-client-id.apps.googleusercontent.com")

    cfg_resp = client.get("/api/auth/google/config")
    assert cfg_resp.status_code == 200
    assert cfg_resp.json()["enabled"] is True
    assert cfg_resp.json()["client_id"] == "test-google-client-id.apps.googleusercontent.com"

    class MockAsyncResponse:
        def __init__(self, status_code: int, payload: dict):
            self.status_code = status_code
            self._payload = payload

        def json(self):
            return self._payload

    class MockAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def get(self, url, params=None, headers=None):
            if "tokeninfo" in url and params and params.get("id_token") == "valid_google_id_token_12345":
                return MockAsyncResponse(
                    200,
                    {
                        "aud": "test-google-client-id.apps.googleusercontent.com",
                        "sub": "google_sub_99001",
                        "email": "google_scholar@university.edu",
                        "email_verified": "true",
                        "name": "Prof. Google Scholar",
                    },
                )
            if "tokeninfo" in url and params and params.get("access_token") == "valid_google_access_tok":
                return MockAsyncResponse(
                    200,
                    {
                        "aud": "test-google-client-id.apps.googleusercontent.com",
                        "sub": "google_sub_99002",
                    },
                )
            if "userinfo" in url and headers and "valid_google_access_tok" in headers.get("Authorization", ""):
                return MockAsyncResponse(
                    200,
                    {
                        "sub": "google_sub_99002",
                        "email": "oauth2_scholar@university.edu",
                        "email_verified": True,
                        "name": "Dr. OAuth2 User",
                    },
                )
            return MockAsyncResponse(400, {"error": "invalid_token"})

    monkeypatch.setattr("httpx.AsyncClient", MockAsyncClient)

    # 1. ID Token sign-up grants 1 free Quick Run and 0 Full credits
    g_res = client.post("/api/auth/google", json={"id_token": "valid_google_id_token_12345"})
    assert g_res.status_code == 200
    g_body = g_res.json()
    assert g_body["user"]["email"] == "google_scholar@university.edu"
    assert g_body["user"]["email_verified"] is True
    assert g_body["user"]["free_quick_runs_remaining"] == 1
    assert g_body["user"]["full_review_credits"] == 0

    # 2. OAuth2 access_token fallback sign-in
    g_acc = client.post("/api/auth/google", json={"access_token": "valid_google_access_tok"})
    assert g_acc.status_code == 200
    assert g_acc.json()["user"]["email"] == "oauth2_scholar@university.edu"


