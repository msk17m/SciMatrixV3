"""Multi-Tier RapidRouter Model Router, Token-Diet Preprocessor, Vision Bridge & Circuit Breaker.

Implements the Dual-Star Hybrid architecture:
  - Tier 0 Micro: Mistral-Nemo-Instruct / Qwen2.5-7B (relation, search_expand, blueprint)
  - Tier 1 Extraction: z-ai/glm-5.3-flash (7-cloud HA, Top-10 Math) / Mistral-Small-3.2 (0-think)
  - Tier 2 Deep Synthesis/Audit: DeepSeek V4.1 Flash 1017 (97% prefix cache) / Claude Haiku 5.5
  - Tier 3 Vision & Scanned PDFs: z-ai/glm-5.3-flash / DeepSeek V4.1 Flash 1017 via PyMuPDF JPEG rendering
"""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import base64
import logging
import re
import threading
import time
import uuid
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple, Type

import httpx
from pydantic import BaseModel
from sqlalchemy import func

from backend import config
from backend.database import SessionLocal
from backend.models import AIUsageLogModel
from backend.services.platform_config_service import get_ai_router_settings

logger = logging.getLogger("scimatrix.router")

CONFIDENTIAL_CTX: ContextVar[bool] = ContextVar("scimatrix_confidential_ctx", default=False)

_SECRET_REDACT_PATTERNS = (
    re.compile(r"sk-rr-[A-Za-z0-9_\-]{6,}"),
    re.compile(r"gsk_[A-Za-z0-9_\-]{6,}"),
    re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]{8,}", re.IGNORECASE),
)


def redact_secrets(text: Optional[str]) -> str:
    """Strips bearer tokens and provider API keys from upstream error messages/logs."""
    cleaned = str(text or "")
    for pat in _SECRET_REDACT_PATTERNS:
        cleaned = pat.sub(r"\1[REDACTED_API_KEY]" if pat.groups else "[REDACTED_API_KEY]", cleaned)
    return cleaned

INR_ALL_IN_MULTIPLIER = 119.43  # Market ₹92.68 + 4% FX + 5% RR fee + unrecovered 18% GST
INR_NET_MULTIPLIER = 101.21     # Net ex-GST ITC-recovered effective rate

_BREAKER_LOCK = threading.Lock()
_CONSECUTIVE_FAILURES: Dict[str, int] = {}
_CIRCUIT_BREAKER_UNTIL: Dict[str, float] = {}

NON_THINKING_MARKERS = ("-instruct", "gemma-3", "mistral-nemo", "mistral-small")
REASONING_MODEL_MARKERS = (
    "deepseek-v4",
    "glm-5",
    "gpt-oss",
    "gpt-5",
    "gpt-6",
    "claude-haiku-5",
    "claude-sonnet",
    "deepseek-r1",
    "deepseek-v3.2",
    "qwen3-8b",
    "gemma-4",
)

FREE_EMERGENCY_MODELS: Tuple[str, ...] = (
    "google/gemma-4-31b-it:free",
    "google/gemma-4-26b-a4b-it:free",
)

KNOWN_MODEL_RATES_USD_PER_M: Dict[str, Tuple[float, float]] = {
    "google/gemma-4-31b-it:free": (0.0, 0.0),
    "google/gemma-4-26b-a4b-it:free": (0.0, 0.0),
    "mistralai/mistral-nemo-instruct-2407": (0.029, 0.030),
    "qwen/qwen2.5-7b-instruct": (0.050, 0.050),
    "qwen/qwen3-8b": (0.060, 0.060),
    "openai/gpt-oss-120b": (0.037, 0.170),
    "openai/gpt-oss-20b": (0.030, 0.140),
    "mistralai/mistral-small-3.2-24b-instruct-2506": (0.075, 0.200),
    "qwen/qwen3-30b-a3b-instruct-2507": (0.090, 0.300),
    "meta-llama/llama-3.3-70b-instruct": (0.100, 0.320),
    "openai/gpt-5-nano": (0.050, 0.400),
    "z-ai/glm-5.3-flash": (0.1005, 0.335),
    "deepinfra/deepseek-ai/deepseek-v4.1-flash-1017": (0.098, 0.294),
    "deepseek/deepseek-v4-flash": (0.090, 0.180),
    "anthropic/claude-haiku-5-5": (0.100, 0.500),
    "qwen/qwen3-235b-a22b-instruct-2507": (0.090, 0.550),
    "google/gemma-3-27b-it": (0.080, 0.160),
    "google/gemini-3.1-flash-lite": (0.250, 1.500),
}

