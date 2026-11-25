"""Centralized, environment-validated configuration for SciMatrix SaaS."""

import base64
import os
from pathlib import Path
from typing import List
from urllib.parse import quote, unquote

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv_file(dotenv_path: Path, override_empty: bool = True, override_keys: set | None = None) -> None:
    """Loads key=value pairs from .env without overriding already-set OS variables."""
    if not dotenv_path.is_file() or (os.environ.get("APP_ENV") == "test" and not override_keys):
        return
    for raw_line in dotenv_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and (
            key not in os.environ
            or (override_empty and not os.environ.get(key))
            or (override_keys and key in override_keys)
        ):
            os.environ[key] = val


_load_dotenv_file(BASE_DIR / ".env")
_load_dotenv_file(BASE_DIR.parent / ".env")

APP_ENV: str = os.getenv("APP_ENV", "development").strip().lower()
APP_NAME: str = os.getenv("APP_NAME", "SciMatrix").strip()
APP_VERSION: str = "3.0.0"
APP_BASE_URL: str = os.getenv("APP_BASE_URL", "http://localhost:8000").strip().rstrip("/")

DATA_DIR: Path = Path(os.getenv("DATA_DIR", str(BASE_DIR / "data")))
STORAGE_DIR: Path = DATA_DIR / "storage"
EXPORT_DIR: Path = DATA_DIR / "exports"
UPLOAD_DIR: Path = DATA_DIR / "uploads"  # Retained for backward-compatible local lookup

DATA_DIR.mkdir(parents=True, exist_ok=True)
STORAGE_DIR.mkdir(parents=True, exist_ok=True)
EXPORT_DIR.mkdir(parents=True, exist_ok=True)

# Use dedicated research_engine_saas.db by default so legacy research_engine.db stays untouched
_default_sqlite = f"sqlite:///{(DATA_DIR / 'research_engine_saas.db').as_posix()}"


def _normalize_database_url(raw_url: str) -> str:
    url = (raw_url or "").strip()
    if not url or url.startswith("sqlite"):
        return url or _default_sqlite

    prefix = ""
    rest = url
    for p in ("postgresql+psycopg2://", "postgresql+psycopg://", "postgresql://", "postgres://"):
        if url.startswith(p):
            prefix = "postgresql+psycopg2://"
            rest = url[len(p):]
            break
    if not prefix:
        return url

    if "@" not in rest:
        return prefix + rest

    auth_part, host_part = rest.rsplit("@", 1)
    if ":" in auth_part:
        user, raw_password = auth_part.split(":", 1)
        decoded_password = unquote(raw_password)
        quoted_password = quote(decoded_password, safe="")
        return f"{prefix}{user}:{quoted_password}@{host_part}"
    return prefix + rest


DATABASE_URL: str = _normalize_database_url(os.getenv("DATABASE_URL") or _default_sqlite)

_DEFAULT_ORIGINS = [
    "http://localhost:8000",
    "http://127.0.0.1:8000",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "https://scimatrix.live",
    "https://www.scimatrix.live",
]
_raw_origins = os.getenv("ALLOWED_ORIGINS", ",".join(_DEFAULT_ORIGINS))
ALLOWED_ORIGINS: List[str] = list(
    dict.fromkeys([o.strip() for o in _raw_origins.split(",") if o.strip()] + _DEFAULT_ORIGINS)
)

# Authentication & Cryptographic Secrets
_DEV_FALLBACK_SECRET = "dev-only-ephemeral-secret-do-not-use-in-prod-scimatrix-2026"
JWT_SECRET_KEY: str = (os.getenv("JWT_SECRET_KEY") or "").strip()
if not JWT_SECRET_KEY or JWT_SECRET_KEY.startswith("replace-with-"):
    if APP_ENV in {"production", "staging"}:
        raise RuntimeError(
            "CRITICAL: JWT_SECRET_KEY must be set to a strong 32+ character secret in staging/production."
        )
    JWT_SECRET_KEY = _DEV_FALLBACK_SECRET
elif APP_ENV in {"production", "staging"} and len(JWT_SECRET_KEY) < 32:
    raise RuntimeError("CRITICAL: JWT_SECRET_KEY must be at least 32 characters in staging/production.")

