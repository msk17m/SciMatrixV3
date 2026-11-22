# API Documentation — SciMatrix SaaS

All API routes are prefixed with `/api` and return JSON unless streaming a downloadable file export. Protected routes require `Authorization: Bearer <access_token>`.

---

## 1. System & Schema (Public)

| Method | Path | Auth | Description |
|---|---|---|---|
| `GET` | `/api/health` | Public | Returns DB liveness, AI/billing/OAuth readiness flags, active Gemini model names, and INR pricing summary |
| `GET` | `/api/schema` | Public | Returns canonical 20-column definitions (`CANONICAL_MATRIX_COLUMNS`), Quick Mode keys, and upload limits |

---

## 2. Authentication (`/api/auth`)

| Method | Path | Auth | Request Body | Response / Notes |
|---|---|---|---|---|
| `POST` | `/api/auth/register` | Public | `{ "email": "...", "password": "...", "full_name": "..." }` | `201 Created` — issues `access_token`, sets `HttpOnly` `re_refresh_token` cookie, sends verification email |
| `POST` | `/api/auth/verify-email` | Public | `{ "token": "..." }` | `200 OK` — marks `email_verified=true` and adds `1` complimentary Quick Review |
| `POST` | `/api/auth/resend-verification` | Bearer | — | `200 OK` — rate-limited (`3 / 5m`) verification email resend |
| `POST` | `/api/auth/login` | Public | `{ "email": "...", "password": "..." }` | `200 OK` — issues `access_token` + rotating refresh cookie; `401` on invalid credentials |
| `POST` | `/api/auth/google` | Public | `{ "id_token": "..." }` | `200 OK` — verifies Google ID token audience & `email_verified`; `503` if `GOOGLE_CLIENT_ID` unset |
| `POST` | `/api/auth/refresh` | Cookie | (`re_refresh_token` cookie) | `200 OK` — consumes current refresh token, issues new `access_token` + rotated refresh cookie |
| `POST` | `/api/auth/logout` | Cookie | — | `200 OK` — revokes active refresh token in DB and clears cookie |
| `POST` | `/api/auth/forgot-password` | Public | `{ "email": "..." }` | `200 OK` — sends reset token without leaking email existence |
| `POST` | `/api/auth/reset-password` | Public | `{ "token": "...", "new_password": "..." }` | `200 OK` — updates Argon2id hash and revokes all active refresh tokens |

---

## 3. User Account & Privacy (`/api/users`)

| Method | Path | Auth | Request Body | Response / Notes |
|---|---|---|---|---|
| `GET` | `/api/users/me` | Bearer | — | Returns profile, `phone`, credit balance, active subscription & UPI AutoPay mandate summary, and `total_sessions` |
| `PATCH` | `/api/users/me` | Bearer | `{ "full_name": "...", "phone": "...", "current_password": "...", "new_password": "..." }` | Updates name, 10-digit Indian mobile number, and/or rotates password (revoking active refresh tokens) |
| `DELETE` | `/api/users/me` | Bearer | `{ "confirm_email": "..." }` | Revokes any active PayU UPI AutoPay mandate first, then permanently deletes user, sessions, papers, stored PDFs, and export files (DPDP/GDPR) |

---

## 4. Billing, PayU India UPI AutoPay & Webhooks (`/api/billing`)

| Method | Path | Auth | Request Body | Response / Notes |
|---|---|---|---|---|
| `GET` | `/api/billing/plans` | Public | — | Server-authoritative INR packages (`single_full_19`, `pack_5_99`, `pro_monthly_299`, `pro_yearly_2999`) + PayU/Razorpay gateway status |
| `POST` | `/api/billing/payu/checkout` | Bearer | `{ "plan_code": "pro_monthly_299" \| "pro_yearly_2999", "phone": "9876543210", "idempotency_key": "..." }` | Creates server-signed PayU Hosted Checkout (`api_version=7`, `si_details`, `enforce_paymethod=upi`, SHA-512 hash) and persists `subscriptions`, `payment_mandates`, and `payment_transactions` |
| `POST` | `/api/billing/payu/callback/success` | PayU Form POST | Signed PayU `surl` form fields | Validates reverse SHA-512 hash + UDF bindings, executes S2S `verify_payment` + `check_mandate_status`, issues `303 See Other` redirect to `/?payment_return=<txnid>&state=<state>` |
| `POST` | `/api/billing/payu/callback/failure` | PayU Form POST | Signed PayU `furl` form fields | Validates reverse SHA-512 hash, reconciles transaction failure, issues `303 See Other` redirect |
| `GET` | `/api/billing/payu/status/{txnid}` | Bearer | — | User-scoped status polling & S2S reconciliation for SPA return view (`mandate_active`, `verification_in_progress`, `mandate_failed`, `payment_failed`, `authorisation_pending`) |
| `GET` | `/api/billing/subscription` | Bearer | — | Returns full subscription details, UPI AutoPay mandate state (`upi_handle_masked`, `payu_mandate_id`), transaction history, and invoices |
| `POST` | `/api/billing/mandates/refresh` | Bearer | — | Queries PayU `check_mandate_status` S2S API to sync the customer's UPI AutoPay mandate state |
| `POST` | `/api/billing/subscriptions/cancel` | Bearer | — | Revokes customer's UPI AutoPay mandate at PayU via `upi_mandate_revoke`, sets `cancel_at_period_end=true`, clears `next_billing_at`, and preserves paid access until `current_period_end` |
| `POST` | `/api/billing/webhooks/payu` | PayU S2S | PayU form or JSON webhook (`hash`, `txnid`, `mihpayid`, `status`) | Verifies reverse SHA-512 signature (`400` + logged on mismatch), deduplicates via `webhook_events`, reconciles via S2S APIs |
| `GET` | `/api/billing/transactions` | Bearer | — | Lists authenticated user's PayU initial and recurring debit transactions |
| `GET` | `/api/billing/invoices` | Bearer | — | Unified invoice list combining PayU subscription invoices (`invoices`) and one-time credit orders (`payment_orders`) |
| `POST` | `/api/billing/orders` | Bearer | `{ "package_code": "single_full_19" }` | Creates Razorpay Order in integer paise for one-time credit packs (`₹19` / `₹99`) |
| `POST` | `/api/billing/verify-payment` | Bearer | `{ "razorpay_order_id": "...", "razorpay_payment_id": "...", "razorpay_signature": "..." }` | Verifies Razorpay HMAC-SHA256 signature and idempotently grants credits |
| `POST` | `/api/billing/webhooks/razorpay` | HMAC Header | Raw Razorpay JSON (`X-Razorpay-Signature`, `X-Razorpay-Event-Id`) | Verifies Razorpay webhook HMAC and deduplicates via `webhook_events` |

