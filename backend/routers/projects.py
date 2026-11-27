"""Authenticated Research Project CRUD, Top-Down AI Blueprint, Bottom-Up Clustering, Meta-Synthesis & PRISMA Router."""

import asyncio
from datetime import timedelta
import hashlib
import json
import logging
import re
import uuid
from typing import Any, Dict, List, Optional, Set

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend import config
from backend.database import SessionLocal, get_db
from backend.models import (
    AIUsageLogModel,
    LibraryPaperModel,
    ManuscriptModel,
    PaperModel,
    PaperPassageModel,
    ResearchProjectModel,
    SessionModel,
    UserModel,
    utcnow,
)
from backend.security import get_client_ip, get_current_user, rate_limiter, record_audit_log
from backend.services.billing_service import get_active_subscription, reserve_session_entitlement
from backend.services.citation_service import generate_cite_key, parse_bibtex_or_ris
from backend.services.gemini_service import (
    AIConfigurationError,
    AIProviderError,
    build_usage_log_entry,
    get_ai_provider,
)
from backend.services.pdf_service import (
    process_and_trim_pdf_bytes,
    read_upload_bounded,
    sanitize_filename,
)
from backend.services.platform_config_service import get_quota_limit, is_feature_enabled
from backend.services.prisma_service import (
    build_prisma_2020_svg,
    build_prisma_protocol_summary,
    normalize_prisma_stats,
)
from backend.services.reference_enrichment_service import enrich_references_batch
from backend.services.retrieval_index_service import (
    cluster_papers_into_subtopics,
    index_library_paper_passages,
)
from backend.services.spreadsheet_import_service import parse_excel_or_csv_references
from backend.services.storage_service import get_storage
from backend.services.url_import_service import (
    build_academic_fallback_pdf_bytes,
    extract_pmcid_from_url_or_tags,
    fetch_academic_pdf_url,
    is_likely_direct_oa_pdf_url,
    resolve_and_fetch_oa_paper_pdf,
)

logger = logging.getLogger("scimatrix.projects")
router = APIRouter(prefix="/api/projects", tags=["projects"])
ACTIVE_PROJECT_BATCH_TASKS: Dict[str, asyncio.Task] = {}
ACTIVE_PROJECT_OA_INGEST_TASKS: Dict[str, asyncio.Task] = {}
PROJECT_OA_INGEST_STATUS: Dict[str, Dict[str, Any]] = {}


def recover_interrupted_project_batches() -> int:
    """Marks any stranded project batch runs as interrupted after server restart."""
    db = SessionLocal()
    recovered = 0
    try:
        rows = (
            db.query(ResearchProjectModel)
            .filter(ResearchProjectModel.batch_job_json.isnot(None))
            .all()
        )
        for proj in rows:
            st = _safe_json_loads(proj.batch_job_json, None)
            if isinstance(st, dict) and st.get("status") in {"running", "processing"}:
                st["status"] = "interrupted"
                st["active_bucket_id"] = None
                st["message"] = "Interrupted by server restart — click Run Batch to resume remaining sections."
                for it in st.get("items") or []:
                    if isinstance(it, dict) and it.get("status") in {"running", "processing", "queued"}:
                        it["status"] = "interrupted"
                        it["error"] = it.get("error") or "Interrupted by server restart."
                proj.batch_job_json = json.dumps(st, ensure_ascii=False)
                recovered += 1
        if recovered:
            db.commit()
            logger.warning("Recovered %d stranded project batch jobs on startup", recovered)
        return recovered
    finally:
        db.close()


def get_owned_project_or_404(db: Session, project_id: str, user_id: str) -> ResearchProjectModel:
    """Fetches a research project strictly scoped to the authenticated owner."""
    proj = (
        db.query(ResearchProjectModel)
        .filter(ResearchProjectModel.id == project_id, ResearchProjectModel.user_id == user_id)
        .first()
    )
    if not proj:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Research project not found.")
    return proj


class CreateProjectRequest(BaseModel):
    title: str = Field(..., min_length=2, max_length=240)
    overarching_topic: str = Field(..., min_length=3, max_length=500)
    subtopics: Optional[List[Dict[str, Any]]] = Field(default=None)


class UpdateProjectRequest(BaseModel):
    title: Optional[str] = Field(default=None, min_length=2, max_length=240)
    overarching_topic: Optional[str] = Field(default=None, min_length=3, max_length=500)
    subtopics: Optional[List[Dict[str, Any]]] = Field(default=None)
    prisma_stats: Optional[Dict[str, int]] = Field(default=None)


class BlueprintRequest(BaseModel):
    target_buckets: int = Field(default=4, ge=1, le=20)
    overarching_topic: Optional[str] = Field(default=None, max_length=500)


class AutoClusterRequest(BaseModel):
    max_bucket_size: int = Field(default=20, ge=2, le=50)


