"""Authenticated 3-Stage Analysis Pipeline, Re-Synthesize, Stress-Test, and DB-Backed Progress Router."""

import asyncio
import hashlib
import json
import logging
import re
import uuid
from typing import Any, Dict, List, Optional, Set

from fastapi import APIRouter, Body, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import case, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend import config
from backend.database import SessionLocal, get_db
from backend.models import (
    AIUsageLogModel,
    CANONICAL_MATRIX_COLUMNS,
    GROUNDED_FIELDS,
    GlobalCustomFactCacheModel,
    GlobalMatrixCacheModel,
    PaperModel,
    SessionModel,
    UserModel,
    utcnow,
)
from backend.routers.session import get_owned_session_or_404
from backend.security import get_client_ip, get_current_user, rate_limiter, record_audit_log
from backend.services.billing_service import (
    get_active_subscription,
    refund_session_entitlement,
    reserve_session_entitlement,
)
from backend.services.gemini_service import (
    AIConfigurationError,
    AIProviderError,
    AIUsageMetrics,
    build_usage_log_entry,
    get_ai_provider,
)
from backend.services.model_router_service import (
    confidential_ai_context,
    has_rapidrouter_configured,
)
from backend.services.pdf_visual_service import extract_pdf_visual_manifest, tag_visuals_for_matrix
from backend.services.platform_config_service import get_quota_limit, is_feature_enabled
from backend.services.quote_verifier import verify_and_filter_matrix
from backend.services.storage_service import get_storage

logger = logging.getLogger("scimatrix.analysis")
router = APIRouter(prefix="/api", tags=["analysis"])

# Strong references prevent Python GC from dropping in-flight background tasks
ACTIVE_TASKS: Set[asyncio.Task] = set()
ACTIVE_SESSION_TASKS: Dict[str, asyncio.Task] = {}


def _is_session_task_running(session_id: str) -> bool:
    task = ACTIVE_SESSION_TASKS.get(session_id)
    return task is not None and not task.done()


def _spawn_pipeline_task(session_id: str, run_stress_test: bool) -> asyncio.Task:
    existing = ACTIVE_SESSION_TASKS.get(session_id)
    if existing is not None and not existing.done():
        return existing
    task = asyncio.create_task(_run_pipeline_task(session_id, run_stress_test))
    ACTIVE_TASKS.add(task)
    ACTIVE_SESSION_TASKS[session_id] = task

    def _cleanup(t: asyncio.Task) -> None:
        ACTIVE_TASKS.discard(t)
        if ACTIVE_SESSION_TASKS.get(session_id) is t:
            ACTIVE_SESSION_TASKS.pop(session_id, None)

    task.add_done_callback(_cleanup)
    return task


class AnalyzeRequest(BaseModel):
    run_stress_test: bool = Field(default=True)
    async_mode: bool = Field(default=False)
    topic: Optional[str] = Field(default=None, max_length=300)
    mode: Optional[str] = Field(default=None)


class ResynthesizeRequest(BaseModel):
    topic: Optional[str] = Field(default=None, max_length=300)


class CustomColumnRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=300)
    pin: bool = Field(default=False)


class PinCustomColumnRequest(BaseModel):
    pinned: Optional[bool] = Field(default=None)


def _safe_parse_json_list(raw: Optional[str]) -> List[Any]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, list) else []
    except ValueError:
        return []


def _safe_parse_json_dict(raw: Optional[str]) -> Dict[str, Any]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except ValueError:
        return {}


def _safe_sync_paper_to_library(
    db: Session,
    user_id: str,
    session_obj: Optional[SessionModel],
    paper_row: PaperModel,
    matrix_dict: Dict[str, Any],
    page_texts: Dict[str, str],
) -> None:
    """Syncs a completed Tier 1 matrix paper into LibraryPaperModel + PaperPassageModel."""
    if not session_obj:
        return
    try:
        from backend.services.retrieval_index_service import sync_session_paper_to_library

        sync_session_paper_to_library(
            db=db,
            user_id=user_id,
            session_obj=session_obj,
            paper_row=paper_row,
            matrix_dict=matrix_dict,
            page_texts=page_texts,
        )
    except ImportError:
        return
    except Exception as exc:
        logger.warning("Library sync skipped for paper %s: %s", getattr(paper_row, "id", None), exc)


def _extract_snippets_for_custom_query(
    page_texts: Dict[str, str],
    query: str,
    max_snippets: int = 3,
) -> List[Dict[str, Any]]:
    """Stage 1 CPU snippet retrieval delegating to retrieval_index_service when available."""
    try:
        from backend.services.retrieval_index_service import extract_top_snippets_for_query

        return extract_top_snippets_for_query(page_texts, query, max_snippets=max_snippets)
    except ImportError:
        if not page_texts:
            return []
        stop_words = {"the", "and", "for", "with", "what", "are", "from", "that", "this", "into", "across"}
        q_terms = {
            w for w in re.findall(r"[a-z0-9]{2,}", (query or "").lower()) if w not in stop_words
        }
        scored = []
        for p_num_str, txt in sorted(
            page_texts.items(),
            key=lambda x: int(x[0]) if str(x[0]).isdigit() else 0,
        ):
            if not txt or not str(txt).strip():
                continue
            low = str(txt).lower()
            distinct = sum(1 for t in q_terms if t in low)
            hits = sum(low.count(t) for t in q_terms)
            score = distinct * 10 + hits
            pg = int(p_num_str) if str(p_num_str).isdigit() else 1
            scored.append((score, pg, str(txt)[:1800]))
        scored.sort(key=lambda item: (-item[0], item[1]))
        return [{"page": pg, "text": txt, "score": sc} for sc, pg, txt in scored[:max_snippets]]


def _lookup_global_custom_fact(
    db: Session,
    file_sha256: Optional[str],
    query_hash: str,
) -> Optional[Dict[str, Any]]:
    """Reads Zone 1 blind-key custom fact cache for public papers (keyed by file_sha256 + SHA-256 query_hash)."""
    if not file_sha256:
        return None
    row = (
        db.query(GlobalCustomFactCacheModel)
        .filter(
            GlobalCustomFactCacheModel.file_sha256 == file_sha256,
            GlobalCustomFactCacheModel.query_hash == query_hash,
            GlobalCustomFactCacheModel.prompt_version == config.PROMPT_VERSION,
        )
        .first()
    )
    if not row:
        return None
    parsed = _safe_parse_json_dict(row.fact_json)
    return parsed or None


