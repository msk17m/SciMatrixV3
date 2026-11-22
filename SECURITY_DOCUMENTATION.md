# Security Documentation — SciMatrix SaaS

## 1. Authentication & Session Security

- **Password Hashing:** Argon2id (`argon2-cffi` with `time_cost=2`, `memory_cost=32768`, `parallelism=2`) verified in constant time.
- **Password Policy:** Enforces `8–128` characters with both alphabetic and numeric complexity.
- **Short-Lived Access Tokens:** HS256-signed JWTs (`15` minutes default) kept strictly in browser memory (`frontend/src/api.js`) — never persisted in `localStorage`. In `staging` and `production`, `config.py` refuses to boot unless `JWT_SECRET_KEY` is at least `32` characters long.
- **Rotating Refresh Cookies:** Cryptographically random 36-byte opaque tokens (`secrets.token_urlsafe(36)`) transmitted in an `HttpOnly`, `SameSite=Lax` cookie (`re_refresh_token`, `Path=/api/auth`, `Secure=True` in production/HTTPS). Only SHA-256 digests (`token_hash`) are stored in `auth_tokens`. Every call to `POST /api/auth/refresh` revokes the used token and issues a fresh one.
- **Password Reset Hardening:** Reset tokens expire in `30` minutes, are single-use, and immediately revoke all active refresh sessions upon password change.

## 2. Multi-Tenant Authorization & IDOR Prevention

- Every research session (`sessions.user_id`) and paper (`papers.user_id`) is bound to its owner via foreign keys (`ON DELETE CASCADE`).
- `get_owned_session_or_404(db, session_id, current_user.id)` scopes every read, status poll, upload, URL import, analysis, re-synthesis, stress-test, export, and delete query to `current_user.id`, returning `404 Not Found` to unauthorized callers.
- Content-hash (`SHA-256`) matrix reuse in `backend/routers/analysis.py` filters strictly by `PaperModel.user_id == session_user_id`, preventing cross-tenant inference or metadata leakage.
- Administrative endpoints (`/api/admin/*`) enforce `require_admin` (`403 Forbidden` for non-admin users).

## 3. Payment, UPI AutoPay Mandate & Entitlement Integrity

- **Server-Authoritative Pricing:** Pricing is strictly defined on the backend (`BILLING_PACKAGES` in integer paise in `backend/config.py`); frontend price or plan tampering is ignored.
- **Zero Secret Exposure:** `PAYU_MERCHANT_SALT`, `PAYU_WEBHOOK_SECRET`, `RAZORPAY_KEY_SECRET`, and `RAZORPAY_WEBHOOK_SECRET` are strictly server-side and never returned in any API payload or logged.
- **PayU SHA-512 Cryptographic Signing & Constant-Time Verification:**
  - Hosted Subscription Request Hash (`api_version=7`): `SHA512(key|txnid|amount|productinfo|firstname|email|udf1|udf2|udf3|udf4|udf5||||||si_details|SALT)` (with exact 6 pipes `||||||` before `si_details`).
  - Reverse Callback & Webhook Hash: `SHA512([additionalCharges|]SALT|status||||||udf5|udf4|udf3|udf2|udf1|email|firstname|productinfo|amount|txnid|key)` verified via `hmac.compare_digest`.
  - S2S WebService Command Hash: `SHA512(key|command|var1|SALT)` for `verify_payment`, `check_mandate_status`, `pre_debit_SI`, `si_transaction`, and `upi_mandate_revoke`.
- **Triple-Check Subscription Activation Gate:** A browser redirect (`surl`) never activates a subscription on its own. `_verify_and_reconcile_transaction()` requires (1) valid reverse SHA-512 hash + UDF user/subscription binding, (2) independent PayU S2S `verify_payment` confirming `status == "success"` and exact settled amount in paise, and (3) independent PayU S2S `check_mandate_status` confirming `mandate_status == "active"`. If payment succeeds but mandate registration fails, the subscription is marked `halted` (`state=mandate_failed`) rather than falsely activated.
- **Webhook Replay & Forgery Defense:** Forged PayU webhooks return `400 Bad Request` and are logged in `webhook_events` (`signature_valid=False`, `status="rejected"`). Replayed webhooks are deduplicated via `webhook_events.event_id`.
- **Concurrent Recurring Billing Lease Lock:** `_try_acquire_subscription_lease()` atomically sets `subscriptions.locked_until` so multiple worker processes cannot send duplicate `pre_debit_SI` notifications or execute duplicate `si_transaction` charges.
- **GDPR / DPDP Account Deletion Mandate Safety:** `DELETE /api/users/me` calls `revoke_active_mandates_for_user_deletion()` (`upi_mandate_revoke`) before deleting the user record so a deleted customer is never billed again.

## 4. File Upload, Storage & SSRF Protections

- **Streaming Upload Cap:** `read_upload_bounded()` reads uploads in `64 KB` chunks, aborting immediately above `50 MB` (`413`) and verifying `%PDF-` magic bytes before opening PyMuPDF.
- **Path Traversal Defense:** `sanitize_filename()` strips directory components and unsafe characters; `LocalStorageBackend._resolve_safe()` enforces `candidate.is_relative_to(self.root_dir)`.
- **SSRF Protection (`url_import_service.py`):** Permits `https://` only, rejects embedded credentials and raw IP literals, enforces an explicit open-access academic repository domain allowlist, resolves DNS records prior to connecting, blocks private/loopback/link-local/reserved/multicast/metadata IPs, and re-validates every HTTP redirect hop (max `3` hops).

## 5. Prompt Injection, HTTP Headers & Rate Limiting

- **Prompt Injection Containment:** Untrusted user topics and extracted matrix JSON are escaped (`<` / `>`) and isolated inside explicit XML tags (`<user_research_topic>`, `<extracted_matrices_json>`) with system instructions prohibiting instruction overrides from document content.
- **Removed Client API Keys:** Public `X-Gemini-Api-Key` headers and UI inputs are removed; all Gemini requests use server-side `GEMINI_API_KEY`.
- **OWASP Security Headers (`middleware.py`):** Sets `Content-Security-Policy` (no `unsafe-eval`), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy`, and `Strict-Transport-Security` (when `COOKIE_SECURE` is active).
- **Rate Limiting & Audit Logging:** `SlidingWindowRateLimiter` returns `429 Too Many Requests` + `Retry-After` on auth, upload, AI, billing, and export endpoints. Security-sensitive events are recorded in `audit_logs`.