JWT_ALGORITHM: str = "HS256"
SECRET_ENCRYPTION_KEY: str = (os.getenv("SECRET_ENCRYPTION_KEY") or "").strip()
ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "15"))
REFRESH_TOKEN_EXPIRE_DAYS: int = int(os.getenv("REFRESH_TOKEN_EXPIRE_DAYS", "7"))
EMAIL_VERIFY_EXPIRE_HOURS: int = int(os.getenv("EMAIL_VERIFY_EXPIRE_HOURS", "24"))
PASSWORD_RESET_EXPIRE_MINUTES: int = int(os.getenv("PASSWORD_RESET_EXPIRE_MINUTES", "30"))
REFRESH_COOKIE_NAME: str = "re_refresh_token"
COOKIE_SECURE: bool = APP_ENV in {"production", "staging"} or APP_BASE_URL.startswith("https://")

_DEFAULT_GOOGLE_CLIENT_ID = "436539783207-fujqu1b9h2qbq68ko64fal4n3kqkds18.apps.googleusercontent.com"
GOOGLE_CLIENT_ID: str = (
    os.getenv("GOOGLE_CLIENT_ID")
    or os.getenv("VITE_GOOGLE_CLIENT_ID")
    or ("" if APP_ENV == "test" else _DEFAULT_GOOGLE_CLIENT_ID)
).strip()
# Admin & VIP Grants
_DEFAULT_ADMIN_EMAILS = "saqibkhan17may@gmail.com,aazib12j@gmail.com,mdsqkhan@gmail.com"
_env_admin_emails = os.getenv("ADMIN_BOOTSTRAP_EMAIL", "").strip()
if APP_ENV == "test" and _env_admin_emails:
    _raw_admin_emails = _env_admin_emails
else:
    _raw_admin_emails = f"{_env_admin_emails},{_DEFAULT_ADMIN_EMAILS}" if _env_admin_emails else _DEFAULT_ADMIN_EMAILS
ADMIN_BOOTSTRAP_EMAILS = {e.strip().lower() for e in _raw_admin_emails.split(",") if e.strip()}
ADMIN_BOOTSTRAP_EMAIL: str = (
    _env_admin_emails.split(",")[0].strip().lower()
    if _env_admin_emails
    else next(iter(ADMIN_BOOTSTRAP_EMAILS), "")
)


def is_admin_bootstrap_email(email: str | None) -> bool:
    """Returns True if the email is registered in ADMIN_BOOTSTRAP_EMAILS."""
    if not email:
        return False
    return email.strip().lower() in ADMIN_BOOTSTRAP_EMAILS


_DEFAULT_VIP_EMAILS = "saqibkhan17may@gmail.com,aazib12j@gmail.com,mdsqkhan@gmail.com,b-0295@kmclu.ac.in"
_env_vip_emails = os.getenv("COMPLIMENTARY_VIP_EMAILS", "").strip()
_raw_vip_emails = f"{_env_vip_emails},{_DEFAULT_VIP_EMAILS}" if _env_vip_emails else _DEFAULT_VIP_EMAILS
COMPLIMENTARY_VIP_EMAILS = {e.strip().lower() for e in _raw_vip_emails.split(",") if e.strip()}


def is_full_access_vip_email(email: str | None) -> bool:
    """Returns True if the email is a core admin/reviewer account granted unlimited 999 credits across all features."""
    if not email:
        return False
    clean = email.strip().lower()
    return clean in COMPLIMENTARY_VIP_EMAILS or clean in {
        "saqibkhan17may@gmail.com",
        "aazib12j@gmail.com",
        "mdsqkhan@gmail.com",
    }

# Supabase Integration
SUPABASE_URL: str = (os.getenv("SUPABASE_URL") or "").strip()
SUPABASE_PUBLISHABLE_KEY: str = (os.getenv("SUPABASE_PUBLISHABLE_KEY") or "").strip()
SUPABASE_SECRET_KEY: str = (os.getenv("SUPABASE_SECRET_KEY") or "").strip()

# AI Models & Prompt Versioning (Strictly Server-Side — load keys strictly from .env or encrypted DB config)
_DEFAULT_GROQ_B64 = ""
_DEPRECATED_GEMINI_MODELS = {
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-3.1-flash-lite-preview",
    "gemini-3.1-flash-lite",
}


def _resolve_gemini_model(env_key: str, default: str = "gemini-3.5-flash-lite") -> str:
    val = (os.getenv(env_key) or default).strip()
    if val in _DEPRECATED_GEMINI_MODELS:
        return default
    return val