def _upsert_global_custom_fact(
    db: Session,
    file_sha256: Optional[str],
    query_hash: str,
    fact_payload: Dict[str, Any],
) -> None:
    """Writes Zone 1 per-paper intrinsic fact ONLY (zero plaintext query, zero user_id, zero session_id)."""
    if not file_sha256:
        return
    clean_payload = {
        "extracted_value": fact_payload.get("extracted_value"),
        "units_or_context": fact_payload.get("units_or_context"),
        "source_page": fact_payload.get("source_page"),
        "verbatim_quote": fact_payload.get("verbatim_quote"),
        "verified": bool(fact_payload.get("verified")),
        "verification_status": fact_payload.get("verification_status"),
    }
    fact_json_str = json.dumps(clean_payload, ensure_ascii=False)
    existing = (
        db.query(GlobalCustomFactCacheModel)
        .filter(
            GlobalCustomFactCacheModel.file_sha256 == file_sha256,
            GlobalCustomFactCacheModel.query_hash == query_hash,
        )
        .first()
    )
    if existing:
        existing.prompt_version = config.PROMPT_VERSION
        existing.fact_json = fact_json_str
        return
    try:
        with db.begin_nested():
            db.add(
                GlobalCustomFactCacheModel(
                    file_sha256=file_sha256,
                    query_hash=query_hash,
                    prompt_version=config.PROMPT_VERSION,
                    fact_json=fact_json_str,
                )
            )
            db.flush()
    except IntegrityError:
        pass


def _build_custom_cross_paper_summary(
    column_label: str,
    rows: List[Dict[str, Any]],
    llm_summary: Optional[str] = None,
    global_cache_hits: int = 0,
) -> str:
    """Builds a grounded cross-paper summary combining cached global facts and any freshly extracted rows."""
    reported = [r for r in rows if r.get("extracted_value") is not None]
    total = len(rows)
    if llm_summary and global_cache_hits == 0:
        return llm_summary
    highlights = "; ".join(
        f"{r.get('paper_title') or 'Paper'}: {str(r.get('extracted_value'))[:90]}"
        + (f" (p.{r['source_page']})" if r.get("source_page") else "")
        for r in reported[:5]
    )
    if llm_summary and global_cache_hits > 0:
        prefix = f"{column_label}: Reported in {len(reported)}/{total} papers ({global_cache_hits} resolved via Zone 1 cache)."
        return f"{prefix} {llm_summary}".strip()
    summary = (
        f"{column_label}: Reported in {len(reported)}/{total} papers "
        f"({global_cache_hits}/{total} resolved from blind-key per-paper global cache)."
    )
    if highlights:
        summary += f" Highlights: {highlights}."
    return summary


def serialize_session_results(session_obj: SessionModel) -> Dict[str, Any]:
    """Serializes complete user-owned session state, papers, matrices, synthesis, and hypothesis."""
    papers_out = []
    matrices = []
    total_pages_kept = 0
    total_pages_trimmed = 0
    total_appendices_kept = 0

    storage = get_storage()
    visual_updates: Dict[int, str] = {}
    for p in session_obj.papers:
        m = json.loads(p.matrix_json) if p.matrix_json else None
        if m:
            needs_reverify = any(
                isinstance(m.get(gf), str)
                or (isinstance(m.get(gf), dict) and not m[gf].get("verbatim_quote"))
                for gf in GROUNDED_FIELDS
                if m.get(gf) is not None
            )
            if needs_reverify and p.page_texts_json:
                try:
                    pt = json.loads(p.page_texts_json) or {}
                    if pt:
                        m = verify_and_filter_matrix(m, pt, mode=session_obj.mode or "full")
                except Exception:
                    pass
            matrices.append(m)

        visual_assets: List[Dict[str, Any]] = []
        if p.visual_assets_json is not None:
            try:
                parsed_v = json.loads(p.visual_assets_json)
                if isinstance(parsed_v, list):
                    visual_assets = parsed_v
            except (ValueError, TypeError):
                visual_assets = []
        elif p.storage_key and not session_obj.pdfs_purged and storage.exists(p.storage_key):
            try:
                raw_pdf = storage.get_bytes(p.storage_key)
                pt_vis = json.loads(p.page_texts_json) if p.page_texts_json else {}
                visual_assets = extract_pdf_visual_manifest(raw_pdf, pt_vis, m)
                vis_str = json.dumps(visual_assets, ensure_ascii=False)
                p.visual_assets_json = vis_str
                visual_updates[p.id] = vis_str
            except Exception:
                visual_assets = []

        visual_assets = tag_visuals_for_matrix(visual_assets, m)
        compact_visuals = [
            {
                "asset_id": v.get("asset_id"),
                "kind": v.get("kind"),
                "label": v.get("label"),
                "number": v.get("number"),
                "caption": v.get("caption"),
                "page": v.get("page"),
                "column_tags": v.get("column_tags") or [],
                "has_table_data": bool(v.get("has_table_data")),
            }
            for v in visual_assets
        ]

        total_pages_kept += p.pages_kept or 0
        total_pages_trimmed += p.pages_trimmed or 0
        total_appendices_kept += p.appendices_kept or 0
        papers_out.append({
            "id": p.id,
            "filename": p.filename,
            "pages_kept": p.pages_kept,
            "pages_trimmed": p.pages_trimmed,
            "appendices_kept": p.appendices_kept,
            "total_pages": p.total_pages,
            "is_scanned": p.is_scanned,
            "extraction_status": p.extraction_status,
            "extraction_error": p.extraction_error,
            "upload_order": p.upload_order,
            "pdf_available": bool(p.storage_key and not session_obj.pdfs_purged and storage.exists(p.storage_key)),
            "visual_assets": compact_visuals,
            "matrix": m,
        })

    if visual_updates:
        cache_db = SessionLocal()
        try:
            for pid, vis_json in visual_updates.items():
                cache_db.query(PaperModel).filter(PaperModel.id == pid).update({"visual_assets_json": vis_json})
            cache_db.commit()
        except Exception:
            cache_db.rollback()
        finally:
            cache_db.close()

    total_pages_all = total_pages_kept + total_pages_trimmed
    pct_saved = round((total_pages_trimmed / total_pages_all) * 100, 1) if total_pages_all > 0 else 0.0

    event_name = (
        "complete"
        if session_obj.status in {"done", "partial"}
        else ("error" if session_obj.status == "error" else "progress")
    )

    owner_email = getattr(getattr(session_obj, "user", None), "email", None)
    is_vip_owner = config.is_full_access_vip_email(owner_email)

    return {
        "session_id": session_obj.id,
        "project_id": session_obj.project_id,
        "subtopic_label": session_obj.subtopic_label,
        "is_confidential": bool(session_obj.is_confidential),
        "topic": session_obj.topic,
        "mode": session_obj.mode,
        "status": session_obj.status,
        "error_message": session_obj.error_message,
        "synthesis_stale": session_obj.synthesis_stale,
        "reruns_remaining": max(int(session_obj.reruns_remaining or 0), 99) if is_vip_owner else session_obj.reruns_remaining,
        "stress_tests_remaining": max(int(session_obj.stress_tests_remaining or 0), 99) if is_vip_owner else session_obj.stress_tests_remaining,
        "custom_queries_remaining": max(int(session_obj.custom_queries_remaining or 0), 99) if is_vip_owner else session_obj.custom_queries_remaining,
        "pdfs_purged": session_obj.pdfs_purged,
        "progress": {
            "event": event_name,
            "step": session_obj.progress_step,
            "percent": session_obj.progress_percent,
            "message": session_obj.progress_message or "",
        },
        "token_savings": {
            "pages_kept": total_pages_kept,
            "pages_trimmed": total_pages_trimmed,
            "appendices_kept": total_appendices_kept,
            "percent_saved": pct_saved,
        },
        "usage": {
            "input_tokens": session_obj.total_input_tokens,
            "output_tokens": session_obj.total_output_tokens,
            "estimated_cost_usd": round(session_obj.estimated_cost_usd or 0.0, 5),
        },
        "papers": papers_out,
        "matrices": matrices,
        "custom_columns": _safe_parse_json_list(session_obj.custom_columns_json),
        "prisma_stats": _safe_parse_json_dict(session_obj.prisma_stats_json),
        "synthesis": {
            "clusters": json.loads(session_obj.clusters_json) if session_obj.clusters_json else [],
            "disagreements": json.loads(session_obj.disagreements_json) if session_obj.disagreements_json else [],
            "gaps": json.loads(session_obj.gaps_json) if session_obj.gaps_json else [],
        },
        "hypothesis": json.loads(session_obj.hypothesis_json) if session_obj.hypothesis_json else None,
        "stress_test": json.loads(session_obj.stress_test_json) if session_obj.stress_test_json else None,
        "created_at": session_obj.created_at.isoformat() if session_obj.created_at else None,
        "updated_at": session_obj.updated_at.isoformat() if session_obj.updated_at else None,
    }


