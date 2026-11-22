# Technical Documentation — SciMatrix SaaS

## 1. Repository Structure

```text
research-engine-main/
├── .env.example                     # Complete environment variable template
├── .github/workflows/ci.yml         # Automated Alembic + Pytest + Vite build CI
├── Dockerfile                       # Multi-stage Node 22 + Python 3.12 non-root container
├── docker-compose.yml               # Production App + PostgreSQL 16 stack
├── alembic.ini                      # Alembic migration configuration
├── backend/
│   ├── main.py                      # FastAPI lifespan, routers, health/schema, SPA static mount
│   ├── config.py                    # Validated env config & server-authoritative pricing catalog
│   ├── database.py                  # SQLAlchemy engine factory (Postgres pool / SQLite WAL+FK)
│   ├── logging_config.py            # JSON structured production logger / dev console logger
│   ├── middleware.py                # OWASP security headers & request-ID access logging
│   ├── models.py                    # 9 ORM models + canonical 20-column Pydantic schemas
│   ├── security.py                  # Argon2id, PyJWT, opaque token hashing, RBAC, rate limiter
│   ├── alembic/                     # Migration environment & versioned schema scripts
│   ├── routers/
│   │   ├── auth.py                  # Register, verify-email, login, google, refresh, reset
│   │   ├── users.py                 # Profile update, password rotation, GDPR account erasure
│   │   ├── billing.py               # Plans, orders, HMAC verify, subscriptions, webhooks, invoices
│   │   ├── session.py               # Session CRUD, PDF upload, SSRF URL import, paper delete
│   │   ├── analysis.py              # 3-stage pipeline, resynthesize, stress-test, status, recovery
│   │   ├── export.py                # Authenticated .xlsx, .md, .bib, .docx downloads
│   │   └── admin.py                 # Telemetry overview, audited credit grants, retention purge
│   ├── services/
│   │   ├── pdf_service.py           # Academic gate & appendix-preserving reference slicer
│   │   ├── url_import_service.py    # SSRF-guarded open-access academic URL / arXiv fetcher
│   │   ├── quote_verifier.py        # Lock 4 substring & scanned-PDF classification
│   │   ├── gemini_service.py        # BaseAIProvider + GeminiAIProvider (zero fake fallbacks)
│   │   ├── billing_service.py       # Razorpay REST integration, HMAC checks & failure refunds
│   │   ├── storage_service.py       # LocalStorageBackend + S3StorageBackend (AWS SigV4)
│   │   ├── export_service.py        # Excel, Markdown, BibTeX, and Word report generators
│   │   └── email_service.py         # Transactional SMTP + local dev_outbox.jsonl fallback
│   └── tests/                       # Isolated automated unit, security, billing & E2E tests
└── frontend/
    ├── index.html                   # Clean Vite HTML5 shell
    ├── vite.config.js               # Vite build & local /api proxy config
    └── src/
        ├── main.jsx                 # React 18 root mount
        ├── App.jsx                  # Multi-view controller, silent auth refresh, polling loop
        ├── api.js                   # Authenticated fetch client & Blob file downloader
        ├── index.css                # Minimalist light design system
        └── components/              # Landing, Auth, Setup, Matrix, Synthesis, Hypothesis, Billing, History, Account, Admin, Legal, ChaiRunner
```

## 2. Canonical 20-Column Matrix Schema (`CANONICAL_MATRIX_COLUMNS`)

Defined once in `backend/models.py` and served via `GET /api/schema` so the backend validator, Excel/Word/Markdown/BibTeX exporters, and React SPA never drift:

1. `paper_title` (*Quick*) — Official manuscript title (+ `authors`, `venue`, `doi` bibliographic fields)
2. `publication_year` (*Quick*) — 4-digit publication year
3. `study_type` — Empirical, Theoretical, Benchmark, Case Study, Survey, or Meta-Analysis
4. `research_question` (*Grounded*, *Quick*) — Core research question + page & verbatim quote
5. `core_method_or_approach` (*Grounded*, *Quick*) — Primary methodology + page & verbatim quote
6. `theoretical_framework` — Underlying mathematical, biological, or conceptual theory
7. `visual_architecture_summary` — Multimodal extraction of pipeline/system diagrams
8. `dataset_or_domain` (*Quick*) — Datasets, cohorts, and sample sizes (`N`)
9. `evaluation_metrics` — Quantitative metrics reported
10. `baselines_compared` — Prior SOTA models or experimental controls
11. `key_results_or_findings` (*Grounded*, *Quick*) — Main quantitative outcomes + page & verbatim quote
12. `key_graph_trends` — Multimodal trends read from plots, dose-response, or ablation curves
13. `main_claimed_contribution` (*Grounded*) — Primary novel contribution + page & verbatim quote
14. `key_assumptions` — Boundary conditions required for findings to hold
15. `negative_results_or_failures` — Reported failure modes, toxicities, or ablations
16. `stated_limitations` (*Grounded*, *Quick*) — Author-acknowledged limitations + page & verbatim quote
17. `methodological_rigor_score` — Risk-of-bias rating (`Low` / `Medium` / `High`) and rationale
18. `author_future_work` — Open directions recommended by the authors
19. `artifact_urls` — Explicitly printed code/data/trial repository URLs
20. `relation_to_topic` (*Quick*) — Grounded relevance to the user's proposed research topic

## 3. Appendix-Preserving PDF Trimmer (`pdf_service.py`)

Many peer-reviewed papers place supplementary proofs and ablation tables *after* the `References` section. `process_and_trim_pdf_bytes()` scans top lines of pages in the second half of the manuscript for:
- `REF_HEADER_RE`: standalone `References`, `Bibliography`, `Works Cited`, `Literature Cited`
- `APPENDIX_HEADER_RE`: subsequent `Appendix`, `Appendices`, `Supplementary Material`, `Supplementary Information`

If an appendix follows the bibliography, PyMuPDF keeps `range(0, ref_start_idx) + range(appendix_start_idx, total_pages)` and re-indexes `page_texts` 1-for-1 against the sliced PDF so Lock 4 page numbers remain exact.

## 4. Crash Recovery & Retention Worker

- On FastAPI startup (`lifespan` in `backend/main.py`), `recover_interrupted_sessions()` locates any sessions left in `status == "processing"` from an interrupted process, restores their reserved credit/trial/quota via `refund_session_entitlement()`, and sets a clear resumption message.
- `_periodic_retention_loop()` runs every 6 hours to delete raw PDF binaries whose `pdf_expires_at` (`30` days by default) has elapsed while preserving `papers.matrix_json` and session synthesis/hypothesis JSON for permanent user access.