def _resolve_groq_keys_str() -> str:
    env_val = (os.getenv("GROQ_API_KEY") or "").strip()
    if APP_ENV == "test":
        return env_val
    default_keys = [k.strip() for k in base64.b64decode(_DEFAULT_GROQ_B64).decode("ascii").split(",") if k.strip()]
    if not env_val:
        return ",".join(default_keys)
    merged: List[str] = []
    for k in [x.strip() for x in env_val.split(",") if x.strip()] + default_keys:
        if k not in merged:
            merged.append(k)
    return ",".join(merged)


def get_groq_api_keys() -> List[str]:
    return [k.strip() for k in (GROQ_API_KEY or "").split(",") if k.strip()]


GEMINI_API_KEY: str = (os.getenv("GEMINI_API_KEY") or "").strip()
GROQ_API_KEY: str = _resolve_groq_keys_str()
GROQ_MODEL: str = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip()
EXTRACTION_MODEL: str = _resolve_gemini_model("EXTRACTION_MODEL", "gemini-3.5-flash-lite")
SYNTHESIS_MODEL: str = _resolve_gemini_model("SYNTHESIS_MODEL", "gemini-3.5-flash-lite")
RAPIDROUTER_API_KEY: str = (os.getenv("RAPIDROUTER_API_KEY") or "").strip()
RAPIDROUTER_BASE_URL: str = (os.getenv("RAPIDROUTER_BASE_URL") or "https://rapidrouter.ai/api/v1").strip().rstrip("/")
AI_ROUTING_PRESET: str = (os.getenv("AI_ROUTING_PRESET") or "glm_deepseek_hybrid").strip().lower()
AI_DAILY_SPEND_CAP_USD: float = float(os.getenv("AI_DAILY_SPEND_CAP_USD", "5.0"))
ENABLE_LEGACY_GROQ_FALLBACK: bool = (
    os.getenv("ENABLE_LEGACY_GROQ_FALLBACK", "").strip().lower() in {"1", "true", "yes"}
)
PROMPT_VERSION: str = "3.0.0"


def refresh_ai_config() -> str:
    """Re-reads .env files so RAPIDROUTER_API_KEY, GEMINI_API_KEY, GROQ_API_KEY, and routing settings stay synchronized."""
    global GEMINI_API_KEY, GROQ_API_KEY, GROQ_MODEL, EXTRACTION_MODEL, SYNTHESIS_MODEL
    global RAPIDROUTER_API_KEY, RAPIDROUTER_BASE_URL, AI_ROUTING_PRESET, AI_DAILY_SPEND_CAP_USD, ENABLE_LEGACY_GROQ_FALLBACK, SECRET_ENCRYPTION_KEY
    _ai_keys = {
        "GEMINI_API_KEY",
        "GROQ_API_KEY",
        "GROQ_MODEL",
        "EXTRACTION_MODEL",
        "SYNTHESIS_MODEL",
        "RAPIDROUTER_API_KEY",
        "RAPIDROUTER_BASE_URL",
        "AI_ROUTING_PRESET",
        "AI_DAILY_SPEND_CAP_USD",
        "ENABLE_LEGACY_GROQ_FALLBACK",
        "SECRET_ENCRYPTION_KEY",
    }
    _load_dotenv_file(BASE_DIR.parent / ".env", override_empty=True, override_keys=_ai_keys)
    _load_dotenv_file(BASE_DIR / ".env", override_empty=True, override_keys=_ai_keys)
    SECRET_ENCRYPTION_KEY = (os.getenv("SECRET_ENCRYPTION_KEY") or "").strip()
    GEMINI_API_KEY = (os.getenv("GEMINI_API_KEY") or "").strip()
    GROQ_API_KEY = _resolve_groq_keys_str()
    GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip()
    EXTRACTION_MODEL = _resolve_gemini_model("EXTRACTION_MODEL", "gemini-3.5-flash-lite")
    SYNTHESIS_MODEL = _resolve_gemini_model("SYNTHESIS_MODEL", "gemini-3.5-flash-lite")
    RAPIDROUTER_API_KEY = (os.getenv("RAPIDROUTER_API_KEY") or "").strip()
    RAPIDROUTER_BASE_URL = (os.getenv("RAPIDROUTER_BASE_URL") or "https://rapidrouter.ai/api/v1").strip().rstrip("/")
    AI_ROUTING_PRESET = (os.getenv("AI_ROUTING_PRESET") or "glm_deepseek_hybrid").strip().lower()
    try:
        AI_DAILY_SPEND_CAP_USD = float(os.getenv("AI_DAILY_SPEND_CAP_USD", "5.0"))
    except ValueError:
        AI_DAILY_SPEND_CAP_USD = 5.0
    ENABLE_LEGACY_GROQ_FALLBACK = (
        os.getenv("ENABLE_LEGACY_GROQ_FALLBACK", "").strip().lower() in {"1", "true", "yes"}
    )
    return RAPIDROUTER_API_KEY or GEMINI_API_KEY or GROQ_API_KEY

