"""Authenticated Research Project CRUD, Top-Down AI Blueprint, Bottom-Up Clustering, Meta-Synthesis & PRISMA Router."""

import json
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend import config
from backend.database import get_db
from backend.models import (
    AIUsageLogModel,
    LibraryPaperModel,
    ManuscriptModel,
    ResearchProjectModel,
    SessionModel,
    UserModel,
)
from backend.security import get_client_ip, get_current_user, rate_limiter, record_audit_log
from backend.services.gemini_service import AIConfigurationError, AIProviderError, get_ai_provider
from backend.services.prisma_service import (
    build_prisma_2020_svg,
    build_prisma_protocol_summary,
    normalize_prisma_stats,
)
from backend.services.retrieval_index_service import cluster_papers_into_subtopics

router = APIRouter(prefix="/api/projects", tags=["projects"])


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
            .order_by(SessionModel.created_at.desc())
            .all()
        )
        out["sessions"] = [
            {
                "session_id": s.id,
                "topic": s.topic,
                "subtopic_label": s.subtopic_label,
                "mode": s.mode,
                "status": s.status,
                "paper_count": len(s.papers),
                "created_at": s.created_at.isoformat() if s.created_at else None,
            }
            for s in sess_rows
        ]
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

    topic = (req.overarching_topic or proj.overarching_topic).strip()
    try:
        raw_bp, metrics = await provider.generate_subtopic_blueprint(
            overarching_topic=topic,
            target_buckets=req.target_buckets,
        )
    except AIConfigurationError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except AIProviderError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    raw_subtopics = list(raw_bp.get("subtopics") or [])[: req.target_buckets]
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
        AIUsageLogModel(
            user_id=current_user.id,
            session_id=None,
            stage=metrics.stage,
            model_name=metrics.model_name,
            input_tokens=metrics.input_tokens,
            output_tokens=metrics.output_tokens,
            estimated_cost_usd=metrics.estimated_cost_usd,
            latency_ms=metrics.latency_ms,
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

    buckets = cluster_papers_into_subtopics(paper_dicts, max_bucket_size=req.max_bucket_size)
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
        AIUsageLogModel(
            user_id=current_user.id,
            session_id=None,
            stage="meta_synthesis",
            model_name=metrics.model_name,
            input_tokens=metrics.input_tokens,
            output_tokens=metrics.output_tokens,
            estimated_cost_usd=metrics.estimated_cost_usd,
            latency_ms=metrics.latency_ms,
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
