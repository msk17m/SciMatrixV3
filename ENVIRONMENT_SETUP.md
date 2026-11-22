# Environment Setup — SciMatrix SaaS

Copy `.env.example` to `.env` in the project root before launching the server. Never commit `.env` to version control.

---

## 1. Core Application & Security Variables

| Variable                      | Required in Prod    | Default (Dev)                                     | Description                                                                                           |
| ----------------------------- | ------------------- | ------------------------------------------------- | ----------------------------------------------------------------------------------------------------- |
| `APP_ENV`                     | **Yes**             | `development`                                     | `development`, `test`, `staging`, or `production`                                                     |
| `APP_NAME`                    | No                  | `SciMatrix`                                       | Application display name                                                                              |
| `APP_BASE_URL`                | **Yes**             | `http://localhost:8000`                           | Public canonical origin used in email verification & password-reset links                             |
| `ALLOWED_ORIGINS`             | **Yes**             | `http://localhost:8000,http://localhost:5173,...` | Comma-separated CORS allowlist                                                                        |
| `JWT_SECRET_KEY`              | **Yes (32+ chars)** | Ephemeral dev secret                              | Signing key for JWT access tokens (`RuntimeError` at boot if missing/short in `staging`/`production`) |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | No                  | `15`                                              | JWT access token lifetime in minutes                                                                  |
| `REFRESH_TOKEN_EXPIRE_DAYS`   | No                  | `7`                                               | Rotating `HttpOnly` refresh cookie lifetime in days                                                   |
| `ADMIN_BOOTSTRAP_EMAIL`       | Recommended         | _(empty)_                                         | Email address automatically granted `role="admin"` upon email verification                            |
| `GOOGLE_CLIENT_ID`            | Optional            | _(empty)_                                         | Enables `POST /api/auth/google` when set                                                              |

---

## 2. Database & Object Storage Variables

| Variable               | Required in Prod        | Default (Dev)                                | Description                                                                       |
| ---------------------- | ----------------------- | -------------------------------------------- | --------------------------------------------------------------------------------- |
| `DATABASE_URL`         | **Yes**                 | `sqlite:///.../data/research_engine_saas.db` | PostgreSQL connection string (`postgresql+psycopg2://user:pass@host:5432/dbname`) |
| `STORAGE_BACKEND`      | Recommended             | `local`                                      | `local` (`data/storage/`) or `s3` (AWS S3 / Cloudflare R2 via SigV4)              |
| `S3_ENDPOINT_URL`      | If `STORAGE_BACKEND=s3` | _(empty)_                                    | S3 or Cloudflare R2 HTTPS endpoint                                                |
| `S3_REGION`            | If `STORAGE_BACKEND=s3` | `auto`                                       | Bucket region (`auto` for R2, e.g. `ap-south-1` for AWS S3)                       |
| `S3_BUCKET`            | If `STORAGE_BACKEND=s3` | `scimatrix-files`                            | Bucket name                                                                       |
| `S3_ACCESS_KEY_ID`     | If `STORAGE_BACKEND=s3` | _(empty)_                                    | Access key ID                                                                     |
| `S3_SECRET_ACCESS_KEY` | If `STORAGE_BACKEND=s3` | _(empty)_                                    | Secret access key                                                                 |
| `PDF_RETENTION_DAYS`   | No                      | `30`                                         | Days before raw PDF binaries are purged (structured JSON matrices are retained)   |

---

## 3. Google Gemini AI Variables (Server-Side Only)

| Variable           | Required in Prod | Default                 | Description                                                  |
| ------------------ | ---------------- | ----------------------- | ------------------------------------------------------------ |
| `GEMINI_API_KEY`   | **Yes**          | _(empty)_               | Server-side Google Gemini API key (never exposed to browser) |
| `EXTRACTION_MODEL` | No               | `gemini-3.5-flash-lite` | Stage 1 multimodal 20-column PDF extraction model            |
| `SYNTHESIS_MODEL`  | No               | `gemini-3.5-flash`      | Stage 2–3 cross-synthesis, hypothesis & stress-test model    |

---

## 4. PayU India UPI AutoPay, Razorpay & Transactional Email Variables