PRESET_METADATA: List[Dict[str, Any]] = [
    {
        "id": "glm_deepseek_hybrid",
        "name": "GLM-5.3 + DeepSeek Hybrid",
        "badge": "Recommended · 8-Cloud HA",
        "tagline": "z-ai/glm-5.3-flash (Top-10 Math, 7 clouds, 683ms) for extraction/vision + DeepSeek V4.1 1017 (97% cache) for synthesis/audit.",
        "cold_20p_inr": 1.58,
        "warm_20p_inr": 0.96,
        "clouds_count": 8,
    },
    {
        "id": "balanced",
        "name": "Balanced Zero-Waste",
        "badge": "Zero-Thinking Extract",
        "tagline": "Mistral-Small-3.2 (0 thinking tokens) for extraction + DeepSeek V4.1 Flash 1017 for synthesis/audit + GLM-5.3 7-cloud fallback.",
        "cold_20p_inr": 1.22,
        "warm_20p_inr": 0.74,
        "clouds_count": 8,
    },
    {
        "id": "economy",
        "name": "Ultra-Saver Economy",
        "badge": "Lowest Cost",
        "tagline": "gpt-oss-120b + DeepSeek V4 Flash + Gemma-3-27B Vision for maximum margin under tight budgets.",
        "cold_20p_inr": 1.03,
        "warm_20p_inr": 0.62,
        "clouds_count": 3,
    },
    {
        "id": "premium",
        "name": "Frontier Premium",
        "badge": "Max Depth & Prose",
        "tagline": "z-ai/glm-5.3-flash + Claude Haiku 5.5 + Qwen3-235B Instruct for publication-ready synthesis and critique.",
        "cold_20p_inr": 3.60,
        "warm_20p_inr": 2.10,
        "clouds_count": 8,
    },
]

PRESET_BENCHMARKS_INR: Dict[str, Dict[str, float]] = {
    p["id"]: {"cold": p["cold_20p_inr"], "warm": p["warm_20p_inr"]}
    for p in PRESET_METADATA
}


class AIDailySpendCapError(RuntimeError):
    """Raised when configured daily RapidRouter USD spend cap has been reached."""


@contextmanager
def confidential_ai_context(is_confidential: bool) -> Iterator[None]:
    """Marks current async/sync execution scope as Zone-2 confidential (no gateway caching)."""
    token = CONFIDENTIAL_CTX.set(bool(is_confidential))
    try:
        yield
    finally:
        CONFIDENTIAL_CTX.reset(token)


def is_confidential_context() -> bool:
    return bool(CONFIDENTIAL_CTX.get(False))


def is_reasoning_model(model_id: str) -> bool:
    low = (model_id or "").strip().lower()
    if not low:
        return False
    if any(marker in low for marker in NON_THINKING_MARKERS):
        return False
    return any(marker in low for marker in REASONING_MODEL_MARKERS)


def estimate_rapidrouter_cost_usd(
    model_id: str,
    input_tokens: int,
    output_tokens: int,
    cached_tokens: int = 0,
) -> float:
    if ":free" in (model_id or "").lower():
        return 0.0
    in_rate, out_rate = KNOWN_MODEL_RATES_USD_PER_M.get((model_id or "").strip(), (0.10, 0.35))
    uncached_in = max(0, int(input_tokens) - max(0, int(cached_tokens)))
    cached_in = max(0, min(int(input_tokens), int(cached_tokens)))
    cache_factor = 0.03 if "deepseek-v4.1" in (model_id or "").lower() else 0.20
    cost = (
        (uncached_in / 1_000_000) * in_rate
        + (cached_in / 1_000_000) * (in_rate * cache_factor)
        + (max(0, int(output_tokens)) / 1_000_000) * out_rate
    )
    return round(cost, 7)


def is_model_healthy(model_id: str) -> bool:
    now = time.monotonic()
    with _BREAKER_LOCK:
        until = _CIRCUIT_BREAKER_UNTIL.get(model_id, 0.0)
        if until and now >= until:
            _CIRCUIT_BREAKER_UNTIL.pop(model_id, None)
            _CONSECUTIVE_FAILURES[model_id] = 0
            return True
        return until == 0.0


def record_model_failure(model_id: str, cooldown_sec: float = 60.0) -> bool:
    """Tracks consecutive failures; trips 60s circuit breaker on 2+ consecutive failures."""
    with _BREAKER_LOCK:
        cnt = _CONSECUTIVE_FAILURES.get(model_id, 0) + 1
        _CONSECUTIVE_FAILURES[model_id] = cnt
        if cnt >= 2:
            _CIRCUIT_BREAKER_UNTIL[model_id] = time.monotonic() + max(5.0, float(cooldown_sec))
            logger.warning("Circuit breaker tripped for %s (cooldown=%.0fs)", model_id, cooldown_sec)
            return True
        return False


def record_model_success(model_id: str) -> None:
    with _BREAKER_LOCK:
        _CONSECUTIVE_FAILURES[model_id] = 0
        _CIRCUIT_BREAKER_UNTIL.pop(model_id, None)


def reset_circuit_breakers() -> None:
    with _BREAKER_LOCK:
        _CONSECUTIVE_FAILURES.clear()
        _CIRCUIT_BREAKER_UNTIL.clear()


def get_circuit_breaker_snapshot() -> Dict[str, int]:
    now = time.monotonic()
    out: Dict[str, int] = {}
    with _BREAKER_LOCK:
        for mid, until in list(_CIRCUIT_BREAKER_UNTIL.items()):
            rem = int(round(until - now))
            if rem > 0:
                out[mid] = rem
            else:
                _CIRCUIT_BREAKER_UNTIL.pop(mid, None)
    return out


