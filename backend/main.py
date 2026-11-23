"""FastAPI main application entrypoint for SciMatrix SaaS."""

import asyncio
from contextlib import asynccontextmanager
import logging
from pathlib import Path
import sys

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from backend import config
from backend.database import SessionLocal, init_db
from backend.logging_config import configure_logging
from backend.middleware import SecurityAndObservabilityMiddleware
from backend.models import CANONICAL_MATRIX_COLUMNS, QUICK_MODE_ALLOWED_FIELDS
from backend.routers import (
    admin,
    analysis,
    auth,
    billing,
    export,
    library,
    manuscripts,
    projects,
    search,
    session,
    users,
)
from backend.services.billing_service import is_billing_configured
from backend.services.gemini_service import get_ai_provider
from backend.services.payu_service import is_payu_configured
from backend.services.storage_service import purge_expired_session_pdfs
from backend.services.subscription_service import run_recurring_billing_cycle

logger = configure_logging(config.APP_ENV)
FRONTEND_DIST_DIR = config.BASE_DIR / "frontend" / "dist"


async def _periodic_retention_loop() -> None:
    """Runs PDF binary retention cleanup every 6 hours while preserving extracted matrices."""
    while True:
        try:
            await asyncio.sleep(6 * 3600)
            db = SessionLocal()
            try:
                purge_expired_session_pdfs(db)
            finally:
                db.close()
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.error("Retention loop error: %s", exc)


async def _periodic_recurring_billing_loop() -> None:
    """Runs PayU UPI AutoPay 24-36h pre-debit notifications, due renewals, and pending reconciliation every 15 minutes."""
    while True:
        try:
            await asyncio.sleep(15 * 60)
            db = SessionLocal()
            try:
                await run_recurring_billing_cycle(db)
            finally:
                db.close()
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.error("Recurring billing loop error: %s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):  # noqa: ARG001
    """Initializes database schema, recovers stranded jobs, and launches retention and recurring billing workers."""
    init_db()
    analysis.recover_interrupted_sessions()
    db = SessionLocal()
    try:
        purge_expired_session_pdfs(db)
    finally:
        db.close()

    retention_task = None
    billing_task = None
    if config.APP_ENV != "test":
        retention_task = asyncio.create_task(_periodic_retention_loop())
        billing_task = asyncio.create_task(_periodic_recurring_billing_loop())
    try:
        yield
    finally:
        if retention_task:
            retention_task.cancel()
        if billing_task:
            billing_task.cancel()


app = FastAPI(
    title=config.APP_NAME,
    description=(
        "Production SaaS for Zero-Hallucination Literature Review Matrices (20 Distinct Columns), "
        "Cross-Synthesis, Hypothesis Formulation & Devil's Advocate Peer Stress-Testing."
    ),
    version=config.APP_VERSION,
    lifespan=lifespan,
    docs_url="/api/docs" if config.APP_ENV != "production" else None,
    redoc_url=None,
)

app.add_middleware(GZipMiddleware, minimum_size=500)
app.add_middleware(SecurityAndObservabilityMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.ALLOWED_ORIGINS,
    allow_origin_regex=r"^https://(.*\.vercel\.app|(?:www\.)?scimatrix\.live)$",
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Request-Id"],
)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    """Prevents leaking stack traces or internal secrets on unexpected 500 errors."""
    logging.getLogger("scimatrix.errors").exception(
        "Unhandled error on %s %s: %s", request.method, request.url.path, exc
    )
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": "An internal server error occurred."},
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):  # noqa: ARG001
    first_err = exc.errors()[0] if exc.errors() else {}
    loc = " -> ".join(str(p) for p in first_err.get("loc", []) if p != "body")
    msg = first_err.get("msg", "Invalid request payload.")
    detail = f"{loc}: {msg}" if loc else msg
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={"detail": detail},
    )


app.include_router(auth.router)
app.include_router(users.router)
app.include_router(billing.router)
app.include_router(session.router)
app.include_router(analysis.router)
app.include_router(export.router)
app.include_router(search.router)
app.include_router(projects.router)
app.include_router(library.router)
app.include_router(manuscripts.router)
app.include_router(admin.router)


