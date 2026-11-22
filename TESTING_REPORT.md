# Testing Report — SciMatrix SaaS

## 1. Verification Summary

| Verification Layer | Command Executed | Result | Duration |
|---|---|---|---|
| **Alembic Schema Reversibility (`0001` + `0002`)** | `alembic upgrade head` -> `downgrade 0001_initial_saas` -> `downgrade base` -> `upgrade head` | **PASSED** (`exit code 0`) | `< 2s` |
| **Backend Automated Test Suite** | `python -m pytest backend/tests -v` | **18 / 18 PASSED** (`0` failures) | `4.14s` |
| **Frontend Production Bundle** | `npm --prefix frontend run build` | **PASSED** (`45` modules, `69.85 kB` gzipped JS) | `1.54s` |

All backend tests run in an isolated temporary directory (`APP_ENV=test`) with an ephemeral SQLite database, `DeterministicTestAIProvider`, and `DeterministicTestPayUClient`, leaving `data/` completely untouched.

---

## 2. Automated Test Coverage (`backend/tests/`)

### 2.1 `backend/tests/test_engine.py` (6 Tests)
1. `test_pdf_gate_reference_trimming_and_appendix_preservation`: Verifies 7-page academic PDF (`4` body + `2` References + `1` Appendix A) keeps `5` pages, trims `2` bibliography pages, preserves `appendices_kept == 1`, and rejects non-academic PDFs (`ValueError`).
2. `test_lock4_quote_verifier_digital_unverified_and_scanned_visual`: Verifies `verified` (`verified=True`), hallucinated substring (`verified=False, verification_status="unverified"`), explicit `null` (`None`), and pure scanned PDFs (`verified=False, verification_status="scanned_visual"`).
3. `test_filename_sanitization_and_storage_path_traversal_defense`: Verifies `../../etc/passwd.pdf` sanitization and `LocalStorageBackend` directory-escape rejection.
4. `test_ssrf_url_importer_blocks_non_https_private_ips_and_disallowed_hosts`: Verifies rejection of `http://`, `127.0.0.1`, `169.254.169.254`, non-allowlisted domains, and DNS rebinding to private RFC1918 IPs, plus shorthand arXiv ID normalization.
5. `test_full_20_column_lifecycle_reruns_stress_test_and_4_exports`: Verifies authenticated Full Mode lifecycle, duplicate SHA-256 detection, `<2` paper guard, 20-column + bibliographic (`authors`, `venue`, `doi`) extraction, `2` free Re-Synthesize runs clearing stale `stress_test`, `2` bounded Stress-Test refreshes, and valid `.xlsx` (`23` cols across `3` sheets), `.md`, `.bib`, and `.docx` exports.
6. `test_per_paper_fault_isolation_partial_status`: Verifies that when `1` of `3` uploaded PDFs fails extraction, the session completes with `status == "partial"` and `2` valid synthesized matrices.

### 2.2 `backend/tests/test_security_and_billing.py` (7 Tests)
7. `test_auth_lifecycle_verify_email_refresh_rotation_and_password_reset`: Verifies password complexity enforcement, unverified registration (`0` free runs), email verification unlocking `1` Quick run, single-use token consumption, rotating refresh cookies, replay rejection of rotated tokens, and password reset revoking active refresh sessions.
8. `test_strict_multi_tenant_isolation_and_idor_prevention`: Verifies unauthenticated `401` and confirms User B receives `404` across every endpoint (`GET`, `status`, `upload`, `analyze`, `export`, `DELETE`, and `sessions/latest`) when probing User A's session.
9. `test_entitlement_gates_razorpay_hmac_webhook_idempotency_and_ai_failure_refund`: Verifies unverified Quick `403`, unpaid Full `402`, invalid payment HMAC `400`, valid Razorpay `order.paid` webhook credit grant, duplicate `X-Razorpay-Event-Id` idempotency, and automatic credit refund upon upstream AI failure (`502`).
10. `test_missing_gemini_key_fails_explicitly_without_fake_fallback`: Verifies production `GeminiAIProvider` returns `503` when `GEMINI_API_KEY` is unset (zero simulated/fake AI output).
11. `test_admin_rbac_credit_grant_pdf_retention_purge_and_gdpr_account_deletion`: Verifies non-admin `403`, admin overview `200`, audited credit adjustment, 30-day expired PDF binary purge (preserving `matrix_json`), and email-confirmed DPDP/GDPR account & file deletion.
12. `test_rate_limiter_enforces_429_and_security_headers`: Verifies OWASP response headers (`Content-Security-Policy`, `X-Content-Type-Options`, `X-Frame-Options`, `X-Request-Id`) and sliding-window `429` enforcement.
13. `test_spa_serving_and_stranded_session_recovery`: Verifies compiled SPA `index.html` serving at `/`, JSON `404` on unknown `/api/*` paths, and startup crash recovery (`recover_interrupted_sessions()`) refunding stranded processing credits.