@dataclass
class StageRoutePolicy:
    stage: str
    tier: str
    primary_model: str
    fallback_models: List[str]
    max_input_chars: int
    max_output_tokens: int
    reasoning_max_output_tokens: int
    max_prompt_usd_per_m: float
    max_completion_usd_per_m: float
    reasoning_effort: Optional[str] = None
    temperature: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _build_preset_table(preset_id: str) -> Dict[str, StageRoutePolicy]:
    p = (preset_id or "glm_deepseek_hybrid").strip().lower()

    # Tier 0: Micro / Classification / Query Expansion
    if p == "premium":
        t0_primary = "z-ai/glm-5.3-flash"
        t0_fallbacks = ["mistralai/mistral-nemo-instruct-2407", "qwen/qwen2.5-7b-instruct"]
        t0_price = (0.20, 0.65)
    else:
        t0_primary = "mistralai/mistral-nemo-instruct-2407"
        t0_fallbacks = ["qwen/qwen2.5-7b-instruct", "z-ai/glm-5.3-flash"]
        t0_price = (0.18, 0.60)

    # Tier 1: Structured Extraction & Batch Assignment
    if p == "economy":
        t1_primary = "openai/gpt-oss-120b"
        t1_fallbacks = ["mistralai/mistral-small-3.2-24b-instruct-2506", "deepseek/deepseek-v4-flash"]
        t1_price = (0.18, 0.55)
    elif p == "balanced":
        t1_primary = "mistralai/mistral-small-3.2-24b-instruct-2506"
        t1_fallbacks = ["z-ai/glm-5.3-flash", "deepinfra/deepseek-ai/deepseek-v4.1-flash-1017"]
        t1_price = (0.20, 0.65)
    elif p == "premium":
        t1_primary = "z-ai/glm-5.3-flash"
        t1_fallbacks = ["anthropic/claude-haiku-5-5", "deepinfra/deepseek-ai/deepseek-v4.1-flash-1017"]
        t1_price = (0.60, 2.60)
    else:  # glm_deepseek_hybrid (default)
        t1_primary = "z-ai/glm-5.3-flash"
        t1_fallbacks = ["mistralai/mistral-small-3.2-24b-instruct-2506", "deepinfra/deepseek-ai/deepseek-v4.1-flash-1017"]
        t1_price = (0.20, 0.65)

    # Tier 2: Cross-Synthesis, Hypothesis, Stress-Test, Audit, Allocator, Drafting
    if p == "economy":
        t2_primary = "deepseek/deepseek-v4-flash"
        t2_fallbacks = ["deepinfra/deepseek-ai/deepseek-v4.1-flash-1017", "z-ai/glm-5.3-flash"]
        t2_draft_primary = "z-ai/glm-5.3-flash"
        t2_draft_fallbacks = ["deepinfra/deepseek-ai/deepseek-v4.1-flash-1017", "deepseek/deepseek-v4-flash"]
        t2_price = (0.20, 0.60)
    elif p == "premium":
        t2_primary = "anthropic/claude-haiku-5-5"
        t2_fallbacks = ["qwen/qwen3-235b-a22b-instruct-2507", "deepinfra/deepseek-ai/deepseek-v4.1-flash-1017"]
        t2_draft_primary = "anthropic/claude-haiku-5-5"
        t2_draft_fallbacks = ["deepinfra/deepseek-ai/deepseek-v4.1-flash-1017", "z-ai/glm-5.3-flash"]
        t2_price = (0.65, 2.60)
    else:  # glm_deepseek_hybrid & balanced
        t2_primary = "deepinfra/deepseek-ai/deepseek-v4.1-flash-1017"
        t2_fallbacks = ["z-ai/glm-5.3-flash", "anthropic/claude-haiku-5-5"]
        t2_draft_primary = "anthropic/claude-haiku-5-5"
        t2_draft_fallbacks = ["deepinfra/deepseek-ai/deepseek-v4.1-flash-1017", "z-ai/glm-5.3-flash"]
        t2_price = (0.25, 0.75)

    # Tier 3: Multimodal Vision & Scanned PDFs
    if p == "economy":
        t3_primary = "google/gemma-3-27b-it"
        t3_fallbacks = ["z-ai/glm-5.3-flash", "deepinfra/deepseek-ai/deepseek-v4.1-flash-1017"]
        t3_price = (0.22, 0.70)
    else:
        t3_primary = "z-ai/glm-5.3-flash"
        t3_fallbacks = ["deepinfra/deepseek-ai/deepseek-v4.1-flash-1017", "anthropic/claude-haiku-5-5"]
        t3_price = (0.30, 1.60)

    specs: List[StageRoutePolicy] = [
        # Tier 0
        StageRoutePolicy("relation", "tier0_micro", t0_primary, list(t0_fallbacks), 1800, 240, 650, t0_price[0], t0_price[1], "low", 0.0),
        StageRoutePolicy("search_expand", "tier0_micro", t0_primary, list(t0_fallbacks), 1200, 320, 750, t0_price[0], t0_price[1], "low", 0.0),
        StageRoutePolicy("blueprint", "tier0_micro", t0_primary, list(t0_fallbacks), 1500, 650, 1300, t0_price[0], t0_price[1], "low", 0.1),
        # Tier 1
        StageRoutePolicy("matrix", "tier1_extraction", t1_primary, list(t1_fallbacks), 11000, 1550, 2600, t1_price[0], t1_price[1], "low", 0.0),
        StageRoutePolicy("custom_column", "tier1_extraction", t1_primary, list(t1_fallbacks), 12500, 1400, 2400, t1_price[0], t1_price[1], "low", 0.0),
        StageRoutePolicy("cite_recommend", "tier1_extraction", t1_primary, list(t1_fallbacks), 5500, 650, 1300, t1_price[0], t1_price[1], "low", 0.0),
        StageRoutePolicy("section_allocate_batch", "tier1_extraction", t1_primary, list(t1_fallbacks), 14000, 1200, 2200, t1_price[0], t1_price[1], "low", 0.0),
        # Tier 2
        StageRoutePolicy("synthesis", "tier2_synthesis", t2_primary, list(t2_fallbacks), 42000, 3200, 4800, t2_price[0], t2_price[1], None, 0.0),
        StageRoutePolicy("hypothesis", "tier2_synthesis", t2_primary, list(t2_fallbacks), 28000, 1400, 2800, t2_price[0], t2_price[1], None, 0.1),
        StageRoutePolicy("stress_test", "tier2_synthesis", t2_primary, list(t2_fallbacks), 18000, 1500, 2600, t2_price[0], t2_price[1], None, 0.1),
        StageRoutePolicy("audit_citations", "tier2_synthesis", t2_primary, list(t2_fallbacks), 18000, 2200, 3400, t2_price[0], t2_price[1], None, 0.0),
        StageRoutePolicy("section_allocate", "tier2_synthesis", t2_primary, list(t2_fallbacks), 22000, 2200, 3400, t2_price[0], t2_price[1], None, 0.0),
        StageRoutePolicy("section_allocate_arch", "tier2_synthesis", t2_primary, list(t2_fallbacks), 12000, 1200, 2000, t2_price[0], t2_price[1], None, 0.0),
        StageRoutePolicy("draft_section", "tier2_synthesis", t2_draft_primary, list(t2_draft_fallbacks), 24000, 2200, 3400, t2_price[0], t2_price[1], None, 0.1),
        # Tier 2 Orchestra Multi-Agent Manuscript Stages
        StageRoutePolicy("orchestra_outline", "tier2_synthesis", t2_primary, list(t2_fallbacks), 48000, 4500, 6500, t2_price[0], t2_price[1], None, 0.05),
        StageRoutePolicy("orchestra_section", "tier2_synthesis", t2_draft_primary, list(t2_draft_fallbacks), 44000, 3800, 5500, t2_price[0], t2_price[1], None, 0.15),
        StageRoutePolicy("orchestra_table", "tier1_extraction", t1_primary, list(t1_fallbacks), 32000, 3000, 4200, t1_price[0], t1_price[1], "low", 0.0),
        StageRoutePolicy("orchestra_patch", "tier2_synthesis", t2_primary, list(t2_fallbacks), 36000, 3200, 4800, t2_price[0], t2_price[1], None, 0.0),
        StageRoutePolicy("orchestra_abstract", "tier2_synthesis", t2_draft_primary, list(t2_draft_fallbacks), 26000, 2000, 3200, t2_price[0], t2_price[1], None, 0.1),
        # Tier 3 Multimodal
        StageRoutePolicy("student_id_verify", "tier3_vision", t3_primary, list(t3_fallbacks), 600, 260, 700, t3_price[0], t3_price[1], "low", 0.0),
        StageRoutePolicy("matrix_scanned", "tier3_vision", t3_primary, list(t3_fallbacks), 4000, 1600, 2600, t3_price[0], t3_price[1], "low", 0.0),
    ]
    return {s.stage: s for s in specs}


