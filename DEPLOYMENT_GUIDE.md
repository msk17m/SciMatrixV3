# Deployment Guide — SciMatrix SaaS

## 1. Docker Compose Deployment (Single-Host / VPS)

`docker-compose.yml` provisions **PostgreSQL 16** (`db`) with healthchecks and the multi-stage **SciMatrix** container (`app`) running as non-root `appuser`.

```bash
# 1. Create production .env from template
cp .env.example .env

# 2. Populate required secrets in .env:
#    POSTGRES_PASSWORD=<strong-db-password>
#    JWT_SECRET_KEY=<32+ char cryptographic secret>
#    APP_ENV=production
#    APP_BASE_URL=https://yourdomain.com
#    ALLOWED_ORIGINS=https://yourdomain.com
#    GEMINI_API_KEY=<server-gemini-key>
#    PAYU_ENV=production
#    PAYU_MERCHANT_KEY=<payu-live-merchant-key>
#    PAYU_MERCHANT_SALT=<payu-live-merchant-salt>
#    PAYU_WEBHOOK_SECRET=<payu-webhook-salt>
#    RAZORPAY_KEY_ID=<rzp_live_...>
#    RAZORPAY_KEY_SECRET=<secret>
#    RAZORPAY_WEBHOOK_SECRET=<webhook-secret>
#    SMTP_HOST=<smtp-provider-host>
#    SMTP_USER=<smtp-user>
#    SMTP_PASSWORD=<smtp-password>

# 3. Build and start services (runs `alembic upgrade head` automatically on container boot)
docker compose up -d --build

# 4. Verify health probe
curl -fsS http://127.0.0.1:8000/api/health
```

Place Caddy, Nginx, or Cloudflare Tunnel in front of port `8000` to terminate TLS (`HTTPS`) and forward `X-Forwarded-For` / `X-Forwarded-Proto`.

---

## 2. Cloud PaaS Container Deployment (Render / Railway / Fly.io / Cloud Run)

1. Point the platform to `Dockerfile` at the repository root.
2. Provision a managed PostgreSQL 16 database and set `DATABASE_URL`.
3. Configure S3-compatible object storage (Cloudflare R2 or AWS S3) by setting `STORAGE_BACKEND=s3`, `S3_ENDPOINT_URL`, `S3_BUCKET`, `S3_ACCESS_KEY_ID`, and `S3_SECRET_ACCESS_KEY` so uploaded PDFs survive stateless container restarts and horizontal scaling.
4. Configure healthcheck path `/api/health`.

---

## 3. PayU India UPI AutoPay & Razorpay Live Configuration Checklist

### 3.1 PayU India Hosted Checkout (UPI AutoPay Subscriptions — `₹299/mo` & `₹2,999/yr`)
See [`PAYU_MERCHANT_CHECKLIST.md`](./PAYU_MERCHANT_CHECKLIST.md) for the complete step-by-step dashboard checklist:
1. Enable **Standing Instructions (SI) — UPI AutoPay (`api_version=7`)** on your live PayU Merchant Key.
2. Set `PAYU_ENV=production`, `PAYU_MERCHANT_KEY`, `PAYU_MERCHANT_SALT`, and `PAYU_WEBHOOK_SECRET` in `.env`.
3. Whitelist return callback URLs `https://<your-domain>/api/billing/payu/callback/success` (`surl`) and `https://<your-domain>/api/billing/payu/callback/failure` (`furl`).
4. Register webhook endpoint `https://<your-domain>/api/billing/webhooks/payu` for payment and SI mandate lifecycle events.

### 3.2 Razorpay (One-Time Credit Packs — `₹19` & `₹99`)
1. In Razorpay Dashboard -> **API Keys**, generate Live keys and set `RAZORPAY_KEY_ID` and `RAZORPAY_KEY_SECRET`.
2. Under **Developers -> Webhooks**, add endpoint `https://<your-domain>/api/billing/webhooks/razorpay` with events `order.paid`, `payment.captured`, and `payment.failed`.
3. Copy the webhook secret into `RAZORPAY_WEBHOOK_SECRET`.

---

## 4. Database Backups & Rollback Procedure

```bash
# Backup PostgreSQL database
docker compose exec db pg_dump -U sm_user -Fc scimatrix > backup_$(date +%Y%m%d_%H%M).dump

# Roll back one Alembic migration revision if required
docker compose exec app alembic downgrade -1
```

