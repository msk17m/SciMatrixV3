# Changelog — SciMatrix SaaS

## [2.1.0] — PayU India UPI AutoPay Recurring Subscription Integration

### Added
- **PayU India Hosted Checkout UPI AutoPay (`backend/services/payu_service.py`, `backend/services/subscription_service.py`):**
  - Added recurring **Pro Researcher Monthly (`₹299/mo`, 15 Full Reviews)** and **Pro Researcher Yearly (`₹2,999/yr`, 180 Full Reviews)** subscriptions via PayU Hosted Checkout (`api_version=7`, `si_details`, `enforce_paymethod=upi`) so customers subscribe via UPI QR or UPI ID without entering debit or credit card details.
  - Implemented official PayU SHA-512 request hash (`key|txnid|amount|productinfo|firstname|email|udf1|udf2|udf3|udf4|udf5||||||si_details|SALT`), reverse response/webhook hash verification (with and without `additionalCharges`), and S2S command hash (`key|command|var1|SALT`).
  - Added triple-verified callback & reconciliation flow (`POST /api/billing/payu/callback/success`, `POST /api/billing/payu/callback/failure`, `GET /api/billing/payu/status/{txnid}`) that verifies both `verify_payment` and `check_mandate_status` (`active`) before activating a subscription.
- **12-Step Recurring Billing Lifecycle & RBI 24–36h Pre-Debit Engine:**
  - Added automated background scheduler (`_periodic_recurring_billing_loop` in `backend/main.py`) and admin trigger (`POST /api/admin/billing/run-recurring-cycle`) with DB lease locking (`subscriptions.locked_until`), 24–36h `pre_debit_SI` notifications, due-date `si_transaction` execution, 3-day grace period (`past_due`), bounded 24h retries (`SUBSCRIPTION_MAX_RETRIES=2`), and pending transaction reconciliation.
- **Customer Mandate Management & GDPR Mandate Revocation:**
  - Added `GET /api/billing/subscription`, `POST /api/billing/mandates/refresh`, `POST /api/billing/subscriptions/cancel` (`upi_mandate_revoke` with access retained until `current_period_end`), and automatic mandate revocation on `DELETE /api/users/me`.
- **12-Table Schema & Reversible Migration (`0002_payu_upi_autopay.py`):**
  - Added `payment_mandates`, `payment_transactions`, and `invoices` tables (`backend/services/invoice_service.py` with optional 18% GST CGST/SGST split when `MERCHANT_GSTIN` is configured), plus `users.phone` and extended `subscriptions` and `webhook_events` columns.
- **5 New Transactional AutoPay Emails (`backend/services/email_service.py`):**
  - Added `send_mandate_activated_email`, `send_payment_receipt_email`, `send_pre_debit_notification_email`, `send_renewal_failed_email`, and `send_mandate_cancelled_email`.
- **Frontend Checkout, Return Status Polling & Mandate Dashboard (`BillingModal.jsx`, `App.jsx`, `AccountModal.jsx`, `LandingView.jsx`, `AdminConsole.jsx`):**
  - Added UPI AutoPay plan selector, 10-digit mobile input, pre-checkout disclosure card, auto-submitting PayU Hosted Checkout form, payment return banner (`/?payment_return=<txnid>`), mandate status & cancellation controls, invoice/transaction tables, and Admin Console billing operations KPIs.

---

## [2.0.0] — SaaS Production Transformation

### Added
- **Multi-Tenant Authentication & RBAC:** Argon2id password hashing, 15-minute HS256 JWT access tokens, rotating `HttpOnly` refresh cookies (`re_refresh_token`), cryptographic email verification (`1` complimentary Quick Review unlocked on verify), password recovery, optional Google OAuth (`POST /api/auth/google`), and administrator role (`ADMIN_BOOTSTRAP_EMAIL`).
- **9-Table Relational Schema & Alembic Migrations:** Added `users`, `auth_tokens`, `subscriptions`, `payment_orders`, `webhook_events`, `ai_usage_logs`, and `audit_logs`, upgraded `sessions` and `papers` with foreign-key cascades, and added reversible Alembic migrations (`0001_initial_saas_schema.py`).
- **Server-Authoritative Razorpay Billing:** Added `single_full_19` (`₹19`), `pack_5_99` (`₹99`), and `pro_monthly_299` (`₹299/mo`) tiers, constant-time HMAC-SHA256 payment & webhook signature verification, `webhook_events` replay deduplication, invoice generation, and automatic entitlement refunds on AI failure or server restart.
- **Appendix-Preserving PDF Slicer & SSRF URL Importer:** Preserves post-reference `Appendix` / `Supplementary Material` sections during bibliography slicing and imports open-access academic PDFs / arXiv IDs with strict HTTPS allowlist and private-IP DNS blocking.
- **Word (`.docx`) & Enriched BibTeX (`.bib`) Exports:** Added formatted Microsoft Word thesis report export (`python-docx`) and extracted `authors`, `venue`, and `doi` fields into `PaperMatrix`.
- **Storage & Retention Lifecycle:** Added `LocalStorageBackend` + `S3StorageBackend` (AWS SigV4 for S3/Cloudflare R2), automatic 30-day expired PDF binary cleanup, and DPDP/GDPR-compliant `DELETE /api/users/me` account erasure.
- **Compiled Vite + React 18 SPA:** Replaced runtime `@babel/standalone` HTML monolith with compiled modular React 18 SPA (`LandingView`, `AuthModal`, `SetupPanel`, `MatrixTable`, `SynthesisPanel`, `HypothesisPanel`, `ExportBar`, `BillingModal`, `HistoryDrawer`, `AccountModal`, `AdminConsole`, `LegalModal`, `ChaiRunnerGame`).
- **DevOps & Documentation:** Added multi-stage non-root `Dockerfile`, `docker-compose.yml` (PostgreSQL 16 + App), `.github/workflows/ci.yml`, 13-test isolated `pytest` suite, and 12 technical/operational handover documents.

### Changed
- **Honest Scanned-PDF Lock 4 Classification:** Pure image-scanned PDFs (`<200` extracted characters) are now classified as `verification_status="scanned_visual"` (`verified=False`) rather than falsely marked `Verified`.
- **Canonical 20-Column Schema:** Unified backend, UI, and exports around `GET /api/schema` (`CANONICAL_MATRIX_COLUMNS`), fixing prior frontend/backend column drift and stale `stress_test_json` on re-synthesis.

### Removed
- **Zero Fake AI Fallbacks:** Removed all simulated regex/mad-libs matrix, synthesis, hypothesis, and stress-test generators when `GEMINI_API_KEY` is missing or upstream calls fail.
- **Removed Public Client API Key Header:** Removed browser `X-Gemini-Api-Key` input and header handling; AI credentials are strictly server-managed.
- **Removed Orphaned Prototype Files:** Upgraded legacy unreferenced dark-mode component stubs into active light-minimalist SPA components and removed empty 0-byte `data/research_assistant.db`.

---

## [1.1.0] — Pre-SaaS Baseline (`baseline-pre-saas`)
- Single-tenant prototype with FastAPI, SQLite (`data/research_engine.db`), PyMuPDF reference trimming, Gemini extraction, `.xlsx`/`.md`/`.bib` exports, and runtime Babel `frontend/index.html`.