ORDERED_STAGE_NAMES: List[str] = list(_build_preset_table("glm_deepseek_hybrid").keys())


def get_effective_rapidrouter_key(settings: Optional[Dict[str, Any]] = None) -> str:
    cfg = settings if settings is not None else get_ai_router_settings()
    return str(cfg.get("rapidrouter_api_key") or "").strip()


def has_rapidrouter_configured(settings: Optional[Dict[str, Any]] = None) -> bool:
    return bool(get_effective_rapidrouter_key(settings))


def is_legacy_groq_fallback_enabled(settings: Optional[Dict[str, Any]] = None) -> bool:
    cfg = settings if settings is not None else get_ai_router_settings()
    return bool(cfg.get("enable_legacy_groq_fallback"))


def get_effective_stage_policy(stage: str, settings: Optional[Dict[str, Any]] = None) -> Tuple[StageRoutePolicy, bool]:
    """Returns (StageRoutePolicy, has_override) merged with live Admin DB overrides."""
    cfg = settings if settings is not None else get_ai_router_settings()
    table = _build_preset_table(cfg.get("preset") or "glm_deepseek_hybrid")
    base = table.get(stage) or table["matrix"]
    policy = StageRoutePolicy(**asdict(base))

    ov = (cfg.get("stage_overrides") or {}).get(stage)
    has_override = bool(isinstance(ov, dict) and ov)
    if has_override:
        if ov.get("primary_model"):
            policy.primary_model = str(ov["primary_model"]).strip()
        if isinstance(ov.get("fallback_models"), list) and ov["fallback_models"]:
            policy.fallback_models = [str(m).strip() for m in ov["fallback_models"] if str(m).strip()]
        if ov.get("max_input_chars") is not None:
            policy.max_input_chars = max(400, int(ov["max_input_chars"]))
        if ov.get("max_output_tokens") is not None:
            policy.max_output_tokens = max(64, int(ov["max_output_tokens"]))
        if ov.get("reasoning_max_output_tokens") is not None:
            policy.reasoning_max_output_tokens = max(128, int(ov["reasoning_max_output_tokens"]))
        if ov.get("max_prompt_usd_per_m") is not None:
            policy.max_prompt_usd_per_m = float(ov["max_prompt_usd_per_m"])
        if ov.get("max_completion_usd_per_m") is not None:
            policy.max_completion_usd_per_m = float(ov["max_completion_usd_per_m"])
    return policy, has_override