@app.get("/api/health")
def health_check():
    """Production liveness, database connectivity, and integration readiness probe."""
    db_ok = False
    db = SessionLocal()
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False
    finally:
        db.close()

    return {
        "status": "ok" if db_ok else "degraded",
        "version": config.APP_VERSION,
        "environment": config.APP_ENV,
        "database_connected": db_ok,
        "ai_configured": get_ai_provider().is_configured(),
        "billing_configured": is_billing_configured(),
        "payu_autopay_configured": is_payu_configured(),
        "google_oauth_configured": bool(config.GOOGLE_CLIENT_ID),
        "models": {
            "stage1_extraction": config.EXTRACTION_MODEL,
            "stage2_3_synthesis_hypothesis": config.SYNTHESIS_MODEL,
        },
        "zero_hallucination_locks": [
            "Lock 1: Deterministic Decoding (temperature=0.0)",
            "Lock 2: Nullable 20-Column + Citation Pydantic JSON Schema",
            "Lock 3: Click-to-Verify Evidence Tuple (value, source_page, verbatim_quote)",
            "Lock 4: Python Deterministic Quote Verifier (Honest Scanned-PDF Labeling)",
        ],
        "pricing_inr": {
            "quick_mode": 0,
            "full_mode_promo": config.PROMO_PRICE_INR,
            "full_mode_regular": config.REGULAR_PRICE_INR,
            "pack_5_promo": config.PACK_5_PROMO_INR,
            "pro_monthly": config.PRO_MONTHLY_INR,
            "pro_yearly": config.PRO_YEARLY_INR,
        },
    }


@app.get("/api/config/public")
def get_public_platform_config():
    """Returns live dynamic pricing, feature flags, and quota limits for Landing & Workspace."""
    from backend.services.platform_config_service import get_effective_catalog

    db = SessionLocal()
    try:
        return get_effective_catalog(db=db, include_disabled=False)
    finally:
        db.close()


@app.get("/api/schema")
def get_matrix_schema():
    """Single canonical 20-column + bibliographic schema shared across backend, exports, and SPA."""
    return {
        "columns": CANONICAL_MATRIX_COLUMNS,
        "quick_mode_keys": sorted(QUICK_MODE_ALLOWED_FIELDS),
        "bibliographic_fields": ["authors", "venue", "doi"],
        "limits": {
            "min_papers": config.MIN_PAPERS,
            "max_papers_quick": config.MAX_PAPERS_QUICK,
            "max_papers_full": config.MAX_PAPERS_FULL,
            "max_file_size_mb": config.MAX_FILE_SIZE_MB,
            "max_pdf_pages": config.MAX_PDF_PAGES,
            "pdf_retention_days": config.PDF_RETENTION_DAYS,
        },
    }


if (FRONTEND_DIST_DIR / "assets").exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST_DIR / "assets")), name="assets")


@app.get("/{full_path:path}", include_in_schema=False)
def serve_spa(full_path: str, request: Request):
    """Serves compiled Vite SPA assets or redirects to standalone frontend host (e.g. Vercel)."""
    if full_path.startswith("api/"):
        return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content={"detail": "API endpoint not found."})

    if FRONTEND_DIST_DIR.exists():
        candidate = (FRONTEND_DIST_DIR / full_path).resolve()
        if full_path and candidate.is_relative_to(FRONTEND_DIST_DIR.resolve()) and candidate.is_file():
            return FileResponse(str(candidate))
        index_file = FRONTEND_DIST_DIR / "index.html"
        if index_file.is_file():
            return FileResponse(str(index_file))

    if config.APP_BASE_URL and not config.APP_BASE_URL.startswith("http://localhost"):
        clean_target = f"{config.APP_BASE_URL.rstrip('/')}/{full_path.lstrip('/')}"
        query_str = str(request.query_params)
        if query_str:
            clean_target = f"{clean_target}?{query_str}"
        return RedirectResponse(url=clean_target, status_code=status.HTTP_302_FOUND)

    return {"message": f"{config.APP_NAME} API v{config.APP_VERSION} is running."}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("backend.main:app", host="127.0.0.1", port=8000, reload=True)