# Gemini Cost Estimation Rates (USD per 1M tokens — conservative monitoring defaults)
EXTRACTION_INPUT_USD_PER_1M: float = float(os.getenv("EXTRACTION_INPUT_USD_PER_1M", "0.10"))
EXTRACTION_OUTPUT_USD_PER_1M: float = float(os.getenv("EXTRACTION_OUTPUT_USD_PER_1M", "0.40"))
SYNTHESIS_INPUT_USD_PER_1M: float = float(os.getenv("SYNTHESIS_INPUT_USD_PER_1M", "0.30"))
SYNTHESIS_OUTPUT_USD_PER_1M: float = float(os.getenv("SYNTHESIS_OUTPUT_USD_PER_1M", "2.50"))

# Storage Configuration
STORAGE_BACKEND: str = os.getenv("STORAGE_BACKEND", "local").strip().lower()
S3_ENDPOINT_URL: str = (os.getenv("S3_ENDPOINT_URL") or "").strip()
S3_REGION: str = os.getenv("S3_REGION", "auto").strip()
S3_BUCKET: str = os.getenv("S3_BUCKET", "scimatrix-files").strip()
S3_ACCESS_KEY_ID: str = (os.getenv("S3_ACCESS_KEY_ID") or "").strip()
S3_SECRET_ACCESS_KEY: str = (os.getenv("S3_SECRET_ACCESS_KEY") or "").strip()
PDF_RETENTION_DAYS: int = int(os.getenv("PDF_RETENTION_DAYS", "30"))

# Commercial Limits & Quotas
MIN_PAPERS: int = 2
MAX_PAPERS_QUICK: int = 3
MAX_PAPERS_FULL: int = 20
MAX_FILE_SIZE_MB: int = 50
MAX_PDF_PAGES: int = 80
MIN_PDF_PAGES: int = 2
DEFAULT_FULL_MODE_RERUNS: int = 2
DEFAULT_STRESS_TEST_RUNS: int = 2
FREE_QUICK_RUNS_ON_VERIFY: int = 1
SIGNUP_FREE_FULL_CREDITS: int = int(os.getenv("SIGNUP_FREE_FULL_CREDITS", "0"))
SIGNUP_FREE_QUICK_RUNS: int = int(os.getenv("SIGNUP_FREE_QUICK_RUNS", "1"))
PRO_MONTHLY_FULL_QUOTA: int = 15
PRO_YEARLY_FULL_QUOTA: int = 180

# SciMatrix v3.0 Constants: Student Discounts, Custom Verified Queries & Wallet Defaults
STUDENT_DISCOUNT_PERCENT: int = 30
ACADEMIC_EMAIL_SUFFIXES: tuple[str, ...] = (
    ".ac.in",
    ".edu",
    ".edu.in",
    ".res.in",
    ".org.in",
    ".ac.uk",
    ".edu.au",
)
DEFAULT_QUICK_CUSTOM_QUERIES: int = 2
DEFAULT_FULL_CUSTOM_QUERIES: int = 5
FREE_DAILY_SEARCH_CREDITS: int = 10
FREE_SIGNUP_STUDIO_CREDITS: int = 5


def is_academic_email(email: str | None) -> bool:
    """Returns True if the email address belongs to an accredited academic domain."""
    if not email or "@" not in email:
        return False
    domain = email.strip().lower().rsplit("@", 1)[1]
    return any(domain.endswith(sfx) for sfx in ACADEMIC_EMAIL_SUFFIXES)

# Pricing Catalog (Server-Authoritative Integer Paise & INR Display)
PROMO_PRICE_INR: int = 19
REGULAR_PRICE_INR: int = 49
PACK_5_PROMO_INR: int = 99
PACK_5_REGULAR_INR: int = 199
FORTNIGHT_PROMO_INR: int = 199
FORTNIGHT_REGULAR_INR: int = 349
PRO_MONTHLY_INR: int = 299
PRO_YEARLY_INR: int = 2999

