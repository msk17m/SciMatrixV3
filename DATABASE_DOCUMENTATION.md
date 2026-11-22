# Database Documentation — SciMatrix SaaS

## 1. Engine & Migration Strategy

- **Production:** PostgreSQL 16 (`postgresql+psycopg2://...`) with connection pooling (`pool_size=10`, `max_overflow=20`, `pool_pre_ping=True`).
- **Local Development & CI:** SQLite (`data/research_engine_saas.db`) configured automatically via SQLAlchemy `connect` event listeners with `PRAGMA journal_mode=WAL`, `PRAGMA synchronous=NORMAL`, `PRAGMA busy_timeout=15000`, and `PRAGMA foreign_keys=ON`.
- **Legacy Preservation:** Any pre-existing `data/research_engine.db` is left untouched.
- **Schema Migrations:** Managed via **Alembic** (`alembic.ini`, `backend/alembic/versions/0001_initial_saas_schema.py`, `backend/alembic/versions/0002_payu_upi_autopay.py`). Both `alembic upgrade head` and `alembic downgrade base` are verified.

---

## 2. Entity-Relationship Diagram

```mermaid
erDiagram
    USERS ||--o{ AUTH_TOKENS : owns
    USERS ||--o{ SUBSCRIPTIONS : holds
    USERS ||--o{ PAYMENT_MANDATES : authorises
    USERS ||--o{ PAYMENT_TRANSACTIONS : executes
    USERS ||--o{ INVOICES : receives
    USERS ||--o{ PAYMENT_ORDERS : places
    USERS ||--o{ SESSIONS : creates
    USERS ||--o{ AI_USAGE_LOGS : incurs
    USERS ||--o{ AUDIT_LOGS : triggers
    SUBSCRIPTIONS ||--o{ PAYMENT_MANDATES : backed_by
    SUBSCRIPTIONS ||--o{ PAYMENT_TRANSACTIONS : bills
    SUBSCRIPTIONS ||--o{ INVOICES : generates
    PAYMENT_MANDATES ||--o{ PAYMENT_TRANSACTIONS : debits
    PAYMENT_TRANSACTIONS ||--o| INVOICES : settles
    SESSIONS ||--o{ PAPERS : contains
    SESSIONS ||--o{ AI_USAGE_LOGS : tracks
```

---

## 3. Table Catalog (12 Tables)

### 3.1 `users`
Stores registered accounts, Argon2id password hashes, 10-digit Indian mobile numbers (`phone`), verification flags, RBAC roles, and entitlement balances.
- Primary Key: `id` (`VARCHAR(64)` UUID)
- Unique Indexes: `ix_users_email` (`email`), `google_sub`
- Key Columns: `password_hash` (nullable for Google-only accounts), `full_name`, `phone`, `role` (`user` | `admin`), `email_verified`, `is_active`, `free_quick_runs_remaining`, `full_review_credits`, `plan_tier` (`free` | `pro_monthly` | `pro_yearly`), `created_at`, `updated_at`.

### 3.2 `auth_tokens`
Stores **only SHA-256 digests** (`token_hash`) of opaque refresh cookies, email verification links, and password reset tokens.
- Primary Key: `id` (`INTEGER` autoincrement)
- Foreign Key: `user_id -> users.id ON DELETE CASCADE`
- Unique Index: `ix_auth_tokens_token_hash`
- Key Columns: `token_type` (`refresh` | `verify_email` | `reset_password`), `expires_at`, `revoked_at`, `ip_address`, `user_agent`.

### 3.3 `subscriptions`
Tracks recurring Pro Researcher Monthly (`₹299/mo`) and Yearly (`₹2,999/yr`) subscriptions backed by PayU India UPI AutoPay (and legacy Razorpay).
- Primary Key: `id` (`VARCHAR(64)` UUID)
- Foreign Key: `user_id -> users.id ON DELETE CASCADE`
- Unique Index: `ix_subscriptions_provider_subscription_id` (`provider_subscription_id`, nullable until mandate verification)
- Key Columns: `provider` (`payu` | `razorpay`), `plan_code` (`pro_monthly_299` | `pro_yearly_2999`), `amount_paise`, `currency` (`INR`), `billing_interval` (`MONTHLY` | `YEARLY`), `status` (`created` | `pending_mandate` | `active` | `past_due` | `halted` | `cancelled` | `expired`), `monthly_quota` (`15` or `180`), `quota_used`, `start_date`, `current_period_start`, `current_period_end`, `next_billing_at`, `grace_until`, `ended_at`, `cancel_at_period_end`, `cancelled_at`, `retry_count`, `last_retry_at`, `locked_until` (DB lease lock for concurrent recurring billing workers).

### 3.4 `payment_mandates`
Stores PayU India UPI AutoPay Standing Instruction (`SI`) mandates without storing raw bank account or card credentials.
- Primary Key: `id` (`VARCHAR(64)` UUID)
- Foreign Keys: `user_id -> users.id ON DELETE CASCADE`, `subscription_id -> subscriptions.id ON DELETE CASCADE`
- Unique Indexes: `ix_payment_mandates_payu_txnid` (`payu_txnid`), `ix_payment_mandates_payu_mandate_id` (`payu_mandate_id` / `authpayuid`)
- Key Columns: `gateway` (`payu`), `upi_handle_masked` (e.g. `sc***@okhdfcbank`), `status` (`initiated` | `active` | `paused` | `revoked` | `expired` | `failed`), `max_amount_paise`, `currency` (`INR`), `billing_cycle` (`MONTHLY` | `YEARLY`), `billing_interval` (`1`), `mandate_start_date`, `mandate_end_date`, `revoked_at`, `last_checked_at`.

