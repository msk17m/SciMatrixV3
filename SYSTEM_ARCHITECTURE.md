# System Architecture — SciMatrix SaaS

## 1. High-Level Topology

```mermaid
flowchart TD
    Browser["Vite + React 18 SPA (Compiled Static Assets)"]
    MW["FastAPI Middleware (OWASP Headers, Strict CORS, Request-ID, Rate Limiter)"]
    AuthR["Auth & Users Routers (/api/auth, /api/users)"]
    BillR["Billing Router (/api/billing + Razorpay Webhooks)"]
    SessR["Session & Analysis Routers (/api/sessions)"]
    ExpR["Export & Admin Routers (/api/sessions/*/export, /api/admin)"]

    DB[("PostgreSQL 16 (Prod) / SQLite WAL (Dev)")]
    Store[("StorageBackend: AWS S3 / R2 SigV4 or Local Vault")]
    Gemini["Google Gemini API (Server-Side Only)"]
    Razorpay["Razorpay Orders, Subscriptions & HMAC Webhooks"]
    SMTP["Transactional SMTP / Dev Outbox"]

    Browser -->|HTTPS + Bearer JWT + HttpOnly Refresh Cookie| MW
    MW --> AuthR
    MW --> BillR
    MW --> SessR
    MW --> ExpR

    AuthR --> DB
    AuthR --> SMTP
    BillR --> DB
    BillR --> Razorpay
    SessR --> DB
    SessR --> Store
    SessR --> Gemini
    ExpR --> DB
    ExpR --> Store
```

## 2. Architectural Layers

### 2.1 Presentation Layer (`frontend/`)
- Compiled **Vite 5 + React 18 SPA** (`frontend/dist`) served directly by FastAPI in single-container deployments or via CDN.
- Zero runtime Babel compilation (`@babel/standalone` removed).
- In-memory JWT storage (`frontend/src/api.js`) paired with single-flight silent token rotation (`POST /api/auth/refresh`) using an `HttpOnly`, `SameSite=Lax` cookie scoped to `/api/auth`.
- Authenticated `Blob` file downloads for `.xlsx`, `.docx`, `.md`, and `.bib` exports.

### 2.2 API & Security Boundary (`backend/main.py`, `backend/middleware.py`, `backend/security.py`)
- Attaches `Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`, `Strict-Transport-Security` (when HTTPS/production), and `X-Request-Id`.
- Thread-safe `SlidingWindowRateLimiter` protecting registration, login, verification, password reset, uploads, URL imports, analysis, billing, and exports.
- Global exception handlers ensure internal stack traces and secrets are never leaked in `500` responses.

### 2.3 Domain Services (`backend/services/`)
- `pdf_service.py`: Bounded 64 KB chunked upload reader (`50 MB` limit), `<5ms` academic structure gate, and PyMuPDF `doc.select()` reference slicer that preserves post-reference `Appendix` / `Supplementary` pages.
- `url_import_service.py`: Open-access HTTPS repository allowlist (`arxiv.org`, `biorxiv.org`, `medrxiv.org`, `openreview.net`, `aclanthology.org`, `ncbi.nlm.nih.gov`, etc.) with DNS resolution inspection blocking loopback, link-local, RFC1918, and cloud metadata IPs across redirects.
- `gemini_service.py`: `BaseAIProvider` interface + `GeminiAIProvider` implementation using `gemini-3.5-flash-lite` (Stage 1 extraction) and `gemini-3.5-flash` (Stages 2–3 synthesis, hypothesis, and stress-test), bounded exponential backoff retries, XML prompt-injection delimiters, and per-call token/cost telemetry (`ai_usage_logs`).
- `quote_verifier.py`: Deterministic Lock 4 substring & token-overlap verifier distinguishing `verified`, `unverified`, and `scanned_visual`.
- `billing_service.py`: Server-priced Razorpay Orders & Subscriptions, constant-time `hmac.compare_digest` signature verification, `webhook_events` replay deduplication, atomic entitlement reservation, and automatic refund on AI failure or server restart recovery.
- `storage_service.py`: Pluggable `LocalStorageBackend` (path-traversal hardened) and `S3StorageBackend` (AWS SigV4 over `httpx` compatible with AWS S3 and Cloudflare R2), plus scheduled 30-day expired PDF binary cleanup.
- `export_service.py`: Generates `.xlsx`, `.md`, `.bib`, and `.docx` reports from the canonical 20-column schema.

### 2.4 Persistence Layer (`backend/database.py`, `backend/models.py`, `backend/alembic/`)
- 9 normalized relational tables managed via reversible Alembic migrations.
- Connection pooling (`pool_pre_ping=True`) on PostgreSQL; `PRAGMA journal_mode=WAL` and `PRAGMA foreign_keys=ON` enforced on SQLite.

## 3. Analysis & Billing Sequence

```mermaid
sequenceDiagram
    participant U as Researcher (SPA)
    participant API as FastAPI Server
    participant DB as Database
    participant S3 as StorageBackend
    participant AI as Gemini API

    U->>API: POST /api/sessions/{id}/analyze (Bearer JWT)
    API->>DB: Verify session ownership & reserve entitlement (credit / pro quota / free trial)
    API-->>U: 200 (status="processing", progress=4%)
    loop Parallel per Paper (Semaphore=3)
        API->>DB: Check same-user SHA-256 matrix cache
        alt Cache Miss
            API->>S3: Read trimmed PDF
            API->>AI: Extract 20-col PaperMatrix (temp=0.0)
            API->>API: Run Lock 4 Quote Verifier
            API->>DB: Persist matrix_json + AIUsageLog
        end
    end
    API->>AI: Cross-Synthesize Clusters, Conflicts & Gaps
    API->>AI: Formulate Hypothesis & Stress-Test
    alt Pipeline Succeeds (>= 2 valid papers)
        API->>DB: Save synthesis/hypothesis, status="done" or "partial"
    else Upstream AI Failure
        API->>DB: Refund entitlement atomically, status="error"
    end
    U->>API: GET /api/sessions/{id}/status -> GET /api/sessions/{id}
```