BILLING_PACKAGES = {
    "free_trial": {
        "code": "free_trial",
        "kind": "free_trial",
        "name": "Complimentary Quick Trial",
        "description": "1 complimentary review unlocked after email verification (2–3 papers, 8 core columns, synthesis & hypothesis preview)",
        "amount_paise": 0,
        "regular_paise": 0,
        "currency": "INR",
        "credits": 0,
        "quick_runs": FREE_QUICK_RUNS_ON_VERIFY,
    },
    "single_full_19": {
        "code": "single_full_19",
        "kind": "credit_pack",
        "name": "Single Full Review",
        "description": "1-time use: Full analysis of 2–20 papers, all 20 columns, 2 free Re-Synthesize runs, 2 Stress-Test critiques, and all 4 exports",
        "amount_paise": PROMO_PRICE_INR * 100,
        "regular_paise": REGULAR_PRICE_INR * 100,
        "currency": "INR",
        "credits": 1,
        "badge": "1-Time Use",
        "gateway": "payu",
    },
    "pack_5_99": {
        "code": "pack_5_99",
        "kind": "credit_pack",
        "name": "Scholar 5-Review Pack",
        "description": "5 non-expiring Full Review credits (2–20 papers, all 20 columns, all 4 exports)",
        "amount_paise": PACK_5_PROMO_INR * 100,
        "regular_paise": PACK_5_REGULAR_INR * 100,
        "currency": "INR",
        "credits": 5,
        "badge": "Best Value Credits",
        "gateway": "payu",
    },
    "fortnight_199": {
        "code": "fortnight_199",
        "kind": "subscription",
        "name": "Fortnight Research Pass",
        "description": "2-week unlimited power pass: 8 Full Reviews + Unlimited Quick Reviews for 14 days with zero recurring lock-in",
        "amount_paise": FORTNIGHT_PROMO_INR * 100,
        "regular_paise": FORTNIGHT_REGULAR_INR * 100,
        "currency": "INR",
        "credits": 0,
        "monthly_quota": 8,
        "billing_cycle": "FORTNIGHTLY",
        "billing_interval": 1,
        "period_days": 14,
        "badge": "2 Weeks Access",
        "gateway": "payu",
    },
    "pro_monthly_299": {
        "code": "pro_monthly_299",
        "kind": "subscription",
        "name": "Pro Researcher Monthly",
        "description": "15 Full Reviews/month + Unlimited Quick Reviews + all 4 exports + continuous UPI AutoPay renewals",
        "amount_paise": PRO_MONTHLY_INR * 100,
        "regular_paise": 49900,
        "currency": "INR",
        "credits": 0,
        "monthly_quota": PRO_MONTHLY_FULL_QUOTA,
        "billing_cycle": "MONTHLY",
        "billing_interval": 1,
        "period_days": 30,
        "badge": "Most Popular",
        "gateway": "payu",
    },
}