| Variable                            | Required in Prod             | Default                                | Description                                                                                              |
| ----------------------------------- | ---------------------------- | -------------------------------------- | -------------------------------------------------------------------------------------------------------- |
| `PAYU_ENV`                          | **Yes**                      | `test`                                 | `test` (`https://test.payu.in`) or `production` (`https://secure.payu.in` / `https://info.payu.in`)      |
| `PAYU_MERCHANT_KEY`                 | **Yes (for UPI AutoPay)**    | _(empty)_                              | PayU Merchant Key used to sign Hosted Checkout (`api_version=7`) & S2S commands                          |
| `PAYU_MERCHANT_SALT`                | **Yes (for UPI AutoPay)**    | _(empty)_                              | PayU 32-bit/v1 SHA-512 Merchant Salt (strictly server-side; never exposed to browser)                    |
| `PAYU_WEBHOOK_SECRET`               | Recommended                  | _(falls back to `PAYU_MERCHANT_SALT`)_ | Secret salt used to verify `POST /api/billing/webhooks/payu` reverse SHA-512 hashes                      |
| `PAYU_SI_MODE`                      | No                           | `4`                                    | `4` = Pay & Subscribe (`₹299`/`₹2,999` charged on mandate registration); `1` = Mandate-only registration |
| `PAYU_MANDATE_ONLY_INITIAL_AMOUNT`  | No                           | _(empty)_                              | Optional initial consent amount (e.g. `1.00`) when `PAYU_SI_MODE=1`                                      |
| `PAYU_ENFORCE_UPI_AUTOPAY`          | No                           | `true`                                 | Sends `enforce_paymethod="upi"` so Hosted Checkout displays only UPI AutoPay without card fields         |
| `PAYU_MANDATE_VALIDITY_YEARS`       | No                           | `3`                                    | Mandate validity horizon (`paymentEndDate` = `start_date + N years`)                                     |
| `SUBSCRIPTION_GRACE_DAYS`           | No                           | `3`                                    | Grace period (`past_due`) in days when a recurring debit fails                                           |
| `SUBSCRIPTION_MAX_RETRIES`          | No                           | `2`                                    | Maximum recurring debit retry attempts during the grace period                                           |
| `SUBSCRIPTION_RETRY_INTERVAL_HOURS` | No                           | `24`                                   | Minimum spacing in hours between recurring debit retries                                                 |
| `PRE_DEBIT_WINDOW_MIN_HOURS`        | No                           | `24`                                   | Minimum hours before `next_billing_at` for RBI `pre_debit_SI` notification                               |
| `PRE_DEBIT_WINDOW_MAX_HOURS`        | No                           | `36`                                   | Maximum hours before `next_billing_at` for RBI `pre_debit_SI` notification                               |
| `MERCHANT_LEGAL_NAME`               | No                           | `SciMatrix`                            | Seller legal name printed on generated subscription invoices                                             |
| `MERCHANT_GSTIN`                    | Optional                     | _(empty)_                              | 15-character GSTIN; when set, invoices split inclusive 18% GST (`CGST` + `SGST`)                         |
| `MERCHANT_STATE_CODE`               | No                           | `27`                                   | Seller state code for GST invoice metadata                                                               |
| `RAZORPAY_KEY_ID`                   | Optional (for ₹19/₹99 packs) | _(empty)_                              | Razorpay Key ID (`rzp_live_...` or `rzp_test_...`)                                                       |
| `RAZORPAY_KEY_SECRET`               | Optional (for ₹19/₹99 packs) | _(empty)_                              | Razorpay Key Secret for one-time Order creation & HMAC verification                                      |
| `RAZORPAY_WEBHOOK_SECRET`           | Optional                     | _(empty)_                              | Webhook signing secret configured in Razorpay Dashboard                                                  |
| `RAZORPAY_PRO_PLAN_ID`              | Optional                     | _(empty)_                              | Legacy Razorpay Plan ID fallback                                                                         |
| `SMTP_HOST`                         | **Yes**                      | _(empty)_                              | Transactional SMTP server host (falls back to `data/dev_outbox.jsonl` in `development`/`test`)           |
| `SMTP_PORT`                         | No                           | `587`                                  | SMTP port                                                                                                |
| `SMTP_USER`                         | If SMTP auth used            | _(empty)_                              | SMTP username                                                                                            |
| `SMTP_PASSWORD`                     | If SMTP auth used            | _(empty)_                              | SMTP password / API key                                                                                  |
| `SMTP_FROM_EMAIL`                   | No                           | `noreply@scimatrix.in`                 | Sender address for verification, password-reset, and AutoPay billing emails                              |
| `SMTP_USE_TLS`                      | No                           | `true`                                 | Enables STARTTLS (`true` / `false`)                                                                      |