---

## 5. Research Sessions, Analysis & Exports (`/api/sessions`)

All session endpoints enforce strict ownership (`session.user_id == current_user.id`), returning `404 Not Found` on unauthorized IDs to prevent IDOR enumeration.

| Method | Path | Auth | Description |
|---|---|---|---|
| `GET` | `/api/sessions` | Bearer | Paginated session history (`?limit=25&offset=0`) |
| `POST` | `/api/sessions` | Bearer | Creates session (`{ "topic": "...", "mode": "full" \| "quick" }`) |
| `GET` | `/api/sessions/latest` | Bearer | Returns the authenticated user's most recent session (`404` if none) |
| `GET` | `/api/sessions/{id}` | Bearer | Full session payload: papers, 20-col matrices, synthesis, hypothesis, stress-test, token savings |
| `GET` | `/api/sessions/{id}/status` | Bearer | Lightweight (`<1 KB`) progress poll (`status`, `step`, `percent`, `message`) |
| `DELETE` | `/api/sessions/{id}` | Bearer | Deletes session, stored PDF binaries, and cached export files |
| `POST` | `/api/sessions/{id}/upload` | Bearer | `multipart/form-data` (`files`) — streams PDFs, enforces caps & SHA-256 dedup, slices references |
| `POST` | `/api/sessions/{id}/import-url` | Bearer | `{ "url": "2310.06825" }` — SSRF-guarded open-access academic PDF / arXiv importer |
| `DELETE` | `/api/sessions/{id}/papers/{paper_id}` | Bearer | Removes paper and deletes its stored PDF binary |
| `POST` | `/api/sessions/{id}/analyze` | Bearer | Reserves entitlement (`402`/`403` if unpaid/unverified) and runs 3-stage pipeline (`async_mode` supported) |
| `POST` | `/api/sessions/{id}/resynthesize` | Bearer | `{ "topic": "..." }` — Re-runs synthesis & hypothesis on cached matrices (`2` free reruns in Full Mode) |
| `POST` | `/api/sessions/{id}/stress-test` | Bearer | Refreshes Devil's Advocate peer-review critique (`2` refreshes in Full Mode) |
| `GET` | `/api/sessions/{id}/export/{fmt}` | Bearer | Downloads `excel` (`.xlsx`), `docx` (`.docx`), `markdown` (`.md`), or `bibtex` (`.bib`) |

---

## 6. Owner Administration (`/api/admin`)

Requires `current_user.role == "admin"` (`403 Forbidden` otherwise).

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/admin/overview` | Platform KPIs: users, verified revenue (INR), active subscriptions, `billing_operations` (active/revoked UPI mandates, past-due subs, pending/failed txns, rejected webhooks), Gemini token/cost telemetry, failed jobs, recent audit logs |
| `POST` | `/api/admin/users/{user_id}/credits` | Audited customer-support credit/trial adjustment (`full_credits_delta`, `quick_runs_delta`, `reason`) |
| `POST` | `/api/admin/maintenance/purge-expired-pdfs` | Triggers immediate cleanup of expired (`>30` days) PDF binaries while preserving structured matrices |
| `POST` | `/api/admin/billing/run-recurring-cycle` | Triggers an immediate, audited execution pass of the PayU UPI AutoPay recurring billing engine (`pre_debit_SI` + `si_transaction` + pending reconciliation) |