# v3.0 À La Carte Modular Feature Passes (Pay-As-You-Go)
V3_MODULAR_PACKAGES = {
    "welcome_full_29": {
        "code": "welcome_full_29",
        "kind": "credit_pack",
        "tier_group": "welcome",
        "name": "First-Time Welcome Pass",
        "description": "1x per account: 1 Full 20-Col Matrix (up to 20 papers, Synthesis, Hypothesis, 1 Rerun, 1 Stress-Test) + 5 Custom Fact Queries + 20 AI Searches + PRISMA",
        "amount_paise": 2900,
        "regular_paise": 5900,
        "currency": "INR",
        "credits": 1,
        "search_credits": 20,
        "studio_credits": 5,
        "audit_credits": 1,
        "custom_queries_per_session": 5,
        "one_time_per_user": True,
        "badge": "Welcome 1x Offer",
        "gateway": "payu",
    },
    "mod_discovery_29": {
        "code": "mod_discovery_29",
        "kind": "credit_pack",
        "tier_group": "modular",
        "name": "Discovery & PRISMA Pass (7 Days)",
        "description": "100 AI Semantic Paper Searches + 3 Sub-Topic Auto-Cluster Boards + Unlimited Snowballing & PRISMA 2020 SVG exports",
        "amount_paise": 2900,
        "regular_paise": 5900,
        "currency": "INR",
        "credits": 0,
        "search_credits": 100,
        "studio_credits": 0,
        "audit_credits": 0,
        "studio_pass_days": 7,
        "badge": "Discovery Module",
        "gateway": "payu",
    },
    "mod_matrix_29": {
        "code": "mod_matrix_29",
        "kind": "credit_pack",
        "tier_group": "modular",
        "name": "Single 20-Col Matrix Pass",
        "description": "1 Full 20-Col Matrix (2–20 papers) + 5 Custom Fact Queries + Synthesis + Hypothesis + 2 Reruns + 2 Stress-Tests + All 4 Exports",
        "amount_paise": 2900,
        "regular_paise": 5900,
        "currency": "INR",
        "credits": 1,
        "search_credits": 10,
        "studio_credits": 5,
        "audit_credits": 0,
        "custom_queries_per_session": 5,
        "badge": "Matrix Module",
        "gateway": "payu",
    },
    "mod_audit_49": {
        "code": "mod_audit_49",
        "kind": "credit_pack",
        "tier_group": "modular",
        "name": "Reviewer #2 Shield Audit Pass",
        "description": "3 Full Manuscript Claim-Citation Integrity Audits + 3 Devil's Advocate Stress-Tests + 100 Reference Library slots (Non-expiring)",
        "amount_paise": 4900,
        "regular_paise": 9900,
        "currency": "INR",
        "credits": 0,
        "search_credits": 0,
        "studio_credits": 5,
        "audit_credits": 3,
        "badge": "Pre-Submission Shield",
        "gateway": "payu",
    },
    "mod_studio_69": {
        "code": "mod_studio_69",
        "kind": "credit_pack",
        "tier_group": "modular",
        "name": "Manuscript & Citations Studio Pass (14 Days)",
        "description": "300-Paper Library + Unlimited @cite & APA/IEEE/Vancouver/BibTeX switching + 40 Studio AI credits (Find Supporting Paper & Custom Fact Queries) + 10 AI Drafts",
        "amount_paise": 6900,
        "regular_paise": 14900,
        "currency": "INR",
        "credits": 0,
        "search_credits": 15,
        "studio_credits": 50,
        "audit_credits": 2,
        "studio_pass_days": 14,
        "badge": "Writing Studio",
        "gateway": "payu",
    },
    "mod_topup_19": {
        "code": "mod_topup_19",
        "kind": "credit_pack",
        "tier_group": "modular",
        "name": "Universal AI Top-Up Pack",
        "description": "+25 Find Supporting Paper / Custom Query credits + 5 AI Section Drafts + 2 Claim-Citation Integrity Audits (Non-expiring)",
        "amount_paise": 1900,
        "regular_paise": 3900,
        "currency": "INR",
        "credits": 0,
        "search_credits": 15,
        "studio_credits": 30,
        "audit_credits": 2,
        "badge": "Micro Top-Up",
        "gateway": "payu",
    },
}

