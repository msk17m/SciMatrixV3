"""Dynamic Server-Authoritative Platform Pricing, Package Entitlements, Feature Flags & Quota Configuration."""

import base64
from copy import deepcopy
import hashlib
import json
import logging
import threading
from typing import Any, Dict, Optional

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy.orm import Session

from backend import config
from backend.database import SessionLocal
from backend.models import PlatformConfigModel

logger = logging.getLogger("scimatrix.config")

_CACHE_LOCK = threading.Lock()
_CONFIG_CACHE: Optional[Dict[str, Any]] = None

DEFAULT_FEATURE_FLAGS: Dict[str, bool] = {
    "visual_figures_tables_enabled": True,
    "multisection_intake_enabled": True,
    "batch_matrix_queue_enabled": True,
    "semantic_search_enabled": True,
    "custom_fact_columns_enabled": True,
    "manuscript_studio_enabled": True,
    "paper_orchestra_enabled": True,
    "reviewer_audit_enabled": True,
    "student_discount_enabled": True,
    "abstract_fallback_default": False,
    "legacy_v1_packs_enabled": False,
    "maintenance_mode": False,
}

DEFAULT_QUOTA_LIMITS: Dict[str, int] = {
    "max_papers_quick": config.MAX_PAPERS_QUICK,
    "max_papers_full": config.MAX_PAPERS_FULL,
    "max_sections_per_project": 12,
    "free_ai_allocations_per_project": 1,
    "reallocation_studio_credit_cost": 1,
    "orchestra_plan_studio_credits": 2,
    "orchestra_draft_studio_credits": 3,
    "orchestra_full_studio_credits": 5,
    "default_full_custom_queries": config.DEFAULT_FULL_CUSTOM_QUERIES,
    "default_quick_custom_queries": config.DEFAULT_QUICK_CUSTOM_QUERIES,
    "free_daily_search_credits": config.FREE_DAILY_SEARCH_CREDITS,
    "student_discount_percent": config.STUDENT_DISCOUNT_PERCENT,
    "pdf_retention_days": config.PDF_RETENTION_DAYS,
}

_CONFIG_KEY_PRICING = "pricing_overrides"
_CONFIG_KEY_FEATURES = "feature_flags"
_CONFIG_KEY_QUOTAS = "quota_limits"
_CONFIG_KEY_BANNER = "announcement_banner"
_CONFIG_KEY_SITE_PROFILE = "site_profile"
_CONFIG_KEY_AI_ROUTER = "ai_router_config"

DEFAULT_SITE_PROFILE: Dict[str, str] = {
    "contact_email": "mdsqkhan@gmail.com",
    "about_headline": "Zero-Hallucination Academic Research Studio",
    "about_summary": (
        "SciMatrix turns research PDFs, DOIs, and literature links into structured, page-quoted "
        "comparison matrices, multi-section thesis projects, and verifiable Word (.docx) manuscripts — "
        "built to be clear for both seasoned researchers and first-time readers."
    ),
    "contact_note": (
        "Questions, feedback, institutional plans, or bug reports — reach out directly by email."
    ),
}

VALID_AI_PRESETS = ("economy", "balanced", "glm_deepseek_hybrid", "premium")

_LEGACY_VISIBLE_CODES = {
    "free_trial",
    "single_full_19",
    "pack_5_99",
    "fortnight_199",
    "pro_monthly_299",
    "pro_yearly_2999",
}

_EDITABLE_INT_FIELDS = (
    "credits",
    "monthly_quota",
    "search_credits",
    "studio_credits",
    "audit_credits",
    "studio_pass_days",
    "custom_queries_per_session",
    "period_days",
    "quick_runs",
)


def invalidate_platform_config_cache() -> None:
    global _CONFIG_CACHE
    with _CACHE_LOCK:
        _CONFIG_CACHE = None


