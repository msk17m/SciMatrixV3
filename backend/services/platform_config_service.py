"""Dynamic Server-Authoritative Platform Pricing, Package Entitlements, Feature Flags & Quota Configuration."""

from copy import deepcopy
import json
import logging
import threading
from typing import Any, Dict, Optional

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

    merged = {
        "pricing_overrides": raw.get("pricing_overrides") or {},
        "feature_flags": flags,
        "quota_limits": quotas,
        "announcement_banner": str(raw.get("announcement_banner") or "").strip(),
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
    admin_user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Persists validated admin edits to global feature flags, limits, and announcement banner."""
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

    db.flush()
    invalidate_platform_config_cache()
    return get_effective_catalog(db=db, include_disabled=True)


def reset_platform_config(db: Session, admin_user_id: Optional[str] = None) -> Dict[str, Any]:
    """Clears all dynamic admin overrides back to factory defaults."""
    db.query(PlatformConfigModel).filter(
        PlatformConfigModel.key.in_(
            [_CONFIG_KEY_PRICING, _CONFIG_KEY_FEATURES, _CONFIG_KEY_QUOTAS, _CONFIG_KEY_BANNER]
        )
    ).delete(synchronize_session=False)
    db.flush()
    invalidate_platform_config_cache()
    return get_effective_catalog(db=db, include_disabled=True)