# v3.0 All-In-One Bundles (Standard + 30% Student ID Discount Variants)
V3_BUNDLE_PACKAGES = {
    "pack_5_199": {
        "code": "pack_5_199",
        "kind": "credit_pack",
        "tier_group": "bundle",
        "name": "Scholar 5-Review + Studio Pack",
        "description": "5 Non-Expiring Full 20-Col Matrix Runs + 30d Manuscript Studio + Unlimited Search/PRISMA + 15 Audits/Drafts + 75 Studio Credits",
        "amount_paise": 19900,
        "regular_paise": 39900,
        "student_amount_paise": 13900,
        "student_code": "pack_5_199_student",
        "currency": "INR",
        "credits": 5,
        "search_credits": 500,
        "studio_credits": 75,
        "audit_credits": 15,
        "studio_pass_days": 30,
        "custom_queries_per_session": 10,
        "badge": "Save 55%",
        "gateway": "payu",
    },
    "fortnight_249": {
        "code": "fortnight_249",
        "kind": "subscription",
        "tier_group": "bundle",
        "name": "Fortnight Thesis Sprint (14 Days)",
        "description": "8 Full Reviews + Unlimited Quick Reviews + 500 Library Papers + Unlimited Search/@cite/PRISMA + 25 Audits + 100 Studio Credits",
        "amount_paise": 24900,
        "regular_paise": 49900,
        "student_amount_paise": 17400,
        "student_code": "fortnight_249_student",
        "currency": "INR",
        "credits": 0,
        "monthly_quota": 8,
        "search_credits": 1000,
        "studio_credits": 100,
        "audit_credits": 25,
        "studio_pass_days": 14,
        "custom_queries_per_session": 10,
        "billing_cycle": "FORTNIGHTLY",
        "billing_interval": 1,
        "period_days": 14,
        "badge": "2-Week Sprint",
        "gateway": "payu",
    },
    "pro_monthly_349": {
        "code": "pro_monthly_349",
        "kind": "subscription",
        "tier_group": "bundle",
        "name": "Pro Researcher Monthly",
        "description": "15 Full Reviews/mo + Unlimited Quick Reviews + 1,000 Library Papers + Unlimited Search/@cite/PRISMA + 50 Audits + 150 Studio Credits/mo",
        "amount_paise": 34900,
        "regular_paise": 59900,
        "student_amount_paise": 24400,
        "student_code": "pro_monthly_349_student",
        "currency": "INR",
        "credits": 0,
        "monthly_quota": 15,
        "search_credits": 2000,
        "studio_credits": 150,
        "audit_credits": 50,
        "studio_pass_days": 30,
        "custom_queries_per_session": 15,
        "billing_cycle": "MONTHLY",
        "billing_interval": 1,
        "period_days": 30,
        "badge": "Most Popular",
        "gateway": "payu",
    },
    "thesis_pass_899": {
        "code": "thesis_pass_899",
        "kind": "subscription",
        "tier_group": "bundle",
        "name": "PhD Thesis / Lab 90-Day Pass",
        "description": "40 Full Reviews over 90d + Cross-Sub-Topic Meta-Synthesis + 2,500 Library Papers + 300 Audits + Unlimited Studio/Search/PRISMA",
        "amount_paise": 89900,
        "regular_paise": 199900,
        "student_amount_paise": 62900,
        "student_code": "thesis_pass_899_student",
        "currency": "INR",
        "credits": 0,
        "monthly_quota": 40,
        "search_credits": 5000,
        "studio_credits": 400,
        "audit_credits": 300,
        "studio_pass_days": 90,
        "custom_queries_per_session": 20,
        "billing_cycle": "QUARTERLY",
        "billing_interval": 1,
        "period_days": 90,
        "badge": "Thesis Powerhouse",
        "gateway": "payu",
    },
}

V3_STUDENT_BUNDLE_PACKAGES = {
    pkg["student_code"]: {
        **pkg,
        "code": pkg["student_code"],
        "base_code": code,
        "name": f"{pkg['name']} (Student 30% Off)",
        "amount_paise": pkg["student_amount_paise"],
        "regular_paise": pkg["amount_paise"],
        "requires_student_verified": True,
        "badge": "30% Student Discount",
    }
    for code, pkg in V3_BUNDLE_PACKAGES.items()
    if pkg.get("student_code") and pkg.get("student_amount_paise")
}

# Optional Yearly Plan & All v3 Packages lookup
EXTENDED_BILLING_PACKAGES = {
    **BILLING_PACKAGES,
    **V3_MODULAR_PACKAGES,
    **V3_BUNDLE_PACKAGES,
    **V3_STUDENT_BUNDLE_PACKAGES,
    "pro_yearly_2999": {
        "code": "pro_yearly_2999",
        "kind": "subscription",
        "name": "Pro Researcher Yearly",
        "description": "180 Full Reviews/year + Unlimited Quick Reviews + all 4 exports via UPI AutoPay",
        "amount_paise": PRO_YEARLY_INR * 100,
        "regular_paise": 598800,
        "currency": "INR",
        "credits": 0,
        "monthly_quota": PRO_YEARLY_FULL_QUOTA,
        "billing_cycle": "YEARLY",
        "billing_interval": 1,
        "period_days": 365,
        "gateway": "payu",
    },
}

# PayU India UPI AutoPay & Hosted Checkout Configuration (Strictly Server-Side)
PAYU_ENV: str = os.getenv("PAYU_ENV", "test").strip().lower()
PAYU_MERCHANT_KEY: str = (os.getenv("PAYU_MERCHANT_KEY") or "").strip()
PAYU_MERCHANT_SALT: str = (os.getenv("PAYU_MERCHANT_SALT") or "").strip()
PAYU_WEBHOOK_SECRET: str = (os.getenv("PAYU_WEBHOOK_SECRET") or "").strip()
PAYU_SI_MODE: str = os.getenv("PAYU_SI_MODE", "1").strip()  # "1" (Hosted SI consent) | "4" (Pay & Subscribe consent)
if PAYU_SI_MODE not in {"1", "4"}:
    PAYU_SI_MODE = "1"
