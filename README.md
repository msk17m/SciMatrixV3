# SciMatrix (v2.1.0)

**SciMatrix** is a multi-tenant academic literature review SaaS built with **FastAPI**, **SQLAlchemy 2 + Alembic** (PostgreSQL in production / SQLite WAL in local dev), **PyMuPDF**, **Google Gemini (`gemini-3.5-flash-lite` + `gemini-3.5-flash`)**, **PayU India UPI AutoPay & Hosted Checkout** (plus optional Razorpay fallback), and a compiled **Vite + React 18 SPA**.

---

## Core Capabilities

1. **4-Lock Zero-Hallucination Extraction Pipeline**
   - **Lock 1:** Deterministic decoding (`temperature = 0.0`) with XML untrusted-document prompt delimiters.
   - **Lock 2:** Nullable 20-column + bibliographic (`authors`, `venue`, `doi`) Pydantic JSON schema (`PaperMatrix`).
   - **Lock 3:** Click-to-Verify evidence tuples (`value`, `source_page`, `verbatim_quote`).
   - **Lock 4:** Deterministic Python Quote Verifier (`backend/services/quote_verifier.py`) checking extracted PyMuPDF page text and labeling pure image-scanned PDFs honestly as `scanned_visual` (`Visual Extraction`).
2. **Appendix-Preserving PDF Gate & SSRF-Hardened URL Importer**
   - Fast `<5ms` academic structure validation (`backend/services/pdf_service.py`).
   - Strips standalone `References` / `Bibliography` pages while preserving post-reference `Appendix` / `Supplementary Material` sections.
   - Imports open-access academic PDFs and arXiv IDs (`backend/services/url_import_service.py`) over an HTTPS domain allowlist with DNS private-IP SSRF blocking.
3. **Multi-Tenant Authentication, RBAC & Privacy**
   - Argon2id password hashing, 15-minute JWT access tokens, rotating `HttpOnly` refresh cookies (`re_refresh_token`), email verification, password reset, optional Google OAuth, admin telemetry console (`/api/admin/*`), 30-day PDF binary retention cleanup, and DPDP/GDPR account erasure (`DELETE /api/users/me`).
4. **Server-Authoritative Razorpay Billing & Failure Refund Protection**
   - `1` complimentary Quick Review (`2–3` papers, `8` columns) unlocked after email verification.
   - Paid Full Review (`2–20` papers, `20` columns, `2` free Re-Synthesize runs, `2` Devil's Advocate stress-tests): `₹19` Single Credit, `₹99` 5-Pack, and `₹299/mo` Pro Researcher Monthly (`15` Full + unlimited Quick reviews).
   - Constant-time HMAC-SHA256 payment & webhook verification, replay deduplication (`webhook_events`), and automatic credit restoration if upstream AI processing fails.
5. **4 Publication-Grade Thesis Exports**
   - **Excel (`.xlsx`)**, **Word (`.docx`)**, **Markdown (`.md`)**, and **Annotated BibTeX (`.bib`)**.

---

## Quick Start (Local Development)

```powershell
# 1. Copy environment template and set your GEMINI_API_KEY
Copy-Item .env.example .env

# 2. Install Python backend dependencies and run database migrations
python -m pip install -r backend/requirements.txt
python -m alembic upgrade head

# 3. Build compiled Vite + React 18 frontend bundle
npm --prefix frontend install
npm --prefix frontend run build

# 4. Launch FastAPI server (serves both API and compiled SPA on port 8000)
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000` in your browser. In development (`APP_ENV=development`), verification and password-reset emails are written to `data/dev_outbox.jsonl` whenever `SMTP_HOST` is unset.

---

## Running Automated Tests

```powershell
python -m pytest backend/tests -v
```

---

## Documentation Index

- `PROJECT_OVERVIEW.md` — Product vision, target customers, commercial tiers, and workflows
- `SYSTEM_ARCHITECTURE.md` — High-level architecture, component boundaries, and sequence diagrams
- `TECHNICAL_DOCUMENTATION.md` — Backend services, 4-Lock pipeline, storage backends, and SPA structure
- `API_DOCUMENTATION.md` — Complete REST endpoint reference
- `DATABASE_DOCUMENTATION.md` — 9-table relational schema, indexes, and Alembic migrations
- `ENVIRONMENT_SETUP.md` — Required and optional environment variables
- `DEPLOYMENT_GUIDE.md` — Docker Compose, cloud container, PostgreSQL, S3/R2, and Razorpay setup
- `SECURITY_DOCUMENTATION.md` — Auth, IDOR prevention, SSRF protection, CSP, and rate limiting
- `TESTING_REPORT.md` — Verified automated test suite and build results
- `PRODUCTION_READINESS_REPORT.md` — Honest audit of implemented, verified, and live-credential items
- `CHANGELOG.md` — Release history (`v1.1` baseline to `v2.0.0` SaaS transformation)
