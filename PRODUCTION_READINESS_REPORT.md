# Production Readiness Report — SciMatrix SaaS

## 1. Executive Readiness Status

**Codebase Readiness:** **Production-Ready (Pending Live Cloud Credentials & Domain Provisioning)**

All architectural, security, multi-tenancy, billing, AI reliability, frontend compilation, containerization, and automated testing requirements have been implemented and verified locally. No fake authentication, hardcoded dashboard metrics, client-side payment bypasses, or simulated AI responses exist in the production codebase.

---

## 2. Honest Status Matrix

| Subsystem | Implementation Status | Verification Status | Remaining Live Ops Step |
|---|---|---|---|
| **Compiled Vite + React 18 SPA** | Implemented | Verified (`vite build` exit 0, `69.85 kB` gzip) | Served automatically by FastAPI / Docker |
| **12-Table Relational Schema & Alembic (`0001` + `0002`)** | Implemented | Verified (`upgrade`/`downgrade`/`upgrade` exit 0) | Point `DATABASE_URL` to managed PostgreSQL 16 |
| **Auth (Argon2id, JWT, Rotating Refresh, Reset)** | Implemented | Verified (`pytest` auth & replay tests) | Set strong 32+ char `JWT_SECRET_KEY` & `SMTP_*` |
| **Google Sign-In (`/api/auth/google`)** | Implemented | Verified (`503` guard when unset) | Optional: set `GOOGLE_CLIENT_ID` |
| **Strict Multi-Tenant IDOR Isolation** | Implemented | Verified (`pytest` cross-tenant tests) | None |
| **4-Lock Extraction, Appendix Preservation & Scanned Honesty** | Implemented | Verified (`pytest` unit & E2E tests) | Set server-side `GEMINI_API_KEY` |
| **SSRF-Hardened Open-Access / arXiv URL Importer** | Implemented | Verified (`pytest` SSRF & DNS tests) | None |
| **4 Thesis Exports (`.xlsx`, `.docx`, `.md`, `.bib`)** | Implemented | Verified (`openpyxl`, `python-docx`, text checks) | None |
| **PayU India Hosted Checkout UPI AutoPay (`₹299/mo`, `₹2,999/yr`)** | Implemented | Verified (`pytest` 10-step E2E, hash, S2S & security tests) | Set `PAYU_ENV=production`, `PAYU_MERCHANT_KEY`, `PAYU_MERCHANT_SALT`, `PAYU_WEBHOOK_SECRET` |
| **24–36h Pre-Debit (`pre_debit_SI`) & Recurring Debit (`si_transaction`)** | Implemented | Verified (`pytest` pre-debit, renewal, grace & retry tests) | Enabled automatically by background lifespan worker |
| **UPI Mandate Cancellation (`upi_mandate_revoke`) & GDPR Revocation** | Implemented | Verified (`pytest` cancel & account deletion tests) | None |
| **Razorpay One-Time Credit Packs (`₹19`, `₹99`) & HMAC Webhooks** | Implemented | Verified (`pytest` HMAC & idempotency tests) | Set `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET` |
| **Automatic Credit Refund on AI Failure / Crash** | Implemented | Verified (`pytest` failure & crash recovery tests) | None |
| **Storage (`LocalStorageBackend` + `S3StorageBackend` SigV4)** | Implemented | Local backend verified; SigV4 implemented | Set `STORAGE_BACKEND=s3` + R2/S3 credentials for multi-instance cloud |
| **30-Day PDF Retention Purge & GDPR Account Erasure** | Implemented | Verified (`pytest` retention & deletion tests) | None |
| **Docker, Docker Compose & GitHub Actions CI** | Implemented | Configurations created & paths verified | Deploy container behind TLS reverse proxy / cloud PaaS |

---

## 3. Pre-Launch Owner Checklist

1. Provision a PostgreSQL 16 database and set `DATABASE_URL`.
2. Generate a cryptographic secret (`python -c "import secrets; print(secrets.token_urlsafe(48))"`) and set `JWT_SECRET_KEY`.
3. Configure `GEMINI_API_KEY` on the server.
4. Follow [`PAYU_MERCHANT_CHECKLIST.md`](./PAYU_MERCHANT_CHECKLIST.md) to configure live PayU India UPI AutoPay credentials (`PAYU_ENV=production`, `PAYU_MERCHANT_KEY`, `PAYU_MERCHANT_SALT`, `PAYU_WEBHOOK_SECRET`) and register webhook `https://<domain>/api/billing/webhooks/payu`.
5. Configure Razorpay Live keys (`RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`) for one-time `₹19` / `₹99` credit packs.
6. Configure transactional SMTP credentials (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`).
7. Set `ADMIN_BOOTSTRAP_EMAIL` to your owner email address, register, and verify your email to unlock `/api/admin/*` and the UI Admin Console.