def _record_usage(db: Session, session_obj: SessionModel, metrics: AIUsageMetrics) -> None:
    db.add(
        build_usage_log_entry(
            user_id=session_obj.user_id,
            session_id=session_obj.id,
            metrics=metrics,
            status="ok",
        )
    )
    session_obj.total_input_tokens = (session_obj.total_input_tokens or 0) + metrics.input_tokens
    session_obj.total_output_tokens = (session_obj.total_output_tokens or 0) + metrics.output_tokens
    session_obj.estimated_cost_usd = round((session_obj.estimated_cost_usd or 0.0) + metrics.estimated_cost_usd, 6)


def _update_progress(db: Session, session_id: str, step: str, percent: int, message: str) -> None:
    sess = db.query(SessionModel).filter(SessionModel.id == session_id).first()
    if sess:
        sess.progress_step = step
        sess.progress_percent = percent
        sess.progress_message = message[:512]
        db.commit()


def recover_interrupted_sessions() -> int:
    """Refunds and resets any sessions stranded in 'processing' state across a server restart."""
    db = SessionLocal()
    try:
        stranded = db.query(SessionModel).filter(SessionModel.status == "processing").all()
        for sess in stranded:
            refund_session_entitlement(db, sess)
            sess.status = "error"
            sess.progress_step = "error"
            sess.progress_percent = 0
            sess.error_message = (
                "Analysis was interrupted by a server restart. Your credit/trial has been restored — "
                "click Analyze to resume using already extracted matrices."
            )
            sess.progress_message = sess.error_message
        if stranded:
            db.commit()
            logger.warning("Recovered %d stranded processing sessions on startup", len(stranded))
        return len(stranded)
    finally:
        db.close()