def get_all_effective_stage_policies(settings: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    cfg = settings if settings is not None else get_ai_router_settings()
    rows: List[Dict[str, Any]] = []
    for st in ORDERED_STAGE_NAMES:
        pol, has_ov = get_effective_stage_policy(st, settings=cfg)
        item = pol.to_dict()
        item["has_override"] = has_ov
        rows.append(item)
    return rows


# ---------------------------------------------------------------------
# Token Diet Layer 3: Boilerplate-Stripping Section-Aware Page Slicer
# ---------------------------------------------------------------------

_HEADER_BOILERPLATE_RE = re.compile(
    r"^(?:correspondence(?:\s+to)?|electronic\s+address|\*\s*corresponding\s+author|"
    r"received\s+\d|accepted\s+\d|published\s+online|doi:\s*10\.|"
    r"creative\s+commons\s+license|copyright\s*©|this\s+article\s+is\s+protected\s+by\s+copyright)\b",
    re.IGNORECASE,
)
_TAIL_BOILERPLATE_START_RE = re.compile(
    r"^(?:acknowledg(?:e)?ments?|funding(?:\s+statement|\s+information)?|author\s+contributions?|"
    r"competing\s+interests?|conflicts?\s+of\s+interest|ethics\s+declarations?|"
    r"institutional\s+review\s+board\s+statement|consent\s+for\s+publication)(?:\s*[:.\-]\s*.*|\s*$)",
    re.IGNORECASE,
)
_CONTENT_RESUME_RE = re.compile(
    r"^(?:fig(?:ure|\.)\s*\d|table\s*\d|appendix|supplementary|references\b|discussion\b|methods\b)",
    re.IGNORECASE,
)
_HIGH_VALUE_SCIENCE_RE = re.compile(
    r"\b(?:method|experiment|dataset|cohort|sample|table\s+\d|fig(?:ure|\.)\s*\d|p\s*[<=>]\s*0\.\d|"
    r"±|ic50|ec50|auc|f1|rmse|accuracy|limitation|conclusion|future\s+work)\b",
    re.IGNORECASE,
)


def _strip_page_boilerplate(
    sorted_items: List[Tuple[str, str]],
) -> List[Tuple[str, str]]:
    """Removes repeated running headers/footers & trailing acknowledgements while preserving all body sentences."""
    if not sorted_items:
        return []

    edge_line_counts: Dict[str, int] = {}
    page_lines_list: List[Tuple[str, List[str]]] = []
    for p_num, raw_text in sorted_items:
        lines = (raw_text or "").splitlines()
        page_lines_list.append((p_num, lines))
        non_empty = [ln.strip() for ln in lines if ln.strip()]
        candidates = set(non_empty[:2] + non_empty[-2:]) if len(non_empty) >= 2 else set(non_empty)
        for cand in candidates:
            if 4 <= len(cand) <= 110:
                edge_line_counts[cand] = edge_line_counts.get(cand, 0) + 1

    repeated_edges = {ln for ln, cnt in edge_line_counts.items() if cnt >= 3}

    cleaned_pages: List[Tuple[str, str]] = []
    total_pages = len(page_lines_list)
    for idx, (p_num, lines) in enumerate(page_lines_list):
        kept_lines: List[str] = []
        skipping_tail = False
        for l_idx, ln in enumerate(lines):
            stripped = ln.strip()
            if not stripped:
                if kept_lines and kept_lines[-1] != "":
                    kept_lines.append("")
                continue
            if stripped in repeated_edges and (l_idx < 3 or l_idx >= len(lines) - 3):
                continue
            if idx == 0 and _HEADER_BOILERPLATE_RE.match(stripped) and len(stripped) < 220:
                continue
            if skipping_tail:
                if _CONTENT_RESUME_RE.match(stripped):
                    skipping_tail = False
                    kept_lines.append(ln)
                continue
            if idx >= max(1, total_pages - 3) and _TAIL_BOILERPLATE_START_RE.match(stripped):
                skipping_tail = True
                continue
            kept_lines.append(ln)

        cleaned_pages.append((p_num, "\n".join(kept_lines).strip()))
    return cleaned_pages


def smart_slice_paper_pages(page_texts: Dict[str, str], max_chars: int = 11000) -> str:
    """Strips academic boilerplate and allocates section-weighted character budget while preserving --- PAGE k --- headers."""
    if not page_texts:
        return ""

    sorted_items = sorted(
        page_texts.items(),
        key=lambda x: int(x[0]) if str(x[0]).isdigit() else 0,
    )
    cleaned_pages = _strip_page_boilerplate(sorted_items)
    full_str = "\n\n".join(f"--- PAGE {p_num} ---\n{txt}" for p_num, txt in cleaned_pages if txt)
    if len(full_str) <= max_chars:
        return full_str

    non_empty_pages = [(p_num, txt) for p_num, txt in cleaned_pages if txt]
    if not non_empty_pages:
        return ""

    n = len(non_empty_pages)
    weights: List[float] = []
    for idx, (_, txt) in enumerate(non_empty_pages):
        w = 0.65
        if idx == 0:
            w = 1.50
        elif idx == n - 1 or _HIGH_VALUE_SCIENCE_RE.search(txt):
            w = 1.35
        weights.append(w)

    header_overhead = sum(len(f"--- PAGE {p_num} ---\n\n\n") for p_num, _ in non_empty_pages)
    available_body = max(300, max_chars - header_overhead)
    total_weight = sum(weights) or 1.0

    chunks: List[str] = []
    for (p_num, txt), w in zip(non_empty_pages, weights):
        budget = max(120, int(available_body * (w / total_weight)))
        snippet = txt[:budget] if len(txt) > budget else txt
        chunks.append(f"--- PAGE {p_num} ---\n{snippet}")

    joined = "\n\n".join(chunks)
    if len(joined) > max_chars:
        return joined[:max_chars]
    return joined


# ---------------------------------------------------------------------
# Tier 3 Multimodal: PyMuPDF Scanned PDF Page -> Compact JPEG Renderer
# ---------------------------------------------------------------------

def render_scanned_pdf_page_images(
    pdf_bytes: bytes,
    max_pages: int = 8,
    dpi: int = 130,
) -> List[Tuple[int, str]]:
    """Renders key scanned PDF pages into compact JPEG data URIs for vision extraction."""
    import fitz

    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    try:
        total = len(doc)
        if total == 0:
            return []

        if total <= max_pages:
            selected_indices = list(range(total))
        else:
            head_cnt = min(5, max_pages - 2) if max_pages >= 3 else max_pages
            idxs = list(range(head_cnt))
            mid = total // 2
            if mid not in idxs and len(idxs) < max_pages:
                idxs.append(mid)
            tail_start = max(head_cnt, total - 2)
            for ti in range(tail_start, total):
                if ti not in idxs and len(idxs) < max_pages:
                    idxs.append(ti)
            selected_indices = sorted(idxs)

        rendered: List[Tuple[int, str]] = []
        for idx in selected_indices:
            page = doc.load_page(idx)
            pix = page.get_pixmap(dpi=dpi, alpha=False)
            try:
                img_bytes = pix.tobytes("jpeg", jpg_quality=78)
                mime = "image/jpeg"
            except TypeError:
                img_bytes = pix.tobytes("jpeg")
                mime = "image/jpeg"
            except Exception:
                img_bytes = pix.tobytes("png")
                mime = "image/png"
            b64 = base64.b64encode(img_bytes).decode("ascii")
            rendered.append((idx + 1, f"data:{mime};base64,{b64}"))
        return rendered
    finally:
        doc.close()


# ---------------------------------------------------------------------
# Daily Spend Circuit Breaker
# ---------------------------------------------------------------------

def get_today_spend_usd(db: Optional[Any] = None) -> float:
    own_db = False
    if db is None:
        db = SessionLocal()
        own_db = True
    try:
        day_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        spent = (
            db.query(func.coalesce(func.sum(AIUsageLogModel.estimated_cost_usd), 0.0))
            .filter(AIUsageLogModel.created_at >= day_start)
            .scalar()
        )
        return round(float(spent or 0.0), 6)
    except Exception as exc:
        logger.debug("Failed computing daily spend: %s", exc)
        return 0.0
    finally:
        if own_db:
            db.close()


def check_daily_spend_cap(
    cap_usd: float,
    *,
    enforce_in_test: bool = False,
    db: Optional[Any] = None,
) -> Tuple[bool, float]:
    """Ensures cumulative UTC daily spend is below cap_usd."""
    if cap_usd <= 0:
        return True, 0.0
    if config.APP_ENV == "test" and not enforce_in_test:
        return True, 0.0
    spent = get_today_spend_usd(db=db)
    if spent >= cap_usd:
        raise AIDailySpendCapError(
            f"Daily AI spend cap (${cap_usd:.2f}) reached (${spent:.4f} spent today). "
            "Raise the cap in Admin Console -> AI Router & Token Limits."
        )
    return True, spent


# ---------------------------------------------------------------------
# RapidRouter Gateway Client
# ---------------------------------------------------------------------

class RapidRouterClient:
    """OpenAI-compatible RapidRouter execution engine with failover, healing, and cost guardrails."""

    def invoke_structured(
        self,
        *,
        stage: str,
        system_instruction: str,
        user_prompt: str,
        schema_cls: Type[BaseModel],
        compact_schema_spec: str,
        coerce_fn: Callable[[str, Type[BaseModel]], Any],
        temperature: Optional[float] = None,
        multimodal_parts: Optional[List[Dict[str, Any]]] = None,
        override_model: Optional[str] = None,
        settings_override: Optional[Dict[str, Any]] = None,
        enforce_spend_cap_in_test: bool = False,
    ) -> Tuple[Any, Dict[str, Any]]:
        cfg = settings_override if settings_override is not None else get_ai_router_settings()
        api_key = get_effective_rapidrouter_key(cfg)
        if not api_key:
            raise RuntimeError("RAPIDROUTER_API_KEY is not configured.")

        base_url = str(cfg.get("rapidrouter_base_url") or config.RAPIDROUTER_BASE_URL or "https://rapidrouter.ai/api/v1").rstrip("/")
        cap_usd = float(cfg.get("daily_spend_cap_usd") or 0.0)
        check_daily_spend_cap(cap_usd, enforce_in_test=enforce_spend_cap_in_test)

        policy, _ = get_effective_stage_policy(stage, settings=cfg)
        raw_candidates: List[str] = []
        for m in ([override_model] if override_model else []) + [policy.primary_model, *policy.fallback_models]:
            if m and m not in raw_candidates:
                raw_candidates.append(m)

        healthy_candidates = [m for m in raw_candidates if is_model_healthy(m)]
        degraded_candidates = [m for m in raw_candidates if m not in healthy_candidates]
        ordered_candidates = healthy_candidates + degraded_candidates

        full_sys = (
            f"{system_instruction.strip()}\n\n"
            "SPARSE TOKEN RULE: Output compact single-line JSON with no markdown fences. "
            "Omit any optional field whose value is null (or set null concisely) and never invent quotes.\n"
            f"SCHEMA: {compact_schema_spec}"
        )

        if user_prompt and len(user_prompt) > policy.max_input_chars:
            logger.warning(
                "Stage %s prompt (%d chars) exceeded max_input_chars (%d); clipping.",
                stage,
                len(user_prompt),
                policy.max_input_chars,
            )
            clipped_prompt = user_prompt[:policy.max_input_chars]
        else:
            clipped_prompt = user_prompt or ""
        user_content: Any = multimodal_parts if multimodal_parts else clipped_prompt
        call_nonce = uuid.uuid4().hex[:16]

        is_conf = is_confidential_context()
        temp_val = policy.temperature if temperature is None else float(temperature)
        last_exc: Optional[Exception] = None
        saw_insufficient_credits = False
        pending_models: List[str] = list(ordered_candidates)
        tried_models: set[str] = set()
        attempt_idx = -1

        while pending_models:
            model_id = pending_models.pop(0)
            if not model_id or model_id in tried_models:
                continue
            tried_models.add(model_id)
            attempt_idx += 1

            reasoning_flag = is_reasoning_model(model_id)
            out_cap = policy.reasoning_max_output_tokens if reasoning_flag else policy.max_output_tokens
            include_effort = bool(reasoning_flag and policy.reasoning_effort)
            include_data_deny = is_conf

            # Inner single-retry loop for parameter stripping or reasoning_consumed_budget boost
            for inner_try in range(2):
                t0 = time.perf_counter()
                provider_cfg: Dict[str, Any] = {
                    "sort": "price",
                    "allow_fallbacks": True,
                    "require_parameters": False,
                    "max_price": {
                        "prompt": policy.max_prompt_usd_per_m,
                        "completion": policy.max_completion_usd_per_m,
                    },
                }
                if include_data_deny:
                    provider_cfg["data_collection"] = "deny"

                payload: Dict[str, Any] = {
                    "model": model_id,
                    "messages": [
                        {"role": "system", "content": full_sys},
                        {"role": "user", "content": user_content},
                    ],
                    "response_format": {"type": "json_object"},
                    "max_tokens": out_cap,
                    "temperature": temp_val,
                    "plugins": [{"id": "response-healing"}],
                    "provider": provider_cfg,
                }
                if include_effort and policy.reasoning_effort:
                    payload["reasoning_effort"] = policy.reasoning_effort
                if is_conf:
                    payload["cache"] = False

                headers = {
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                    "HTTP-Referer": "https://scimatrix.live",
                    "X-Title": "SciMatrix",
                    "Idempotency-Key": f"scimatrix-{stage}-{call_nonce}-{attempt_idx}-{inner_try}",
                }
                if is_conf:
                    headers["Cache-Control"] = "no-store"

                try:
                    with httpx.Client(timeout=45.0) as client:
                        resp = client.post(
                            f"{base_url}/chat/completions",
                            headers=headers,
                            json=payload,
                        )

                    if resp.status_code == 400 and inner_try == 0:
                        err_low = (resp.text or "").lower()
                        if ("reasoning_effort" in err_low and include_effort) or ("data_collection" in err_low and include_data_deny) or ("cache" in err_low and is_conf):
                            if "reasoning_effort" in err_low:
                                include_effort = False
                            if "data_collection" in err_low:
                                include_data_deny = False
                            continue

                    if resp.status_code in {401, 403}:
                        raise RuntimeError(f"RapidRouter auth error HTTP {resp.status_code}: {redact_secrets(resp.text[:240])}")

                    if resp.status_code == 402 or "insufficient_credits" in (resp.text or "").lower():
                        # Account balance exhausted: never trip per-model circuit breakers; skip paid chain -> :free emergency models
                        last_exc = RuntimeError(f"RapidRouter {model_id} HTTP 402: {redact_secrets(resp.text[:240])}")
                        logger.warning(
                            "RapidRouter %s returned HTTP 402 insufficient_credits on stage %s; switching to :free fallback chain.",
                            model_id,
                            stage,
                        )
                        saw_insufficient_credits = True
                        pending_models = [fm for fm in FREE_EMERGENCY_MODELS if fm not in tried_models]
                        break

                    if resp.status_code >= 400:
                        raise RuntimeError(f"RapidRouter {model_id} HTTP {resp.status_code}: {redact_secrets(resp.text[:240])}")

                    body = resp.json()
                    warning = body.get("warning") or {}
                    choices = body.get("choices") or []
                    first_choice = choices[0] if choices else {}
                    msg_obj = first_choice.get("message") or {}
                    out_text = msg_obj.get("content") or ""
                    finish_reason = str(first_choice.get("finish_reason") or "").lower()

                    if warning.get("code") == "reasoning_consumed_budget" or (finish_reason == "length" and not out_text.strip()):
                        if inner_try == 0:
                            out_cap = min(max(out_cap * 2, 3200), 6000)
                            include_effort = False
                            logger.warning("Model %s hit reasoning_consumed_budget on %s; boosting max_tokens=%d", model_id, stage, out_cap)
                            continue
                        raise RuntimeError(f"{model_id} exhausted reasoning budget on stage {stage}")

                    if not out_text.strip():
                        raise RuntimeError(f"{model_id} returned empty response content on stage {stage}")

                    validated = coerce_fn(out_text, schema_cls)
                    record_model_success(model_id)

                    usage = body.get("usage") or {}
                    prompt_details = usage.get("prompt_tokens_details") or {}
                    comp_details = usage.get("completion_tokens_details") or {}
                    in_tok = int(usage.get("prompt_tokens") or max(1, len(clipped_prompt) // 4))
                    out_tok = int(usage.get("completion_tokens") or max(1, len(out_text) // 4))
                    cached_tok = int(prompt_details.get("cached_tokens") or 0)
                    reasoning_tok = int(comp_details.get("reasoning_tokens") or 0)

                    raw_cost = usage.get("cost")
                    if raw_cost is not None:
                        cost_usd = round(float(raw_cost), 7)
                    else:
                        cost_usd = estimate_rapidrouter_cost_usd(model_id, in_tok, out_tok, cached_tok)

                    served_provider = str(body.get("provider") or model_id.split("/")[0])[:64]
                    fb_raw = body.get("fallbacks_tried")
                    gw_fallbacks = len(fb_raw) if isinstance(fb_raw, list) else int(fb_raw or 0)
                    healing_applied = bool(body.get("healing_applied") or msg_obj.get("healing_applied"))

                    metrics_dict = {
                        "model_name": str(model_id)[:128],
                        "stage": stage,
                        "input_tokens": in_tok,
                        "output_tokens": out_tok,
                        "estimated_cost_usd": cost_usd,
                        "latency_ms": int((time.perf_counter() - t0) * 1000),
                        "provider_name": served_provider,
                        "cached_tokens": cached_tok,
                        "reasoning_tokens": reasoning_tok,
                        "fallbacks_tried": attempt_idx + gw_fallbacks,
                        "healing_applied": healing_applied,
                        "balance_exhausted_free_fallback": bool(saw_insufficient_credits and ":free" in model_id.lower()),
                    }
                    return validated, metrics_dict
                except Exception as exc:
                    last_exc = exc
                    logger.warning("RapidRouter %s failed on stage %s: %s", model_id, stage, redact_secrets(str(exc)))
                    record_model_failure(model_id)
                    break

        raise RuntimeError(f"RapidRouter failed across models ({redact_secrets(str(last_exc))}).") from last_exc