### 3.5 `payment_transactions`
Tracks every initial mandate charge, mandate-consent verification, and recurring `si_transaction` debit attempt.
- Primary Key: `id` (`VARCHAR(64)` UUID)
- Foreign Keys: `user_id -> users.id ON DELETE CASCADE`, `subscription_id -> subscriptions.id ON DELETE SET NULL`, `mandate_id -> payment_mandates.id ON DELETE SET NULL`
- Unique Indexes: `ix_payment_transactions_payu_txnid` (`payu_txnid`), `ix_payment_transactions_idempotency_key` (`idempotency_key`)
- Key Columns: `payu_payment_id` (`mihpayid`), `bank_ref_num`, `amount_paise`, `currency` (`INR`), `payment_type` (`initial_charge` | `mandate_consent` | `recurring_debit`), `status` (`initiated` | `pending` | `success` | `failed` | `refunded`), `gateway_response_ref`, `failure_reason`, `pre_debit_request_id`, `pre_debit_notified_at` (RBI 24–36h pre-debit timestamp), `transaction_at`, `verified_at`.

### 3.6 `invoices`
Immutable subscription receipts and optional GST tax invoices issued only after S2S payment + mandate verification.
- Primary Key: `id` (`VARCHAR(64)` UUID)
- Foreign Keys: `user_id -> users.id ON DELETE SET NULL`, `subscription_id -> subscriptions.id ON DELETE SET NULL`, `transaction_id -> payment_transactions.id ON DELETE SET NULL`
- Unique Indexes: `ix_invoices_invoice_number` (`invoice_number`), `ix_invoices_transaction_id` (`transaction_id`)
- Key Columns: `customer_email`, `customer_name`, `plan_code`, `subtotal_paise`, `tax_paise`, `total_paise`, `currency` (`INR`), `tax_details_json` (CGST/SGST breakdown when `MERCHANT_GSTIN` is set), `status` (`paid` | `void` | `refunded`), `issued_at`, `paid_at`.

### 3.7 `payment_orders`
Server-authoritative one-time credit pack orders (`single_full_19`, `pack_5_99`), verified payment signatures, and receipt numbers.
- Primary Key: `id` (`VARCHAR(64)` UUID)
- Foreign Key: `user_id -> users.id ON DELETE CASCADE`
- Unique Indexes: `ix_payment_orders_provider_order_id`, `invoice_number`
- Key Columns: `package_code`, `amount_paise`, `currency` (`INR`), `credits_granted`, `provider_payment_id`, `provider_signature`, `status` (`created` | `paid` | `failed`), `entitlement_applied`, `paid_at`.

### 3.8 `webhook_events`
Guarantees idempotent webhook processing, stores signature verification audit state, and blocks replay attacks across PayU and Razorpay.
- Primary Key: `id` (`INTEGER` autoincrement)
- Unique Index: `ix_webhook_events_event_id`
- Key Columns: `provider` (`payu` | `razorpay`), `event_id`, `event_type`, `gateway_reference` (`mihpayid` or `txnid`), `payload_json`, `signature_valid` (`BOOLEAN`), `status` (`received` | `processed` | `rejected` | `failed`), `received_at`, `processed_at`.

### 3.9 `sessions`
User-owned literature review workspaces, DB-backed progress state, synthesis/hypothesis JSON outputs, and retention timestamps.
- Primary Key: `id` (`VARCHAR(64)` UUID)
- Foreign Key: `user_id -> users.id ON DELETE CASCADE`
- Composite Index: `ix_sessions_user_created` (`user_id`, `created_at`)
- Key Columns: `topic`, `mode` (`quick` | `full`), `status` (`draft` | `processing` | `done` | `partial` | `error`), `progress_step`, `progress_percent`, `progress_message`, `error_message`, `entitlement_source`, `entitlement_consumed`, `reruns_remaining`, `stress_tests_remaining`, `synthesis_stale`, `clusters_json`, `disagreements_json`, `gaps_json`, `hypothesis_json`, `stress_test_json`, `prompt_version`, `extraction_model`, `synthesis_model`, `total_input_tokens`, `total_output_tokens`, `estimated_cost_usd`, `pdf_expires_at`, `pdfs_purged`.

### 3.10 `papers`
Uploaded or imported manuscripts, reference-trimming metrics, storage object keys, and verified 20-column `PaperMatrix` JSON.
- Primary Key: `id` (`INTEGER` autoincrement)
- Foreign Keys: `session_id -> sessions.id ON DELETE CASCADE`, `user_id -> users.id ON DELETE CASCADE`
- Composite Index: `ix_papers_user_sha256` (`user_id`, `file_sha256`) for strict same-user SHA-256 content cache lookups.
- Key Columns: `filename`, `file_sha256`, `storage_key`, `file_size_bytes`, `source_url`, `total_pages`, `pages_kept`, `pages_trimmed`, `appendices_kept`, `is_scanned`, `extraction_status`, `extraction_error`, `page_texts_json`, `matrix_json`, `upload_order`.

### 3.11 `ai_usage_logs`
Granular per-call Gemini token, latency, and estimated USD cost telemetry.
- Primary Key: `id` (`INTEGER` autoincrement)
- Foreign Keys: `user_id -> users.id ON DELETE CASCADE`, `session_id -> sessions.id ON DELETE SET NULL`

### 3.12 `audit_logs`
Immutable security and administrative event trail (`register`, `login_failed`, `payu_checkout_initiated`, `payu_subscription_activated`, `payu_mandate_cancelled`, `payu_pre_debit_notified`, `payu_renewal_failed`, `payment_verified`, `admin_credit_grant`, `account_deleted`, etc.).
- Primary Key: `id` (`INTEGER` autoincrement)
- Foreign Key: `user_id -> users.id ON DELETE SET NULL` (preserves audit trail even after user account deletion).

