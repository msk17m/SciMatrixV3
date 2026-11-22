# PayU India Merchant Dashboard Configuration Checklist (UPI AutoPay)

This operational checklist covers every setting required on the **PayU India Merchant Dashboard** (`onboarding.payu.in` / `payu.in`) to take **SciMatrix** recurring subscriptions (`₹299/mo` and `₹2,999/yr`) and credit packs (`₹19` and `₹99`) live on **PayU Hosted Checkout** with **UPI AutoPay** and **UPI**.

---

## 1. Merchant Account & Standing Instructions (SI) Activation

1. **Merchant Account KYC & Live Status:**
   - Confirm that the PayU India merchant account is fully KYC-verified and activated for live collections.
2. **Enable Standing Instructions (SI) / Recurring Subscriptions:**
   - In the PayU Merchant Dashboard (or via your PayU Key Account Manager / Support ticket), confirm that **Standing Instructions (SI) — UPI AutoPay (`api_version=7`)** is enabled on your Merchant Key.
3. **Enable Hosted Checkout Subscription Consent (`free_trial` / `si=1`):**
   - Confirm that PayU Hosted Checkout (`https://secure.payu.in/_payment`) has **UPI AutoPay Mandate Registration** enabled for both `MONTHLY` and `YEARLY` billing cycles.
4. **Verify `enforce_paymethod=upi` Compatibility:**
   - SciMatrix sends `enforce_paymethod="upi"` by default (`PAYU_ENFORCE_UPI_AUTOPAY=true`) so the PayU Hosted Checkout displays **only** UPI QR and UPI ID / VPA options without asking for debit or credit card details.
   - If your specific PayU MID requires PayU Support to enable `enforce_paymethod` for SI transactions, request activation or set `PAYU_ENFORCE_UPI_AUTOPAY=false` temporarily while PayU enables it.

---

## 2. API Credentials Retrieval (`Key` & `Salt`)

1. Navigate to **Developer / Payment Gateway Settings -> API Keys** in the PayU Dashboard.
2. Copy the following values into your server `.env` file (never commit `.env` to Git):
   - **Merchant Key** -> `PAYU_MERCHANT_KEY`
   - **Merchant Salt (32-bit / v1 SHA-512 Salt)** -> `PAYU_MERCHANT_SALT`
   - **Webhook Secret / Salt** (if separate from Merchant Salt) -> `PAYU_WEBHOOK_SECRET`
3. Set `PAYU_ENV=production` for live traffic (`https://secure.payu.in/_payment` and `https://info.payu.in/merchant/postservice.php?form=2`) or `PAYU_ENV=test` for PayU Sandbox (`https://test.payu.in/_payment` and `https://test.payu.in/merchant/postservice.php?form=2`).

---

## 3. Redirect Callback URLs (`surl` & `furl`)

SciMatrix dynamically supplies signed `surl` and `furl` values on every checkout request based on `APP_BASE_URL`:

- **Success Callback URL (`surl`):** `https://<your-production-domain>/api/billing/payu/callback/success`
- **Failure Callback URL (`furl`):** `https://<your-production-domain>/api/billing/payu/callback/failure`

**Dashboard Checklist:**

- Ensure `<your-production-domain>` is whitelisted under **Merchant Website / Return URL Whitelist** in the PayU Dashboard.
- Ensure `APP_BASE_URL` in `.env` uses `https://` in production.

---

## 4. Webhook Configuration (`POST /api/billing/webhooks/payu`)

Configure the following webhook endpoint in **PayU Dashboard -> Settings -> Webhooks**:

- **Webhook URL:** `https://<your-production-domain>/api/billing/webhooks/payu`
- **HTTP Method:** `POST` (`application/x-www-form-urlencoded` or `application/json`)
- **Events to Enable:**
  - Successful Payment / Captured (`payment_success`)
  - Failed Payment (`payment_failed`)
  - Standing Instruction / UPI AutoPay Mandate Registration (`si_mandate_active` / `si_registration`)
  - Standing Instruction Mandate Pause / Revoke / Cancel (`si_mandate_revoked` / `si_mandate_paused`)
  - Recurring Debit Success & Failure (`si_debit_success` / `si_debit_failed`)

---

## 5. Server-to-Server (S2S) Postservice Commands Enabled

Verify with PayU that your Merchant Key is permitted to call the following S2S commands on `https://info.payu.in/merchant/postservice.php?form=2`:

1. `verify_payment` — Real-time transaction verification after redirect/webhook.
2. `check_mandate_status` — Real-time UPI AutoPay mandate status inspection (`authPayuId`).
3. `pre_debit_SI` — Mandatory RBI 24–36 hour pre-debit notification before every recurring charge.
4. `si_transaction` — Recurring off-session debit execution on the billing due date.
5. `upi_mandate_revoke` — Instant gateway-level mandate cancellation when a customer cancels their subscription or deletes their account.

---

## 6. Go-Live Smoke Test Procedure

Before announcing live UPI AutoPay subscriptions:

1. Check `GET https://<your-production-domain>/api/health` and verify `"payu_autopay_configured": true`.
2. Initiate a live test subscription from **Plans & Billing** using a real 10-digit Indian mobile number and complete UPI AutoPay mandate approval via UPI QR or VPA (`@okaxis`, `@okhdfcbank`, `@ybl`, etc.).
3. Confirm redirect back to `/?payment_return=<txnid>&state=active`, verify that **15 Full Review credits** (or **180** for yearly) are granted immediately, and verify that invoice `RE-INV-...` appears in the **Billing & AutoPay** modal.
4. Click **Refresh Mandate Status** and confirm `"mandate_status": "active"`.
5. Click **Cancel UPI AutoPay Mandate** on the test account and confirm `"mandate_revoked_at_gateway": true` and that your UPI app sends a mandate revocation notification.