def _safe_json_loads(raw: Optional[str], default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return default


def _load_raw_overrides(db: Session) -> Dict[str, Any]:
    rows = db.query(PlatformConfigModel).all()
    mapped = {r.key: r.value_json for r in rows}
    return {
        "pricing_overrides": _safe_json_loads(mapped.get(_CONFIG_KEY_PRICING), {}) or {},
        "feature_flags": _safe_json_loads(mapped.get(_CONFIG_KEY_FEATURES), {}) or {},
        "quota_limits": _safe_json_loads(mapped.get(_CONFIG_KEY_QUOTAS), {}) or {},
        "announcement_banner": str(_safe_json_loads(mapped.get(_CONFIG_KEY_BANNER), "") or ""),
        "site_profile": _safe_json_loads(mapped.get(_CONFIG_KEY_SITE_PROFILE), {}) or {},
    }


def _upsert_config_row(db: Session, key: str, value: Any, updated_by: Optional[str]) -> None:
    row = db.query(PlatformConfigModel).filter(PlatformConfigModel.key == key).first()
    val_str = json.dumps(value, ensure_ascii=False)
    if row:
        row.value_json = val_str
        row.updated_by = updated_by
    else:
        db.add(PlatformConfigModel(key=key, value_json=val_str, updated_by=updated_by))


def get_platform_settings(db: Optional[Session] = None) -> Dict[str, Any]:
    """Returns merged feature_flags, quota_limits, pricing_overrides, and announcement_banner."""
    global _CONFIG_CACHE
    use_cache = config.APP_ENV != "test"
    if use_cache:
        with _CACHE_LOCK:
            if _CONFIG_CACHE is not None:
                return deepcopy(_CONFIG_CACHE)

    own_db = False
    if db is None:
        db = SessionLocal()
        own_db = True

    try:
        raw = _load_raw_overrides(db)
    except Exception as exc:
        logger.debug("Falling back to default platform settings: %s", exc)
        raw = {
            "pricing_overrides": {},
            "feature_flags": {},
            "quota_limits": {},
            "announcement_banner": "",
            "site_profile": {},
        }
    finally:
        if own_db:
            db.close()

    flags = dict(DEFAULT_FEATURE_FLAGS)
    for k, v in (raw.get("feature_flags") or {}).items():
        if k in flags:
            flags[k] = bool(v)

    quotas = dict(DEFAULT_QUOTA_LIMITS)
    for k, v in (raw.get("quota_limits") or {}).items():
        if k in quotas and v is not None:
            try:
                quotas[k] = int(v)
            except (TypeError, ValueError):
                pass

    site_profile = dict(DEFAULT_SITE_PROFILE)
    for k, v in (raw.get("site_profile") or {}).items():
        if k in site_profile and isinstance(v, str) and v.strip():
            site_profile[k] = v.strip()

    merged = {
        "pricing_overrides": raw.get("pricing_overrides") or {},
        "feature_flags": flags,
        "quota_limits": quotas,
        "announcement_banner": str(raw.get("announcement_banner") or "").strip(),
        "site_profile": site_profile,
    }

    if use_cache:
        with _CACHE_LOCK:
            _CONFIG_CACHE = deepcopy(merged)

    return merged


def is_feature_enabled(flag_name: str, db: Optional[Session] = None) -> bool:
    settings = get_platform_settings(db)
    return bool(settings["feature_flags"].get(flag_name, DEFAULT_FEATURE_FLAGS.get(flag_name, True)))


def get_quota_limit(key: str, db: Optional[Session] = None) -> int:
    settings = get_platform_settings(db)
    return int(settings["quota_limits"].get(key, DEFAULT_QUOTA_LIMITS.get(key, 0)))


def _apply_override_to_package(
    base_pkg: Dict[str, Any],
    override: Optional[Dict[str, Any]],
    student_discount_pct: int,
) -> Dict[str, Any]:
    pkg = dict(base_pkg)
    ov = override or {}

    if "enabled" in ov:
        pkg["admin_disabled"] = not bool(ov["enabled"])
    else:
        pkg["admin_disabled"] = bool(pkg.get("admin_disabled", False))

    for str_key in ("name", "badge", "description"):
        if str_key in ov and ov[str_key] is not None:
            pkg[str_key] = str(ov[str_key]).strip()

    if "amount_paise" in ov and ov["amount_paise"] is not None:
        pkg["amount_paise"] = max(0, int(ov["amount_paise"]))
    if "regular_paise" in ov and ov["regular_paise"] is not None:
        pkg["regular_paise"] = max(0, int(ov["regular_paise"]))

    for int_key in _EDITABLE_INT_FIELDS:
        if int_key in ov and ov[int_key] is not None:
            pkg[int_key] = max(0, int(ov[int_key]))

    if pkg.get("student_code") or pkg.get("student_amount_paise") is not None:
        if "student_amount_paise" in ov and ov["student_amount_paise"] is not None:
            pkg["student_amount_paise"] = max(0, int(ov["student_amount_paise"]))
        elif "amount_paise" in ov and ov["amount_paise"] is not None:
            # Auto-recompute student price using live student discount percentage when base price changes
            factor = max(0.0, min(1.0, (100 - student_discount_pct) / 100.0))
            pkg["student_amount_paise"] = int(round((pkg["amount_paise"] * factor) / 100.0) * 100)

    pkg["enabled"] = not bool(pkg.get("admin_disabled", False))
    pkg["amount_inr"] = round(pkg.get("amount_paise", 0) / 100, 2)
    pkg["regular_inr"] = round(pkg.get("regular_paise", 0) / 100, 2)
    if pkg.get("student_amount_paise") is not None:
        pkg["student_amount_inr"] = round(pkg["student_amount_paise"] / 100, 2)
    return pkg


def get_effective_package(package_code: str, db: Optional[Session] = None) -> Optional[Dict[str, Any]]:
    """Resolves any v1, v3, or student package merged with live Admin DB overrides."""
    code = (package_code or "").strip()
    if not code:
        return None

    base = config.EXTENDED_BILLING_PACKAGES.get(code) or config.BILLING_PACKAGES.get(code)
    if not base:
        return None

    settings = get_platform_settings(db)
    overrides = settings["pricing_overrides"]
    student_pct = int(settings["quota_limits"].get("student_discount_percent", config.STUDENT_DISCOUNT_PERCENT))

    # Student variant inherits entitlements + price formula from its parent bundle if present
    base_code = base.get("base_code")
    if base_code and base_code in config.V3_BUNDLE_PACKAGES:
        parent_effective = _apply_override_to_package(
            config.V3_BUNDLE_PACKAGES[base_code],
            overrides.get(base_code),
            student_pct,
        )
        merged = dict(parent_effective)
        merged["code"] = code
        merged["base_code"] = base_code
        merged["name"] = f"{parent_effective['name']} (Student {student_pct}% Off)"
        merged["amount_paise"] = int(
            parent_effective.get("student_amount_paise")
            if parent_effective.get("student_amount_paise") is not None
            else base.get("amount_paise", 0)
        )
        merged["regular_paise"] = int(parent_effective.get("amount_paise", base.get("regular_paise", 0)))
        merged["requires_student_verified"] = True
        merged["badge"] = f"{student_pct}% Student Discount"
        # Allow explicit override on the student SKU itself if set
        if code in overrides:
            merged = _apply_override_to_package(merged, overrides.get(code), student_pct)
        merged["amount_inr"] = round(merged.get("amount_paise", 0) / 100, 2)
        merged["regular_inr"] = round(merged.get("regular_paise", 0) / 100, 2)
        return merged

    return _apply_override_to_package(base, overrides.get(code), student_pct)


def get_effective_catalog(db: Optional[Session] = None, include_disabled: bool = False) -> Dict[str, Any]:
    """Returns complete live catalog (modular, bundles, legacy, feature flags, quotas, banner)."""
    settings = get_platform_settings(db)
    overrides = settings["pricing_overrides"]
    flags = settings["feature_flags"]
    quotas = settings["quota_limits"]
    student_pct = int(quotas.get("student_discount_percent", config.STUDENT_DISCOUNT_PERCENT))

    modular_packages = []
    for code, raw_pkg in config.V3_MODULAR_PACKAGES.items():
        eff = _apply_override_to_package(raw_pkg, overrides.get(code), student_pct)
        if include_disabled or eff["enabled"]:
            modular_packages.append(eff)

    bundle_packages = []
    for code, raw_pkg in config.V3_BUNDLE_PACKAGES.items():
        eff = _apply_override_to_package(raw_pkg, overrides.get(code), student_pct)
        if include_disabled or eff["enabled"]:
            bundle_packages.append(eff)

    legacy_packages = []
    compat_packages = []
    for code in config.BILLING_PACKAGES:
        raw_pkg = config.BILLING_PACKAGES[code]
        eff = _apply_override_to_package(raw_pkg, overrides.get(code), student_pct)
        if include_disabled or eff["enabled"]:
            compat_packages.append(eff)
        if include_disabled or (eff["enabled"] and (flags.get("legacy_v1_packs_enabled", False) or code == "free_trial")):
            legacy_packages.append(eff)

    # Also include pro_yearly_2999 in legacy list for admin inspection
    if "pro_yearly_2999" in config.EXTENDED_BILLING_PACKAGES:
        eff_yr = _apply_override_to_package(
            config.EXTENDED_BILLING_PACKAGES["pro_yearly_2999"],
            overrides.get("pro_yearly_2999"),
            student_pct,
        )
        if include_disabled or (eff_yr["enabled"] and flags.get("legacy_v1_packs_enabled", False)):
            legacy_packages.append(eff_yr)

    return {
        "currency": "INR",
        "student_discount_percent": student_pct,
        "modular_packages": modular_packages,
        "bundle_packages": bundle_packages,
        "legacy_packages": legacy_packages,
        "packages": compat_packages,
        "feature_flags": flags,
        "quota_limits": quotas,
        "announcement_banner": settings["announcement_banner"],
        "site_profile": settings["site_profile"],
    }


def update_package_override(
    db: Session,
    package_code: str,
    updates: Dict[str, Any],
    admin_user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Persists validated admin edits for a single billing package."""
    code = (package_code or "").strip()
    base = config.EXTENDED_BILLING_PACKAGES.get(code) or config.BILLING_PACKAGES.get(code)
    if not base:
        raise ValueError(f"Unknown package code: {code}")

    settings = get_platform_settings(db)
    overrides = dict(settings["pricing_overrides"])
    cur = dict(overrides.get(code) or {})

    if "enabled" in updates and updates["enabled"] is not None:
        cur["enabled"] = bool(updates["enabled"])

    for str_key in ("name", "badge", "description"):
        if str_key in updates and updates[str_key] is not None:
            cur[str_key] = str(updates[str_key]).strip()

    if "amount_inr" in updates and updates["amount_inr"] is not None:
        val = float(updates["amount_inr"])
        if val < 0:
            raise ValueError("Price INR must be >= 0.")
        cur["amount_paise"] = int(round(val * 100))

    if "regular_inr" in updates and updates["regular_inr"] is not None:
        val = float(updates["regular_inr"])
        if val < 0:
            raise ValueError("Regular/anchor INR must be >= 0.")
        cur["regular_paise"] = int(round(val * 100))

    if "student_amount_inr" in updates and updates["student_amount_inr"] is not None:
        val = float(updates["student_amount_inr"])
        if val < 0:
            raise ValueError("Student price INR must be >= 0.")
        cur["student_amount_paise"] = int(round(val * 100))

    for int_key in _EDITABLE_INT_FIELDS:
        if int_key in updates and updates[int_key] is not None:
            ival = int(updates[int_key])
            if ival < 0:
                raise ValueError(f"{int_key} must be >= 0.")
            cur[int_key] = ival

    overrides[code] = cur
    _upsert_config_row(db, _CONFIG_KEY_PRICING, overrides, admin_user_id)
    db.flush()
    invalidate_platform_config_cache()
    return get_effective_package(code, db=db) or {}


def update_platform_features_and_limits(
    db: Session,
    feature_flags: Optional[Dict[str, bool]] = None,
    quota_limits: Optional[Dict[str, int]] = None,
    announcement_banner: Optional[str] = None,
    site_profile: Optional[Dict[str, str]] = None,
    admin_user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Persists validated admin edits to global feature flags, limits, announcement banner, and site profile."""
    settings = get_platform_settings(db)

    if feature_flags is not None:
        merged_flags = dict(settings["feature_flags"])
        for k, v in feature_flags.items():
            if k in DEFAULT_FEATURE_FLAGS:
                merged_flags[k] = bool(v)
        _upsert_config_row(db, _CONFIG_KEY_FEATURES, merged_flags, admin_user_id)

    if quota_limits is not None:
        merged_quotas = dict(settings["quota_limits"])
        bounds = {
            "max_papers_quick": (2, 10),
            "max_papers_full": (2, 50),
            "max_sections_per_project": (1, 30),
            "free_ai_allocations_per_project": (0, 20),
            "reallocation_studio_credit_cost": (0, 20),
            "orchestra_plan_studio_credits": (1, 50),
            "orchestra_draft_studio_credits": (1, 50),
            "orchestra_full_studio_credits": (1, 50),
            "default_full_custom_queries": (0, 50),
            "default_quick_custom_queries": (0, 20),
            "free_daily_search_credits": (0, 500),
            "student_discount_percent": (0, 90),
            "pdf_retention_days": (1, 365),
        }
        for k, v in quota_limits.items():
            if k in DEFAULT_QUOTA_LIMITS and v is not None:
                lo, hi = bounds.get(k, (0, 10000))
                ival = int(v)
                if ival < lo or ival > hi:
                    raise ValueError(f"{k} must be between {lo} and {hi}.")
                merged_quotas[k] = ival
        _upsert_config_row(db, _CONFIG_KEY_QUOTAS, merged_quotas, admin_user_id)

    if announcement_banner is not None:
        _upsert_config_row(db, _CONFIG_KEY_BANNER, str(announcement_banner).strip()[:500], admin_user_id)

    if site_profile is not None:
        import re as _re

        merged_profile = dict(settings["site_profile"])
        max_lens = {
            "contact_email": 160,
            "about_headline": 160,
            "about_summary": 1200,
            "contact_note": 500,
        }
        for k, max_len in max_lens.items():
            if k in site_profile and site_profile[k] is not None:
                cleaned = str(site_profile[k]).strip()[:max_len]
                if k == "contact_email":
                    if cleaned and not _re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", cleaned):
                        raise ValueError("Please provide a valid contact email address.")
                    merged_profile[k] = cleaned or DEFAULT_SITE_PROFILE["contact_email"]
                else:
                    merged_profile[k] = cleaned or DEFAULT_SITE_PROFILE[k]
        _upsert_config_row(db, _CONFIG_KEY_SITE_PROFILE, merged_profile, admin_user_id)

    db.flush()
    invalidate_platform_config_cache()
    return get_effective_catalog(db=db, include_disabled=True)


_ENC_PREFIX = "enc:v1:"


def _get_fernet() -> Fernet:
    """Derives a 32-byte Fernet encryption key from SECRET_ENCRYPTION_KEY (or JWT_SECRET_KEY)."""
    secret_material = (getattr(config, "SECRET_ENCRYPTION_KEY", "") or config.JWT_SECRET_KEY or "").encode("utf-8")
    digest = hashlib.sha256(secret_material).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret_value(plaintext: str) -> str:
    cleaned = (plaintext or "").strip()
    if not cleaned:
        return ""
    token = _get_fernet().encrypt(cleaned.encode("utf-8")).decode("ascii")
    return f"{_ENC_PREFIX}{token}"


def decrypt_secret_value(stored: Optional[str]) -> str:
    raw = str(stored or "").strip()
    if not raw:
        return ""
    if not raw.startswith(_ENC_PREFIX):
        return raw
    cipher_part = raw[len(_ENC_PREFIX):]
    try:
        return _get_fernet().decrypt(cipher_part.encode("ascii")).decode("utf-8").strip()
    except InvalidToken:
        logger.warning("Failed to decrypt stored AI router secret (encryption key mismatch); falling back to env if configured.")
        return ""


def mask_api_key(raw_key: Optional[str]) -> str:
    """Returns a non-sensitive masked preview of an API key (e.g., sk-rr-...9f2a)."""
    cleaned = (raw_key or "").strip()
    if not cleaned:
        return ""
    if len(cleaned) <= 10:
        return "*" * len(cleaned)
    return f"{cleaned[:6]}...{cleaned[-4:]}"


def get_ai_router_settings(db: Optional[Session] = None) -> Dict[str, Any]:
    """Returns server-authoritative RapidRouter preset, key status, spend cap, and stage overrides."""
    own_db = False
    if db is None:
        db = SessionLocal()
        own_db = True

    stored: Dict[str, Any] = {}
    try:
        row = db.query(PlatformConfigModel).filter(PlatformConfigModel.key == _CONFIG_KEY_AI_ROUTER).first()
        if row and row.value_json:
            parsed = _safe_json_loads(row.value_json, {})
            if isinstance(parsed, dict):
                stored = parsed
    except Exception as exc:
        logger.debug("Falling back to default AI router settings: %s", exc)
    finally:
        if own_db:
            db.close()

    default_preset = (config.AI_ROUTING_PRESET or "glm_deepseek_hybrid").strip().lower()
    if default_preset not in VALID_AI_PRESETS:
        default_preset = "glm_deepseek_hybrid"

    preset = str(stored.get("preset") or default_preset).strip().lower()
    if preset not in VALID_AI_PRESETS:
        preset = default_preset

    raw_cap = stored.get("daily_spend_cap_usd")
    try:
        daily_cap = float(raw_cap if raw_cap is not None else config.AI_DAILY_SPEND_CAP_USD)
    except (TypeError, ValueError):
        daily_cap = float(config.AI_DAILY_SPEND_CAP_USD)
    daily_cap = max(0.0, min(daily_cap, 10000.0))

    raw_fallback = stored.get("enable_legacy_groq_fallback")
    enable_groq_fallback = (
        bool(raw_fallback) if raw_fallback is not None else bool(config.ENABLE_LEGACY_GROQ_FALLBACK)
    )

    base_url = str(stored.get("rapidrouter_base_url") or config.RAPIDROUTER_BASE_URL or "https://rapidrouter.ai/api/v1").strip().rstrip("/")
    db_key = decrypt_secret_value(stored.get("rapidrouter_api_key_enc") or stored.get("rapidrouter_api_key"))
    env_key = (config.RAPIDROUTER_API_KEY or "").strip()
    effective_key = db_key or env_key
    key_source = "admin_db" if db_key else ("env" if env_key else "missing")

    raw_overrides = stored.get("stage_overrides")
    stage_overrides: Dict[str, Dict[str, Any]] = raw_overrides if isinstance(raw_overrides, dict) else {}

    return {
        "preset": preset,
        "daily_spend_cap_usd": round(daily_cap, 4),
        "enable_legacy_groq_fallback": enable_groq_fallback,
        "rapidrouter_base_url": base_url,
        "rapidrouter_api_key": effective_key,
        "has_db_key_override": bool(db_key),
        "key_source": key_source,
        "masked_key": mask_api_key(effective_key),
        "stage_overrides": stage_overrides,
    }


def update_ai_router_settings(
    db: Session,
    payload: Dict[str, Any],
    admin_user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Validates and persists dynamic RapidRouter configuration into PlatformConfigModel."""
    current = get_ai_router_settings(db=db)
    row = db.query(PlatformConfigModel).filter(PlatformConfigModel.key == _CONFIG_KEY_AI_ROUTER).first()
    existing_raw = _safe_json_loads(row.value_json, {}) if (row and row.value_json) else {}
    if not isinstance(existing_raw, dict):
        existing_raw = {}

    next_cfg: Dict[str, Any] = dict(existing_raw)

    if "preset" in payload and payload["preset"] is not None:
        preset_val = str(payload["preset"]).strip().lower()
        if preset_val not in VALID_AI_PRESETS:
            raise ValueError(f"Unsupported AI routing preset: {preset_val}")
        next_cfg["preset"] = preset_val
    elif "preset" not in next_cfg:
        next_cfg["preset"] = current["preset"]

    if "daily_spend_cap_usd" in payload and payload["daily_spend_cap_usd"] is not None:
        cap_val = float(payload["daily_spend_cap_usd"])
        if cap_val < 0 or cap_val > 10000:
            raise ValueError("daily_spend_cap_usd must be between 0 and 10000.")
        next_cfg["daily_spend_cap_usd"] = round(cap_val, 4)

    if "enable_legacy_groq_fallback" in payload and payload["enable_legacy_groq_fallback"] is not None:
        next_cfg["enable_legacy_groq_fallback"] = bool(payload["enable_legacy_groq_fallback"])

    if "rapidrouter_base_url" in payload and payload["rapidrouter_base_url"] is not None:
        url_val = str(payload["rapidrouter_base_url"]).strip().rstrip("/")
        if url_val and not (url_val.startswith("https://") or url_val.startswith("http://")):
            raise ValueError("rapidrouter_base_url must be a valid HTTP(S) URL.")
        if url_val:
            next_cfg["rapidrouter_base_url"] = url_val

    if "rapidrouter_api_key" in payload and payload["rapidrouter_api_key"] is not None:
        raw_in_key = str(payload["rapidrouter_api_key"]).strip()
        next_cfg.pop("rapidrouter_api_key", None)
        if raw_in_key in {"__CLEAR__", "CLEAR"} or raw_in_key == "":
            next_cfg.pop("rapidrouter_api_key_enc", None)
        elif "..." not in raw_in_key and not set(raw_in_key) == {"*"}:
            if len(raw_in_key) < 8:
                raise ValueError("RapidRouter API key appears too short.")
            next_cfg["rapidrouter_api_key_enc"] = encrypt_secret_value(raw_in_key)

    if payload.get("reset_stage_overrides"):
        next_cfg["stage_overrides"] = {}
    elif "stage_overrides" in payload and isinstance(payload["stage_overrides"], dict):
        merged_ov = dict(next_cfg.get("stage_overrides") or {})
        for st_name, st_val in payload["stage_overrides"].items():
            if not isinstance(st_val, dict):
                continue
            clean_st: Dict[str, Any] = {}
            if st_val.get("primary_model"):
                clean_st["primary_model"] = str(st_val["primary_model"]).strip()[:128]
            if isinstance(st_val.get("fallback_models"), list):
                clean_st["fallback_models"] = [
                    str(m).strip()[:128] for m in st_val["fallback_models"] if str(m).strip()
                ][:5]
            elif isinstance(st_val.get("fallback_models"), str):
                clean_st["fallback_models"] = [
                    m.strip()[:128] for m in st_val["fallback_models"].split(",") if m.strip()
                ][:5]
            for int_k, (lo, hi) in (
                ("max_input_chars", (400, 120000)),
                ("max_output_tokens", (64, 16000)),
                ("reasoning_max_output_tokens", (128, 32000)),
            ):
                if st_val.get(int_k) is not None and st_val.get(int_k) != "":
                    ival = int(st_val[int_k])
                    clean_st[int_k] = max(lo, min(ival, hi))
            for fl_k, (flo, fhi) in (
                ("max_prompt_usd_per_m", (0.01, 50.0)),
                ("max_completion_usd_per_m", (0.01, 100.0)),
            ):
                if st_val.get(fl_k) is not None and st_val.get(fl_k) != "":
                    fval = float(st_val[fl_k])
                    clean_st[fl_k] = round(max(flo, min(fval, fhi)), 4)
            if clean_st:
                merged_ov[str(st_name).strip()] = clean_st
            else:
                merged_ov.pop(str(st_name).strip(), None)
        next_cfg["stage_overrides"] = merged_ov

    _upsert_config_row(db, _CONFIG_KEY_AI_ROUTER, next_cfg, admin_user_id)
    db.flush()
    return get_ai_router_settings(db=db)


def reset_platform_config(db: Session, admin_user_id: Optional[str] = None) -> Dict[str, Any]:
    """Clears all dynamic admin overrides back to factory defaults."""
    db.query(PlatformConfigModel).filter(
        PlatformConfigModel.key.in_(
            [
                _CONFIG_KEY_PRICING,
                _CONFIG_KEY_FEATURES,
                _CONFIG_KEY_QUOTAS,
                _CONFIG_KEY_BANNER,
                _CONFIG_KEY_SITE_PROFILE,
            ]
        )
    ).delete(synchronize_session=False)
    db.flush()
    invalidate_platform_config_cache()
    return get_effective_catalog(db=db, include_disabled=True)


_ENC_PREFIX = "enc:v1:"


def _get_fernet() -> Fernet:
    """Derives a 32-byte Fernet encryption key from SECRET_ENCRYPTION_KEY (or JWT_SECRET_KEY)."""
    secret_material = (getattr(config, "SECRET_ENCRYPTION_KEY", "") or config.JWT_SECRET_KEY or "").encode("utf-8")
    digest = hashlib.sha256(secret_material).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret_value(plaintext: str) -> str:
    cleaned = (plaintext or "").strip()
    if not cleaned:
        return ""
    token = _get_fernet().encrypt(cleaned.encode("utf-8")).decode("ascii")
    return f"{_ENC_PREFIX}{token}"


def decrypt_secret_value(stored: Optional[str]) -> str:
    raw = str(stored or "").strip()
    if not raw:
        return ""
    if not raw.startswith(_ENC_PREFIX):
        return raw
    cipher_part = raw[len(_ENC_PREFIX):]
    try:
        return _get_fernet().decrypt(cipher_part.encode("ascii")).decode("utf-8").strip()
    except InvalidToken:
        logger.warning("Failed to decrypt stored AI router secret (encryption key mismatch); falling back to env if configured.")
        return ""


def mask_api_key(raw_key: Optional[str]) -> str:
    """Returns a non-sensitive masked preview of an API key (e.g., sk-rr-...9f2a)."""
    cleaned = (raw_key or "").strip()
    if not cleaned:
        return ""
    if len(cleaned) <= 10:
        return "*" * len(cleaned)
    return f"{cleaned[:6]}...{cleaned[-4:]}"


def get_ai_router_settings(db: Optional[Session] = None) -> Dict[str, Any]:
    """Returns server-authoritative RapidRouter preset, key status, spend cap, and stage overrides."""
    own_db = False
    if db is None:
        db = SessionLocal()
        own_db = True

    stored: Dict[str, Any] = {}
    try:
        row = db.query(PlatformConfigModel).filter(PlatformConfigModel.key == _CONFIG_KEY_AI_ROUTER).first()
        if row and row.value_json:
            parsed = _safe_json_loads(row.value_json, {})
            if isinstance(parsed, dict):
                stored = parsed
    except Exception as exc:
        logger.debug("Falling back to default AI router settings: %s", exc)
    finally:
        if own_db:
            db.close()

    default_preset = (config.AI_ROUTING_PRESET or "glm_deepseek_hybrid").strip().lower()
    if default_preset not in VALID_AI_PRESETS:
        default_preset = "glm_deepseek_hybrid"

    preset = str(stored.get("preset") or default_preset).strip().lower()
    if preset not in VALID_AI_PRESETS:
        preset = default_preset

    raw_cap = stored.get("daily_spend_cap_usd")
    try:
        daily_cap = float(raw_cap if raw_cap is not None else config.AI_DAILY_SPEND_CAP_USD)
    except (TypeError, ValueError):
        daily_cap = float(config.AI_DAILY_SPEND_CAP_USD)
    daily_cap = max(0.0, min(daily_cap, 10000.0))

    raw_fallback = stored.get("enable_legacy_groq_fallback")
    enable_groq_fallback = (
        bool(raw_fallback) if raw_fallback is not None else bool(config.ENABLE_LEGACY_GROQ_FALLBACK)
    )

    base_url = str(stored.get("rapidrouter_base_url") or config.RAPIDROUTER_BASE_URL or "https://rapidrouter.ai/api/v1").strip().rstrip("/")
    db_key = decrypt_secret_value(stored.get("rapidrouter_api_key_enc") or stored.get("rapidrouter_api_key"))
    env_key = (config.RAPIDROUTER_API_KEY or "").strip()
    effective_key = db_key or env_key
    key_source = "admin_db" if db_key else ("env" if env_key else "missing")

    raw_overrides = stored.get("stage_overrides")
    stage_overrides: Dict[str, Dict[str, Any]] = raw_overrides if isinstance(raw_overrides, dict) else {}

    return {
        "preset": preset,
        "daily_spend_cap_usd": round(daily_cap, 4),
        "enable_legacy_groq_fallback": enable_groq_fallback,
        "rapidrouter_base_url": base_url,
        "rapidrouter_api_key": effective_key,
        "has_db_key_override": bool(db_key),
        "key_source": key_source,
        "masked_key": mask_api_key(effective_key),
        "stage_overrides": stage_overrides,
    }


def update_ai_router_settings(
    db: Session,
    payload: Dict[str, Any],
    admin_user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Validates and persists dynamic RapidRouter configuration into PlatformConfigModel."""
    current = get_ai_router_settings(db=db)
    row = db.query(PlatformConfigModel).filter(PlatformConfigModel.key == _CONFIG_KEY_AI_ROUTER).first()
    existing_raw = _safe_json_loads(row.value_json, {}) if (row and row.value_json) else {}
    if not isinstance(existing_raw, dict):
        existing_raw = {}

    next_cfg: Dict[str, Any] = dict(existing_raw)

    if "preset" in payload and payload["preset"] is not None:
        preset_val = str(payload["preset"]).strip().lower()
        if preset_val not in VALID_AI_PRESETS:
            raise ValueError(f"Unsupported AI routing preset: {preset_val}")
        next_cfg["preset"] = preset_val
    elif "preset" not in next_cfg:
        next_cfg["preset"] = current["preset"]

    if "daily_spend_cap_usd" in payload and payload["daily_spend_cap_usd"] is not None:
        cap_val = float(payload["daily_spend_cap_usd"])
        if cap_val < 0 or cap_val > 10000:
            raise ValueError("daily_spend_cap_usd must be between 0 and 10000.")
        next_cfg["daily_spend_cap_usd"] = round(cap_val, 4)

    if "enable_legacy_groq_fallback" in payload and payload["enable_legacy_groq_fallback"] is not None:
        next_cfg["enable_legacy_groq_fallback"] = bool(payload["enable_legacy_groq_fallback"])

    if "rapidrouter_base_url" in payload and payload["rapidrouter_base_url"] is not None:
        url_val = str(payload["rapidrouter_base_url"]).strip().rstrip("/")
        if url_val and not (url_val.startswith("https://") or url_val.startswith("http://")):
            raise ValueError("rapidrouter_base_url must be a valid HTTP(S) URL.")
        if url_val:
            next_cfg["rapidrouter_base_url"] = url_val

    if "rapidrouter_api_key" in payload and payload["rapidrouter_api_key"] is not None:
        raw_in_key = str(payload["rapidrouter_api_key"]).strip()
        next_cfg.pop("rapidrouter_api_key", None)
        if raw_in_key in {"__CLEAR__", "CLEAR"} or raw_in_key == "":
            next_cfg.pop("rapidrouter_api_key_enc", None)
        elif "..." not in raw_in_key and not set(raw_in_key) == {"*"}:
            if len(raw_in_key) < 8:
                raise ValueError("RapidRouter API key appears too short.")
            next_cfg["rapidrouter_api_key_enc"] = encrypt_secret_value(raw_in_key)

    if payload.get("reset_stage_overrides"):
        next_cfg["stage_overrides"] = {}
    elif "stage_overrides" in payload and isinstance(payload["stage_overrides"], dict):
        merged_ov = dict(next_cfg.get("stage_overrides") or {})
        for st_name, st_val in payload["stage_overrides"].items():
            if not isinstance(st_val, dict):
                continue
            clean_st: Dict[str, Any] = {}
            if st_val.get("primary_model"):
                clean_st["primary_model"] = str(st_val["primary_model"]).strip()[:128]
            if isinstance(st_val.get("fallback_models"), list):
                clean_st["fallback_models"] = [
                    str(m).strip()[:128] for m in st_val["fallback_models"] if str(m).strip()
                ][:5]
            elif isinstance(st_val.get("fallback_models"), str):
                clean_st["fallback_models"] = [
                    m.strip()[:128] for m in st_val["fallback_models"].split(",") if m.strip()
                ][:5]
            for int_k, (lo, hi) in (
                ("max_input_chars", (400, 120000)),
                ("max_output_tokens", (64, 16000)),
                ("reasoning_max_output_tokens", (128, 32000)),
            ):
                if st_val.get(int_k) is not None and st_val.get(int_k) != "":
                    ival = int(st_val[int_k])
                    clean_st[int_k] = max(lo, min(ival, hi))
            for fl_k, (flo, fhi) in (
                ("max_prompt_usd_per_m", (0.01, 50.0)),
                ("max_completion_usd_per_m", (0.01, 100.0)),
            ):
                if st_val.get(fl_k) is not None and st_val.get(fl_k) != "":
                    fval = float(st_val[fl_k])
                    clean_st[fl_k] = round(max(flo, min(fval, fhi)), 4)
            if clean_st:
                merged_ov[str(st_name).strip()] = clean_st
            else:
                merged_ov.pop(str(st_name).strip(), None)
        next_cfg["stage_overrides"] = merged_ov

    _upsert_config_row(db, _CONFIG_KEY_AI_ROUTER, next_cfg, admin_user_id)
    db.flush()
    return get_ai_router_settings(db=db)