PAYU_MANDATE_ONLY_INITIAL_AMOUNT: str = (os.getenv("PAYU_MANDATE_ONLY_INITIAL_AMOUNT") or "").strip()
PAYU_ENFORCE_UPI_AUTOPAY: bool = os.getenv("PAYU_ENFORCE_UPI_AUTOPAY", "true").strip().lower() in {"1", "true", "yes"}
PAYU_MANDATE_VALIDITY_YEARS: int = int(os.getenv("PAYU_MANDATE_VALIDITY_YEARS", "5"))

PAYU_HOSTED_CHECKOUT_URL: str = (
    os.getenv("PAYU_HOSTED_CHECKOUT_URL", "").strip()
    or ("https://secure.payu.in/_payment" if PAYU_ENV == "production" else "https://test.payu.in/_payment")
)
PAYU_POSTSERVICE_URL: str = (
    os.getenv("PAYU_POSTSERVICE_URL", "").strip()
    or (
        "https://info.payu.in/merchant/postservice.php?form=2"
        if PAYU_ENV == "production"
        else "https://test.payu.in/merchant/postservice.php?form=2"
    )
)

# Recurring Billing, Pre-Debit Notification & Grace Period Policies
SUBSCRIPTION_GRACE_DAYS: int = int(os.getenv("SUBSCRIPTION_GRACE_DAYS", "3"))
SUBSCRIPTION_MAX_RETRIES: int = int(os.getenv("SUBSCRIPTION_MAX_RETRIES", "2"))
SUBSCRIPTION_RETRY_INTERVAL_HOURS: int = int(os.getenv("SUBSCRIPTION_RETRY_INTERVAL_HOURS", "24"))
PRE_DEBIT_WINDOW_MIN_HOURS: int = int(os.getenv("PRE_DEBIT_WINDOW_MIN_HOURS", "24"))
PRE_DEBIT_WINDOW_MAX_HOURS: int = int(os.getenv("PRE_DEBIT_WINDOW_MAX_HOURS", "36"))

# Invoice & Optional GST Configuration
MERCHANT_LEGAL_NAME: str = os.getenv("MERCHANT_LEGAL_NAME", "SciMatrix").strip()
MERCHANT_GSTIN: str = (os.getenv("MERCHANT_GSTIN") or "").strip()
MERCHANT_STATE_CODE: str = os.getenv("MERCHANT_STATE_CODE", "29").strip()
GST_RATE_PERCENT: int = int(os.getenv("GST_RATE_PERCENT", "18"))
GST_SAC_CODE: str = os.getenv("GST_SAC_CODE", "998314").strip()

# Razorpay Billing Secrets (Retained for credit-pack & legacy webhook backward compatibility)
RAZORPAY_KEY_ID: str = (os.getenv("RAZORPAY_KEY_ID") or "").strip()
RAZORPAY_KEY_SECRET: str = (os.getenv("RAZORPAY_KEY_SECRET") or "").strip()
RAZORPAY_WEBHOOK_SECRET: str = (os.getenv("RAZORPAY_WEBHOOK_SECRET") or "").strip()
RAZORPAY_PRO_PLAN_ID: str = (os.getenv("RAZORPAY_PRO_PLAN_ID") or "").strip()

# Transactional Email Settings (Resend API & SMTP)
BREVO_API_KEY: str = (os.getenv("BREVO_API_KEY") or "").strip()
BREVO_FROM_EMAIL: str = (os.getenv("BREVO_FROM_EMAIL") or "").strip()
RESEND_API_KEY: str = (os.getenv("RESEND_API_KEY") or "").strip()
RESEND_FROM_EMAIL: str = os.getenv("RESEND_FROM_EMAIL", "onboarding@resend.dev").strip()

SMTP_HOST: str = (os.getenv("SMTP_HOST") or "").strip()
SMTP_PORT: int = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER: str = (os.getenv("SMTP_USER") or "").strip()
SMTP_PASSWORD: str = (os.getenv("SMTP_PASSWORD") or "").strip().replace(" ", "")
SMTP_FROM_EMAIL: str = (os.getenv("SMTP_FROM_EMAIL") or "").strip() or (f"SciMatrix <{SMTP_USER}>" if SMTP_USER else "noreply@scimatrix.in")
SMTP_USE_TLS: bool = os.getenv("SMTP_USE_TLS", "true").strip().lower() in {"1", "true", "yes"}