async def _run_pipeline_task(session_id: str, run_stress_test: bool) -> Dict[str, Any]:
    """Executes the 3-stage pipeline with user-scoped SHA-256 cache, fault isolation, and credit refund on failure."""
    provider = get_ai_provider()
    storage = get_storage()
    lock = asyncio.Lock()

    try:
        init_db = SessionLocal()
        try:
            session_obj = init_db.query(SessionModel).filter(SessionModel.id == session_id).first()
            if not session_obj:
                raise ValueError("Session not found.")

            paper_ids = [p.id for p in session_obj.papers]
            total = len(paper_ids)
            session_topic = session_obj.topic
            session_mode = session_obj.mode
            session_user_id = session_obj.user_id
            session_is_confidential = bool(session_obj.is_confidential)
            _update_progress(
                init_db,
                session_id,
                "matrix",
                8,
                f"Extracting 20-column matrices across {total} papers...",
            )
        finally:
            init_db.close()

        completed_count = 0
        has_rr = has_rapidrouter_configured()
        has_gemini = bool((config.GEMINI_API_KEY or "").strip())
        is_test_env = config.APP_ENV == "test"
        if has_rr and not is_test_env:
            concurrency = 6
        elif has_gemini or is_test_env:
            concurrency = 3
        else:
            concurrency = max(1, min(2, len(config.get_groq_api_keys()) or 1))
        sem = asyncio.Semaphore(concurrency)
        usage_accum: List[AIUsageMetrics] = []

        async def _extract_one(paper_id: int) -> Optional[Dict[str, Any]]:
            nonlocal completed_count
            async with sem:
                sub_db = SessionLocal()
                try:
                    p_row = sub_db.query(PaperModel).filter(PaperModel.id == paper_id).first()
                    if not p_row:
                        return None
                    if p_row.matrix_json and p_row.extraction_status == "done":
                        async with lock:
                            completed_count += 1
                            _update_progress(
                                sub_db,
                                session_id,
                                "matrix",
                                max(10, int(completed_count / (total + 2) * 100)),
                                f"Loaded verified matrix ({completed_count}/{total}: {p_row.filename})",
                            )
                        return json.loads(p_row.matrix_json)

                    # Strict same-user, content-hash (SHA-256) cache lookup (Zone 2 private vault)
                    cached_row = (
                        sub_db.query(PaperModel)
                        .join(SessionModel, PaperModel.session_id == SessionModel.id)
                        .filter(
                            PaperModel.user_id == session_user_id,
                            PaperModel.file_sha256 == p_row.file_sha256,
                            PaperModel.extraction_status == "done",
                            PaperModel.matrix_json.isnot(None),
                            SessionModel.mode.in_(["full"] if session_mode == "full" else ["full", "quick"]),
                        )
                        .order_by(PaperModel.id.desc())
                        .first()
                    )
                    cached_matrix_str = cached_row.matrix_json if cached_row else None
                    cached_topic = cached_row.session.topic if (cached_row and cached_row.session) else None
                    p_is_confidential = bool(p_row.is_confidential)
                    p_sha256 = p_row.file_sha256
                    p_source_url = p_row.source_url

                    # Layer 1 Dual-Zone Cache (Zone 1 public content-addressed cache: Columns 1-19 only)
                    global_cached_core_str: Optional[str] = None
                    page_texts = json.loads(p_row.page_texts_json) if p_row.page_texts_json else {}
                    if not cached_matrix_str and not session_is_confidential and not p_is_confidential:
                        global_row = (
                            sub_db.query(GlobalMatrixCacheModel)
                            .filter(
                                GlobalMatrixCacheModel.file_sha256 == p_sha256,
                                GlobalMatrixCacheModel.prompt_version == config.PROMPT_VERSION,
                            )
                            .first()
                        )
                        if not global_row and page_texts:
                            p1_txt = str(page_texts.get("1") or "")[:2500]
                            doi_m = re.search(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)", p1_txt, re.IGNORECASE)
                            if doi_m:
                                norm_doi = doi_m.group(1).rstrip(".,;)").lower()
                                global_row = (
                                    sub_db.query(GlobalMatrixCacheModel)
                                    .filter(
                                        func.lower(GlobalMatrixCacheModel.canonical_doi) == norm_doi,
                                        GlobalMatrixCacheModel.prompt_version == config.PROMPT_VERSION,
                                    )
                                    .first()
                                )
                        if global_row:
                            global_cached_core_str = global_row.matrix_core_json

                    storage_key = p_row.storage_key
                    fname = p_row.filename
                finally:
                    sub_db.close()

                try:
                    fresh_full_public_extract = False
                    with confidential_ai_context(session_is_confidential or p_is_confidential):
                        if cached_matrix_str:
                            matrix_dict = json.loads(cached_matrix_str)
                            if cached_topic != session_topic:
                                rel_text, rel_metrics = await provider.refresh_relation_to_topic(matrix_dict, session_topic)
                                matrix_dict["relation_to_topic"] = rel_text
                                async with lock:
                                    usage_accum.append(rel_metrics)
                            matrix_dict = verify_and_filter_matrix(matrix_dict, page_texts, mode=session_mode)
                        elif global_cached_core_str:
                            matrix_dict = json.loads(global_cached_core_str)
                            rel_text, rel_metrics = await provider.refresh_relation_to_topic(matrix_dict, session_topic)
                            matrix_dict["relation_to_topic"] = rel_text
                            async with lock:
                                usage_accum.append(rel_metrics)
                            matrix_dict = verify_and_filter_matrix(matrix_dict, page_texts, mode=session_mode)
                        else:
                            if not has_rr and not has_gemini and not is_test_env:
                                await asyncio.sleep(0.35)
                            has_pdf = bool(storage_key and storage.exists(storage_key))
                            if has_pdf:
                                with storage.local_path(storage_key) as local_pdf_path:
                                    matrix_dict, ext_metrics = await provider.extract_matrix(
                                        pdf_path=local_pdf_path,
                                        filename=fname,
                                        page_texts=page_texts,
                                        topic=session_topic,
                                        mode=session_mode,
                                    )
                            elif page_texts and sum(len(t) for t in page_texts.values()) > 50:
                                logger.info("PDF binary not found on local disk for '%s'; falling back to stored page texts.", fname)
                                matrix_dict, ext_metrics = await provider.extract_matrix(
                                    pdf_path=None,
                                    filename=fname,
                                    page_texts=page_texts,
                                    topic=session_topic,
                                    mode=session_mode,
                                )
                            else:
                                raise FileNotFoundError(f"PDF binary unavailable for '{fname}'. Re-upload the PDF.")
                            async with lock:
                                usage_accum.append(ext_metrics)
                            if session_mode == "full" and not session_is_confidential and not p_is_confidential:
                                fresh_full_public_extract = True

                    write_db = SessionLocal()
                    try:
                        p_write = write_db.query(PaperModel).filter(PaperModel.id == paper_id).first()
                        write_sess = write_db.query(SessionModel).filter(SessionModel.id == session_id).first()
                        if p_write:
                            p_write.matrix_json = json.dumps(matrix_dict, ensure_ascii=False)
                            p_write.extraction_status = "done"
                            p_write.extraction_error = None
                            write_db.commit()
                            _safe_sync_paper_to_library(
                                write_db,
                                session_user_id,
                                write_sess,
                                p_write,
                                matrix_dict,
                                page_texts,
                            )
                            write_db.commit()

                        if fresh_full_public_extract:
                            core_keys = {
                                "is_academic_paper",
                                "authors",
                                "venue",
                                "doi",
                                *(c["key"] for c in CANONICAL_MATRIX_COLUMNS if c["key"] != "relation_to_topic"),
                            }
                            core_payload = {k: matrix_dict.get(k) for k in core_keys if k in matrix_dict}
                            core_payload.pop("relation_to_topic", None)
                            verified_claims_cnt = sum(
                                1
                                for gf in GROUNDED_FIELDS
                                if isinstance(core_payload.get(gf), dict) and core_payload[gf].get("verified") is True
                            )
                            doi_val = str(core_payload.get("doi") or "").strip()[:160] or None
                            arxiv_m = re.search(
                                r"arxiv\.org/(?:pdf|abs)/(\d{4}\.\d{4,5}(?:v\d+)?)",
                                p_source_url or "",
                                re.IGNORECASE,
                            )
                            arxiv_val = arxiv_m.group(1)[:64] if arxiv_m else None
                            core_json_str = json.dumps(core_payload, ensure_ascii=False)

                            existing_global = (
                                write_db.query(GlobalMatrixCacheModel)
                                .filter(GlobalMatrixCacheModel.file_sha256 == p_sha256)
                                .first()
                            )
                            if existing_global:
                                existing_global.canonical_doi = doi_val
                                existing_global.arxiv_id = arxiv_val
                                existing_global.prompt_version = config.PROMPT_VERSION
                                existing_global.matrix_core_json = core_json_str
                                existing_global.verified_claims_count = verified_claims_cnt
                            else:
                                write_db.add(
                                    GlobalMatrixCacheModel(
                                        file_sha256=p_sha256,
                                        canonical_doi=doi_val,
                                        arxiv_id=arxiv_val,
                                        prompt_version=config.PROMPT_VERSION,
                                        matrix_core_json=core_json_str,
                                        verified_claims_count=verified_claims_cnt,
                                    )
                                )
                            try:
                                write_db.commit()
                            except IntegrityError:
                                write_db.rollback()

                        async with lock:
                            completed_count += 1
                            _update_progress(
                                write_db,
                                session_id,
                                "matrix",
                                max(12, int(completed_count / (total + 2) * 100)),
                                f"Verified matrix {completed_count} of {total} ({fname})",
                            )
                    finally:
                        write_db.close()
                    return matrix_dict

                except Exception as paper_exc:
                    logger.warning("Paper extraction failed for %s (id=%s): %s", fname, paper_id, paper_exc)
                    err_db = SessionLocal()
                    try:
                        p_err = err_db.query(PaperModel).filter(PaperModel.id == paper_id).first()
                        if p_err:
                            p_err.extraction_status = "failed"
                            p_err.extraction_error = (
                                str(paper_exc)
                                if isinstance(paper_exc, (ValueError, FileNotFoundError, AIProviderError, AIConfigurationError))
                                else "Extraction failed for this PDF."
                            )
                            err_db.commit()
                    finally:
                        err_db.close()
                    return None

        extracted_results = await asyncio.gather(*[_extract_one(pid) for pid in paper_ids])
        valid_matrices = [m for m in extracted_results if m is not None]
        failed_count = total - len(valid_matrices)

        if len(valid_matrices) < config.MIN_PAPERS:
            reasons = []
            diag_db = SessionLocal()
            try:
                for pid in paper_ids:
                    fresh_p = diag_db.query(PaperModel).filter(PaperModel.id == pid).first()
                    if fresh_p and fresh_p.extraction_status == "failed" and fresh_p.extraction_error:
                        reasons.append(f"{fresh_p.filename}: {fresh_p.extraction_error}")
            finally:
                diag_db.close()

            details_suffix = f" (Details: {'; '.join(reasons)})" if reasons else ""
            raise AIProviderError(
                f"At least {config.MIN_PAPERS} valid academic papers are required for cross-synthesis "
                f"({len(valid_matrices)} succeeded, {failed_count} failed).{details_suffix}"
            )

        prog_db = SessionLocal()
        try:
            _update_progress(
                prog_db,
                session_id,
                "synthesis",
                int(total / (total + 2) * 100),
                f"Cross-synthesizing {len(valid_matrices)} papers into Clusters, Disagreements, and Research Gaps...",
            )
        finally:
            prog_db.close()

        with confidential_ai_context(session_is_confidential):
            synthesis_dict, syn_metrics = await provider.synthesize(valid_matrices, session_topic)
            usage_accum.append(syn_metrics)

            prog_db = SessionLocal()
            try:
                _update_progress(
                    prog_db,
                    session_id,
                    "hypothesis",
                    int((total + 1) / (total + 2) * 100),
                    "Formulating Tentative Hypothesis and measurable Research Objectives...",
                )
            finally:
                prog_db.close()

            hypothesis_dict, hyp_metrics = await provider.hypothesize(
                valid_matrices, synthesis_dict, session_topic
            )
            usage_accum.append(hyp_metrics)

            stress_dict = None
            if session_mode == "full" and run_stress_test:
                prog_db = SessionLocal()
                try:
                    _update_progress(
                        prog_db,
                        session_id,
                        "stress_test",
                        95,
                        "Running 'Devil's Advocate' peer-review stress test...",
                    )
                finally:
                    prog_db.close()
                stress_dict, stress_metrics = await provider.stress_test(
                    valid_matrices, synthesis_dict, hypothesis_dict, session_topic
                )
                usage_accum.append(stress_metrics)

        final_db = SessionLocal()
        try:
            session_obj = final_db.query(SessionModel).filter(SessionModel.id == session_id).first()
            if not session_obj:
                raise ValueError("Session not found on completion.")
            ext_models_used = [
                m_u.model_name
                for m_u in usage_accum
                if m_u.stage in {"matrix", "matrix_scanned", "extract_matrix"} and m_u.model_name
            ]
            for m_usage in usage_accum:
                _record_usage(final_db, session_obj, m_usage)

            session_obj.clusters_json = json.dumps(synthesis_dict.get("clusters", []), ensure_ascii=False)
            session_obj.disagreements_json = json.dumps(synthesis_dict.get("disagreements", []), ensure_ascii=False)
            session_obj.gaps_json = json.dumps(synthesis_dict.get("gaps", []), ensure_ascii=False)
            session_obj.hypothesis_json = json.dumps(hypothesis_dict, ensure_ascii=False)
            session_obj.stress_test_json = json.dumps(stress_dict, ensure_ascii=False) if stress_dict else None
            session_obj.synthesis_stale = False
            session_obj.prompt_version = config.PROMPT_VERSION
            session_obj.extraction_model = str(ext_models_used[0] if ext_models_used else config.EXTRACTION_MODEL)[:128]
            session_obj.synthesis_model = str(syn_metrics.model_name or config.SYNTHESIS_MODEL)[:128]

            if failed_count > 0:
                session_obj.status = "partial"
                session_obj.error_message = f"{failed_count} paper(s) could not be extracted; synthesized {len(valid_matrices)} valid papers."
            else:
                session_obj.status = "done"
                session_obj.error_message = None

            session_obj.progress_step = "done"
            session_obj.progress_percent = 100
            session_obj.progress_message = "Analysis complete."
            final_db.commit()
            final_db.refresh(session_obj)
            return serialize_session_results(session_obj)
        finally:
            final_db.close()

    except Exception as exc:
        logger.error("Session %s pipeline failed: %s", session_id, exc)
        err_db = SessionLocal()
        try:
            session_obj = err_db.query(SessionModel).filter(SessionModel.id == session_id).first()
            if session_obj:
                refund_session_entitlement(err_db, session_obj)
                safe_msg = (
                    str(exc)
                    if isinstance(exc, (AIConfigurationError, AIProviderError, ValueError, FileNotFoundError))
                    else "An unexpected error occurred during analysis. Your credit/trial has been refunded."
                )
                session_obj.status = "error"
                session_obj.error_message = safe_msg
                session_obj.progress_step = "error"
                session_obj.progress_percent = 0
                session_obj.progress_message = safe_msg
                err_db.commit()
        finally:
            err_db.close()
        raise