### 2.3 `backend/tests/test_payu_autopay.py` (5 Comprehensive PayU UPI AutoPay Tests)
14. `test_payu_unit_hashes_validators_and_si_details`: Verifies paise/INR formatting, 10-digit Indian mobile validation (`validate_indian_mobile`), collision-resistant `txnid` generation (`<= 25` chars), compact `si_details` JSON serialization, exact 6-pipe Hosted Subscription Request SHA-512 hash (`||||||si_details`), standard SHA-512 request hash, reverse SHA-512 response hash (with and without `additionalCharges`), and S2S command hash (`key|command|var1|SALT`).
15. `test_payu_checkout_validation_duplicate_guard_and_mandate_failure_refusal`: Verifies rejection of non-subscription plans on `/api/billing/payu/checkout`, server-side price integrity (`₹299.00` enforced despite tampered request body), idempotency key reuse, `409 Conflict` rapid duplicate checkout guard, forged `surl` callback hash rejection (`state=invalid_signature`), and refusal to activate a subscription when initial payment succeeds (`status=success`) but `check_mandate_status` returns `failed` (`state=mandate_failed`, subscription `halted`).
16. `test_complete_10_step_payu_upi_autopay_subscription_lifecycle`: End-to-end 10-step customer lifecycle test:
    - Step 1: Plan catalog inspection (`pro_monthly_299`, `pro_yearly_2999`).
    - Step 2: Hosted Checkout initiation (`POST /api/billing/payu/checkout`).
    - Step 3: Signed `surl` callback (`POST /api/billing/payu/callback/success`) + duplicate callback idempotency.
    - Step 4: S2S `verify_payment` + `check_mandate_status` (`active`, masked VPA `sc***@okhdfcbank`).
    - Step 5: Active subscription (`15` monthly Full Review quota) + Full 20-column literature review execution + `POST /api/billing/mandates/refresh`.
    - Step 6: 24–36h Pre-Debit Notification (`pre_debit_SI`) execution + pre-debit email.
    - Step 7: Due-date Recurring Debit (`si_transaction`) execution + quota reset + period extension.
    - Step 8: Invoice (`INV-...`) and transaction history (`initial_charge`, `recurring_debit`) verification.
    - Step 9: Customer mandate cancellation (`POST /api/billing/subscriptions/cancel` -> `upi_mandate_revoke` called, `cancel_at_period_end=True`, `next_billing_at=None`, access preserved until `current_period_end`).
    - Step 10: Subsequent recurring cycle confirms zero future renewals occur after cancellation.
17. `test_recurring_debit_failure_grace_period_retries_and_expiration`: Verifies that a failed recurring `si_transaction` transitions the subscription to `past_due` with a 3-day `grace_until` window (retaining Pro access), enforces the 24h retry interval up to `SUBSCRIPTION_MAX_RETRIES=2`, and transitions to `expired` once the grace period elapses.
18. `test_payu_webhook_verification_replay_idor_lease_lock_and_gdpr_mandate_revoke`: Verifies cross-user IDOR protection on `GET /api/billing/payu/status/{txnid}` (`404`), yearly Pro plan (`pro_yearly_2999` -> `180` quota), forged PayU webhook rejection (`400` + recorded in `webhook_events` with `signature_valid=False`), replayed webhook deduplication (`duplicate=True`), DB lease lock protection (`_try_acquire_subscription_lease`), and automatic PayU mandate revocation (`upi_mandate_revoke`) on `DELETE /api/users/me`.