def _safe_json_loads(raw: Optional[str], default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return default


def _clean_doi(doi: Optional[str]) -> Optional[str]:
    if not doi:
        return None
    cleaned = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", str(doi).strip(), flags=re.IGNORECASE).strip().lower()
    return cleaned.rstrip(".,;)") or None


def _norm_title(title: Optional[str]) -> str:
    return re.sub(r"[^a-z0-9]", "", (title or "").lower())


def _library_pdf_storage_key(user_id: str, file_sha256: str) -> str:
    return f"library/{user_id}/{file_sha256}.pdf"


def _paper_has_oa_source(lp: LibraryPaperModel) -> bool:
    tags = _safe_json_loads(lp.tags_json, [])
    return bool(
        lp.arxiv_id
        or is_likely_direct_oa_pdf_url(lp.pdf_url)
        or extract_pmcid_from_url_or_tags(lp.pdf_url, tags)
    )


def _serialize_compact_library_paper(lp: LibraryPaperModel) -> Dict[str, Any]:
    pdf_status = "local" if lp.file_sha256 else ("oa" if _paper_has_oa_source(lp) else "missing")
    return {
        "id": lp.id,
        "cite_key": lp.cite_key,
        "title": lp.title,
        "authors": _safe_json_loads(lp.authors_json, []),
        "publication_year": lp.publication_year,
        "venue": lp.venue,
        "doi": lp.doi,
        "arxiv_id": lp.arxiv_id,
        "pdf_url": lp.pdf_url,
        "tier": lp.tier,
        "file_sha256": lp.file_sha256,
        "citation_count": getattr(lp, "citation_count", None),
        "has_abstract": bool(lp.abstract and str(lp.abstract).strip()),
        "pdf_status": pdf_status,
        "tags": _safe_json_loads(lp.tags_json, []),
    }


def _order_project_sessions(
    subtopics: List[Any],
    sess_rows: List[SessionModel],
) -> List[tuple[str, SessionModel]]:
    """Orders a project's sessions canonically: blueprint subtopics order first, then remaining sessions chronologically."""
    sess_by_id = {s.id: s for s in sess_rows}
    ordered: List[tuple[str, SessionModel]] = []
    seen_sids: Set[str] = set()
    for b in (subtopics or []):
        if not isinstance(b, dict):
            continue
        b_title = str(b.get("subtopic_title") or b.get("title") or "").strip()
        b_sid = b.get("session_id")
        matched = sess_by_id.get(b_sid) if b_sid else None
        if not matched and b_title:
            matched = next(
                (s for s in sess_rows if s.id not in seen_sids and (s.subtopic_label == b_title or s.topic == b_title)),
                None,
            )
        if matched and matched.id not in seen_sids:
            seen_sids.add(matched.id)
            ordered.append((b_title or matched.subtopic_label or matched.topic, matched))

    for s in sess_rows:
        if s.id not in seen_sids:
            seen_sids.add(s.id)
            ordered.append((s.subtopic_label or s.topic or f"Section ({s.id[:6]})", s))
    return ordered


def _serialize_project(
    db: Session,
    proj: ResearchProjectModel,
    include_details: bool = False,
) -> Dict[str, Any]:
    subtopics = _safe_json_loads(proj.subtopics_json, [])
    meta_synthesis = _safe_json_loads(proj.meta_synthesis_json, None)
    prisma_stats = normalize_prisma_stats(_safe_json_loads(proj.prisma_stats_json, {}))

    session_count = (
        db.query(func.count(SessionModel.id))
        .filter(SessionModel.project_id == proj.id, SessionModel.user_id == proj.user_id)
        .scalar()
        or 0
    )
    library_count = (
        db.query(func.count(LibraryPaperModel.id))
        .filter(LibraryPaperModel.project_id == proj.id, LibraryPaperModel.user_id == proj.user_id)
        .scalar()
        or 0
    )
    manuscript_count = (
        db.query(func.count(ManuscriptModel.id))
        .filter(ManuscriptModel.project_id == proj.id, ManuscriptModel.user_id == proj.user_id)
        .scalar()
        or 0
    )

    out: Dict[str, Any] = {
        "project_id": proj.id,
        "id": proj.id,
        "title": proj.title,
        "overarching_topic": proj.overarching_topic,
        "subtopics": subtopics,
        "meta_synthesis": meta_synthesis,
        "prisma_stats": prisma_stats,
        "ai_allocations_used": int(getattr(proj, "ai_allocations_used", 0) or 0),
        "batch_job": _safe_json_loads(getattr(proj, "batch_job_json", None), None),
        "counts": {
            "sessions": int(session_count),
            "library_papers": int(library_count),
            "manuscripts": int(manuscript_count),
            "subtopics": len(subtopics) if isinstance(subtopics, list) else 0,
        },
        "created_at": proj.created_at.isoformat() if proj.created_at else None,
        "updated_at": proj.updated_at.isoformat() if proj.updated_at else None,
    }

    if include_details:
        sess_rows = (
            db.query(SessionModel)
            .filter(SessionModel.project_id == proj.id, SessionModel.user_id == proj.user_id)
            .order_by(SessionModel.created_at.asc())
            .all()
        )
        ordered_sessions = _order_project_sessions(subtopics, sess_rows)
        out["sessions"] = [
            {
                "section_order": idx,
                "section_title": sec_label,
                "session_id": s.id,
                "topic": s.topic,
                "subtopic_label": s.subtopic_label,
                "mode": s.mode,
                "status": s.status,
                "paper_count": len(s.papers),
                "extracted_count": sum(1 for p in s.papers if p.extraction_status == "done"),
                "created_at": s.created_at.isoformat() if s.created_at else None,
            }
            for idx, (sec_label, s) in enumerate(ordered_sessions, start=1)
        ]
        lib_rows = (
            db.query(LibraryPaperModel)
            .filter(LibraryPaperModel.project_id == proj.id, LibraryPaperModel.user_id == proj.user_id)
            .order_by(LibraryPaperModel.created_at.asc())
            .all()
        )
        out["library_papers"] = [_serialize_compact_library_paper(lp) for lp in lib_rows]
        out["readiness_summary"] = {
            "total": len(lib_rows),
            "local_pdf": sum(1 for lp in lib_rows if lp.file_sha256),
            "oa_pdf": sum(1 for lp in lib_rows if not lp.file_sha256 and _paper_has_oa_source(lp)),
            "needs_pdf": sum(1 for lp in lib_rows if not lp.file_sha256 and not _paper_has_oa_source(lp)),
        }
        ms_rows = (
            db.query(ManuscriptModel)
            .filter(ManuscriptModel.project_id == proj.id, ManuscriptModel.user_id == proj.user_id)
            .order_by(ManuscriptModel.updated_at.desc())
            .all()
        )
        out["manuscripts"] = [
            {
                "manuscript_id": m.id,
                "title": m.title,
                "citation_style": m.citation_style,
                "word_count": m.word_count,
                "updated_at": m.updated_at.isoformat() if m.updated_at else None,
            }
            for m in ms_rows
        ]
    return out


@router.post("", status_code=status.HTTP_201_CREATED)
def create_project(
    req: CreateProjectRequest,
    request: Request,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Creates a new multi-sub-topic Research Project scoped to the authenticated user."""
    rate_limiter.check("project_create", current_user.id, limit=25, window_seconds=60)
    proj = ResearchProjectModel(
        id=str(uuid.uuid4()),
        user_id=current_user.id,
        title=req.title.strip(),
        overarching_topic=req.overarching_topic.strip(),
        subtopics_json=json.dumps(req.subtopics or [], ensure_ascii=False),
        prisma_stats_json=json.dumps(normalize_prisma_stats({}), ensure_ascii=False),
    )
    db.add(proj)
    record_audit_log(
        db,
        action="project_created",
        user_id=current_user.id,
        target_type="project",
        target_id=proj.id,
        ip_address=get_client_ip(request),
    )
    db.commit()
    db.refresh(proj)
    return _serialize_project(db, proj, include_details=True)


@router.get("")
def list_projects(
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Lists all Research Projects owned by the authenticated user."""
    rows = (
        db.query(ResearchProjectModel)
        .filter(ResearchProjectModel.user_id == current_user.id)
        .order_by(ResearchProjectModel.updated_at.desc())
        .all()
    )
    return {
        "total": len(rows),
        "projects": [_serialize_project(db, row, include_details=False) for row in rows],
    }


@router.get("/{project_id}")
def get_project(
    project_id: str,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retrieves full details of a user-owned Research Project."""
    proj = get_owned_project_or_404(db, project_id, current_user.id)
    return _serialize_project(db, proj, include_details=True)


@router.get("/{project_id}/overview")
def get_project_overview(
    project_id: str,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Aggregates complete section-wise Study Matrices, PDF visuals, Synthesis, and Hypotheses
    across all sessions linked to a Research Project so users can switch section matrices in 1 click.
    """
    from backend.routers.analysis import serialize_session_results

    proj = get_owned_project_or_404(db, project_id, current_user.id)
    proj_data = _serialize_project(db, proj, include_details=True)
    subtopics = proj_data.get("subtopics") or []

    sess_rows = (
        db.query(SessionModel)
        .filter(SessionModel.project_id == proj.id, SessionModel.user_id == current_user.id)
        .order_by(SessionModel.created_at.asc())
        .all()
    )
    ordered_sessions = _order_project_sessions(subtopics, sess_rows)

    sections_out: List[Dict[str, Any]] = []
    combined_matrices: List[Dict[str, Any]] = []
    combined_papers: List[Dict[str, Any]] = []
    completed_sections = 0

    for idx, (sec_label, sess) in enumerate(ordered_sessions, start=1):
        sess_payload = serialize_session_results(sess)
        mats = sess_payload.get("matrices") or []
        p_rows = sess_payload.get("papers") or []
        extracted_cnt = len(mats)
        if extracted_cnt > 0:
            completed_sections += 1

        annotated_papers: List[Dict[str, Any]] = []
        for p_item in p_rows:
            p_copy = dict(p_item)
            p_copy["session_id"] = sess.id
            p_copy["_section_label"] = sec_label
            annotated_papers.append(p_copy)
            if p_item.get("matrix"):
                combined_papers.append(p_copy)

        for m_item in mats:
            m_copy = dict(m_item)
            m_copy["_session_id"] = sess.id
            m_copy["_section_label"] = sec_label
            combined_matrices.append(m_copy)

        sess_payload_copy = dict(sess_payload)
        sess_payload_copy["papers"] = annotated_papers
        sections_out.append({
            "section_order": idx,
            "section_title": sec_label,
            "session_id": sess.id,
            "status": sess.status,
            "mode": sess.mode,
            "paper_count": len(p_rows),
            "extracted_count": extracted_cnt,
            "session_data": sess_payload_copy,
        })

    lib_rows = proj_data.get("library_papers") or []
    return {
        "project": proj_data,
        "summary": {
            "total_sections": len(sections_out),
            "completed_sections": completed_sections,
            "total_matrix_papers": len(combined_matrices),
            "total_library_papers": len(lib_rows),
            "tier1_count": sum(1 for lp in lib_rows if lp.get("tier") == "tier1_matrix"),
            "tier2_count": sum(1 for lp in lib_rows if lp.get("tier") == "tier2_fulltext"),
            "tier3_count": sum(1 for lp in lib_rows if lp.get("tier") == "tier3_metadata"),
            "has_meta_synthesis": bool(proj_data.get("meta_synthesis")),
        },
        "sections": sections_out,
        "combined_matrices": combined_matrices,
        "combined_papers": combined_papers,
        "meta_synthesis": proj_data.get("meta_synthesis"),
    }


@router.patch("/{project_id}")
def update_project(
    project_id: str,
    req: UpdateProjectRequest,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Updates project title, overarching topic, flexible 1..N sub-topic buckets, or PRISMA counters."""
    proj = get_owned_project_or_404(db, project_id, current_user.id)
    if req.title is not None:
        proj.title = req.title.strip()
    if req.overarching_topic is not None:
        proj.overarching_topic = req.overarching_topic.strip()
    if req.subtopics is not None:
        max_sections = max(1, get_quota_limit("max_sections_per_project", db) or 12)
        if len(req.subtopics) > max_sections:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"A project can contain at most {max_sections} sections.",
            )
        proj.subtopics_json = json.dumps(req.subtopics, ensure_ascii=False)
    if req.prisma_stats is not None:
        proj.prisma_stats_json = json.dumps(normalize_prisma_stats(req.prisma_stats), ensure_ascii=False)
    db.commit()
    db.refresh(proj)
    return _serialize_project(db, proj, include_details=True)


@router.delete("/{project_id}")
def delete_project(
    project_id: str,
    request: Request,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Deletes a user-owned Research Project (linked sessions/library papers preserve lifetime data)."""
    proj = get_owned_project_or_404(db, project_id, current_user.id)
    record_audit_log(
        db,
        action="project_deleted",
        user_id=current_user.id,
        target_type="project",
        target_id=project_id,
        ip_address=get_client_ip(request),
    )
    db.delete(proj)
    db.commit()
    return {"ok": True, "deleted_project_id": project_id}


@router.post("/{project_id}/blueprint")
async def generate_project_blueprint(
    project_id: str,
    req: BlueprintRequest = BlueprintRequest(),
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Top-Down AI Blueprint: proposes flexible `1..N` non-overlapping sub-topic buckets with tailored
    search queries and stores them in `subtopics_json`.
    """
    rate_limiter.check("project_blueprint", current_user.id, limit=15, window_seconds=60)
    proj = get_owned_project_or_404(db, project_id, current_user.id)

    provider = get_ai_provider()
    if not provider.is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI engine is not configured on this server.",
        )

    max_sections = max(1, get_quota_limit("max_sections_per_project", db) or 12)
    effective_buckets = min(int(req.target_buckets or 4), max_sections)
    topic = (req.overarching_topic or proj.overarching_topic).strip()
    try:
        raw_bp, metrics = await provider.generate_subtopic_blueprint(
            overarching_topic=topic,
            target_buckets=effective_buckets,
        )
    except AIConfigurationError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except AIProviderError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    raw_subtopics = list(raw_bp.get("subtopics") or [])[:effective_buckets]
    normalized_buckets: List[Dict[str, Any]] = []
    for idx, item in enumerate(raw_subtopics, start=1):
        normalized_buckets.append({
            "bucket_id": f"bucket_{idx}",
            "subtopic_title": item.get("subtopic_title") or f"Sub-Topic {idx}",
            "rationale": item.get("rationale") or "",
            "search_queries": list(item.get("search_queries") or []),
            "suggested_paper_cap": int(item.get("suggested_paper_cap") or config.MAX_PAPERS_FULL),
            "paper_ids": [],
        })

    proj.subtopics_json = json.dumps(normalized_buckets, ensure_ascii=False)
    db.add(
        build_usage_log_entry(
            user_id=current_user.id,
            session_id=None,
            metrics=metrics,
            status="ok",
        )
    )
    db.commit()
    db.refresh(proj)

    return {
        "project_id": proj.id,
        "overarching_topic": topic,
        "subtopics": normalized_buckets,
        "project": _serialize_project(db, proj, include_details=False),
    }


@router.post("/{project_id}/auto-cluster")
def auto_cluster_project_library(
    project_id: str,
    req: AutoClusterRequest = AutoClusterRequest(),
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Bottom-Up CPU TF-IDF Auto-Clustering of the project's Reference Library into
    coherent sub-topic buckets capped at `<= max_bucket_size` (default 20) papers. Zero LLM cost.
    """
    rate_limiter.check("project_cluster", current_user.id, limit=30, window_seconds=60)
    proj = get_owned_project_or_404(db, project_id, current_user.id)

    lib_rows = (
        db.query(LibraryPaperModel)
        .filter(
            LibraryPaperModel.project_id == proj.id,
            LibraryPaperModel.user_id == current_user.id,
        )
        .order_by(LibraryPaperModel.created_at.asc())
        .all()
    )

    if not lib_rows:
        proj.subtopics_json = json.dumps([], ensure_ascii=False)
        db.commit()
        return {
            "project_id": proj.id,
            "total_papers_clustered": 0,
            "buckets": [],
            "subtopics": [],
        }

    paper_dicts: List[Dict[str, Any]] = []
    for lp in lib_rows:
        paper_dicts.append({
            "id": lp.id,
            "library_paper_id": lp.id,
            "cite_key": lp.cite_key,
            "title": lp.title,
            "authors": _safe_json_loads(lp.authors_json, []),
            "publication_year": lp.publication_year,
            "venue": lp.venue,
            "doi": lp.doi,
            "tier": lp.tier,
            "abstract": lp.abstract or "",
            "tldr": lp.tldr or "",
            "tags": _safe_json_loads(lp.tags_json, []),
        })

    max_sections = max(1, get_quota_limit("max_sections_per_project", db) or 12)
    buckets = cluster_papers_into_subtopics(paper_dicts, max_bucket_size=req.max_bucket_size)[:max_sections]
    stored_subtopics = [
        {
            "bucket_id": b["bucket_id"],
            "subtopic_title": b["subtopic_title"],
            "rationale": b["rationale"],
            "paper_count": b["paper_count"],
            "paper_ids": b["paper_ids"],
            "top_keywords": b["top_keywords"],
            "suggested_paper_cap": b["suggested_paper_cap"],
        }
        for b in buckets
    ]
    proj.subtopics_json = json.dumps(stored_subtopics, ensure_ascii=False)
    db.commit()

    return {
        "project_id": proj.id,
        "total_papers_clustered": len(paper_dicts),
        "buckets": buckets,
        "subtopics": stored_subtopics,
    }


@router.post("/{project_id}/meta-synthesis")
async def run_project_meta_synthesis(
    project_id: str,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Cross-Sub-Topic Meta-Synthesis across 2+ completed sub-topic sessions inside a Project,
    synthesizing already-extracted JSON matrices without re-parsing any PDFs.
    """
    rate_limiter.check("project_meta_synth", current_user.id, limit=10, window_seconds=60)
    proj = get_owned_project_or_404(db, project_id, current_user.id)

    sessions = (
        db.query(SessionModel)
        .filter(
            SessionModel.project_id == proj.id,
            SessionModel.user_id == current_user.id,
        )
        .order_by(SessionModel.created_at.asc())
        .all()
    )

    completed_sessions: List[SessionModel] = []
    all_matrices: List[Dict[str, Any]] = []
    for sess in sessions:
        sess_matrices = []
        for p in sess.papers:
            if p.matrix_json:
                parsed = _safe_json_loads(p.matrix_json, None)
                if isinstance(parsed, dict):
                    parsed_copy = dict(parsed)
                    parsed_copy["subtopic_label"] = sess.subtopic_label or sess.topic
                    sess_matrices.append(parsed_copy)
        if sess_matrices and (sess.status in {"done", "partial"} or sess.clusters_json):
            completed_sessions.append(sess)
            all_matrices.extend(sess_matrices)

    if len(completed_sessions) < 2:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "At least 2 completed sub-topic sessions are required for Cross-Sub-Topic Meta-Synthesis. "
                f"Currently completed: {len(completed_sessions)}."
            ),
        )

    provider = get_ai_provider()
    if not provider.is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI engine is not configured on this server.",
        )

    try:
        meta_syn, metrics = await provider.synthesize(all_matrices, proj.overarching_topic)
    except AIConfigurationError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except AIProviderError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    proj.meta_synthesis_json = json.dumps(meta_syn, ensure_ascii=False)
    db.add(
        build_usage_log_entry(
            user_id=current_user.id,
            session_id=None,
            metrics=metrics,
            stage_override="meta_synthesis",
            status="ok",
        )
    )
    db.commit()
    db.refresh(proj)

    return {
        "project_id": proj.id,
        "sessions_synthesized": len(completed_sessions),
        "papers_synthesized": len(all_matrices),
        "meta_synthesis": meta_syn,
    }


@router.get("/{project_id}/prisma")
def get_project_prisma(
    project_id: str,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Generates PRISMA 2020 protocol summary and valid XML SVG flow diagram for the project."""
    proj = get_owned_project_or_404(db, project_id, current_user.id)
    raw_stats = _safe_json_loads(proj.prisma_stats_json, {})
    summary = build_prisma_protocol_summary(raw_stats)
    svg = build_prisma_2020_svg(summary["stats"])
    return {
        "project_id": proj.id,
        "prisma_stats": summary["stats"],
        "summary": summary,
        "svg": svg,
    }


# =====================================================================
# Multi-Section Report / Thesis Intake Hub, AI Allocator & Batch Queue
# =====================================================================

class AIAllocateSectionsRequest(BaseModel):
    overarching_topic: Optional[str] = Field(default=None, max_length=500)
    target_sections: Optional[int] = Field(default=None, ge=1, le=20)
    user_section_hints: Optional[List[str]] = Field(default=None)
    max_papers_per_section: int = Field(default=20, ge=2, le=50)


class MaterializeSectionRequest(BaseModel):
    allow_abstract_fallback: Optional[bool] = Field(default=None)
    is_confidential: bool = Field(default=False)


class RunBatchMatricesRequest(BaseModel):
    bucket_ids: Optional[List[str]] = Field(default=None)
    allow_abstract_fallback: Optional[bool] = Field(default=None)
    run_stress_test: bool = Field(default=True)
    is_confidential: bool = Field(default=False)


def _infer_pdf_title_and_year(page_texts: Dict[str, str], filename: str) -> tuple[str, Optional[int]]:
    p1 = (page_texts.get("1") or "").strip()
    stem = re.sub(r"[_\-]+", " ", str(filename or "").rsplit(".", 1)[0]).strip()
    title = stem.title() if stem else "Uploaded Paper"
    year: Optional[int] = None
    if p1:
        lines = [ln.strip() for ln in p1.splitlines() if ln.strip()]
        for ln in lines[:8]:
            if len(ln) >= 12 and not re.match(r"^(abstract|published|arxiv|doi|http|copyright)", ln, re.IGNORECASE):
                title = ln[:480]
                break
        ym = re.search(r"\b(19\d{2}|20\d{2})\b", p1[:1500])
        if ym:
            year = int(ym.group(1))
    return title, year


@router.post("/{project_id}/bulk-ingest")
async def bulk_ingest_project_sources(
    project_id: str,
    files: List[UploadFile] = File(...),
    is_confidential: bool = Form(default=False),
    enrich_metadata: bool = Form(default=True),
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Unified One-Input Dropzone accepting simultaneous `.pdf`, `.xlsx`, `.csv`/`.tsv`, `.ris`, and `.bib` files.
    Deduplicates and reconciles uploaded PDFs against Excel/RIS/Bib rows by DOI/title (upgrading Tier 3 -> Tier 2)
    and optionally enriches missing abstracts & OA PDF URLs via OpenAlex at zero LLM cost.
    """
    if not is_feature_enabled("multisection_intake_enabled", db):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Multi-section thesis intake is currently disabled by administrator.",
        )
    rate_limiter.check("project_bulk_ingest", current_user.id, limit=25, window_seconds=60)
    proj = get_owned_project_or_404(db, project_id, current_user.id)

    storage = get_storage()
    existing_rows = db.query(LibraryPaperModel).filter(LibraryPaperModel.user_id == current_user.id).all()
    existing_keys: Set[str] = {r.cite_key for r in existing_rows if r.cite_key}
    by_sha: Dict[str, LibraryPaperModel] = {r.file_sha256: r for r in existing_rows if r.file_sha256}
    by_doi: Dict[str, LibraryPaperModel] = {r.doi.lower(): r for r in existing_rows if r.doi}
    by_title: Dict[str, LibraryPaperModel] = {_norm_title(r.title): r for r in existing_rows if _norm_title(r.title)}

    parsed_ref_entries: List[Dict[str, Any]] = []
    parsed_pdfs: List[Dict[str, Any]] = []
    errors: List[str] = []
    detected_columns_all: Dict[str, str] = {}
    file_counts = {"pdf": 0, "spreadsheet": 0, "bib_ris": 0}

    for idx, up in enumerate(files, start=1):
        raw_name = up.filename or f"upload_{idx}"
        low = raw_name.lower()

        if low.endswith(".pdf"):
            try:
                pdf_bytes = await read_upload_bounded(up, max_mb=config.MAX_FILE_SIZE_MB)
                info = process_and_trim_pdf_bytes(pdf_bytes)
                info["filename"] = sanitize_filename(raw_name, fallback_index=idx)
                parsed_pdfs.append(info)
                file_counts["pdf"] += 1
            except ValueError as exc:
                errors.append(f"{raw_name}: {exc}")
        elif low.endswith((".xlsx", ".csv", ".tsv")):
            try:
                raw_bytes = await up.read()
                if len(raw_bytes) > 15 * 1024 * 1024:
                    raise ValueError("Spreadsheet exceeds 15 MB.")
                res = parse_excel_or_csv_references(raw_bytes, raw_name)
                parsed_ref_entries.extend(res["entries"])
                detected_columns_all.update(res.get("detected_columns") or {})
                file_counts["spreadsheet"] += 1
            except ValueError as exc:
                errors.append(f"{raw_name}: {exc}")
        elif low.endswith((".bib", ".bibtex", ".ris")):
            try:
                raw_bytes = await up.read()
                if len(raw_bytes) > 8 * 1024 * 1024:
                    raise ValueError("Bibliography file exceeds 8 MB.")
                txt = raw_bytes.decode("utf-8", errors="ignore")
                fmt = "ris" if low.endswith(".ris") else ("bib" if ".bib" in low else "auto")
                entries = parse_bibtex_or_ris(txt, fmt=fmt)
                parsed_ref_entries.extend(entries)
                file_counts["bib_ris"] += 1
            except ValueError as exc:
                errors.append(f"{raw_name}: {exc}")
        else:
            errors.append(f"{raw_name}: unsupported file type. Accepted: .pdf, .xlsx, .csv, .tsv, .ris, .bib.")

    if not parsed_ref_entries and not parsed_pdfs and errors:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="; ".join(errors[:5]))

    enrich_stats = {"doi_batches_queried": 0, "abstracts_filled": 0, "oa_pdfs_filled": 0}
    if enrich_metadata and parsed_ref_entries and not is_confidential:
        parsed_ref_entries, enrich_stats = await enrich_references_batch(parsed_ref_entries)

    added_refs = 0
    added_pdfs = 0
    matched_pdfs_to_refs = 0
    skipped_duplicates = 0

    # 1. Insert / attach metadata rows from Excel / CSV / RIS / BibTeX
    for entry in parsed_ref_entries:
        doi_clean = _clean_doi(entry.get("doi"))
        title_clean = str(entry.get("title") or "Untitled Paper").strip()[:500]
        tnorm = _norm_title(title_clean)

        existing = (by_doi.get(doi_clean) if doi_clean else None) or (by_title.get(tnorm) if tnorm else None)
        if existing:
            if not existing.project_id:
                existing.project_id = proj.id
            elif existing.project_id != proj.id:
                existing.project_id = proj.id
            if entry.get("abstract") and not existing.abstract:
                existing.abstract = entry["abstract"]
            if existing.pdf_url and not is_likely_direct_oa_pdf_url(existing.pdf_url):
                existing.pdf_url = None
            if entry.get("pdf_url") and not existing.pdf_url:
                existing.pdf_url = entry["pdf_url"][:512]
            if entry.get("tags"):
                merged_tags = list(_safe_json_loads(existing.tags_json, []))
                for tg in entry["tags"]:
                    if tg and tg not in merged_tags:
                        merged_tags.append(tg)
                existing.tags_json = json.dumps(merged_tags, ensure_ascii=False)
            if entry.get("citation_count") is not None and existing.citation_count is None:
                existing.citation_count = int(entry["citation_count"])
            skipped_duplicates += 1
            continue

        authors = entry.get("authors") or []
        year_val = entry.get("publication_year")
        cand_key = entry.get("cite_key") or ""
        if not cand_key or cand_key in existing_keys or cand_key.lower() in {k.lower() for k in existing_keys}:
            cand_key = generate_cite_key(title_clean, authors, year_val, existing_keys=existing_keys)
        existing_keys.add(cand_key)

        lp = LibraryPaperModel(
            id=str(uuid.uuid4()),
            user_id=current_user.id,
            project_id=proj.id,
            tier="tier3_metadata",
            cite_key=cand_key[:96],
            title=title_clean,
            authors_json=json.dumps(authors, ensure_ascii=False) if authors else None,
            publication_year=year_val,
            venue=str(entry.get("venue") or "")[:300] or None,
            doi=doi_clean,
            arxiv_id=str(entry.get("arxiv_id") or "")[:64] or None,
            openalex_id=str(entry.get("openalex_id") or "")[:128] or None,
            pdf_url=str(entry.get("pdf_url") or "")[:512] or None,
            abstract=entry.get("abstract"),
            citation_count=entry.get("citation_count"),
            is_confidential=bool(is_confidential),
            tags_json=json.dumps(entry.get("tags") or [], ensure_ascii=False) if entry.get("tags") else None,
        )
        db.add(lp)
        db.flush()
        index_library_paper_passages(db, lp, {}, abstract=entry.get("abstract") or "")
        if doi_clean:
            by_doi[doi_clean] = lp
        if tnorm:
            by_title[tnorm] = lp
        added_refs += 1

    # 2. Insert or reconcile PDFs (matching by SHA-256, extracted DOI, or Page-1 Title)
    for info in parsed_pdfs:
        sha = info["file_sha256"]
        fname = info["filename"]
        pdf_doi = _clean_doi(info.get("extracted_doi"))
        inferred_title, inferred_year = _infer_pdf_title_and_year(info["page_texts"], fname)
        tnorm = _norm_title(inferred_title)

        if sha in by_sha:
            existing_pdf = by_sha[sha]
            existing_pdf.project_id = proj.id
            if not existing_pdf.visual_assets_json:
                existing_pdf.visual_assets_json = json.dumps(info.get("visual_assets") or [], ensure_ascii=False)
            skipped_duplicates += 1
            continue

        # Reconcile against spreadsheet / RIS / BibTeX card by DOI or normalized title
        matched_ref = (by_doi.get(pdf_doi) if pdf_doi else None) or (by_title.get(tnorm) if tnorm else None)
        storage.put_bytes(
            _library_pdf_storage_key(current_user.id, sha),
            info["trimmed_bytes"],
            content_type="application/pdf",
        )
        vis_str = json.dumps(info.get("visual_assets") or [], ensure_ascii=False)

        if matched_ref:
            matched_ref.project_id = proj.id
            matched_ref.tier = "tier2_fulltext" if matched_ref.tier == "tier3_metadata" else matched_ref.tier
            matched_ref.file_sha256 = sha
            matched_ref.is_confidential = matched_ref.is_confidential or bool(is_confidential)
            matched_ref.visual_assets_json = vis_str
            if pdf_doi and not matched_ref.doi:
                matched_ref.doi = pdf_doi
            index_library_paper_passages(db, matched_ref, info["page_texts"], abstract=matched_ref.abstract or "")
            by_sha[sha] = matched_ref
            matched_pdfs_to_refs += 1
            continue

        cite_key = generate_cite_key(inferred_title, None, inferred_year, existing_keys=existing_keys)
        existing_keys.add(cite_key)
        lp = LibraryPaperModel(
            id=str(uuid.uuid4()),
            user_id=current_user.id,
            project_id=proj.id,
            tier="tier2_fulltext",
            cite_key=cite_key[:96],
            title=inferred_title[:500],
            publication_year=inferred_year,
            doi=pdf_doi,
            file_sha256=sha,
            is_confidential=bool(is_confidential),
            visual_assets_json=vis_str,
        )
        db.add(lp)
        db.flush()
        index_library_paper_passages(db, lp, info["page_texts"])
        by_sha[sha] = lp
        if pdf_doi:
            by_doi[pdf_doi] = lp
        if tnorm:
            by_title[tnorm] = lp
        added_pdfs += 1

    # Update PRISMA stats counters cleanly
    proj_lib = (
        db.query(LibraryPaperModel)
        .filter(LibraryPaperModel.project_id == proj.id, LibraryPaperModel.user_id == current_user.id)
        .all()
    )
    cur_prisma = normalize_prisma_stats(_safe_json_loads(proj.prisma_stats_json, {}))
    cur_prisma["records_identified"] = max(int(cur_prisma.get("records_identified") or 0), len(proj_lib) + skipped_duplicates)
    cur_prisma["duplicates_removed"] = int(cur_prisma.get("duplicates_removed") or 0) + skipped_duplicates
    cur_prisma["records_screened"] = len(proj_lib)
    proj.prisma_stats_json = json.dumps(cur_prisma, ensure_ascii=False)

    record_audit_log(
        db,
        action="project_bulk_ingested",
        user_id=current_user.id,
        target_type="project",
        target_id=proj.id,
        metadata={
            "added_refs": added_refs,
            "added_pdfs": added_pdfs,
            "matched_pdfs_to_refs": matched_pdfs_to_refs,
            "skipped_duplicates": skipped_duplicates,
        },
    )
    db.commit()
    db.refresh(proj)

    return {
        "project_id": proj.id,
        "files_processed": file_counts,
        "added_references": added_refs,
        "added_pdfs": added_pdfs,
        "matched_pdfs_to_refs": matched_pdfs_to_refs,
        "skipped_duplicates": skipped_duplicates,
        "detected_columns": detected_columns_all,
        "enrichment": enrich_stats,
        "errors": errors,
        "project": _serialize_project(db, proj, include_details=True),
    }


async def _refresh_project_library_oa_links(
    db: Session,
    proj: ResearchProjectModel,
    user_id: str,
) -> Dict[str, int]:
    """
    Cleans bogus non-PDF web landing URLs (e.g., consensus.app) on non-local project papers
    and re-queries OpenAlex in batches to populate real OA PDF URLs and PMCIDs.
    """
    rows = (
        db.query(LibraryPaperModel)
        .filter(
            LibraryPaperModel.project_id == proj.id,
            LibraryPaperModel.user_id == user_id,
            LibraryPaperModel.file_sha256.is_(None),
        )
        .all()
    )
    if not rows:
        return {"doi_batches_queried": 0, "abstracts_filled": 0, "oa_pdfs_filled": 0, "pmc_ids_filled": 0, "cleared_invalid_urls": 0}

    row_by_id: Dict[str, LibraryPaperModel] = {}
    batch_entries: List[Dict[str, Any]] = []
    cleared_conf = 0
    for lp in rows:
        if lp.pdf_url and not is_likely_direct_oa_pdf_url(lp.pdf_url):
            lp.pdf_url = None
            cleared_conf += 1
        if lp.is_confidential:
            continue
        row_by_id[lp.id] = lp
        batch_entries.append({
            "_lp_id": lp.id,
            "doi": lp.doi,
            "title": lp.title,
            "abstract": lp.abstract,
            "pdf_url": lp.pdf_url,
            "citation_count": lp.citation_count,
            "openalex_id": lp.openalex_id,
            "venue": lp.venue,
            "publication_year": lp.publication_year,
            "tags": _safe_json_loads(lp.tags_json, []),
        })

    stats = {"doi_batches_queried": 0, "abstracts_filled": 0, "oa_pdfs_filled": 0, "pmc_ids_filled": 0, "cleared_invalid_urls": cleared_conf}
    if batch_entries:
        enriched, estats = await enrich_references_batch(batch_entries, max_title_lookups=15)
        for k, v in estats.items():
            stats[k] = stats.get(k, 0) + v
        for e in enriched:
            lp = row_by_id.get(e["_lp_id"])
            if not lp:
                continue
            if e.get("pdf_url") and not lp.pdf_url:
                lp.pdf_url = e["pdf_url"][:512]
            if e.get("abstract") and not lp.abstract:
                lp.abstract = e["abstract"]
            if e.get("citation_count") is not None and lp.citation_count is None:
                lp.citation_count = int(e["citation_count"])
            if e.get("openalex_id") and not lp.openalex_id:
                lp.openalex_id = e["openalex_id"][:128]
            if e.get("venue") and not lp.venue:
                lp.venue = e["venue"][:300]
            if e.get("publication_year") and not lp.publication_year:
                lp.publication_year = int(e["publication_year"])
            if e.get("tags"):
                lp.tags_json = json.dumps(e["tags"], ensure_ascii=False)

    # Refresh per-bucket readiness counts so Section cards reflect true OA vs Needs PDF immediately
    all_lib = {
        r.id: r
        for r in db.query(LibraryPaperModel)
        .filter(LibraryPaperModel.project_id == proj.id, LibraryPaperModel.user_id == user_id)
        .all()
    }
    subtopics = _safe_json_loads(proj.subtopics_json, [])
    if isinstance(subtopics, list) and subtopics:
        for b in subtopics:
            cids = list(b.get("core_paper_ids") or b.get("paper_ids") or [])
            clps = [all_lib[cid] for cid in cids if cid in all_lib]
            b["readiness"] = {
                "local_pdf": sum(1 for lp in clps if lp.file_sha256),
                "oa_pdf": sum(1 for lp in clps if not lp.file_sha256 and _paper_has_oa_source(lp)),
                "needs_pdf": sum(1 for lp in clps if not lp.file_sha256 and not _paper_has_oa_source(lp)),
            }
        proj.subtopics_json = json.dumps(subtopics, ensure_ascii=False)

    db.flush()
    return stats


@router.post("/{project_id}/refresh-oa-links")
async def refresh_project_oa_links(
    project_id: str,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Cleans non-PDF web links and refreshes verified OA PDF URLs + NIH PMC full-text IDs for project papers."""
    rate_limiter.check("project_refresh_oa", current_user.id, limit=15, window_seconds=60)
    proj = get_owned_project_or_404(db, project_id, current_user.id)
    stats = await _refresh_project_library_oa_links(db, proj, current_user.id)
    db.commit()
    db.refresh(proj)
    return {
        "ok": True,
        "project_id": proj.id,
        "stats": stats,
        "project": _serialize_project(db, proj, include_details=True),
    }


def _sync_incorporated_pdfs_into_linked_sessions(
    db: Session,
    proj: ResearchProjectModel,
    user_id: str,
) -> int:
    """
    Recomputes bucket readiness counters and propagates newly downloaded local PDFs
    into already-materialized section sessions (with 0-byte storage deduplication).
    """
    subtopics = _safe_json_loads(proj.subtopics_json, [])
    if not isinstance(subtopics, list) or not subtopics:
        return 0

    all_lib = {
        r.id: r
        for r in db.query(LibraryPaperModel)
        .filter(LibraryPaperModel.project_id == proj.id, LibraryPaperModel.user_id == user_id)
        .all()
    }
    storage = get_storage()
    max_cap = get_quota_limit("max_papers_full", db)
    synced_count = 0

    for b in subtopics:
        core_ids = list(b.get("core_paper_ids") or b.get("paper_ids") or [])[:max_cap]
        core_lps = [all_lib[cid] for cid in core_ids if cid in all_lib]
        b["readiness"] = {
            "local_pdf": sum(1 for lp in core_lps if lp.file_sha256),
            "oa_pdf": sum(1 for lp in core_lps if not lp.file_sha256 and _paper_has_oa_source(lp)),
            "needs_pdf": sum(1 for lp in core_lps if not lp.file_sha256 and not _paper_has_oa_source(lp)),
        }

        sid = b.get("session_id")
        if not sid:
            continue
        sess = (
            db.query(SessionModel)
            .filter(SessionModel.id == sid, SessionModel.user_id == user_id)
            .first()
        )
        if not sess or sess.status == "processing":
            continue

        existing_papers = list(sess.papers)
        existing_shas = {p.file_sha256 for p in existing_papers if p.file_sha256}
        next_order = (max((p.upload_order for p in existing_papers), default=0)) + 1
        added_here = 0

        for lp in core_lps:
            if len(existing_papers) + added_here >= max_cap:
                break
            if not lp.file_sha256 or lp.file_sha256 in existing_shas:
                continue
            lib_key = _library_pdf_storage_key(user_id, lp.file_sha256)
            if not storage.exists(lib_key):
                continue

            raw_bytes = storage.get_bytes(lib_key)
            passages = (
                db.query(PaperPassageModel)
                .filter(PaperPassageModel.library_paper_id == lp.id, PaperPassageModel.user_id == user_id)
                .order_by(PaperPassageModel.source_page.asc(), PaperPassageModel.chunk_index.asc())
                .all()
            )
            page_texts: Dict[str, str] = {}
            if passages:
                pages_map: Dict[str, List[str]] = {}
                for pas in passages:
                    pages_map.setdefault(str(pas.source_page or 1), []).append(pas.passage_text)
                page_texts = {pg: "\n\n".join(chunks) for pg, chunks in pages_map.items()}
                total_pages = len(page_texts)
                pages_kept = total_pages
                pages_trimmed = 0
                appendices_kept = 0
                is_scanned = False
                visual_assets_raw = lp.visual_assets_json or "[]"
            else:
                pdf_info = process_and_trim_pdf_bytes(raw_bytes)
                page_texts = pdf_info["page_texts"]
                total_pages = pdf_info["total_pages"]
                pages_kept = pdf_info["pages_kept"]
                pages_trimmed = pdf_info["pages_trimmed"]
                appendices_kept = pdf_info["appendices_kept"]
                is_scanned = pdf_info["is_scanned"]
                visual_assets_raw = json.dumps(pdf_info.get("visual_assets") or [], ensure_ascii=False)

            fname = sanitize_filename(f"{lp.cite_key or lp.title[:48]}.pdf", fallback_index=next_order)
            db.add(
                PaperModel(
                    session_id=sess.id,
                    user_id=user_id,
                    filename=fname,
                    file_sha256=lp.file_sha256,
                    storage_key=lib_key,
                    file_size_bytes=len(raw_bytes),
                    source_url=lp.pdf_url,
                    is_confidential=bool(sess.is_confidential or lp.is_confidential),
                    total_pages=total_pages,
                    pages_kept=pages_kept,
                    pages_trimmed=pages_trimmed,
                    appendices_kept=appendices_kept,
                    is_scanned=is_scanned,
                    extraction_status="pending",
                    page_texts_json=json.dumps(page_texts, ensure_ascii=False),
                    visual_assets_json=visual_assets_raw,
                    upload_order=next_order,
                )
            )
            existing_shas.add(lp.file_sha256)
            next_order += 1
            added_here += 1
            synced_count += 1

    proj.subtopics_json = json.dumps(subtopics, ensure_ascii=False)
    db.flush()
    return synced_count


async def _incorporate_project_oa_task(
    project_id: str,
    user_id: str,
    candidate_ids: List[str],
) -> None:
    """
    Background worker that concurrently downloads & parses resolved OA PDFs / NIH BioC
    full-text documents into the user's Local Library Vault, demotes dead links honestly,
    and syncs incorporated papers into any linked section sessions.
    """
    status_obj = PROJECT_OA_INGEST_STATUS.setdefault(
        project_id,
        {
            "status": "running",
            "total": len(candidate_ids),
            "processed": 0,
            "incorporated": 0,
            "unavailable": 0,
            "synced_to_sessions": 0,
            "current_title": "",
            "failures": [],
        },
    )

    prep_db = SessionLocal()
    try:
        rows = (
            prep_db.query(LibraryPaperModel)
            .filter(
                LibraryPaperModel.project_id == project_id,
                LibraryPaperModel.user_id == user_id,
                LibraryPaperModel.id.in_(candidate_ids),
            )
            .all()
        )
        snapshots = [
            {
                "id": r.id,
                "title": r.title,
                "authors": _safe_json_loads(r.authors_json, []),
                "year": r.publication_year,
                "venue": r.venue,
                "doi": r.doi,
                "pdf_url": r.pdf_url,
                "arxiv_id": r.arxiv_id,
                "tags": _safe_json_loads(r.tags_json, []),
                "abstract": r.abstract,
            }
            for r in rows
        ]
    finally:
        prep_db.close()

    storage = get_storage()
    sem = asyncio.Semaphore(6)
    db_write_lock = asyncio.Lock()

    async def _process_one(item: Dict[str, Any]) -> None:
        lp_id = item["id"]
        async with sem:
            status_obj["current_title"] = item["title"] or ""
            try:
                _, pdf_bytes, _ = await resolve_and_fetch_oa_paper_pdf(
                    pdf_url=item["pdf_url"],
                    doi=item["doi"],
                    arxiv_id=item["arxiv_id"],
                    tags=item["tags"],
                    meta={
                        "title": item["title"],
                        "authors": item["authors"],
                        "year": item["year"],
                        "venue": item["venue"],
                        "doi": item["doi"],
                        "abstract": item["abstract"],
                    },
                    max_mb=config.MAX_FILE_SIZE_MB,
                )
                info = await asyncio.to_thread(process_and_trim_pdf_bytes, pdf_bytes)
                sha = info["file_sha256"]
                storage.put_bytes(
                    _library_pdf_storage_key(user_id, sha),
                    info["trimmed_bytes"],
                    content_type="application/pdf",
                )
                vis_str = json.dumps(info.get("visual_assets") or [], ensure_ascii=False)

                async with db_write_lock:
                    wdb = SessionLocal()
                    try:
                        lp = (
                            wdb.query(LibraryPaperModel)
                            .filter(LibraryPaperModel.id == lp_id, LibraryPaperModel.user_id == user_id)
                            .first()
                        )
                        if lp:
                            lp.file_sha256 = sha
                            if lp.tier == "tier3_metadata":
                                lp.tier = "tier2_fulltext"
                            lp.visual_assets_json = vis_str
                            index_library_paper_passages(
                                wdb,
                                lp,
                                info["page_texts"],
                                abstract=lp.abstract or "",
                            )
                            wdb.commit()
                    finally:
                        wdb.close()
                status_obj["incorporated"] += 1
            except Exception as exc:
                async with db_write_lock:
                    wdb = SessionLocal()
                    try:
                        lp = (
                            wdb.query(LibraryPaperModel)
                            .filter(LibraryPaperModel.id == lp_id, LibraryPaperModel.user_id == user_id)
                            .first()
                        )
                        if lp:
                            lp.pdf_url = None
                            clean_tags = [
                                t for t in _safe_json_loads(lp.tags_json, [])
                                if not str(t).lower().startswith(("pmcid:", "oa_alt:"))
                            ]
                            if "oa_unavailable" not in clean_tags:
                                clean_tags.append("oa_unavailable")
                            lp.tags_json = json.dumps(clean_tags, ensure_ascii=False)
                            wdb.commit()
                    finally:
                        wdb.close()
                status_obj["unavailable"] += 1
                if len(status_obj["failures"]) < 20:
                    status_obj["failures"].append({
                        "id": lp_id,
                        "title": (item["title"] or "")[:90],
                        "reason": str(exc)[:140],
                    })
            finally:
                status_obj["processed"] += 1

    try:
        if snapshots:
            await asyncio.gather(*(_process_one(it) for it in snapshots), return_exceptions=True)

        async with db_write_lock:
            sdb = SessionLocal()
            try:
                proj = (
                    sdb.query(ResearchProjectModel)
                    .filter(ResearchProjectModel.id == project_id, ResearchProjectModel.user_id == user_id)
                    .first()
                )
                if proj:
                    synced = _sync_incorporated_pdfs_into_linked_sessions(sdb, proj, user_id)
                    sdb.commit()
                    status_obj["synced_to_sessions"] = synced
            finally:
                sdb.close()
        status_obj["status"] = "completed"
        status_obj["current_title"] = ""
    except Exception as exc:
        logger.exception("Project OA PDF incorporation failed for %s: %s", project_id, exc)
        status_obj["status"] = "error"
        status_obj["error_message"] = str(exc)[:240]
        status_obj["current_title"] = ""
    finally:
        ACTIVE_PROJECT_OA_INGEST_TASKS.pop(project_id, None)


@router.post("/{project_id}/incorporate-oa-pdfs", status_code=status.HTTP_202_ACCEPTED)
async def incorporate_project_oa_pdfs(
    project_id: str,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    One-click download of all resolved Open-Access PDFs and NIH BioC PMC full-text documents
    into the project's Local PDF Vault + linked section sessions.
    """
    rate_limiter.check("project_incorporate_oa", current_user.id, limit=15, window_seconds=60)
    proj = get_owned_project_or_404(db, project_id, current_user.id)

    existing_task = ACTIVE_PROJECT_OA_INGEST_TASKS.get(proj.id)
    if existing_task and not existing_task.done():
        return {
            "ok": True,
            "project_id": proj.id,
            "job": PROJECT_OA_INGEST_STATUS.get(proj.id),
        }

    lib_rows = (
        db.query(LibraryPaperModel)
        .filter(
            LibraryPaperModel.project_id == proj.id,
            LibraryPaperModel.user_id == current_user.id,
            LibraryPaperModel.file_sha256.is_(None),
        )
        .all()
    )
    candidate_ids = [
        lp.id for lp in lib_rows if not lp.is_confidential and _paper_has_oa_source(lp)
    ]
    if not candidate_ids:
        job = {
            "status": "completed",
            "total": 0,
            "processed": 0,
            "incorporated": 0,
            "unavailable": 0,
            "synced_to_sessions": 0,
            "current_title": "",
            "failures": [],
        }
        PROJECT_OA_INGEST_STATUS[proj.id] = job
        return {
            "ok": True,
            "project_id": proj.id,
            "job": job,
            "project": _serialize_project(db, proj, include_details=True),
        }

    job_state = {
        "status": "running",
        "total": len(candidate_ids),
        "processed": 0,
        "incorporated": 0,
        "unavailable": 0,
        "synced_to_sessions": 0,
        "current_title": "",
        "failures": [],
    }
    PROJECT_OA_INGEST_STATUS[proj.id] = job_state
    task = asyncio.create_task(_incorporate_project_oa_task(proj.id, current_user.id, candidate_ids))
    ACTIVE_PROJECT_OA_INGEST_TASKS[proj.id] = task

    return {
        "ok": True,
        "project_id": proj.id,
        "job": job_state,
    }


@router.get("/{project_id}/incorporate-oa-status")
def get_project_incorporate_oa_status(
    project_id: str,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Returns live progress and refreshed project counts during OA PDF incorporation."""
    raw_job = PROJECT_OA_INGEST_STATUS.get(project_id)
    job = (
        {
            **raw_job,
            "failures": list(raw_job.get("failures") or []),
        }
        if raw_job
        else {
            "status": "idle",
            "total": 0,
            "processed": 0,
            "incorporated": 0,
            "unavailable": 0,
            "synced_to_sessions": 0,
            "current_title": "",
            "failures": [],
        }
    )
    proj = get_owned_project_or_404(db, project_id, current_user.id)
    return {
        "project_id": proj.id,
        "job": job,
        "project": _serialize_project(db, proj, include_details=True),
    }


@router.post("/{project_id}/ai-allocate-sections")
async def ai_allocate_project_sections(
    project_id: str,
    req: AIAllocateSectionsRequest = AIAllocateSectionsRequest(),
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Hybrid AI Section Architect & <=20-Paper Allocator:
    Proposes coherent report/thesis sections and allocates all project library papers into
    Core Matrix slots (<= max_papers_per_section, prioritizing Local/OA PDFs) + Supporting Tier 2/3 citations.
    Grants 1st allocation per project free (configurable), then consumes `1 studio_credit` unless VIP/Admin/Studio Pass.
    """
    if not is_feature_enabled("multisection_intake_enabled", db):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Multi-section thesis allocation is currently disabled by administrator.",
        )
    rate_limiter.check("project_ai_allocate", current_user.id, limit=15, window_seconds=60)
    proj = get_owned_project_or_404(db, project_id, current_user.id)

    lib_rows = (
        db.query(LibraryPaperModel)
        .filter(LibraryPaperModel.project_id == proj.id, LibraryPaperModel.user_id == current_user.id)
        .order_by(LibraryPaperModel.created_at.asc())
        .all()
    )
    if not lib_rows:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Upload at least 2 PDFs or references into this project before allocating sections.",
        )

    is_vip_or_admin = current_user.role == "admin" or config.is_full_access_vip_email(current_user.email)
    free_alloc_limit = get_quota_limit("free_ai_allocations_per_project", db)
    realloc_cost = get_quota_limit("reallocation_studio_credit_cost", db)
    cur_used = int(getattr(proj, "ai_allocations_used", 0) or 0)
    pass_exp = current_user.studio_pass_expires_at
    has_active_pass = pass_exp is not None and (
        (pass_exp.replace(tzinfo=utcnow().tzinfo) if pass_exp.tzinfo is None else pass_exp) > utcnow()
    )

    credit_charged = 0
    if not is_vip_or_admin and not has_active_pass and cur_used >= free_alloc_limit and realloc_cost > 0:
        if (current_user.studio_credits or 0) < realloc_cost:
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail=(
                    f"Free AI allocation for this project already used ({cur_used}/{free_alloc_limit}). "
                    f"Re-allocating sections requires {realloc_cost} Studio Credit or an active Studio Pass."
                ),
            )
        credit_charged = realloc_cost

    provider = get_ai_provider()
    if not provider.is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI engine is not configured on this server.",
        )

    max_cap = min(int(req.max_papers_per_section or 20), get_quota_limit("max_papers_full", db))
    max_sections = max(1, get_quota_limit("max_sections_per_project", db) or 12)
    eff_target_sections = min(int(req.target_sections), max_sections) if req.target_sections else None
    catalog: List[Dict[str, Any]] = []
    for lp in lib_rows:
        tags = _safe_json_loads(lp.tags_json, [])
        sec_hint = next((str(t).replace("section:", "", 1) for t in tags if str(t).startswith("section:")), None)
        catalog.append({
            "id": lp.id,
            "title": lp.title,
            "publication_year": lp.publication_year,
            "abstract": lp.abstract or "",
            "tldr": lp.tldr or "",
            "tags": tags,
            "section_hint": sec_hint,
            "has_local_pdf": bool(lp.file_sha256),
            "has_oa_pdf": _paper_has_oa_source(lp),
            "citation_count": getattr(lp, "citation_count", None) or 0,
        })

    topic = (req.overarching_topic or proj.overarching_topic).strip()
    try:
        alloc_out, metrics = await provider.allocate_papers_into_sections(
            overarching_topic=topic,
            papers_catalog=catalog,
            target_sections=eff_target_sections,
            user_section_hints=(req.user_section_hints[:max_sections] if req.user_section_hints else None),
            max_papers_per_section=max_cap,
        )
    except AIConfigurationError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except AIProviderError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    if credit_charged > 0:
        current_user.studio_credits = max(0, (current_user.studio_credits or 0) - credit_charged)

    existing_sessions = {
        s.subtopic_label: s.id
        for s in db.query(SessionModel)
        .filter(SessionModel.project_id == proj.id, SessionModel.user_id == current_user.id)
        .all()
        if s.subtopic_label
    }

    stored_sections: List[Dict[str, Any]] = []
    for idx, sec in enumerate((alloc_out.get("sections") or [])[:max_sections], start=1):
        core_lps = [lib_rows[pi] for pi in sec.get("core_paper_indices") or [] if 0 <= pi < len(lib_rows)]
        supp_lps = [lib_rows[pi] for pi in sec.get("supporting_paper_indices") or [] if 0 <= pi < len(lib_rows)]
        core_ids = [lp.id for lp in core_lps]
        supp_ids = [lp.id for lp in supp_lps]
        title_str = str(sec.get("subtopic_title") or f"Section {idx}").strip()
        readiness = {
            "local_pdf": sum(1 for lp in core_lps if lp.file_sha256),
            "oa_pdf": sum(1 for lp in core_lps if not lp.file_sha256 and _paper_has_oa_source(lp)),
            "needs_pdf": sum(1 for lp in core_lps if not lp.file_sha256 and not _paper_has_oa_source(lp)),
        }
        stored_sections.append({
            "bucket_id": f"section_{idx}_{uuid.uuid4().hex[:6]}",
            "section_order": idx,
            "subtopic_title": title_str,
            "scope_summary": sec.get("scope_summary") or "",
            "rationale": sec.get("rationale") or "",
            "search_queries": list(sec.get("search_queries") or []),
            "suggested_paper_cap": max_cap,
            "core_paper_ids": core_ids,
            "supporting_paper_ids": supp_ids,
            "paper_ids": core_ids,
            "paper_count": len(core_ids),
            "supporting_count": len(supp_ids),
            "readiness": readiness,
            "session_id": existing_sessions.get(title_str),
        })

    proj.subtopics_json = json.dumps(stored_sections, ensure_ascii=False)
    proj.ai_allocations_used = cur_used + 1
    db.add(
        build_usage_log_entry(
            user_id=current_user.id,
            session_id=None,
            metrics=metrics,
            status="ok",
        )
    )
    db.commit()
    db.refresh(proj)

    return {
        "project_id": proj.id,
        "credit_charged": credit_charged,
        "studio_credits_remaining": current_user.studio_credits,
        "subtopics": stored_sections,
        "project": _serialize_project(db, proj, include_details=True),
    }


async def _materialize_bucket_session(
    db: Session,
    proj: ResearchProjectModel,
    user: UserModel,
    bucket_idx: int,
    subtopics: List[Dict[str, Any]],
    allow_abstract_fallback: bool = False,
    is_confidential: bool = False,
) -> Dict[str, Any]:
    bucket = dict(subtopics[bucket_idx])
    sub_title = str(bucket.get("subtopic_title") or f"Section {bucket_idx + 1}").strip()[:160]
    max_cap = get_quota_limit("max_papers_full", db)
    is_vip = config.is_full_access_vip_email(user.email) or user.role == "admin"

    sess: Optional[SessionModel] = None
    if bucket.get("session_id"):
        sess = (
            db.query(SessionModel)
            .filter(SessionModel.id == bucket["session_id"], SessionModel.user_id == user.id)
            .first()
        )
    if not sess:
        sess = SessionModel(
            id=str(uuid.uuid4()),
            user_id=user.id,
            project_id=proj.id,
            subtopic_label=sub_title,
            topic=sub_title,
            mode="full",
            status="draft",
            is_confidential=bool(is_confidential),
            reruns_remaining=99 if is_vip else config.DEFAULT_FULL_MODE_RERUNS,
            stress_tests_remaining=99 if is_vip else config.DEFAULT_STRESS_TEST_RUNS,
            custom_queries_remaining=99 if is_vip else get_quota_limit("default_full_custom_queries", db),
            pdf_expires_at=utcnow() + timedelta(days=get_quota_limit("pdf_retention_days", db)),
        )
        db.add(sess)
        db.flush()

    core_ids = list(bucket.get("core_paper_ids") or bucket.get("paper_ids") or [])[:max_cap]
    if not core_ids:
        return {
            "session": sess,
            "attached_count": 0,
            "missing_pdf_papers": [],
            "oa_fetch_failures": [],
        }

    lib_map = {
        lp.id: lp
        for lp in db.query(LibraryPaperModel)
        .filter(LibraryPaperModel.user_id == user.id, LibraryPaperModel.id.in_(core_ids))
        .all()
    }
    storage = get_storage()
    existing_papers = list(sess.papers)
    existing_shas = {p.file_sha256 for p in existing_papers}
    next_order = (max((p.upload_order for p in existing_papers), default=0)) + 1

    # Upgrade any legacy non-PDF landing URLs (e.g. consensus.app) via OpenAlex before fetching
    if not is_confidential:
        stale_lps: List[LibraryPaperModel] = []
        stale_entries: List[Dict[str, Any]] = []
        for cid in core_ids:
            lp = lib_map.get(cid)
            if not lp or lp.file_sha256 or lp.is_confidential:
                continue
            if lp.pdf_url and not is_likely_direct_oa_pdf_url(lp.pdf_url):
                lp.pdf_url = None
            if lp.doi and not _paper_has_oa_source(lp):
                stale_lps.append(lp)
                stale_entries.append({
                    "_lp_id": lp.id,
                    "doi": lp.doi,
                    "title": lp.title,
                    "abstract": lp.abstract,
                    "pdf_url": lp.pdf_url,
                    "citation_count": lp.citation_count,
                    "openalex_id": lp.openalex_id,
                    "venue": lp.venue,
                    "publication_year": lp.publication_year,
                    "tags": _safe_json_loads(lp.tags_json, []),
                })
        if stale_entries:
            enriched_stale, _ = await enrich_references_batch(stale_entries, max_title_lookups=0)
            by_id_stale = {lp.id: lp for lp in stale_lps}
            for e in enriched_stale:
                lp = by_id_stale.get(e["_lp_id"])
                if not lp:
                    continue
                if e.get("pdf_url") and not lp.pdf_url:
                    lp.pdf_url = e["pdf_url"][:512]
                if e.get("abstract") and not lp.abstract:
                    lp.abstract = e["abstract"]
                if e.get("tags"):
                    lp.tags_json = json.dumps(e["tags"], ensure_ascii=False)
            db.flush()

    # Pre-fetch any remote OA PDFs (or NIH BioC PMC full texts) concurrently before sequential DB writes
    oa_candidates: List[LibraryPaperModel] = []
    for cid in core_ids:
        lp = lib_map.get(cid)
        if not lp:
            continue
        lib_key = _library_pdf_storage_key(user.id, lp.file_sha256) if lp.file_sha256 else None
        if lib_key and storage.exists(lib_key):
            continue
        if _paper_has_oa_source(lp):
            oa_candidates.append(lp)

    oa_results: Dict[str, Dict[str, Any]] = {}
    oa_errors: Dict[str, str] = {}
    if oa_candidates:
        sem = asyncio.Semaphore(4)

        async def _fetch_oa(lp_item: LibraryPaperModel) -> None:
            async with sem:
                try:
                    dl_name, pdf_bytes, final_url = await resolve_and_fetch_oa_paper_pdf(
                        pdf_url=lp_item.pdf_url,
                        doi=lp_item.doi,
                        arxiv_id=lp_item.arxiv_id,
                        tags=_safe_json_loads(lp_item.tags_json, []),
                        meta={
                            "title": lp_item.title,
                            "authors": _safe_json_loads(lp_item.authors_json, []),
                            "year": lp_item.publication_year,
                            "venue": lp_item.venue,
                            "doi": lp_item.doi,
                            "abstract": lp_item.abstract,
                        },
                        max_mb=config.MAX_FILE_SIZE_MB,
                    )
                    info = process_and_trim_pdf_bytes(pdf_bytes)
                    oa_results[lp_item.id] = {
                        "filename": dl_name,
                        "info": info,
                        "source_url": final_url,
                    }
                except Exception as exc:
                    oa_errors[lp_item.id] = str(exc)

        await asyncio.gather(*(_fetch_oa(lp_item) for lp_item in oa_candidates), return_exceptions=True)

    attached_count = 0
    missing_pdf_papers: List[Dict[str, Any]] = []
    oa_fetch_failures: List[Dict[str, Any]] = []

    for cid in core_ids:
        if len(existing_papers) + attached_count >= max_cap:
            break
        lp = lib_map.get(cid)
        if not lp:
            continue
        if lp.file_sha256 and lp.file_sha256 in existing_shas:
            continue

        fname = sanitize_filename(f"{lp.cite_key or lp.title[:48]}.pdf", fallback_index=next_order)
        pdf_info: Optional[Dict[str, Any]] = None
        storage_key: Optional[str] = None
        file_size = 0
        source_url = lp.pdf_url

        # Path 1: Local PDF stored in Library Vault (share storage key = 0 byte duplication)
        lib_key = _library_pdf_storage_key(user.id, lp.file_sha256) if lp.file_sha256 else None
        if lib_key and storage.exists(lib_key):
            try:
                raw_bytes = storage.get_bytes(lib_key)
                pdf_info = process_and_trim_pdf_bytes(raw_bytes)
                storage_key = lib_key
                file_size = len(raw_bytes)
            except Exception:
                pdf_info = None

        # Path 2: Freshly downloaded OA PDF
        if pdf_info is None and lp.id in oa_results:
            oa_hit = oa_results[lp.id]
            pdf_info = oa_hit["info"]
            fname = oa_hit["filename"]
            source_url = oa_hit["source_url"]
            sha = pdf_info["file_sha256"]
            if sha in existing_shas:
                continue
            shared_key = _library_pdf_storage_key(user.id, sha)
            storage.put_bytes(shared_key, pdf_info["trimmed_bytes"], content_type="application/pdf")
            storage_key = shared_key
            file_size = len(pdf_info["trimmed_bytes"])
            lp.file_sha256 = sha
            lp.visual_assets_json = json.dumps(pdf_info.get("visual_assets") or [], ensure_ascii=False)
            if lp.tier == "tier3_metadata":
                lp.tier = "tier2_fulltext"
            index_library_paper_passages(db, lp, pdf_info["page_texts"], abstract=lp.abstract or "")

        # Path 3: Fallback to Tier 2 stored PaperPassageModel chunks if raw PDF binary was purged
        if pdf_info is None and lp.tier in {"tier1_matrix", "tier2_fulltext"}:
            passages = (
                db.query(PaperPassageModel)
                .filter(PaperPassageModel.library_paper_id == lp.id, PaperPassageModel.user_id == user.id)
                .order_by(PaperPassageModel.source_page.asc(), PaperPassageModel.chunk_index.asc())
                .all()
            )
            if passages:
                pages_map: Dict[str, List[str]] = {}
                for pas in passages:
                    pages_map.setdefault(str(pas.source_page or 1), []).append(pas.passage_text)
                reconstructed = {pg: "\n\n".join(chunks) for pg, chunks in pages_map.items()}
                syn_sha = lp.file_sha256 or hashlib.sha256(lp.id.encode("utf-8")).hexdigest()
                if syn_sha not in existing_shas:
                    pdf_info = {
                        "file_sha256": syn_sha,
                        "total_pages": len(reconstructed),
                        "pages_kept": len(reconstructed),
                        "pages_trimmed": 0,
                        "appendices_kept": 0,
                        "is_scanned": False,
                        "page_texts": reconstructed,
                        "visual_assets": _safe_json_loads(lp.visual_assets_json, []),
                    }

        # Path 4: Paywalled / Missing PDF -> either skip (default) or build honest Abstract-Only PDF if opted in
        if pdf_info is None:
            if lp.id in oa_errors:
                oa_fetch_failures.append({"id": lp.id, "title": lp.title, "reason": oa_errors[lp.id]})
            if allow_abstract_fallback and (lp.abstract or lp.tldr or lp.doi or lp.title):
                fb_name, fb_bytes = build_academic_fallback_pdf_bytes({
                    "title": lp.title,
                    "authors": _safe_json_loads(lp.authors_json, []),
                    "year": lp.publication_year,
                    "venue": lp.venue,
                    "doi": lp.doi,
                    "abstract": lp.abstract,
                    "tldr": lp.tldr,
                })
                pdf_info = process_and_trim_pdf_bytes(fb_bytes)
                fname = fb_name
                storage_key = f"sessions/{sess.id}/{uuid.uuid4().hex}_{fname}"
                storage.put_bytes(storage_key, pdf_info["trimmed_bytes"], content_type="application/pdf")
                file_size = len(pdf_info["trimmed_bytes"])
            else:
                missing_pdf_papers.append({
                    "id": lp.id,
                    "title": lp.title,
                    "doi": lp.doi,
                    "year": lp.publication_year,
                })
                continue

        sha_final = pdf_info["file_sha256"]
        if sha_final in existing_shas:
            continue
        existing_shas.add(sha_final)

        paper_row = PaperModel(
            session_id=sess.id,
            user_id=user.id,
            filename=fname,
            file_sha256=sha_final,
            storage_key=storage_key,
            file_size_bytes=file_size,
            source_url=source_url,
            is_confidential=bool(sess.is_confidential or lp.is_confidential),
            total_pages=pdf_info["total_pages"],
            pages_kept=pdf_info["pages_kept"],
            pages_trimmed=pdf_info["pages_trimmed"],
            appendices_kept=pdf_info["appendices_kept"],
            is_scanned=pdf_info["is_scanned"],
            extraction_status="pending",
            page_texts_json=json.dumps(pdf_info["page_texts"], ensure_ascii=False),
            visual_assets_json=json.dumps(pdf_info.get("visual_assets") or [], ensure_ascii=False),
            upload_order=next_order,
        )
        db.add(paper_row)
        next_order += 1
        attached_count += 1

    bucket["session_id"] = sess.id
    subtopics[bucket_idx] = bucket
    proj.subtopics_json = json.dumps(subtopics, ensure_ascii=False)
    db.flush()

    return {
        "session": sess,
        "attached_count": attached_count,
        "total_papers_in_session": len(existing_papers) + attached_count,
        "missing_pdf_papers": missing_pdf_papers,
        "oa_fetch_failures": oa_fetch_failures,
    }


def _find_bucket_idx(subtopics: List[Dict[str, Any]], bucket_id: str) -> int:
    for idx, b in enumerate(subtopics):
        if str(b.get("bucket_id") or b.get("id") or "") == bucket_id:
            return idx
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project section bucket not found.")


@router.post("/{project_id}/sections/{bucket_id}/materialize-session")
async def materialize_project_section_session(
    project_id: str,
    bucket_id: str,
    req: MaterializeSectionRequest = MaterializeSectionRequest(),
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Creates or populates a 20-paper Matrix `SessionModel` from a section's allocated Core papers."""
    from backend.routers.analysis import serialize_session_results

    proj = get_owned_project_or_404(db, project_id, current_user.id)
    subtopics = _safe_json_loads(proj.subtopics_json, [])
    if not isinstance(subtopics, list):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No sections found in this project.")
    b_idx = _find_bucket_idx(subtopics, bucket_id)

    eff_fallback = (
        req.allow_abstract_fallback
        if req.allow_abstract_fallback is not None
        else is_feature_enabled("abstract_fallback_default", db)
    )
    mat_res = await _materialize_bucket_session(
        db=db,
        proj=proj,
        user=current_user,
        bucket_idx=b_idx,
        subtopics=subtopics,
        allow_abstract_fallback=bool(eff_fallback),
        is_confidential=req.is_confidential,
    )
    db.commit()
    db.refresh(mat_res["session"])
    return {
        "ok": True,
        "project_id": proj.id,
        "bucket_id": bucket_id,
        "attached_count": mat_res["attached_count"],
        "total_papers": mat_res["total_papers_in_session"],
        "missing_pdf_papers": mat_res["missing_pdf_papers"],
        "oa_fetch_failures": mat_res["oa_fetch_failures"],
        "session": serialize_session_results(mat_res["session"]),
    }


@router.post("/{project_id}/sections/{bucket_id}/attach-pdf")
async def attach_pdf_to_section_paper(
    project_id: str,
    bucket_id: str,
    library_paper_id: str = Form(...),
    file: UploadFile = File(...),
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Uploads an institutional/local PDF onto a paywalled reference card inside a section."""
    proj = get_owned_project_or_404(db, project_id, current_user.id)
    subtopics = _safe_json_loads(proj.subtopics_json, [])
    b_idx = _find_bucket_idx(subtopics, bucket_id)
    bucket = subtopics[b_idx]

    lp = (
        db.query(LibraryPaperModel)
        .filter(LibraryPaperModel.id == library_paper_id, LibraryPaperModel.user_id == current_user.id)
        .first()
    )
    if not lp:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Library paper not found.")

    raw_name = file.filename or f"{lp.cite_key}.pdf"
    if not raw_name.lower().endswith(".pdf"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file must be a PDF.")

    try:
        pdf_bytes = await read_upload_bounded(file, max_mb=config.MAX_FILE_SIZE_MB)
        pdf_info = process_and_trim_pdf_bytes(pdf_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    sha = pdf_info["file_sha256"]
    shared_key = _library_pdf_storage_key(current_user.id, sha)
    get_storage().put_bytes(shared_key, pdf_info["trimmed_bytes"], content_type="application/pdf")

    lp.tier = "tier2_fulltext" if lp.tier == "tier3_metadata" else lp.tier
    lp.file_sha256 = sha
    lp.visual_assets_json = json.dumps(pdf_info.get("visual_assets") or [], ensure_ascii=False)
    index_library_paper_passages(db, lp, pdf_info["page_texts"], abstract=lp.abstract or "")

    # Also attach into already-materialized session if present
    sid = bucket.get("session_id")
    if sid:
        sess = db.query(SessionModel).filter(SessionModel.id == sid, SessionModel.user_id == current_user.id).first()
        if sess and sess.status != "processing":
            existing_papers = list(sess.papers)
            if not any(p.file_sha256 == sha for p in existing_papers) and len(existing_papers) < get_quota_limit("max_papers_full", db):
                next_order = (max((p.upload_order for p in existing_papers), default=0)) + 1
                db.add(
                    PaperModel(
                        session_id=sess.id,
                        user_id=current_user.id,
                        filename=sanitize_filename(raw_name, fallback_index=next_order),
                        file_sha256=sha,
                        storage_key=shared_key,
                        file_size_bytes=len(pdf_info["trimmed_bytes"]),
                        is_confidential=bool(sess.is_confidential or lp.is_confidential),
                        total_pages=pdf_info["total_pages"],
                        pages_kept=pdf_info["pages_kept"],
                        pages_trimmed=pdf_info["pages_trimmed"],
                        appendices_kept=pdf_info["appendices_kept"],
                        is_scanned=pdf_info["is_scanned"],
                        extraction_status="pending",
                        page_texts_json=json.dumps(pdf_info["page_texts"], ensure_ascii=False),
                        visual_assets_json=lp.visual_assets_json,
                        upload_order=next_order,
                    )
                )

    db.commit()
    return {
        "ok": True,
        "library_paper_id": lp.id,
        "paper": _serialize_compact_library_paper(lp),
    }


def _update_project_batch_state(
    project_id: str,
    updater,
) -> None:
    db = SessionLocal()
    try:
        proj = db.query(ResearchProjectModel).filter(ResearchProjectModel.id == project_id).first()
        if not proj:
            return
        state = _safe_json_loads(proj.batch_job_json, {}) or {}
        updater(state)
        proj.batch_job_json = json.dumps(state, ensure_ascii=False)
        db.commit()
    finally:
        db.close()


async def _run_project_batch_queue_task(
    project_id: str,
    user_id: str,
    queue_entries: List[Dict[str, Any]],
    run_stress_test: bool,
) -> None:
    """Bounded sequential runner: executes 1 section matrix at a time with atomic per-section credit deduction."""
    from backend.routers.analysis import _run_pipeline_task

    try:
        for entry in queue_entries:
            bid = entry["bucket_id"]
            sid = entry.get("session_id")
            if entry.get("status") == "skipped":
                continue

            # Reserve entitlement atomically right before this section executes
            prep_db = SessionLocal()
            try:
                user_obj = prep_db.query(UserModel).filter(UserModel.id == user_id).first()
                sess_obj = (
                    prep_db.query(SessionModel)
                    .filter(SessionModel.id == sid, SessionModel.user_id == user_id)
                    .first()
                )
                if not user_obj or not sess_obj:
                    _update_project_batch_state(
                        project_id,
                        lambda st, b=bid: next(
                            (it.update({"status": "error", "error": "Session missing"}) for it in st.get("items", []) if it["bucket_id"] == b),
                            None,
                        ),
                    )
                    continue
                if len(sess_obj.papers) < config.MIN_PAPERS:
                    _update_project_batch_state(
                        project_id,
                        lambda st, b=bid: next(
                            (it.update({"status": "skipped", "error": f"Needs at least {config.MIN_PAPERS} PDFs"}) for it in st.get("items", []) if it["bucket_id"] == b),
                            None,
                        ),
                    )
                    continue

                if not sess_obj.entitlement_consumed:
                    entitlement_src = reserve_session_entitlement(prep_db, user_obj, sess_obj)
                    sess_obj.entitlement_source = entitlement_src
                    sess_obj.entitlement_consumed = True
                sess_obj.status = "processing"
                sess_obj.progress_step = "starting"
                sess_obj.progress_percent = 3
                sess_obj.progress_message = "Starting section 20-column extraction..."
                sess_obj.error_message = None
                prep_db.commit()
            except HTTPException as exc:
                prep_db.rollback()
                _update_project_batch_state(
                    project_id,
                    lambda st, b=bid, msg=exc.detail: next(
                        (it.update({"status": "error", "error": str(msg)}) for it in st.get("items", []) if it["bucket_id"] == b),
                        None,
                    ),
                )
                continue
            finally:
                prep_db.close()

            _update_project_batch_state(
                project_id,
                lambda st, b=bid: (
                    st.update({"active_bucket_id": b}),
                    next(
                        (it.update({"status": "processing"}) for it in st.get("items", []) if it["bucket_id"] == b),
                        None,
                    ),
                ),
            )

            try:
                res = await _run_pipeline_task(sid, run_stress_test=run_stress_test)
                final_status = res.get("status") or "done"
                extracted_cnt = len(res.get("matrices") or [])
                total_cnt = len(res.get("papers") or [])
                failed_cnt = max(0, total_cnt - extracted_cnt)
                _update_project_batch_state(
                    project_id,
                    lambda st, b=bid, fst=final_status, ec=extracted_cnt, tc=total_cnt, fc=failed_cnt: next(
                        (
                            it.update({
                                "status": fst,
                                "extracted_count": ec,
                                "total_papers": tc,
                                "failed_count": fc,
                            })
                            for it in st.get("items", [])
                            if it["bucket_id"] == b
                        ),
                        None,
                    ),
                )
            except Exception as exc:
                _update_project_batch_state(
                    project_id,
                    lambda st, b=bid, msg=str(exc): next(
                        (it.update({"status": "error", "error": msg[:240]}) for it in st.get("items", []) if it["bucket_id"] == b),
                        None,
                    ),
                )

        _update_project_batch_state(
            project_id,
            lambda st: st.update({"status": "completed", "active_bucket_id": None}),
        )
    finally:
        ACTIVE_PROJECT_BATCH_TASKS.pop(project_id, None)


@router.post("/{project_id}/run-batch-matrices", status_code=status.HTTP_202_ACCEPTED)
async def run_project_batch_matrices(
    project_id: str,
    req: RunBatchMatricesRequest = RunBatchMatricesRequest(),
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Runs 20-Column Study Matrix analysis sequentially across selected project sections (1 Credit = 1 Section).
    Pre-flight checks total Full Matrix credits upfront before launching the bounded queue.
    """
    if not is_feature_enabled("batch_matrix_queue_enabled", db):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Batch multi-section queue is currently disabled by administrator.",
        )
    existing_task = ACTIVE_PROJECT_BATCH_TASKS.get(project_id)
    if existing_task and not existing_task.done():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A multi-section batch run is already executing for this project.",
        )

    proj = get_owned_project_or_404(db, project_id, current_user.id)
    subtopics = _safe_json_loads(proj.subtopics_json, [])
    if not isinstance(subtopics, list) or not subtopics:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No sub-topic sections defined yet.")

    target_set = set(req.bucket_ids) if req.bucket_ids else None
    selected_idxs = [
        idx
        for idx, b in enumerate(subtopics)
        if target_set is None or str(b.get("bucket_id") or b.get("id") or "") in target_set
    ]
    if not selected_idxs:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No matching sections selected.")

    eff_fallback = (
        req.allow_abstract_fallback
        if req.allow_abstract_fallback is not None
        else is_feature_enabled("abstract_fallback_default", db)
    )
    # Materialize sections first to determine exact paper readiness & credits needed
    queue_items: List[Dict[str, Any]] = []
    credits_needed = 0
    for b_idx in selected_idxs:
        b = subtopics[b_idx]
        bid = str(b.get("bucket_id") or b.get("id") or f"section_{b_idx + 1}")
        mat = await _materialize_bucket_session(
            db=db,
            proj=proj,
            user=current_user,
            bucket_idx=b_idx,
            subtopics=subtopics,
            allow_abstract_fallback=bool(eff_fallback),
            is_confidential=req.is_confidential,
        )
        sess: SessionModel = mat["session"]
        if mat["total_papers_in_session"] < config.MIN_PAPERS:
            queue_items.append({
                "bucket_id": bid,
                "subtopic_title": b.get("subtopic_title") or f"Section {b_idx + 1}",
                "session_id": sess.id,
                "paper_count": mat["total_papers_in_session"],
                "status": "skipped",
                "error": f"Needs at least {config.MIN_PAPERS} full-text PDFs (found {mat['total_papers_in_session']}).",
            })
            continue
        if not sess.entitlement_consumed:
            credits_needed += 1
        queue_items.append({
            "bucket_id": bid,
            "subtopic_title": b.get("subtopic_title") or f"Section {b_idx + 1}",
            "session_id": sess.id,
            "paper_count": mat["total_papers_in_session"],
            "status": "queued",
            "error": None,
        })

    db.commit()

    runnable_count = sum(1 for q in queue_items if q["status"] == "queued")
    if runnable_count == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="None of the selected sections have at least 2 downloadable/local PDFs. Attach PDFs or enable Abstract-Only Fallback.",
        )

    is_vip_or_admin = current_user.role == "admin" or config.is_full_access_vip_email(current_user.email)
    if not is_vip_or_admin and credits_needed > 0:
        sub = get_active_subscription(db, current_user.id)
        sub_left = max(0, (sub.monthly_quota or 0) - (sub.quota_used or 0)) if sub else 0
        available = int(current_user.full_review_credits or 0) + int(sub_left)
        if available < credits_needed:
            rec_pkg = (
                "mod_matrix_29"
                if credits_needed <= 1
                else ("pack_5_199" if credits_needed <= 5 else ("fortnight_249" if credits_needed <= 8 else "thesis_pass_899"))
            )
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail={
                    "message": (
                        f"Selected {credits_needed} section(s) require {credits_needed} Full Matrix Credit(s), "
                        f"but your wallet has {available}."
                    ),
                    "credits_needed": credits_needed,
                    "credits_available": available,
                    "recommended_package": rec_pkg,
                },
            )

    batch_state = {
        "status": "running",
        "started_at": utcnow().isoformat(),
        "credits_required": credits_needed,
        "active_bucket_id": None,
        "items": queue_items,
    }
    proj.batch_job_json = json.dumps(batch_state, ensure_ascii=False)
    db.commit()

    task = asyncio.create_task(
        _run_project_batch_queue_task(
            project_id=proj.id,
            user_id=current_user.id,
            queue_entries=queue_items,
            run_stress_test=req.run_stress_test,
        )
    )
    ACTIVE_PROJECT_BATCH_TASKS[proj.id] = task
    return {
        "ok": True,
        "project_id": proj.id,
        "credits_required": credits_needed,
        "batch_job": batch_state,
    }


@router.get("/{project_id}/batch-status")
def get_project_batch_status(
    project_id: str,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Returns live per-section progress for an active or completed multi-section batch run."""
    proj = get_owned_project_or_404(db, project_id, current_user.id)
    batch_job = _safe_json_loads(getattr(proj, "batch_job_json", None), None) or {"status": "idle", "items": []}
    sids = [it.get("session_id") for it in batch_job.get("items", []) if it.get("session_id")]
    sess_map: Dict[str, SessionModel] = {}
    if sids:
        for s in db.query(SessionModel).filter(SessionModel.id.in_(sids), SessionModel.user_id == current_user.id).all():
            sess_map[s.id] = s

    enriched_items = []
    for it in batch_job.get("items", []):
        copy_it = dict(it)
        s = sess_map.get(copy_it.get("session_id") or "")
        if s:
            copy_it["session_status"] = s.status
            copy_it["progress_percent"] = s.progress_percent
            copy_it["progress_message"] = s.progress_message
            copy_it["total_papers"] = len(s.papers)
            copy_it["extracted_count"] = sum(1 for p in s.papers if p.extraction_status == "done")
            copy_it["failed_count"] = sum(1 for p in s.papers if p.extraction_status == "failed")
            copy_it["pending_count"] = sum(1 for p in s.papers if p.extraction_status not in {"done", "failed"})
        enriched_items.append(copy_it)

    batch_job["items"] = enriched_items
    return {"project_id": proj.id, "batch_job": batch_job}