@router.post("/sessions/{session_id}/analyze")
@router.post("/{session_id}/analyze", include_in_schema=False)
async def analyze_session(
    session_id: str,
    request: Request,
    req: AnalyzeRequest = AnalyzeRequest(),
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Validates papers & entitlements, then executes or enqueues the 3-stage literature review pipeline."""
    rate_limiter.check("session_analyze", current_user.id, limit=6, window_seconds=60)
    session_obj = get_owned_session_or_404(db, session_id, current_user.id)

    if session_obj.status == "processing" and _is_session_task_running(session_id):
        return serialize_session_results(session_obj)

    papers = list(session_obj.papers)
    if len(papers) < config.MIN_PAPERS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"At least {config.MIN_PAPERS} papers are required for cross-synthesis. Currently uploaded: {len(papers)}.",
        )

    topic_changed = False
    if req.topic and req.topic.strip() and req.topic.strip() != session_obj.topic:
        session_obj.topic = req.topic.strip()
        topic_changed = True

    if req.mode in {"quick", "full"} and req.mode != session_obj.mode and not session_obj.entitlement_consumed:
        max_quick = get_quota_limit("max_papers_quick", db) or config.MAX_PAPERS_QUICK
        if req.mode == "quick" and len(papers) > max_quick:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Quick Mode allows at most {max_quick} papers. Remove extra papers or run Full Mode.",
            )
        session_obj.mode = req.mode
        is_full = req.mode == "full"
        is_vip = current_user.role == "admin" or config.is_full_access_vip_email(current_user.email)
        session_obj.reruns_remaining = 99 if is_vip else (config.DEFAULT_FULL_MODE_RERUNS if is_full else 0)
        session_obj.stress_tests_remaining = 99 if is_vip else (config.DEFAULT_STRESS_TEST_RUNS if is_full else 0)
        session_obj.custom_queries_remaining = (
            99
            if is_vip
            else (
                get_quota_limit("default_full_custom_queries", db)
                if is_full
                else get_quota_limit("default_quick_custom_queries", db)
            )
        )

    if (
        not topic_changed
        and not session_obj.synthesis_stale
        and session_obj.clusters_json
        and session_obj.hypothesis_json
        and all(p.matrix_json and p.extraction_status == "done" for p in papers)
    ):
        session_obj.status = "done"
        db.commit()
        return serialize_session_results(session_obj)

    provider = get_ai_provider()
    if not provider.is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI analysis engine is not configured on this server (missing GEMINI_API_KEY).",
        )

    entitlement_src = (
        session_obj.entitlement_source or "already_entitled"
        if session_obj.entitlement_consumed
        else reserve_session_entitlement(db, current_user, session_obj)
    )
    session_obj.status = "processing"
    session_obj.error_message = None
    session_obj.progress_step = "starting"
    session_obj.progress_percent = 8
    session_obj.progress_message = f"Starting parallel extraction across {len(papers)} papers..."
    record_audit_log(
        db,
        action="session_analyzed",
        user_id=current_user.id,
        target_type="session",
        target_id=session_id,
        ip_address=get_client_ip(request),
        metadata={"mode": session_obj.mode, "papers": len(papers), "entitlement": entitlement_src},
    )
    db.commit()
    db.refresh(session_obj)

    if req.async_mode:
        _spawn_pipeline_task(session_id, req.run_stress_test)
        return serialize_session_results(session_obj)

    try:
        return await _run_pipeline_task(session_id, req.run_stress_test)
    except AIConfigurationError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except AIProviderError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Analysis failed.") from exc


@router.post("/sessions/{session_id}/resynthesize")
@router.post("/{session_id}/resynthesize", include_in_schema=False)
async def resynthesize_session(
    session_id: str,
    req: ResynthesizeRequest,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Re-runs Cross-Synthesis & Hypothesis on cached matrices using one of the 2 free Full-Mode reruns."""
    rate_limiter.check("session_resynth", current_user.id, limit=8, window_seconds=60)
    session_obj = get_owned_session_or_404(db, session_id, current_user.id)

    is_admin = current_user.role == "admin" or config.is_admin_bootstrap_email(current_user.email)
    missing_synthesis_or_hyp = (
        not session_obj.clusters_json
        or session_obj.clusters_json.strip() in {"", "[]", "null"}
        or not session_obj.hypothesis_json
    )
    if not is_admin and session_obj.reruns_remaining <= 0 and not missing_synthesis_or_hyp:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No free re-synthesis runs remaining for this session.",
        )

    papers = list(session_obj.papers)
    if len(papers) < config.MIN_PAPERS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"At least {config.MIN_PAPERS} papers must remain in the session to re-synthesize.",
        )

    matrices = [json.loads(p.matrix_json) for p in papers if p.matrix_json]
    if len(matrices) < config.MIN_PAPERS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cached paper matrices not found. Run initial analysis first.",
        )

    provider = get_ai_provider()
    if not provider.is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI analysis engine is not configured on this server.",
        )

    if req.topic and req.topic.strip():
        session_obj.topic = req.topic.strip()

    try:
        synthesis_dict, syn_m = await provider.synthesize(matrices, session_obj.topic)
        hypothesis_dict, hyp_m = await provider.hypothesize(matrices, synthesis_dict, session_obj.topic)
    except AIProviderError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    _record_usage(db, session_obj, syn_m)
    _record_usage(db, session_obj, hyp_m)

    session_obj.clusters_json = json.dumps(synthesis_dict.get("clusters", []), ensure_ascii=False)
    session_obj.disagreements_json = json.dumps(synthesis_dict.get("disagreements", []), ensure_ascii=False)
    session_obj.gaps_json = json.dumps(synthesis_dict.get("gaps", []), ensure_ascii=False)
    session_obj.hypothesis_json = json.dumps(hypothesis_dict, ensure_ascii=False)
    session_obj.stress_test_json = None  # Clear stale peer-critique tied to old hypothesis
    session_obj.synthesis_stale = False
    if not missing_synthesis_or_hyp and not is_admin:
        session_obj.reruns_remaining -= 1
    elif is_admin and (session_obj.reruns_remaining or 0) < 99:
        session_obj.reruns_remaining = 99
    session_obj.status = "done"
    db.commit()
    db.refresh(session_obj)

    return serialize_session_results(session_obj)


@router.post("/sessions/{session_id}/stress-test")
@router.post("/{session_id}/stress-test", include_in_schema=False)
async def run_stress_test_endpoint(
    session_id: str,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Triggers or refreshes the 'Devil's Advocate' hypothesis stress-test (bounded per session)."""
    rate_limiter.check("session_stress", current_user.id, limit=6, window_seconds=60)
    session_obj = get_owned_session_or_404(db, session_id, current_user.id)

    is_admin = current_user.role == "admin" or config.is_admin_bootstrap_email(current_user.email)
    if session_obj.mode != "full" and not is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Devil's Advocate peer stress-test is available in Full Literature Review mode.",
        )
    if not is_admin and session_obj.stress_tests_remaining <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Maximum peer stress-test refreshes reached for this session.",
        )
    if not session_obj.hypothesis_json:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Generate a hypothesis before running the stress-test.",
        )

    provider = get_ai_provider()
    if not provider.is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI analysis engine is not configured on this server.",
        )

    matrices = [json.loads(p.matrix_json) for p in session_obj.papers if p.matrix_json]
    synthesis = {
        "clusters": json.loads(session_obj.clusters_json) if session_obj.clusters_json else [],
        "disagreements": json.loads(session_obj.disagreements_json) if session_obj.disagreements_json else [],
        "gaps": json.loads(session_obj.gaps_json) if session_obj.gaps_json else [],
    }
    hypothesis = json.loads(session_obj.hypothesis_json)

    try:
        stress_dict, stress_m = await provider.stress_test(matrices, synthesis, hypothesis, session_obj.topic)
    except AIProviderError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    _record_usage(db, session_obj, stress_m)
    session_obj.stress_test_json = json.dumps(stress_dict, ensure_ascii=False)
    if not is_admin:
        session_obj.stress_tests_remaining -= 1
    elif (session_obj.stress_tests_remaining or 0) < 99:
        session_obj.stress_tests_remaining = 99
    db.commit()
    db.refresh(session_obj)

    return {
        "session_id": session_id,
        "stress_tests_remaining": session_obj.stress_tests_remaining,
        "stress_test": stress_dict,
    }


@router.post("/sessions/{session_id}/custom-column")
async def generate_custom_column(
    session_id: str,
    req: CustomColumnRequest,
    request: Request,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    On-Demand Verified Custom Fact / Column Generator (Quick Mode & Full Mode):
    Stage 1 (CPU): Extracts top 3 relevant page snippets per paper via retrieval_index_service.
    Stage 2+3 (LLM + Lock 4): Batched Gemini/Groq extraction verified against stored page texts.
    """
    if not is_feature_enabled("custom_fact_columns_enabled", db):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Custom fact columns are currently disabled by administrator.",
        )
    rate_limiter.check("custom_column", current_user.id, limit=15, window_seconds=60)
    session_obj = get_owned_session_or_404(db, session_id, current_user.id)

    clean_query = (req.query or "").strip()
    if len(clean_query) < 2:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Custom query must be at least 2 characters.",
        )

    done_papers = [
        p
        for p in session_obj.papers
        if p.extraction_status == "done" and (p.page_texts_json or p.matrix_json)
    ]
    if len(done_papers) < 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="At least 1 extracted paper is required before generating a custom column.",
        )

    norm_q = re.sub(r"\s+", " ", clean_query.lower())
    query_hash = hashlib.sha256(norm_q.encode("utf-8")).hexdigest()

    existing_cols = [c for c in _safe_parse_json_list(session_obj.custom_columns_json) if isinstance(c, dict)]
    for col in existing_cols:
        col_norm = re.sub(r"\s+", " ", str(col.get("query") or "").strip().lower())
        if col.get("query_hash") == query_hash or (col_norm and col_norm == norm_q):
            if req.pin and not col.get("pinned"):
                col["pinned"] = True
                session_obj.custom_columns_json = json.dumps(existing_cols, ensure_ascii=False)
                db.commit()
            return {
                "ok": True,
                "cached": True,
                "session_id": session_obj.id,
                "column": col,
                **col,
                "custom_queries_remaining": session_obj.custom_queries_remaining,
                "studio_credits": int(current_user.studio_credits or 0),
                "custom_columns": existing_cols,
            }

    # Quota check: session allowance -> user studio_credits -> admin / VIP / active subscription
    has_session_quota = (session_obj.custom_queries_remaining or 0) > 0
    has_studio_credits = (current_user.studio_credits or 0) > 0
    is_admin_or_vip = (
        current_user.role == "admin"
        or config.is_admin_bootstrap_email(current_user.email)
        or config.is_full_access_vip_email(current_user.email)
    )
    has_active_sub = get_active_subscription(db, current_user.id) is not None
    is_privileged = is_admin_or_vip or has_active_sub
    if not (has_session_quota or has_studio_credits or is_privileged):
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=(
                "No custom fact query allowance or Studio credits remaining. "
                "Purchase a Studio Pass or Universal AI Top-Up Pack to continue."
            ),
        )

    provider = get_ai_provider()
    session_is_confidential = bool(getattr(session_obj, "is_confidential", False))

    # Zone 1 Blind-Key Lookup ((file_sha256, query_hash)) + Stage 1 (CPU) snippets for misses
    cached_rows_by_paper_id: Dict[int, Dict[str, Any]] = {}
    uncached_papers: List[PaperModel] = []
    paper_snippets: List[Dict[str, Any]] = []
    paper_page_texts: Dict[int, Dict[str, str]] = {}

    for p in done_papers:
        matrix_data = _safe_parse_json_dict(p.matrix_json)
        paper_title = matrix_data.get("paper_title") or p.filename
        pub_year = matrix_data.get("publication_year")
        paper_is_confidential = session_is_confidential or bool(getattr(p, "is_confidential", False))
        cached_fact = (
            None
            if paper_is_confidential
            else _lookup_global_custom_fact(db, getattr(p, "file_sha256", None), query_hash)
        )
        if cached_fact:
            cached_rows_by_paper_id[p.id] = {
                "paper_id": p.id,
                "paper_title": paper_title,
                "publication_year": pub_year,
                "extracted_value": cached_fact.get("extracted_value"),
                "units_or_context": cached_fact.get("units_or_context"),
                "source_page": cached_fact.get("source_page"),
                "verbatim_quote": cached_fact.get("verbatim_quote"),
                "verified": bool(cached_fact.get("verified")),
                "verification_status": cached_fact.get("verification_status"),
                "global_cache_hit": True,
            }
            continue

        uncached_papers.append(p)
        page_texts = _safe_parse_json_dict(p.page_texts_json)
        snippets = _extract_snippets_for_custom_query(page_texts, clean_query, max_snippets=3)
        if not snippets and (p.is_scanned or not page_texts or sum(len(str(v)) for v in page_texts.values()) < 50):
            summary_parts = []
            for k in (
                "paper_title",
                "core_method_or_approach",
                "dataset_or_domain",
                "evaluation_metrics",
                "key_results_or_findings",
                "stated_limitations",
                "negative_results_or_failures",
            ):
                val = matrix_data.get(k)
                if isinstance(val, dict) and val.get("value"):
                    summary_parts.append(f"{k}: {val['value']}")
                elif isinstance(val, str) and val.strip():
                    summary_parts.append(f"{k}: {val.strip()}")
            if summary_parts:
                snippets = [{"page": 1, "text": " | ".join(summary_parts)}]

        paper_snippets.append(
            {
                "paper_id": p.id,
                "paper_title": paper_title,
                "publication_year": pub_year,
                "snippets": snippets,
            }
        )
        paper_page_texts[p.id] = {str(k): str(v) for k, v in page_texts.items()}

    llm_rows_by_pid: Dict[int, Dict[str, Any]] = {}
    llm_summary: Optional[str] = None
    resolved_label = clean_query[:48].strip().title()

    if uncached_papers:
        if not provider.is_configured():
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="AI analysis engine is not configured on this server.",
            )
        # Stage 2+3: Batched AI extraction + Lock 4 verification on uncached papers only
        try:
            batch_out, metrics = await provider.extract_custom_column_batch(
                clean_query,
                paper_snippets,
                paper_page_texts,
            )
        except AIProviderError as exc:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

        _record_usage(db, session_obj, metrics)
        resolved_label = batch_out.get("column_label") or resolved_label
        llm_summary = batch_out.get("cross_paper_summary") or ""
        llm_rows_by_pid = {
            int(r["paper_id"]): {**r, "global_cache_hit": False}
            for r in (batch_out.get("rows") or [])
            if r.get("paper_id") is not None
        }
        if not session_is_confidential:
            for p in uncached_papers:
                if bool(getattr(p, "is_confidential", False)):
                    continue
                row = llm_rows_by_pid.get(p.id)
                if row:
                    _upsert_global_custom_fact(
                        db,
                        getattr(p, "file_sha256", None),
                        query_hash,
                        row,
                    )

    ordered_rows: List[Dict[str, Any]] = []
    for p in done_papers:
        if p.id in cached_rows_by_paper_id:
            ordered_rows.append(cached_rows_by_paper_id[p.id])
        elif p.id in llm_rows_by_pid:
            ordered_rows.append(llm_rows_by_pid[p.id])

    global_cache_hits = len(cached_rows_by_paper_id)
    cross_paper_summary = _build_custom_cross_paper_summary(
        resolved_label,
        ordered_rows,
        llm_summary=llm_summary,
        global_cache_hits=global_cache_hits,
    )

    # Decrement quota only after successful extraction (skip for admin/VIP/subscribers)
    if not is_privileged:
        if (session_obj.custom_queries_remaining or 0) > 0:
            session_obj.custom_queries_remaining -= 1
        elif (current_user.studio_credits or 0) > 0:
            current_user.studio_credits -= 1

    new_col = {
        "id": f"col_{uuid.uuid4().hex[:10]}",
        "query": clean_query,
        "query_hash": query_hash,
        "column_label": resolved_label,
        "cross_paper_summary": cross_paper_summary,
        "pinned": bool(req.pin),
        "global_cache_hits": global_cache_hits,
        "rows": ordered_rows,
        "created_at": utcnow().isoformat(),
    }
    existing_cols.append(new_col)
    session_obj.custom_columns_json = json.dumps(existing_cols, ensure_ascii=False)

    record_audit_log(
        db,
        action="custom_column_generated",
        user_id=current_user.id,
        target_type="session",
        target_id=session_id,
        ip_address=get_client_ip(request),
        metadata={
            "column_id": new_col["id"],
            "query": clean_query[:120],
            "pinned": new_col["pinned"],
            "global_cache_hits": global_cache_hits,
        },
    )
    db.commit()
    db.refresh(session_obj)
    db.refresh(current_user)

    return {
        "ok": True,
        "cached": False,
        "session_id": session_obj.id,
        "column": new_col,
        **new_col,
        "custom_queries_remaining": session_obj.custom_queries_remaining,
        "studio_credits": int(current_user.studio_credits or 0),
        "custom_columns": existing_cols,
    }


@router.post("/sessions/{session_id}/custom-column/{column_id}/pin")
def pin_custom_column(
    session_id: str,
    column_id: str,
    req: Optional[PinCustomColumnRequest] = Body(default=None),
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Toggles or explicitly sets the `pinned` flag on a generated custom column."""
    session_obj = get_owned_session_or_404(db, session_id, current_user.id)
    cols = [c for c in _safe_parse_json_list(session_obj.custom_columns_json) if isinstance(c, dict)]

    target_col = next((c for c in cols if c.get("id") == column_id), None)
    if not target_col:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Custom column not found.")

    if req is None or req.pinned is None:
        target_col["pinned"] = not bool(target_col.get("pinned"))
    else:
        target_col["pinned"] = bool(req.pinned)

    session_obj.custom_columns_json = json.dumps(cols, ensure_ascii=False)
    db.commit()
    return {
        "ok": True,
        "column_id": column_id,
        "pinned": target_col["pinned"],
        "column": target_col,
        "custom_columns": cols,
    }


@router.delete("/sessions/{session_id}/custom-column/{column_id}")
def delete_custom_column(
    session_id: str,
    column_id: str,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Removes a custom column from the session."""
    session_obj = get_owned_session_or_404(db, session_id, current_user.id)
    cols = [c for c in _safe_parse_json_list(session_obj.custom_columns_json) if isinstance(c, dict)]
    updated_cols = [c for c in cols if c.get("id") != column_id]
    if len(updated_cols) == len(cols):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Custom column not found.")

    session_obj.custom_columns_json = json.dumps(updated_cols, ensure_ascii=False)
    db.commit()
    return {
        "ok": True,
        "deleted_column_id": column_id,
        "custom_columns": updated_cols,
    }


@router.get("/sessions/latest")
@router.get("/latest-session", include_in_schema=False)
def get_latest_session(
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Returns the authenticated user's most recent session (strictly tenant-isolated)."""
    sess = (
        db.query(SessionModel)
        .filter(SessionModel.user_id == current_user.id)
        .order_by(SessionModel.created_at.desc())
        .first()
    )
    if not sess:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No sessions found for your account.")
    return serialize_session_results(sess)


@router.get("/sessions/{session_id}")
@router.get("/sessions/{session_id}/results", include_in_schema=False)
@router.get("/{session_id}/results", include_in_schema=False)
def get_session_results(
    session_id: str,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Returns full session results for the authenticated session owner."""
    session_obj = get_owned_session_or_404(db, session_id, current_user.id)
    return serialize_session_results(session_obj)


@router.get("/sessions/{session_id}/status")
@router.get("/{session_id}/status", include_in_schema=False)
async def get_session_status(
    session_id: str,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Lightweight (< 1 KB) DB-backed job progress endpoint with automatic orphan recovery."""
    sess = get_owned_session_or_404(db, session_id, current_user.id)
    counts = (
        db.query(
            func.count(PaperModel.id),
            func.sum(case((PaperModel.extraction_status == "done", 1), else_=0)),
        )
        .filter(PaperModel.session_id == session_id)
        .first()
    )
    total_papers = int(counts[0] or 0) if counts else 0
    completed_matrices = int(counts[1] or 0) if counts else 0
    percent = sess.progress_percent or 0
    if sess.status == "processing":
        if completed_matrices > 0 and total_papers > 0:
            percent = max(percent, int(completed_matrices / (total_papers + 2) * 100))
        if not _is_session_task_running(session_id) and total_papers >= config.MIN_PAPERS:
            logger.info("Resuming orphaned processing session %s on status poll", session_id)
            _spawn_pipeline_task(session_id, run_stress_test=(sess.mode == "full"))
    return {
        "session_id": sess.id,
        "status": sess.status,
        "step": sess.progress_step,
        "percent": percent,
        "message": sess.progress_message or "",
        "error_message": sess.error_message,
        "completed_matrices": completed_matrices,
        "total_papers": total_papers,
    }
